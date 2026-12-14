"""Ryu'dan bağımsız toplayıcı çekirdeği.

stats_collector (Ryu) olayları buraya iletir. Çekirdek:
  - her olaya artan bir `seq` verir,
  - ts'i mikrosaniyeye yuvarlar ve aynı değeri hem dosyaya yazar hem
    FeatureExtractor'a verir (yeniden oynatma bit düzeyinde aynı girdiyi görür),
  - ham satırları ve canlı öznitelikleri tamponlar; diske yalnızca flush()
    yazar (olay işleyicisinde disk G/Ç'si yok; sorgu döngüsü başına bir kez).
"""

import os

import raw_schema as rs
from features import FEATURE_COLUMNS, ID_COLUMNS, FeatureExtractor

LIVE_FIELDS = ID_COLUMNS + FEATURE_COLUMNS


class CollectorCore(object):
    def __init__(self, out_dir, run_id, flow_limit, poll_period, ignore_deleted=False):
        self.out_dir = out_dir
        self.run_id = run_id
        self.extractor = FeatureExtractor(flow_limit, poll_period, run_id=run_id,
                                          ignore_deleted=ignore_deleted)
        self._seq = 0
        self._flows = []
        self._switch = []
        self._locations = []
        self._live = []
        self._load = []

    def _next_seq(self):
        s = self._seq
        self._seq += 1
        return s

    def location(self, ts, ip, dpid, port):
        ts = round(ts, 6)
        self._locations.append({"seq": self._next_seq(), "ts": ts, "ipv4": ip,
                                "dpid": dpid, "port": port})
        self.extractor.on_location(ts, ip, dpid, port)

    def poll_complete(self, ts, dpid, poll_id, flows, switch):
        ts = round(ts, 6)
        seq = self._next_seq()
        for rec in flows:
            row = {"seq": seq, "ts": ts, "poll_id": poll_id, "dpid": dpid,
                   "source": "stats", "removed_reason": None}
            row.update(rec)
            self._flows.append(row)
        srow = {"seq": seq, "ts": ts, "poll_id": poll_id, "dpid": dpid}
        srow.update(switch)
        self._switch.append(srow)
        rows = self.extractor.on_poll(ts, dpid, flows, switch)
        self._live.extend(rows)
        return rows

    def flow_removed(self, ts, dpid, flow, reason):
        ts = round(ts, 6)
        row = {"seq": self._next_seq(), "ts": ts, "poll_id": None, "dpid": dpid,
               "source": "removed", "removed_reason": reason}
        row.update(flow)
        self._flows.append(row)
        out = self.extractor.on_flow_removed(ts, dpid, flow, reason)
        if out is not None:
            self._live.append(out)
        return out

    def flush(self, load_row=None):
        if load_row is not None:
            self._load.append(load_row)
        if not any((self._flows, self._switch, self._locations, self._live,
                    self._load)):
            return
        os.makedirs(self.out_dir, exist_ok=True)
        for name, fields, buf in (
                (rs.RAW_LOCATIONS, rs.LOCATION_FIELDS, self._locations),
                (rs.RAW_FLOWS, rs.FLOW_FIELDS, self._flows),
                (rs.RAW_SWITCH, rs.SWITCH_FIELDS, self._switch),
                (rs.FEATURES_LIVE, LIVE_FIELDS, self._live),
                (rs.CONTROLLER_LOAD, rs.LOAD_FIELDS, self._load)):
            rs.append_rows(os.path.join(self.out_dir, name), fields, buf)
            del buf[:]
