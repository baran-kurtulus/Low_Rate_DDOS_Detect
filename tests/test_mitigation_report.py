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

    def test_rejected_drop_counts_from_accepted_retry(self):
        eps, _ = self.write([(1000, 1120, "slow_udp")],
                            [(1006, "block", ATT, 17), (1006.1, "drop_rejected", ATT, 17),
                             (1009, "drop_retry", ATT, 17)])
        self.assertAlmostEqual(eps[0]["latency_s"], 9.0)

    def test_only_rejected_drop_is_not_blocked(self):
        eps, _ = self.write([(1000, 1120, "slow_udp")],
                            [(1006, "block", ATT, 17), (1006.1, "drop_rejected", ATT, 17)])
        self.assertFalse(eps[0]["blocked"])

    def test_side_blocks_and_live_f1(self):
        import mitigation_report as mr
        eps, fb = self.write([(1000, 1120, "slow_udp")],
                             [(1006, "block", ATT, 17), (1010, "block", ATT, 1, OTHER),
                              (1010, "block", ATT, 1, VICTIM),
                              (1011, "block", LEGIT, 6), (1080, "block", LEGIT, 6)])
        side, related = mr.side_blocks(mr.read_events(os.path.join(self.tmp, "mitigation_log.csv")),
                              eps, {ATT})
        self.assertEqual([(e["ipv4_dst"], e["ip_proto"]) for e in side], [(OTHER, 1)])
        self.assertEqual([e["ipv4_dst"] for e in related], [VICTIM])
        self.assertEqual(mr.live_scores(eps, fb, side), (1, 2, 0, 0.5))
        self.assertIsNone(mr.live_scores([], [], [])[3])

    def test_legit_only_run_reports_false_blocks(self):
        import mitigation_report as mr
        self.write([], [(1006, "block", "10.0.0.4", 6)])
        os.remove(os.path.join(self.tmp, "attack_log.csv"))
        row, eps, fb, _ = mr.analyze_run(self.tmp)
        self.assertEqual((row["false_blocks"], len(eps), len(fb)), (1, 0, 1))

    def test_alert_is_not_a_block_and_legit_rate(self):
        import json
        import mitigation_report as mr
        self.write([(1000, 1120, "slow_udp")],
                   [(1006, "alert", ATT, 17), (1010, "block", LEGIT, 17),
                    (1011, "alert", LEGIT, 1)])
        with open(os.path.join(self.tmp, "ips_config.json"), "w") as fh:
            json.dump({"detector": "ml", "reply_gate": True,
                       "model": "/r/ml/models/v2/model.joblib"}, fh)
        import raw_schema
        raw_schema.append_rows(os.path.join(self.tmp, raw_schema.FEATURES_LIVE),
                               ["ipv4_src", "ipv4_dst", "ip_proto"],
                               [{"ipv4_src": s, "ipv4_dst": d, "ip_proto": p} for s, d, p in
                                ((LEGIT, VICTIM, 17), (LEGIT, VICTIM, 17), (LEGIT, VICTIM, 1),
                                 (ATT, OTHER, 6), (ATT, VICTIM, 17), (VICTIM, LEGIT, 17))])
        from unittest import mock
        with mock.patch.object(mr.roles, "ATTACKER_IPS", frozenset({ATT})):
            row, eps, _, _ = mr.analyze_run(self.tmp)
        self.assertEqual(row["detector"], "ml-v2+gate")
        self.assertEqual(eps[0]["outcome"], "alert")
        self.assertEqual((row["blocked"], row["alert_only"], row["missed"], row["fn"]),
                         (0, 1, 0, 1))
        self.assertEqual((row["legit_keys"], row["legit_blocked"], row["legit_udp_keys"],
                          row["legit_udp_blocked"], row["legit_alerted"]), (3, 1, 1, 1, 1))

    def test_port_mode_block_covers_other_protocol_attack(self):
        import mitigation_report as mr
        self.write([(1000, 1100, "syn_pulse"), (1050, 1120, "slow_udp")],
                   [(1006, "block", ATT, 6)])
        paths = [os.path.join(self.tmp, f) for f in ("attack_log.csv", "mitigation_log.csv")]
        got = {m: [e["latency_s"] for e in mr.summarize(*paths, {ATT}, {VICTIM},
                                                         block_mode=m)[0]]
               for m in ("flow", "port")}
        self.assertEqual(got, {"flow": [6.0, None], "port": [6.0, 0.0]})

    def test_aggregate_mean_and_std(self):
        import mitigation_report as mr
        head = {"detector": "ml", "poll_period": 3.0, "scenario": "s"}
        runs = [dict(head, run_id=str(i), attacks=1, blocked=1, cpu_mean=c)
                for i, c in enumerate((2.0, 4.0))]
        eps = [dict(head, blocked=True, latency_s=v) for v in (5.0, 7.0)]
        out = mr.aggregate(runs, eps)[0]
        self.assertEqual((out["runs"], out["blocked"], out["latency_s_mean"],
                          out["cpu_mean_mean"]), (2, 2, 6.0, 3.0))
        self.assertAlmostEqual(out["latency_s_std"], 2 ** 0.5)

    def test_false_block_listed(self):
        _, fb = self.write([(1000, 1120, "slow_udp")],
                           [(1006, "block", LEGIT, 1), (1007, "block", VICTIM, 6),
                            (1008, "block", ATT, 17)])
        self.assertEqual([(f["ipv4_src"], f["ip_proto"]) for f in fb], [(LEGIT, 1)])


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class DetectorLabelTest(unittest.TestCase):
    def test_named_model_versions_are_separate_groups(self):
        import mitigation_report as mr
        self.assertEqual(mr.detector_label({"detector": "ml", "model": "/r/ml/models/model.joblib"}), "ml")
        self.assertEqual(mr.detector_label({"detector": "ml", "model": "/r/ml/models/v1/model.joblib"}), "ml-v1")
        self.assertEqual(mr.detector_label({"detector": "none", "model": "/r/ml/models/v1/model.joblib"}), "none")

    def test_only_detections_within_target_count(self):
        import mitigation_report as mr
        self.assertEqual(mr._in_target([{"latency_s": x} for x in (None, 0.0, 9.9, 10.0, 128.0)]), 2)


if __name__ == "__main__":
    unittest.main()
