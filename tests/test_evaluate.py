import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "ml"))
sys.path.insert(0, os.path.join(HERE, "..", "controller"))

try:
    import numpy as np
    import pandas as pd
    HAVE_PANDAS = True
except ImportError:
    HAVE_PANDAS = False

H6, H4 = "10.0.0.6", "10.0.0.4"
H1, H2 = "10.0.0.1", "10.0.0.2"


def rows(spec):
    """spec: (run_id, ts, src, proto, label, attack_type)"""
    return pd.DataFrame([{"run_id": r, "ts": ts, "ipv4_src": s, "ipv4_dst": H1, "ip_proto": p,
                          "label": lab, "attack_type": t}
                         for r, ts, s, p, lab, t in spec])


def ep(start, end, atype="syn_pulse", ip=H6):
    return {"attack_type": atype, "attacker_ip": ip, "start_ts": start, "end_ts": end}


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class RowMetricsTest(unittest.TestCase):
    def setUp(self):
        import evaluate
        self.ev = evaluate

    def test_row_metrics(self):
        y = np.array([0, 0, 1, 1])
        m = self.ev.row_metrics(y, np.array([0, 1, 1, 0]), score=np.array([.1, .6, .9, .4]))
        self.assertAlmostEqual(m["f1"], 0.5)
        self.assertAlmostEqual(m["accuracy"], 0.5)
        self.assertAlmostEqual(m["roc_auc"], 0.75)
        self.assertTrue(np.isnan(self.ev.row_metrics(y, y)["roc_auc"]))

    def test_per_type_f1_zero_and_macro(self):
        df = rows([("r", 0, H4, 6, 0, ""), ("r", 0, H4, 6, 0, ""),
                   ("r", 0, H6, 6, 1, "syn_pulse"), ("r", 0, H6, 1, 1, "low_icmp")])
        pred = np.array([0, 0, 1, 0])
        out = self.ev.per_type_f1(df, pred)
        self.assertAlmostEqual(out["syn_pulse"], 1.0)
        self.assertEqual(out["low_icmp"], 0.0)
        self.assertAlmostEqual(out["macro_type_f1"], 0.5)
        self.assertNotIn("table_flood", out)

    def test_inference_ms(self):
        X = pd.DataFrame({"a": np.arange(10.0)})
        self.assertGreater(self.ev.inference_ms(lambda x: x["a"] > 1, X, n=1000, repeats=3), 0)


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class EpisodeEvalTest(unittest.TestCase):
    def setUp(self):
        import evaluate
        self.ev = evaluate

    def test_blocked_with_latency(self):
        df = rows([("r", 5.0, H6, 6, 1, "syn_pulse"), ("r", 5.0, H6, 6, 1, "syn_pulse"),
                   ("r", 8.0, H6, 6, 1, "syn_pulse")])
        eps, fb = self.ev.episode_eval(df, np.array([1, 1, 1]), {"r": [ep(2.0, 20.0)]},
                                       {H6})
        self.assertEqual(len(eps), 1)
        self.assertTrue(bool(eps.iloc[0]["blocked"]))
        self.assertAlmostEqual(eps.iloc[0]["latency_s"], 6.0)
        self.assertEqual(len(fb), 0)

    def test_single_detection_not_blocked(self):
        df = rows([("r", 5.0, H6, 6, 1, "syn_pulse"), ("r", 8.0, H6, 6, 1, "syn_pulse")])
        eps, _ = self.ev.episode_eval(df, np.array([1, 0]), {"r": [ep(2.0, 20.0)]}, {H6})
        self.assertFalse(bool(eps.iloc[0]["blocked"]))
        self.assertTrue(np.isnan(eps.iloc[0]["latency_s"]))

    def test_each_episode_evaluated_separately(self):
        df = rows([("r", 5.0, H6, 6, 1, "syn_pulse"), ("r", 8.0, H6, 6, 1, "syn_pulse"),
                   ("r", 105.0, H6, 6, 1, "syn_pulse"), ("r", 109.0, H6, 6, 1, "syn_pulse")])
        eps, _ = self.ev.episode_eval(df, np.ones(4, dtype=int),
                                      {"r": [ep(2.0, 20.0), ep(100.0, 120.0)]}, {H6})
        self.assertEqual(list(eps["blocked"]), [True, True])
        self.assertAlmostEqual(eps.iloc[1]["latency_s"], 9.0)

    def test_merge_overlapping_pulses(self):
        eps = [ep(0.0, 0.5), ep(5.0, 5.5), ep(10.0, 10.5), ep(100.0, 100.5),
               ep(6.0, 7.0, atype="slow_udp")]
        merged = self.ev.merge_episodes(eps, margin=14.0)
        syn = [e for e in merged if e["attack_type"] == "syn_pulse"]
        self.assertEqual([(e["start_ts"], e["end_ts"], e["n_parts"]) for e in syn],
                         [(0.0, 10.5, 3), (100.0, 100.5, 1)])
        self.assertEqual(len(merged), 3)

    def test_pulses_measured_from_first_start(self):
        df = rows([("r", 3.0, H6, 6, 1, "syn_pulse"), ("r", 6.0, H6, 6, 1, "syn_pulse")])
        eps, _ = self.ev.episode_eval(df, np.array([1, 1]),
                                      {"r": [ep(0.0, 0.5), ep(5.0, 5.5)]}, {H6})
        self.assertEqual(len(eps), 1)
        self.assertAlmostEqual(eps.iloc[0]["latency_s"], 6.0)

    def test_other_protocol_does_not_count(self):
        df = rows([("r", 5.0, H6, 1, 0, ""), ("r", 8.0, H6, 1, 0, "")])
        eps, _ = self.ev.episode_eval(df, np.array([1, 1]), {"r": [ep(2.0, 20.0)]}, {H6})
        self.assertFalse(bool(eps.iloc[0]["blocked"]))

    def test_attackers_legit_traffic_does_not_count_as_blocked_attack(self):
        df = rows([("r", 5.0, H6, 6, 0, ""), ("r", 8.0, H6, 6, 0, "")])
        df["ipv4_dst"] = H2
        e = dict(ep(2.0, 20.0), target_ip=H1)
        eps, _ = self.ev.episode_eval(df, np.array([1, 1]), {"r": [e]}, {H6})
        self.assertFalse(bool(eps.iloc[0]["blocked"]))
        self.assertEqual(self.ev.side_blocks(df, np.array([1, 1]), {H6}),
                         [("r", H6, H2, 6)])

    def test_false_block_on_legit_source(self):
        df = rows([("r", 5.0, H4, 6, 0, ""), ("r", 9.0, H4, 6, 0, ""),
                   ("r", 9.0, "10.0.0.1", 6, 0, ""), ("r", 12.0, "10.0.0.1", 6, 0, "")])
        _, fb = self.ev.episode_eval(df, np.ones(4, dtype=int), {"r": []}, {H6},
                                     whitelist={"10.0.0.1"})
        self.assertEqual(len(fb), 1)
        self.assertEqual(fb.iloc[0]["ipv4_src"], H4)
        self.assertAlmostEqual(fb.iloc[0]["block_ts"], 9.0)


if __name__ == "__main__":
    unittest.main()
