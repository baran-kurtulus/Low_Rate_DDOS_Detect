"""Ryu'dan bağımsız IPS karar çekirdeği (H8).

sdn_ips_controller olayları buraya iletir; çekirdek FlowMod göndermez, yalnızca
karar verir ve günlük tutar. Spec:
docs/superpowers/specs/2026-12-14-h8-ips-kontrolcu-design.md.

  - on_rows: canlı öznitelik satırları tek predict çağrısında sınıflandırılır;
    pozitifler ConfirmWindow'a (anahtar (ipv4_src, ipv4_dst, ip_proto),
    satırın ts'i) verilir. Çevrimdışı ml/evaluate.episode_eval ile aynı mantık;
    tek fark anahtarda hedefin de olması: engel yalnızca saldırgan -> hedef
    trafiğini keser, saldırganın başka hostlara meşru trafiği sürer ve DROP
    sayacını büyütüp engeli gereksiz yere yenilemez.
  - DROP yenileme (sayaç yöntemi): DROP kuralının sorgularda görülen sayacı
    izlenir. Kural süresi dolunca son sayaç son görülenden büyükse ya da son
    renew_window_s içinde arttıysa "renew", aksi hâlde "unblock".
  - ReplyGate (isteğe bağlı): modelin saldırı dediği, düşük hızlı ve kurbandan
    yanıt alan UDP satırı engellemeye sayılmaz; aynı onay kuralıyla "alert"
    üretir. Ses görüşmesi gibi meşru akışlar bu satırlardan ayrılamıyor.
    Sınır: yanıt alan gerçek saldırı da yalnızca alarm üretir.
  - Günlük tamponda tutulur; flush() diske yazar (olay işleyicisinde G/Ç yok).
"""

import os
from collections import namedtuple

import raw_schema as rs
from detectors import ConfirmWindow
from features import FEATURE_COLUMNS

MITIGATION_LOG = "mitigation_log.csv"
LOG_FIELDS = ["ts", "event", "ipv4_src", "ipv4_dst", "ip_proto", "dpid", "detector",
              "score", "detail"]

Block = namedtuple("Block", "src dst proto ts score")
UDP = 17


class ReplyGate(object):
    """Belirsiz satır: UDP, pps < max_pps ve reply_ratio >= min_ratio."""

    def __init__(self, min_ratio=0.5, max_pps=200.0, alert_cooldown_s=60.0):
        self.min_ratio = min_ratio
        self.max_pps = max_pps
        self.alert_cooldown_s = alert_cooldown_s

    def holds(self, row):
        return (int(row["ip_proto"]) == UDP and row["pps"] < self.max_pps
                and row.get("reply_ratio", 0.0) >= self.min_ratio)


class IPSCore(object):
    def __init__(self, detector, detector_name, whitelist=(), window_s=30.0,
                 min_detections=2, renew_window_s=10.0, reply_gate=None):
        self.detector = detector
        self.detector_name = detector_name
        self.whitelist = frozenset(whitelist)
        self.renew_window_s = renew_window_s
        self.confirm = ConfirmWindow(window_s, min_detections)
        self.reply_gate = reply_gate
        self.alerts = ConfirmWindow(window_s, min_detections)
        self._alert_ts = {}   # (src, dst, proto) -> son alarmın ts'i
        self._drops = {}   # (src, dst, proto) -> {"counts": {dpid: sayaç}, "last_grow_ts"}
        self._log = []

    # ------------------------------------------------------------------ günlük
    def log(self, ts, event, src=None, dst=None, proto=None, dpid=None, score=None,
            detail=None):
        self._log.append({"ts": round(ts, 6), "event": event, "ipv4_src": src,
                          "ipv4_dst": dst, "ip_proto": proto, "dpid": dpid,
                          "detector": self.detector_name,
                          "score": None if score is None else round(float(score), 6),
                          "detail": detail})

    def flush(self, out_dir):
        if not self._log:
            return
        os.makedirs(out_dir, exist_ok=True)
        rs.append_rows(os.path.join(out_dir, MITIGATION_LOG), LOG_FIELDS, self._log)
        del self._log[:]

    # ----------------------------------------------------------------- tespit
    def on_rows(self, rows):
        """Satırları sınıflandırır; bu çağrıda engellenecek Block listesi."""
        if not rows:
            return []
        import numpy as np
        import pandas as pd
        try:
            X = pd.DataFrame(rows)[FEATURE_COLUMNS]
            pred = np.asarray(self.detector.predict(X))
            score_fn = getattr(self.detector, "score", None)
            scores = np.asarray(score_fn(X)) if score_fn is not None else None
        except Exception as exc:
            self.log(rows[0]["ts"], "error", detail=repr(exc)[:200])
            return []
        hits = {}   # (src, dst, proto) -> [ts listesi, en yüksek skor, dpid]
        for i, r in enumerate(rows):
            if not pred[i]:
                continue
            key = (r["ipv4_src"], r["ipv4_dst"], int(r["ip_proto"]))
            if key[0] in self.whitelist:
                continue
            s = None if scores is None else float(scores[i])
            if self.reply_gate is not None and self.reply_gate.holds(r):
                self._suspect(key, r, s)
                continue
            h = hits.setdefault(key, [[], None, r.get("dpid")])
            h[0].append(r["ts"])
            if s is not None and (h[1] is None or s > h[1]):
                h[1] = s
        blocks = []
        for key, (ts_list, best, dpid) in hits.items():
            self.log(max(ts_list), "detect", key[0], key[1], key[2], dpid, best)
            for ts in sorted(ts_list):
                if self.confirm.observe(key, ts):
                    blocks.append(Block(key[0], key[1], key[2], ts, best))
                    break
        return blocks

    def _suspect(self, key, row, score):
        """Belirsiz satır: engellemez; onaylanınca alarm, soğuma süresince tekrar yok."""
        ts = row["ts"]
        detail = "reply_ratio=%.3f pps=%.1f" % (row["reply_ratio"], row["pps"])
        self.log(ts, "suspect", key[0], key[1], key[2], row.get("dpid"), score, detail)
        last = self._alert_ts.get(key)
        if last is not None and ts - last >= self.reply_gate.alert_cooldown_s:
            self.alerts.unblock(key)
            del self._alert_ts[key]
        if self.alerts.observe(key, ts):
            self._alert_ts[key] = ts
            self.log(ts, "alert", key[0], key[1], key[2], row.get("dpid"), score, detail)

    def is_blocked(self, src, dst, proto):
        return (src, dst, proto) in self.confirm.blocked

    # ------------------------------------------------------------- engelleme
    def mark_blocked(self, block, dpid, renew=False, detail=None):
        key = (block.src, block.dst, block.proto)
        self.confirm.blocked.add(key)
        self._drops[key] = {"counts": {}, "last_grow_ts": block.ts}
        self.log(block.ts, "renew" if renew else "block", block.src, block.dst,
                 block.proto, dpid, block.score, detail)

    def on_drop_stats(self, ts, src, dst, proto, packet_count, dpid=None):
        """Sayaç anahtarlayıcı başına izlenir (konum bilinmiyorsa DROP birden
        çok anahtarlayıcıdadır; sayaçları birbirinin üzerine yazılmamalı)."""
        d = self._drops.get((src, dst, proto))
        if d is None:
            return
        if packet_count > d["counts"].get(dpid, 0):
            d["last_grow_ts"] = ts
        d["counts"][dpid] = packet_count

    def on_drop_removed(self, ts, src, dst, proto, packet_count, dpid=None):
        key = (src, dst, proto)
        d = self._drops.pop(key, None)
        if d is None:
            return "unknown"
        if (packet_count > d["counts"].get(dpid, 0)
                or ts - d["last_grow_ts"] <= self.renew_window_s):
            return "renew"
        self.confirm.unblock(key)
        self.log(ts, "unblock", src, dst, proto, detail="drop_count=%d" % packet_count)
        return "unblock"
