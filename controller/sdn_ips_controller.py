"""Canlı tespit ve otomatik engelleme (H8): StatsCollector + dedektör + DROP.

Çalıştırma (depo kökünden, .venv etkin; önce `sudo mn -c`):
    LOWRATE_DETECTOR=ml LOWRATE_RUN_ID=deneme ryu-manager controller/sdn_ips_controller.py

Ortam değişkenleri (stats_collector'ınkilere ek olarak):
    LOWRATE_DETECTOR        ml | threshold_volume | threshold_flow | none (varsayılan ml)
    LOWRATE_MODEL           ML paketi (varsayılan ml/models/model.joblib)
    LOWRATE_THRESHOLDS      eşikler (varsayılan ml/models/thresholds.json)
    LOWRATE_CONFIRM_WINDOW  onay penceresi, s (30)
    LOWRATE_CONFIRM_MIN     pencerede gereken tespit (2)
    LOWRATE_DROP_TIMEOUT    DROP hard_timeout, s (60)
    LOWRATE_RENEW_WINDOW    DROP sayacı bu kadar s içinde arttıysa yenile (10)
    LOWRATE_BLOCK_MODE      flow (varsayılan) | port. port yalnızca H9 karşılaştırma
                            deneyi içindir: saldırganın portundan giren her şey düşer.
    LOWRATE_REPLY_GATE      1: kurbandan yanıt alan düşük hızlı UDP engellenmez, alarm
                            verilir (ips_core.ReplyGate); varsayılan 0

Spec: docs/superpowers/specs/2026-12-14-h8-ips-kontrolcu-design.md. Telemetri ve
öznitelikler stats_collector ile aynıdır; karar mantığı ips_core'dadır. Poll
satırları geldiği anda, FlowRemoved satırları 0,5 s'lik toplu tahminle
sınıflandırılır. Engelleme: (ipv4_src, ipv4_dst, ip_proto) kuralları tüm
anahtarlayıcılarda silinir, ardından DROP kenar anahtarlayıcıya yazılır.
Kararlar <out_dir>/mitigation_log.csv'ye yazılır.
"""

import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(REPO_DIR, "topology"))

from ryu.controller import ofp_event  # noqa: E402
from ryu.controller.handler import MAIN_DISPATCHER, set_ev_cls  # noqa: E402
from ryu.lib import hub  # noqa: E402
from ryu.ofproto import ofproto_v1_3  # noqa: E402

import raw_schema as rs  # noqa: E402
import roles  # noqa: E402
from base_switch import (PRIORITY_DROP, delete_host_mod, delete_source_mod,  # noqa: E402
                         drop_mod, drop_port_mod)
from detectors import MLDetector, load_thresholds  # noqa: E402
from ips_core import Block, IPSCore, ReplyGate  # noqa: E402
from stats_collector import POLL_PERIOD, StatsCollector  # noqa: E402

DETECTORS = ("ml", "threshold_volume", "threshold_flow", "none")
BLOCK_MODES = ("flow", "port")
REMOVED_BATCH_S = 0.5


def load_config(environ):
    det = environ.get("LOWRATE_DETECTOR", "ml")
    if det not in DETECTORS:
        raise ValueError("bilinmeyen dedektör %r; seçenekler: %s"
                         % (det, ", ".join(DETECTORS)))
    mode = environ.get("LOWRATE_BLOCK_MODE", "flow")
    if mode not in BLOCK_MODES:
        raise ValueError("bilinmeyen engelleme modu %r; seçenekler: %s"
                         % (mode, ", ".join(BLOCK_MODES)))
    gate = environ.get("LOWRATE_REPLY_GATE", "0")
    if gate not in ("0", "1"):
        raise ValueError("LOWRATE_REPLY_GATE 0 ya da 1 olmalı: %r" % gate)
    models = os.path.join(REPO_DIR, "ml", "models")
    return {"detector": det, "block_mode": mode, "reply_gate": gate == "1",
            "model": environ.get("LOWRATE_MODEL", os.path.join(models, "model.joblib")),
            "thresholds": environ.get("LOWRATE_THRESHOLDS",
                                      os.path.join(models, "thresholds.json")),
            "window_s": float(environ.get("LOWRATE_CONFIRM_WINDOW", "30")),
            "min_detections": int(environ.get("LOWRATE_CONFIRM_MIN", "2")),
            "drop_timeout": int(environ.get("LOWRATE_DROP_TIMEOUT", "60")),
            "renew_window_s": float(environ.get("LOWRATE_RENEW_WINDOW", "10"))}


def make_detector(cfg):
    det = cfg["detector"]
    if det == "none":
        return None
    if det == "ml":
        return MLDetector(bundle_path=cfg["model"])
    return load_thresholds(cfg["thresholds"])[det]


def write_ips_config(out_dir, cfg):
    """Koşu dizinine dedektör yapılandırması; build_features oynatması bu
    dosyayı görünce silme nedenli FlowRemoved'ları öznitelikten çıkarır."""
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, rs.IPS_CONFIG), "w") as fh:
        json.dump(dict(cfg, ignore_deleted=True, poll_period=POLL_PERIOD), fh, indent=1, sort_keys=True)


class SDNIPSController(StatsCollector):
    IGNORE_DELETED = True

    def __init__(self, *args, **kwargs):
        super(SDNIPSController, self).__init__(*args, **kwargs)
        self.cfg = load_config(os.environ)
        write_ips_config(self.core.out_dir, self.cfg)
        self.detector = make_detector(self.cfg)   # model bir kez yüklenir
        self.ips = IPSCore(self.detector, self.cfg["detector"], roles.WHITELIST_IPS,
                           self.cfg["window_s"], self.cfg["min_detections"],
                           self.cfg["renew_window_s"],
                           ReplyGate() if self.cfg["reply_gate"] else None)
        self.core.extractor.reply_columns = self.cfg["reply_gate"]
        self._removed_buf = []
        self._drop_xids = {}     # (dpid, xid) -> (src, dst, proto)
        self._rejected = set()   # DROP'u reddedilen anahtarlar; sonraki tick'te yeniden denenir
        self._port_keys = {}     # port modu: (dpid, in_port) -> engeli başlatan anahtar
        self._infer = [0.0, 0]   # döngü başına toplam tahmin süresi (ms), satır
        name = getattr(self.detector, "bundle", {}).get("name", "") if self.detector else ""
        self.logger.info("sdn_ips_controller: dedektör=%s %s yapılandırma=%s",
                         self.cfg["detector"], name, self.cfg)
        if self.detector is not None:
            hub.spawn(self._removed_loop)

    # ------------------------------------------------------------- tahmin
    def _on_poll_rows(self, dpid, flows, rows):
        now = time.time()
        for f in flows:
            if f["priority"] == PRIORITY_DROP:
                key = self._drop_key(dpid, f)
                if key is not None:
                    self.ips.on_drop_stats(now, key[0], key[1], key[2], f["packet_count"],
                                           dpid=dpid)
        if self.detector is not None:
            self._classify(rows)

    def _classify(self, rows):
        t0 = time.perf_counter()
        blocks = self.ips.on_rows(rows)
        self._infer[0] += (time.perf_counter() - t0) * 1000.0
        self._infer[1] += len(rows)
        for b in blocks:
            self._apply_block(b)

    def _take_infer_stats(self):
        inf = getattr(self, "_infer", None)   # ilk tick __init__ bitmeden gelebilir
        if inf is None or self.detector is None:
            return None, None
        self._infer = [0.0, 0]
        return round(inf[0], 3), inf[1]

    def _on_removed_row(self, row, flow, reason):
        if self.detector is not None:
            self._removed_buf.append(row)

    def _removed_loop(self):
        while True:
            hub.sleep(REMOVED_BATCH_S)
            try:
                self._flush_removed()
            except Exception:
                self.logger.exception("FlowRemoved toplu tahmini başarısız")

    def _flush_removed(self):
        if not self._removed_buf:
            return
        rows, self._removed_buf = self._removed_buf, []
        self._classify(rows)

    # ---------------------------------------------------------- engelleme
    def _drop_key(self, dpid, flow):
        """DROP kuralının engel anahtarı; port kuralında eşleme alanları boştur."""
        if flow["ipv4_src"] is None:
            return self._port_keys.get((dpid, flow.get("in_port")))
        return flow["ipv4_src"], flow["ipv4_dst"], flow["ip_proto"]

    def _install_port_drop(self, key, loc, edge):
        self._forget_xids(key)
        for dp in list(self.datapaths.values()):
            dp.send_msg(delete_host_mod(dp, key[0]))
        mod = drop_port_mod(edge, loc[1], self.cfg["drop_timeout"])
        self._drop_xids[(edge.id, edge.set_xid(mod))] = key
        edge.send_msg(mod)
        self._port_keys[(edge.id, loc[1])] = key
        return edge

    def _port_already_blocked(self, src):
        loc = self.ip_to_location.get(src)
        return loc is not None and tuple(loc) in self._port_keys

    def _install_drop(self, key):
        """Önce sil, sonra DROP yaz. Kenar datapath'i döner (konum yoksa None)."""
        src, dst, proto = key
        loc = self.ip_to_location.get(src)
        if self.cfg["block_mode"] == "port" and loc and loc[0] in self.datapaths:
            return self._install_port_drop(key, loc, self.datapaths[loc[0]])
        dps = list(self.datapaths.values())
        self._forget_xids(key)
        for dp in dps:
            dp.send_msg(delete_source_mod(dp, src, dst, proto))
        edge = self.datapaths.get(loc[0]) if loc else None
        for dp in ([edge] if edge is not None else dps):
            mod = drop_mod(dp, src, dst, proto, self.cfg["drop_timeout"])
            self._drop_xids[(dp.id, dp.set_xid(mod))] = key
            dp.send_msg(mod)
        return edge

    def _retry_rejected(self):
        """Tablo doluyken reddedilen DROP'lar: engel açık kaldıkça her sorgu
        döngüsünde yeniden denenir; aksi hâlde kural hiç yazılmadan engelli sayılır."""
        keys, self._rejected = self._rejected, set()
        for key in keys:
            if key in self.blocked_sources:
                edge = self._install_drop(key)
                self.ips.log(time.time(), "drop_retry", key[0], key[1], key[2],
                             edge.id if edge is not None else None)

    def _apply_block(self, block, renew=False):
        key = (block.src, block.dst, block.proto)
        if self.cfg["block_mode"] == "port" and not renew \
                and self._port_already_blocked(block.src):
            self.ips.confirm.unblock(key)   # port zaten kapalı; ayrı engel açılmaz
            return
        edge = self._install_drop(key)
        self.blocked_sources.add(key)
        self.ips.mark_blocked(block, edge.id if edge is not None else None, renew=renew,
                              detail=None if edge is not None else "location_unknown")
        self.logger.info("%s: %s -> %s proto=%s dpid=%s skor=%s", "yenilendi" if renew
                         else "ENGELLENDİ", block.src, block.dst, block.proto,
                         edge.id if edge is not None else "tümü", block.score)

    def _forget_xids(self, key):
        self._drop_xids = {k: v for k, v in self._drop_xids.items() if v != key}

    def _on_flow_removed_raw(self, dpid, flow, msg):
        if flow["priority"] != PRIORITY_DROP:
            return
        # Kendi silme mesajımızın (yenileme sırasında diğer anahtarlayıcılardaki
        # DROP'lar) sonucu: karar konusu değil; aksi hâlde yenileme kendini besler.
        if msg is not None and msg.reason == ofproto_v1_3.OFPRR_DELETE:
            return
        now = time.time()
        key = self._drop_key(dpid, flow)
        if key is None:
            return
        self._port_keys.pop((dpid, flow.get("in_port")), None)
        decision = self.ips.on_drop_removed(now, key[0], key[1], key[2],
                                            flow["packet_count"], dpid=dpid)
        if decision == "renew":
            self._apply_block(Block(key[0], key[1], key[2], now, None), renew=True)
        elif decision == "unblock":
            self.blocked_sources.discard(key)
            self._forget_xids(key)
            self.logger.info("engel kalktı: %s -> %s proto=%s", *key)

    # ------------------------------------------------------------- günlük
    def _tick(self):
        super(SDNIPSController, self)._tick()
        ips = getattr(self, "ips", None)   # ilk tick __init__ bitmeden gelebilir
        if ips is not None:
            self._retry_rejected()
            ips.flush(self.core.out_dir)

    @set_ev_cls(ofp_event.EventOFPErrorMsg, MAIN_DISPATCHER)
    def error_msg_handler(self, ev):
        super(SDNIPSController, self).error_msg_handler(ev)
        try:
            msg = ev.msg
            dp = msg.datapath
            ofp = dp.ofproto
            key = self._drop_xids.get((dp.id, msg.xid))
            if key is not None:
                self._rejected.add(key)
                self.ips.log(time.time(), "drop_rejected", key[0], key[1], key[2], dp.id,
                             detail="type=%s code=%s" % (msg.type, msg.code))
            elif (msg.type == ofp.OFPET_FLOW_MOD_FAILED
                  and msg.code == ofp.OFPFMFC_TABLE_FULL):
                n = self.table_full_errors.get(dp.id, 0)
                if n == 1 or n % 100 == 0:
                    self.ips.log(time.time(), "table_full", dpid=dp.id,
                                 detail="total=%d" % n)
        except Exception:
            self.logger.exception("OFPT_ERROR işlenemedi")

    def stop(self):
        try:
            self.ips.flush(self.core.out_dir)
        except Exception:
            self.logger.exception("mitigation_log flush başarısız")
        super(SDNIPSController, self).stop()
