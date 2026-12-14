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
from base_switch import PRIORITY_DROP, delete_source_mod, drop_mod  # noqa: E402
from detectors import MLDetector, load_thresholds  # noqa: E402
from ips_core import Block, IPSCore  # noqa: E402
from stats_collector import StatsCollector  # noqa: E402

DETECTORS = ("ml", "threshold_volume", "threshold_flow", "none")
REMOVED_BATCH_S = 0.5


def load_config(environ):
    det = environ.get("LOWRATE_DETECTOR", "ml")
    if det not in DETECTORS:
        raise ValueError("bilinmeyen dedektör %r; seçenekler: %s"
                         % (det, ", ".join(DETECTORS)))
    models = os.path.join(REPO_DIR, "ml", "models")
    return {"detector": det,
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
        json.dump(dict(cfg, ignore_deleted=True), fh, indent=1, sort_keys=True)


class SDNIPSController(StatsCollector):
    IGNORE_DELETED = True

    def __init__(self, *args, **kwargs):
        super(SDNIPSController, self).__init__(*args, **kwargs)
        self.cfg = load_config(os.environ)
        write_ips_config(self.core.out_dir, self.cfg)
        self.detector = make_detector(self.cfg)   # model bir kez yüklenir
        self.ips = IPSCore(self.detector, self.cfg["detector"], roles.WHITELIST_IPS,
                           self.cfg["window_s"], self.cfg["min_detections"],
                           self.cfg["renew_window_s"])
        self._removed_buf = []
        self._drop_xids = {}     # (dpid, xid) -> (src, dst, proto)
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
                self.ips.on_drop_stats(now, f["ipv4_src"], f["ipv4_dst"], f["ip_proto"],
                                       f["packet_count"], dpid=dpid)
        if self.detector is not None:
            for b in self.ips.on_rows(rows):
                self._apply_block(b)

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
        for b in self.ips.on_rows(rows):
            self._apply_block(b)

    # ---------------------------------------------------------- engelleme
    def _apply_block(self, block, renew=False):
        key = (block.src, block.dst, block.proto)
        loc = self.ip_to_location.get(block.src)
        dps = list(self.datapaths.values())
        self._forget_xids(key)
        for dp in dps:
            dp.send_msg(delete_source_mod(dp, block.src, block.dst, block.proto))
        edge = self.datapaths.get(loc[0]) if loc else None
        for dp in ([edge] if edge is not None else dps):
            mod = drop_mod(dp, block.src, block.dst, block.proto, self.cfg["drop_timeout"])
            self._drop_xids[(dp.id, dp.set_xid(mod))] = key
            dp.send_msg(mod)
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
        key = (flow["ipv4_src"], flow["ipv4_dst"], flow["ip_proto"])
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
