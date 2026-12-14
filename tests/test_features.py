import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))
from features import FEATURE_COLUMNS, ID_COLUMNS, FeatureExtractor  # noqa: E402

ATK = "10.0.0.6"   # s3 (dpid 3)
VIC = "10.0.0.1"   # s2 (dpid 2)


def flow(src=ATK, dst=VIC, proto=6, sp=1234, dp=80, dur=2.0, pkts=10, byts=600,
         prio=10, eth_type=0x0800):
    sec = int(dur)
    return {"priority": prio, "eth_type": eth_type, "ipv4_src": src,
            "ipv4_dst": dst, "ip_proto": proto, "l4_src": sp, "l4_dst": dp,
            "duration_sec": sec, "duration_nsec": int(round((dur - sec) * 1e9)),
            "packet_count": pkts, "byte_count": byts}


def table_miss(dur, pkts):
    return flow(src=None, dst=None, proto=None, sp=None, dp=None, dur=dur,
                pkts=pkts, byts=pkts * 60, prio=0, eth_type=None)


def sw(pin=0, flow_count=0):
    return {"packet_in_total": pin, "table_full_errors_total": 0,
            "flow_count": flow_count, "reply_latency_ms": 1.0}


class FeatureExtractorTest(unittest.TestCase):
    def setUp(self):
        self.fx = FeatureExtractor(flow_limit=1000, poll_period=3.0)
        self.fx.on_location(0, ATK, 3, 3)
        self.fx.on_location(0, VIC, 2, 1)

    def test_first_reading_rate_is_count_over_duration(self):
        rows = self.fx.on_poll(3.0, 3, [flow(dur=2.0, pkts=10, byts=600)], sw())
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["pps"], 5.0)
        self.assertAlmostEqual(rows[0]["bps"], 300.0)
        self.assertEqual(rows[0]["is_removed"], 0)
        self.assertEqual(rows[0]["source"], "stats")
        self.assertAlmostEqual(rows[0]["bytes_per_pkt"], 60.0)
        self.assertEqual(rows[0]["proto_tcp"], 1)
        self.assertEqual(rows[0]["proto_udp"], 0)

    def test_second_reading_uses_delta(self):
        self.fx.on_poll(3.0, 3, [flow(dur=2.0, pkts=10, byts=600)], sw())
        rows = self.fx.on_poll(6.0, 3, [flow(dur=5.0, pkts=40, byts=2400)], sw())
        self.assertAlmostEqual(rows[0]["pps"], 10.0)
        self.assertAlmostEqual(rows[0]["bps"], 600.0)

    def test_zero_duration_and_zero_packets_no_division(self):
        rows = self.fx.on_poll(3.0, 3, [flow(dur=0.0, pkts=0, byts=0)], sw())
        self.assertEqual(rows[0]["pps"], 0)
        self.assertEqual(rows[0]["bps"], 0)
        self.assertEqual(rows[0]["bytes_per_pkt"], 0)

    def test_reinstalled_rule_shorter_duration_is_first_reading(self):
        self.fx.on_poll(3.0, 3, [flow(dur=8.0, pkts=100, byts=6000)], sw())
        rows = self.fx.on_poll(6.0, 3, [flow(dur=1.0, pkts=4, byts=240)], sw())
        self.assertAlmostEqual(rows[0]["pps"], 4.0)

    def test_only_edge_switch_produces_rows(self):
        self.assertEqual(self.fx.on_poll(3.0, 1, [flow()], sw()), [])

    def test_unknown_location_skipped_then_first_reading(self):
        fx = FeatureExtractor(1000, 3.0)
        self.assertEqual(fx.on_poll(3.0, 3, [flow(dur=2.0, pkts=10, byts=600)], sw()), [])
        self.assertEqual(fx.skipped_unknown_location, 1)
        fx.on_location(4.0, ATK, 3, 3)
        rows = fx.on_poll(6.0, 3, [flow(dur=5.0, pkts=40, byts=2400)], sw())
        self.assertAlmostEqual(rows[0]["pps"], 8.0)

    def test_priority_0_and_100_and_l2_produce_no_rows(self):
        flows = [table_miss(3.0, 30), flow(prio=100),
                 flow(prio=1, eth_type=0x0806, proto=None, sp=None, dp=None)]
        self.assertEqual(self.fx.on_poll(3.0, 3, flows, sw()), [])

    def test_window_features(self):
        flows = [flow(sp=1, dp=80, pkts=1), flow(sp=2, dp=81, pkts=10),
                 flow(sp=3, dp=81, pkts=10),
                 flow(src=VIC, dst=ATK, sp=81, dp=3, pkts=10)]
        rows = [r for r in self.fx.on_poll(3.0, 3, flows, sw())
                if r["ipv4_src"] == ATK]
        self.assertEqual(len(rows), 3)
        r = rows[0]
        self.assertEqual(r["src_flow_count"], 3)
        self.assertEqual(r["src_distinct_dports"], 2)
        self.assertAlmostEqual(r["src_single_pkt_ratio"], 1 / 3)
        self.assertAlmostEqual(r["src_bidir_ratio"], 1 / 3)

    def test_new_flow_rate_counts_first_readings_and_unseen_removed(self):
        self.fx.on_poll(3.0, 3, [flow(sp=1, dur=2.0)], sw())
        self.fx.on_flow_removed(4.0, 3, flow(sp=9, dur=0.5, pkts=1, byts=60))
        rows = self.fx.on_poll(6.0, 3, [flow(sp=1, dur=5.0, pkts=20),
                                        flow(sp=2, dur=1.0), flow(sp=3, dur=1.0)],
                               sw())
        self.assertAlmostEqual(rows[0]["src_new_flow_rate"], 1.0)  # (2 + 1) / 3

    def test_delete_reason_removed_is_ignored_when_enabled(self):
        # IPS koşusu: kontrolcünün kendi silmesi (OFPRR_DELETE=2) satır üretmez,
        # yeni akış hızına girmez
        fx = FeatureExtractor(1000, 3.0, run_id="t", ignore_deleted=True)
        fx.on_location(0.0, ATK, 3, 3)
        fx.on_poll(3.0, 3, [flow(sp=1, dur=2.0)], sw())
        self.assertIsNone(fx.on_flow_removed(4.0, 3, flow(sp=9, dur=0.5, pkts=1,
                                                          byts=60), reason=2))
        self.assertIsNone(fx.on_flow_removed(4.1, 3, flow(sp=1, dur=3.0), reason=2))
        rows = fx.on_poll(6.0, 3, [flow(sp=2, dur=1.0), flow(sp=3, dur=1.0)], sw())
        self.assertAlmostEqual(rows[0]["src_new_flow_rate"], 2 / 3.0)

    def test_delete_reason_kept_by_default(self):
        # toplama koşuları (eğitim verisi) değişmez
        self.fx.on_poll(3.0, 3, [flow(sp=1, dur=2.0)], sw())
        self.assertIsNotNone(self.fx.on_flow_removed(4.0, 3, flow(sp=1, dur=3.0), reason=2))

    def test_first_poll_new_flow_rate_uses_poll_period(self):
        rows = self.fx.on_poll(3.0, 3, [flow(sp=1), flow(sp=2), flow(sp=3)], sw())
        self.assertAlmostEqual(rows[0]["src_new_flow_rate"], 1.0)

    def test_switch_features(self):
        r1 = self.fx.on_poll(3.0, 3, [table_miss(3.0, 30), flow(dur=2.0)], sw(pin=100))
        self.assertEqual(r1[0]["sw_packet_in_rate"], 0)
        self.assertAlmostEqual(r1[0]["sw_table_miss_rate"], 10.0)
        r2 = self.fx.on_poll(6.0, 3, [table_miss(6.0, 330), flow(dur=5.0)], sw(pin=400))
        self.assertAlmostEqual(r2[0]["sw_packet_in_rate"], 100.0)
        self.assertAlmostEqual(r2[0]["sw_table_miss_rate"], 100.0)
        self.assertAlmostEqual(r2[0]["sw_table_occupancy"], 2 / 1000)

    def test_flow_removed_row_uses_delta_and_last_snapshot(self):
        f = flow(dur=2.0, pkts=10, byts=600)
        self.fx.on_poll(3.0, 3, [f], sw())
        row = self.fx.on_flow_removed(4.5, 3, dict(f, packet_count=25, duration_sec=4,
                                                    duration_nsec=0))
        self.assertEqual(row["is_removed"], 1)
        self.assertEqual(row["source"], "removed")
        self.assertAlmostEqual(row["pps"], 10.0)
        self.assertEqual(row["src_flow_count"], 1)
        self.assertEqual(row["ts"], 4.5)

    def test_flow_removed_without_reading_uses_first_reading_rule(self):
        row = self.fx.on_flow_removed(4.0, 3, flow(dur=2.0, pkts=10, byts=600))
        self.assertAlmostEqual(row["pps"], 5.0)
        self.assertEqual(row["src_flow_count"], 0)

    def test_flow_removed_priority_100_returns_none(self):
        self.assertIsNone(self.fx.on_flow_removed(4.0, 3, flow(prio=100)))

    def test_flow_removed_non_edge_returns_none(self):
        self.assertIsNone(self.fx.on_flow_removed(4.0, 1, flow()))

    def test_row_has_all_columns(self):
        rows = self.fx.on_poll(3.0, 3, [flow()], sw())
        self.assertEqual(set(rows[0]), set(ID_COLUMNS + FEATURE_COLUMNS))
        self.assertEqual(len(FEATURE_COLUMNS), 18)


if __name__ == "__main__":
    unittest.main()
