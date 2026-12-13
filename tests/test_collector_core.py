import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))
import raw_schema as rs  # noqa: E402
from collector_core import CollectorCore  # noqa: E402

sys.path.insert(0, os.path.dirname(__file__))
from test_features import flow, sw, table_miss  # noqa: E402

LOAD = {"ts": 3.0, "poll_id": 1, "cycle_ms": 2.0, "n_flows": 2,
        "cpu_percent": 1.0, "rss_mb": 50.0}


class RawSchemaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.p = os.path.join(self.tmp, "x.csv.gz")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_append_rows_multi_member_gzip_roundtrip(self):
        rs.append_rows(self.p, ["a", "b"], [{"a": 1, "b": None}])
        rs.append_rows(self.p, ["a", "b"], [{"a": 2, "b": "x"}])
        self.assertEqual(rs.read_rows(self.p),
                         [{"a": "1", "b": ""}, {"a": "2", "b": "x"}])

    def test_append_rows_plain_csv(self):
        p = os.path.join(self.tmp, "x.csv")
        rs.append_rows(p, ["a"], [{"a": 1}])
        rs.append_rows(p, ["a"], [{"a": 2}])
        self.assertEqual(rs.read_rows(p), [{"a": "1"}, {"a": "2"}])

    def test_append_empty_creates_nothing(self):
        rs.append_rows(self.p, ["a"], [])
        self.assertFalse(os.path.exists(self.p))

    def test_read_rows_tolerates_truncated_last_member(self):
        rows1 = [{"a": i} for i in range(50)]
        rs.append_rows(self.p, ["a"], rows1)
        rs.append_rows(self.p, ["a"], [{"a": i} for i in range(50, 100)])
        with open(self.p, "rb") as fh:
            data = fh.read()
        with open(self.p, "wb") as fh:
            fh.write(data[:-7])
        got = rs.read_rows(self.p)
        self.assertEqual(got[:50], [{"a": str(i)} for i in range(50)])

    def test_read_rows_missing_file_is_empty(self):
        self.assertEqual(rs.read_rows(os.path.join(self.tmp, "yok.csv.gz")), [])

    def test_parse_flow_row_restores_types_and_none(self):
        row = {"seq": "4", "ts": "3.25", "poll_id": "2", "dpid": "3",
               "source": "stats", "removed_reason": "", "priority": "10",
               "eth_type": "2048", "ipv4_src": "10.0.0.6", "ipv4_dst": "10.0.0.1",
               "ip_proto": "1", "l4_src": "", "l4_dst": "", "duration_sec": "2",
               "duration_nsec": "5", "packet_count": "7", "byte_count": "700"}
        seq, ts, poll_id, dpid, source, reason, rec = rs.parse_flow_row(row)
        self.assertEqual((seq, ts, poll_id, dpid, source, reason),
                         (4, 3.25, 2, 3, "stats", None))
        self.assertIsNone(rec["l4_src"])
        self.assertEqual(rec["packet_count"], 7)
        self.assertEqual(rec["eth_type"], 2048)

    def test_parse_switch_and_location_rows(self):
        s = rs.parse_switch_row({"seq": "1", "ts": "3.0", "poll_id": "1", "dpid": "2",
                                 "packet_in_total": "5", "table_full_errors_total": "0",
                                 "flow_count": "3", "reply_latency_ms": "1.5"})
        self.assertEqual(s[:4], (1, 3.0, 1, 2))
        self.assertEqual(s[4]["reply_latency_ms"], 1.5)
        self.assertEqual(s[4]["packet_in_total"], 5)
        loc = rs.parse_location_row({"seq": "0", "ts": "1.0", "ipv4": "10.0.0.6",
                                     "dpid": "3", "port": "3"})
        self.assertEqual(loc, (0, 1.0, "10.0.0.6", 3, 3))


class CollectorCoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.core = CollectorCore(self.tmp, "r1", 1000, 3.0)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def test_core_writes_raw_and_live_and_same_seq_for_poll(self):
        self.core.location(1.0, "10.0.0.6", 3, 3)
        live = self.core.poll_complete(3.0, 3, 1, [flow(), table_miss(3.0, 30)], sw(pin=5))
        self.core.flush(LOAD)
        flows = rs.read_rows(self.path(rs.RAW_FLOWS))
        swr = rs.read_rows(self.path(rs.RAW_SWITCH))
        self.assertEqual(len(flows), 2)
        self.assertEqual({r["seq"] for r in flows}, {swr[0]["seq"]})
        self.assertEqual(len(live), 1)
        feats = rs.read_rows(self.path(rs.FEATURES_LIVE))
        self.assertEqual(len(feats), 1)
        self.assertEqual(feats[0]["run_id"], "r1")
        self.assertEqual(rs.read_rows(self.path(rs.RAW_LOCATIONS))[0]["ipv4"], "10.0.0.6")
        self.assertEqual(rs.read_rows(self.path(rs.CONTROLLER_LOAD))[0]["poll_id"], "1")

    def test_seq_increases_across_events(self):
        self.core.location(1.0, "10.0.0.6", 3, 3)
        self.core.poll_complete(3.0, 3, 1, [flow()], sw())
        self.core.flow_removed(4.0, 3, flow(), 0)
        self.core.flush(None)
        locs = rs.read_rows(self.path(rs.RAW_LOCATIONS))
        flows = rs.read_rows(self.path(rs.RAW_FLOWS))
        self.assertEqual([int(locs[0]["seq"])] + [int(r["seq"]) for r in flows],
                         [0, 1, 2])
        self.assertEqual(flows[1]["source"], "removed")
        self.assertEqual(flows[1]["removed_reason"], "0")

    def test_nothing_written_before_flush(self):
        self.core.location(1.0, "10.0.0.6", 3, 3)
        self.core.poll_complete(3.0, 3, 1, [flow()], sw())
        self.assertEqual(os.listdir(self.tmp), [])

    def test_ts_rounded_to_microseconds(self):
        self.core.location(1.0, "10.0.0.6", 3, 3)
        live = self.core.poll_complete(3.1234567, 3, 1, [flow()], sw())
        self.assertEqual(live[0]["ts"], 3.123457)

    def test_removed_returns_live_row(self):
        self.core.location(1.0, "10.0.0.6", 3, 3)
        row = self.core.flow_removed(4.0, 3, flow(), 0)
        self.assertEqual(row["is_removed"], 1)
        self.core.flush(None)
        self.assertEqual(len(rs.read_rows(self.path(rs.FEATURES_LIVE))), 1)


if __name__ == "__main__":
    unittest.main()
