import csv
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "experiments"))

try:
    import pandas  # noqa: F401
    HAVE_PANDAS = True
except ImportError:
    HAVE_PANDAS = False

ATT, LEGIT, VICTIM, OTHER = "10.0.0.6", "10.0.0.4", "10.0.0.1", "10.0.0.2"


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class SummarizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, attacks, events):
        a = os.path.join(self.tmp, "attack_log.csv")
        with open(a, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["start_ts", "end_ts", "attacker_ip", "target_ip", "attack_type",
                        "params"])
            for start, end, atype in attacks:
                w.writerow([start, end, ATT, VICTIM, atype, ""])
        m = os.path.join(self.tmp, "mitigation_log.csv")
        with open(m, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ts", "event", "ipv4_src", "ipv4_dst", "ip_proto", "dpid",
                        "detector", "score", "detail"])
            for e in events:
                ts, ev, src, proto = e[:4]
                dst = e[4] if len(e) > 4 else VICTIM
                w.writerow([ts, ev, src, dst, proto, 3, "ml", "", ""])
        import mitigation_report
        return mitigation_report.summarize(a, m, attacker_ips={ATT},
                                           whitelist={VICTIM})

    def test_latency_from_first_block(self):
        eps, fb = self.write([(1000, 1120, "slow_udp")],
                             [(1003, "detect", ATT, 17), (1006, "block", ATT, 17)])
        self.assertEqual(len(eps), 1)
        self.assertTrue(eps[0]["blocked"])
        self.assertAlmostEqual(eps[0]["latency_s"], 6.0)
        self.assertEqual(fb, [])

    def test_wrong_proto_not_counted(self):
        eps, _ = self.write([(1000, 1120, "slow_udp")], [(1006, "block", ATT, 6)])
        self.assertFalse(eps[0]["blocked"])

    def test_block_to_other_destination_not_counted(self):
        eps, _ = self.write([(1000, 1120, "slow_udp")], [(1006, "block", ATT, 17, OTHER)])
        self.assertFalse(eps[0]["blocked"])

    def test_other_destination_unblock_does_not_close_victim_block(self):
        eps, _ = self.write([(1000, 1120, "slow_udp")],
                            [(980, "block", ATT, 17, VICTIM), (985, "block", ATT, 17, OTHER),
                             (990, "unblock", ATT, 17, OTHER)])
        self.assertEqual(eps[0]["latency_s"], 0.0)

    def test_old_log_without_dst_column(self):
        m = os.path.join(self.tmp, "old.csv")
        with open(m, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ts", "event", "ipv4_src", "ip_proto", "dpid", "detector", "score",
                        "detail"])
            w.writerow([1006, "block", ATT, 17, 3, "ml", "", ""])
        self.write([(1000, 1120, "slow_udp")], [])
        import mitigation_report
        eps, _ = mitigation_report.summarize(os.path.join(self.tmp, "attack_log.csv"), m,
                                             attacker_ips={ATT}, whitelist={VICTIM})
        self.assertAlmostEqual(eps[0]["latency_s"], 6.0)

    def test_already_blocked_at_start_latency_zero(self):
        eps, _ = self.write([(1000, 1120, "slow_udp")], [(990, "block", ATT, 17)])
        self.assertTrue(eps[0]["blocked"])
        self.assertEqual(eps[0]["latency_s"], 0.0)

    def test_unblocked_before_start_not_counted(self):
        eps, _ = self.write([(1000, 1120, "slow_udp")],
                            [(900, "block", ATT, 17), (960, "unblock", ATT, 17)])
        self.assertFalse(eps[0]["blocked"])

    def test_syn_pulses_merged(self):
        eps, _ = self.write([(1000, 1000.5, "syn_pulse"), (1007, 1007.5, "syn_pulse"),
                             (1014, 1014.5, "syn_pulse")], [(1016, "block", ATT, 6)])
        self.assertEqual(len(eps), 1)
        self.assertEqual(eps[0]["n_parts"], 3)
        self.assertAlmostEqual(eps[0]["latency_s"], 16.0)

    def test_false_block_listed(self):
        _, fb = self.write([(1000, 1120, "slow_udp")],
                           [(1006, "block", LEGIT, 1), (1007, "block", VICTIM, 6),
                            (1008, "block", ATT, 17)])
        self.assertEqual([(f["ipv4_src"], f["ip_proto"]) for f in fb], [(LEGIT, 1)])


if __name__ == "__main__":
    unittest.main()
