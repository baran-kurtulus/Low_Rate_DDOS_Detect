"""İstatistik toplayıcı: BaseSwitch + T = 3 s'lik akış sorgusu + ham ve canlı kayıt.

Çalıştırma (depo kökünden, .venv etkin):
    LOWRATE_RUN_ID=deneme LOWRATE_OUT_DIR=data/raw/deneme \
        ryu-manager controller/stats_collector.py

Ortam değişkenleri:
    LOWRATE_RUN_ID      koşu kimliği (varsayılan "manual")
    LOWRATE_OUT_DIR     çıktı dizini (varsayılan data/raw/<run_id>)
    LOWRATE_FLOW_LIMIT  tablo doluluğu paydası (varsayılan 1000)
    LOWRATE_POLL_PERIOD sorgu periyodu T, s (varsayılan 3; model T = 3 ile eğitildi)

Bu dosya yalnızca Ryu bağdaştırıcısıdır: olayları collector_core'a iletir.
Öznitelik mantığı controller/features.py'de, dosya biçimi raw_schema.py'de.
Olay işleyicileri disk G/Ç'si yapmaz; tamponlar sorgu döngüsünde boşaltılır.
Toplamada engelleme yoktur (blocked_sources boş kalır).
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import psutil  # noqa: E402
from ryu.controller import ofp_event  # noqa: E402
from ryu.controller.handler import DEAD_DISPATCHER, MAIN_DISPATCHER, set_ev_cls  # noqa: E402
from ryu.lib import hub  # noqa: E402

from base_switch import BaseSwitch  # noqa: E402
from collector_core import CollectorCore  # noqa: E402

POLL_PERIOD = float(os.environ.get("LOWRATE_POLL_PERIOD", "3"))
if POLL_PERIOD <= 0:
    raise ValueError("LOWRATE_POLL_PERIOD pozitif olmalı")
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_L4 = (("l4_src", ("tcp_src", "udp_src")), ("l4_dst", ("tcp_dst", "udp_dst")))


def flow_record(match_get, stat):
    """OFPFlowStats / OFPFlowRemoved -> features.py akış kaydı."""
    rec = {"priority": stat.priority, "eth_type": match_get("eth_type"),
           "ipv4_src": match_get("ipv4_src"), "ipv4_dst": match_get("ipv4_dst"),
           "ip_proto": match_get("ip_proto"), "in_port": match_get("in_port")}
    for out, names in _L4:
        val = None
        for name in names:
            val = match_get(name)
            if val is not None:
                break
        rec[out] = val
    rec.update(duration_sec=stat.duration_sec, duration_nsec=stat.duration_nsec,
               packet_count=stat.packet_count, byte_count=stat.byte_count)
    return rec


class StatsCollector(BaseSwitch):
    # IPS kontrolcüsü True yapar: kendi silmelerinin FlowRemoved'ları öznitelik
    # üretmez (features.FeatureExtractor.ignore_deleted).
    IGNORE_DELETED = False

    def __init__(self, *args, **kwargs):
        super(StatsCollector, self).__init__(*args, **kwargs)
        run_id = os.environ.get("LOWRATE_RUN_ID", "manual")
        out_dir = os.environ.get("LOWRATE_OUT_DIR",
                                 os.path.join(REPO_DIR, "data", "raw", run_id))
        flow_limit = int(os.environ.get("LOWRATE_FLOW_LIMIT", "1000"))
        self.core = CollectorCore(out_dir, run_id, flow_limit, POLL_PERIOD,
                                  ignore_deleted=self.IGNORE_DELETED)
        self.proc = psutil.Process()
        self.proc.cpu_percent(None)
        self.poll_id = 0
        self._known_ips = set()
        self._parts = {}         # dpid -> birikmiş akış kayıtları (REPLY_MORE)
        self._sent_at = {}       # dpid -> istek gönderim zamanı
        self._cycle = None       # {"poll_id", "start", "pending", "last", "n_flows"}
        self.logger.info("stats_collector: run_id=%s out=%s flow_limit=%s",
                         run_id, out_dir, flow_limit)
        self.monitor_thread = hub.spawn(self._monitor)

    # ---------------------------------------------------------- sorgu döngüsü
    def _monitor(self):
        while True:
            try:
                self._tick()
            except Exception:  # döngü asla ölmemeli
                self.logger.exception("sorgu döngüsü hatası")
            hub.sleep(POLL_PERIOD)

    def _tick(self):
        self._sync_locations(time.time())
        self.core.flush(self._load_row())
        self.poll_id += 1
        now = time.time()
        self._cycle = {"poll_id": self.poll_id, "start": now, "last": None,
                       "pending": set(self.datapaths), "n_flows": 0}
        for dpid, dp in list(self.datapaths.items()):
            self._parts[dpid] = []
            self._sent_at[dpid] = now
            dp.send_msg(dp.ofproto_parser.OFPFlowStatsRequest(dp))

    def _load_row(self):
        c = self._cycle
        if c is None:
            return None
        cycle_ms = None
        if not c["pending"] and c["last"] is not None:
            cycle_ms = round((c["last"] - c["start"]) * 1000.0, 3)
        infer_ms, infer_rows = self._take_infer_stats()
        return {"ts": round(time.time(), 6), "poll_id": c["poll_id"],
                "infer_ms": infer_ms, "infer_rows": infer_rows,
                "cycle_ms": cycle_ms, "n_flows": c["n_flows"],
                "cpu_percent": self.proc.cpu_percent(None),
                "rss_mb": round(self.proc.memory_info().rss / 1e6, 3)}

    def _sync_locations(self, ts):
        for ip, (dpid, port) in list(self.ip_to_location.items()):
            if ip not in self._known_ips:
                self._known_ips.add(ip)
                self.core.location(ts, ip, dpid, port)

    # ---------------------------------------------------------------- olaylar
    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def flow_stats_reply_handler(self, ev):
        try:
            msg = ev.msg
            dp = msg.datapath
            parts = self._parts.setdefault(dp.id, [])
            parts.extend(flow_record(s.match.get, s) for s in msg.body)
            if msg.flags & dp.ofproto.OFPMPF_REPLY_MORE:
                return
            now = time.time()
            flows = self._parts.pop(dp.id, [])
            sent = self._sent_at.get(dp.id, now)
            switch = {"packet_in_total": self.packet_in_count.get(dp.id, 0),
                      "table_full_errors_total": self.table_full_errors.get(dp.id, 0),
                      "flow_count": len(flows),
                      "reply_latency_ms": round((now - sent) * 1000.0, 3)}
            self._sync_locations(now)
            poll_id = self._cycle["poll_id"] if self._cycle else 0
            rows = self.core.poll_complete(now, dp.id, poll_id, flows, switch)
            if self._cycle is not None:
                self._cycle["pending"].discard(dp.id)
                self._cycle["last"] = time.time()
                self._cycle["n_flows"] += len(flows)
            self._on_poll_rows(dp.id, flows, rows)
        except Exception:
            self.logger.exception("FlowStatsReply işlenemedi")

    @set_ev_cls(ofp_event.EventOFPFlowRemoved, MAIN_DISPATCHER)
    def flow_removed_handler(self, ev):
        try:
            msg = ev.msg
            now = time.time()
            self._sync_locations(now)
            flow = flow_record(msg.match.get, msg)
            self._on_flow_removed_raw(msg.datapath.id, flow, msg)
            row = self.core.flow_removed(now, msg.datapath.id, flow, msg.reason)
            if row is not None:
                self._on_removed_row(row, flow, msg.reason)
        except Exception:
            self.logger.exception("FlowRemoved işlenemedi")

    # ----------------------------------------------------------------- kancalar
    # sdn_ips_controller geçersiz kılar; toplayıcıda boştur.
    def _on_poll_rows(self, dpid, flows, rows):
        """Sorgu yanıtı: ham akış kayıtları (DROP dahil) ve canlı öznitelik satırları."""

    def _take_infer_stats(self):
        """(son sorgu döngüsündeki toplam tahmin süresi ms, satır sayısı)."""
        return None, None

    def _on_removed_row(self, row, flow, reason):
        """FlowRemoved'dan üretilen öznitelik satırı (yalnız normal IP kuralları)."""

    def _on_flow_removed_raw(self, dpid, flow, msg):
        """Her FlowRemoved (DROP kuralları dahil)."""

    @set_ev_cls(ofp_event.EventOFPStateChange, DEAD_DISPATCHER)
    def state_change_handler(self, ev):
        dp = ev.datapath
        if dp.id is not None and self.datapaths.get(dp.id) is dp:
            del self.datapaths[dp.id]
            if self._cycle is not None:
                self._cycle["pending"].discard(dp.id)
            self.logger.info("anahtarlayıcı ayrıldı: dpid=%s", dp.id)

    def stop(self):
        # Kapanış kancasına güvenilmez (spec); yine de son tamponu yazmayı dene.
        try:
            self.core.flush(self._load_row())
        except Exception:
            self.logger.exception("son flush başarısız")
        super(StatsCollector, self).stop()
