"""Öznitelik hesabının tek kaynağı (CLAUDE.md > Telemetri ve öznitelikler).

Canlı toplayıcı (stats_collector -> collector_core) ve çevrimdışı yeniden
oynatma (ml/build_features.py) bu sınıfı aynı çağrı sırasıyla besler; öznitelik
mantığını başka yerde yeniden yazma. Saf Python, Python 3.9 uyumlu; Ryu import
etmez.

Girdi biçimleri:
  akış kaydı (dict): priority, eth_type, ipv4_src, ipv4_dst, ip_proto, l4_src,
      l4_dst, duration_sec, duration_nsec, packet_count, byte_count
      (eksik eşleme alanı None)
  anahtarlayıcı kaydı (dict): packet_in_total, table_full_errors_total,
      flow_count, reply_latency_ms

Kurallar (spec: docs/superpowers/specs/2026-12-13-h5-veri-toplama-design.md):
  - Satır yalnızca IPv4, priority 10 ve kaynağın kenar anahtarlayıcısındaki
    kayıt için üretilir (karar 14). Priority 0 yalnızca table-miss hızında
    kullanılır; priority 100 (DROP) ve L2 kayıtları atlanır.
  - Akış kimliği (dpid, ipv4_src, ipv4_dst, ip_proto, l4_src, l4_dst). Kayıt
    bellekte yoksa ya da süre öncekinden küçükse (kural yeniden kurulmuş) ilk
    okumadır: hız = sayaç / süre. Sonra hız = Δsayaç / Δts. Sıfıra bölme yok.
  - Pencere öznitelikleri aynı poll'daki, aynı kenar anahtarlayıcıdaki, aynı
    kaynaklı akışlar üzerinden; FlowRemoved satırı son poll görüntüsünü kullanır.
  - ignore_deleted=True (yalnızca IPS koşuları): nedeni OFPRR_DELETE olan
    FlowRemoved (IPS'in engelleme sırasında sildiği kurallar) satır üretmez ve
    yeni akış hızına girmez; trafik değil, kontrolcü eylemidir. Akış bellekten
    düşülür. Toplama koşularında (varsayılan False) bu kayıtlar yalnızca ağ
    kapanırken oluşur ve eskisi gibi işlenir; eğitim verisi değişmez.
"""

TCP, UDP, ICMP = 6, 17, 1
ETH_TYPE_IP = 0x0800
PRIORITY_IP = 10
PRIORITY_TABLE_MISS = 0
MIN_DURATION = 1e-6
SINGLE_PKT_MAX = 2
REMOVED_DELETE = 2   # OFPRR_DELETE: kural kontrolcü tarafından silindi

ID_COLUMNS = ["ts", "run_id", "dpid", "source", "ipv4_src", "ipv4_dst",
              "ip_proto", "l4_src", "l4_dst"]
FLOW_COLUMNS = ["duration_s", "pps", "bps", "bytes_per_pkt", "packet_count",
                "byte_count", "proto_tcp", "proto_udp", "proto_icmp", "is_removed"]
CONTEXT_COLUMNS = ["src_flow_count", "src_distinct_dports", "src_new_flow_rate",
                   "src_single_pkt_ratio", "src_bidir_ratio", "sw_packet_in_rate",
                   "sw_table_occupancy", "sw_table_miss_rate"]
FEATURE_COLUMNS = FLOW_COLUMNS + CONTEXT_COLUMNS
# Model girdisi DEĞİLDİR; yalnızca ips_core.ReplyGate kullanır. Satırlara
# FeatureExtractor.reply_columns = True iken eklenir, diske yazılmaz.
#   flow_has_reply  aynı anahtarlayıcıda ters 5'li kural var mı (0/1)
#   reply_ratio     ters akış pps / akış pps (en çok REPLY_RATIO_MAX); akış o
#                   sorguda paket göndermediyse (sessizlik) son bilinen değer
REPLY_COLUMNS = ["flow_has_reply", "reply_ratio"]
REPLY_RATIO_MAX = 10.0


def duration_s(rec):
    return rec["duration_sec"] + rec["duration_nsec"] * 1e-9


def flow_key(dpid, rec):
    return (dpid, rec["ipv4_src"], rec["ipv4_dst"], rec["ip_proto"],
            rec["l4_src"], rec["l4_dst"])


def _is_ip_rule(rec):
    return rec["eth_type"] == ETH_TYPE_IP and rec["priority"] == PRIORITY_IP


def _rates(prev, ts, rec):
    """(pps, bps, ilk_okuma_mı). prev: (ts, süre, paket, bayt) ya da None."""
    dur = duration_s(rec)
    pkts, byts = rec["packet_count"], rec["byte_count"]
    if prev is None or dur < prev[1]:
        if dur < MIN_DURATION:
            return 0.0, 0.0, True
        return pkts / dur, byts / dur, True
    dt = ts - prev[0]
    if dt <= 0:
        return 0.0, 0.0, False
    return (pkts - prev[2]) / dt, (byts - prev[3]) / dt, False


def _zero_context():
    return dict((c, 0) for c in CONTEXT_COLUMNS)


class FeatureExtractor(object):
    def __init__(self, flow_limit, poll_period, run_id="", ignore_deleted=False):
        self.flow_limit = flow_limit
        self.ignore_deleted = ignore_deleted
        self.poll_period = poll_period
        self.run_id = run_id
        self.skipped_unknown_location = 0
        self._location = {}        # ip -> (dpid, port)
        self._prev = {}            # dpid -> {flow_key: (ts, süre, paket, bayt)}
        self._prev_poll = {}       # dpid -> (ts, packet_in_total)
        self._prev_miss = {}       # dpid -> (ts, süre, paket, bayt)
        self._snapshot = {}        # (dpid, src) -> bağlam öznitelikleri
        self.reply_columns = False
        self._both = {}            # dpid -> _prev gibi, ama iki yönün akışları
        self._reply = {}           # dpid -> {flow_key: (flow_has_reply, reply_ratio)}
        self._unseen_removed = {}  # (dpid, src) -> hiç okunmadan silinen akış sayısı

    # ------------------------------------------------------------------ olaylar
    def on_location(self, ts, ip, dpid, port):
        self._location.setdefault(ip, (dpid, port))

    def on_poll(self, ts, dpid, flows, switch):
        prev_poll = self._prev_poll.get(dpid)
        dt = ts - prev_poll[0] if prev_poll is not None else self.poll_period
        if dt <= 0:
            dt = self.poll_period

        sw_ctx = self._switch_context(ts, dpid, flows, switch, prev_poll, dt)
        self._prev_poll[dpid] = (ts, switch["packet_in_total"])

        ip_flows = [f for f in flows if _is_ip_rule(f)]
        present = set(flow_key(dpid, f) for f in ip_flows)
        old = self._prev.get(dpid, {})
        new_mem = {}
        by_src = {}   # src -> [(rec, pps, bps, first)]
        for rec in ip_flows:
            loc = self._location.get(rec["ipv4_src"])
            if loc is None:
                self.skipped_unknown_location += 1
                continue
            if loc[0] != dpid:
                continue
            key = flow_key(dpid, rec)
            pps, bps, first = _rates(old.get(key), ts, rec)
            new_mem[key] = (ts, duration_s(rec), rec["packet_count"],
                            rec["byte_count"])
            by_src.setdefault(rec["ipv4_src"], []).append((rec, pps, bps, first))
        self._prev[dpid] = new_mem
        if self.reply_columns:
            self._update_reply(ts, dpid, ip_flows)

        rows = []
        for src, items in by_src.items():
            ctx = dict(sw_ctx)
            ctx.update(self._window_context(dpid, src, items, present, dt))
            self._snapshot[(dpid, src)] = ctx
            for rec, pps, bps, _first in items:
                rows.append(self._row(ts, dpid, "stats", rec, pps, bps, 0, ctx))
        return rows

    def on_flow_removed(self, ts, dpid, flow, reason=None):
        if not _is_ip_rule(flow):
            return None
        loc = self._location.get(flow["ipv4_src"])
        if loc is None or loc[0] != dpid:
            return None
        key = flow_key(dpid, flow)
        mem = self._prev.get(dpid, {})
        prev = mem.pop(key, None)
        if self.ignore_deleted and reason == REMOVED_DELETE:
            return None
        if prev is None:
            k = (dpid, flow["ipv4_src"])
            self._unseen_removed[k] = self._unseen_removed.get(k, 0) + 1
        pps, bps, _first = _rates(prev, ts, flow)
        ctx = self._snapshot.get((dpid, flow["ipv4_src"])) or _zero_context()
        row = self._row(ts, dpid, "removed", flow, pps, bps, 1, ctx)
        self._reply.get(dpid, {}).pop(key, None)
        return row

    # ---------------------------------------------------------------- yardımcı
    def _update_reply(self, ts, dpid, ip_flows):
        """Her akışın ters yöndeki akışa göre yanıt oranı (bkz. REPLY_COLUMNS)."""
        old, last = self._both.get(dpid, {}), self._reply.get(dpid, {})
        mem, pps, out = {}, {}, {}
        for rec in ip_flows:
            k = flow_key(dpid, rec)
            pps[k] = _rates(old.get(k), ts, rec)[0]
            mem[k] = (ts, duration_s(rec), rec["packet_count"], rec["byte_count"])
        for k, fwd in pps.items():
            rev = pps.get((k[0], k[2], k[1], k[3], k[5], k[4]))
            if fwd > 0:
                out[k] = (int(rev is not None),
                          min(rev / fwd, REPLY_RATIO_MAX) if rev else 0.0)
            else:
                out[k] = last.get(k, (int(rev is not None), 0.0))
        self._both[dpid], self._reply[dpid] = mem, out

    def _switch_context(self, ts, dpid, flows, switch, prev_poll, dt):
        if prev_poll is None:
            pin_rate = 0.0
        else:
            pin_rate = (switch["packet_in_total"] - prev_poll[1]) / dt
        occupancy = len(flows) / self.flow_limit if self.flow_limit > 0 else 0.0
        miss_rate = 0.0
        for rec in flows:
            if rec["priority"] == PRIORITY_TABLE_MISS and rec["eth_type"] is None:
                miss_rate, _bps, _first = _rates(self._prev_miss.get(dpid), ts, rec)
                self._prev_miss[dpid] = (ts, duration_s(rec), rec["packet_count"],
                                         rec["byte_count"])
                break
        return {"sw_packet_in_rate": pin_rate, "sw_table_occupancy": occupancy,
                "sw_table_miss_rate": miss_rate}

    def _window_context(self, dpid, src, items, present, dt):
        n = len(items)
        dports = set(r["l4_dst"] for r, _p, _b, _f in items if r["l4_dst"] is not None)
        single = sum(1 for r, _p, _b, _f in items if r["packet_count"] <= SINGLE_PKT_MAX)
        bidir = sum(1 for r, _p, _b, _f in items
                    if (dpid, r["ipv4_dst"], r["ipv4_src"], r["ip_proto"],
                        r["l4_dst"], r["l4_src"]) in present)
        new = sum(1 for _r, _p, _b, first in items if first)
        new += self._unseen_removed.pop((dpid, src), 0)
        return {"src_flow_count": n, "src_distinct_dports": len(dports),
                "src_new_flow_rate": new / dt,
                "src_single_pkt_ratio": single / n, "src_bidir_ratio": bidir / n}

    def _row(self, ts, dpid, source, rec, pps, bps, is_removed, ctx):
        pkts = rec["packet_count"]
        proto = rec["ip_proto"]
        row = {"ts": ts, "run_id": self.run_id, "dpid": dpid, "source": source,
               "ipv4_src": rec["ipv4_src"], "ipv4_dst": rec["ipv4_dst"],
               "ip_proto": proto, "l4_src": rec["l4_src"], "l4_dst": rec["l4_dst"],
               "duration_s": duration_s(rec), "pps": pps, "bps": bps,
               "bytes_per_pkt": rec["byte_count"] / pkts if pkts else 0.0,
               "packet_count": pkts, "byte_count": rec["byte_count"],
               "proto_tcp": int(proto == TCP), "proto_udp": int(proto == UDP),
               "proto_icmp": int(proto == ICMP), "is_removed": is_removed}
        row.update(ctx)
        if self.reply_columns:
            row["flow_has_reply"], row["reply_ratio"] = self._reply.get(dpid, {}).get(
                flow_key(dpid, rec), (0, 0.0))
        return row
