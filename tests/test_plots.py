import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "experiments"))
import plots  # noqa: E402


def ep(det="ml-v2", lat="4.0", typ="syn_pulse", sc="syn-pulse_test", poll="3", mode="flow"):
    return {"detector": det, "latency_s": lat, "attack_type": typ, "scenario": sc,
            "poll_period": poll, "block_mode": mode}


class PlotsTest(unittest.TestCase):
    def test_pick_separates_versions_period_mode_and_al(self):
        rows = [ep(), ep(det="ml"), ep(poll="1.0"), ep(mode="port"), ep(sc="syn-pulse_test-al")]
        self.assertEqual(plots.pick(rows, "ml-v2"), [rows[0]])
        self.assertEqual(plots.pick(rows, "ml-v2", al=True), [rows[4]])

    def test_detection_counts_late_and_missed(self):
        rows = [ep(), ep(lat="10.4"), ep(lat=""), ep(typ="slow_udp")]
        self.assertEqual(plots.detection_cell(rows, "syn_pulse"), (2, 1, 3))

    def test_binned_weights_repeats_equally(self):
        a, b = [(0, 10.0), (1, 10.0), (2, 10.0)], [(0, 20.0), (1, None)]
        self.assertEqual(plots.binned([a, b], 5, 0, 10), [(2.5, 15.0, 10.0, 20.0)])

    def test_peak_per_poll(self):
        rows = [{"poll_id": "1", "ts": "5", "flow_count": "3"},
                {"poll_id": "1", "ts": "5.1", "flow_count": "9"},
                {"poll_id": "2", "ts": "8", "flow_count": ""}]
        self.assertEqual(plots.peak_per_poll(rows), [(5.0, 9.0)])


if __name__ == "__main__":
    unittest.main()
