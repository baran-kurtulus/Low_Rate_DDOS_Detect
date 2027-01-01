import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "ml"))
sys.path.insert(0, os.path.join(HERE, "..", "controller"))

try:
    import numpy as np
    import pandas as pd
    import sklearn  # noqa: F401
    HAVE_ML = True
except ImportError:
    HAVE_ML = False

from features import FEATURE_COLUMNS, ID_COLUMNS  # noqa: E402

H6, H4 = "10.0.0.6", "10.0.0.4"


def synth_run(run_id, split, rng, t0=1000.0):
    rows = []
    for i in range(300):
        ts = t0 + 3.0 * (i // 10)
        attack = 40.0 <= ts - t0 <= 160.0 and i % 2 == 0
        atype = ("syn_pulse" if i % 4 == 0 else "low_icmp") if attack else ""
        r = {c: float(rng.random()) for c in FEATURE_COLUMNS}
        r["pps"] = float(rng.uniform(50, 100) if attack else rng.uniform(0, 5))
        r.update(ts=ts, run_id=run_id, dpid=3, source="poll",
                 ipv4_src=H6 if attack else H4, ipv4_dst="10.0.0.1",
                 ip_proto=(6 if atype == "syn_pulse" else 1) if attack else 6,
                 l4_src=0, l4_dst=0, label=int(attack), attack_type=atype,
                 attack_side_effect=0, split=split, kind="mixed", variant="v1")
        rows.append(r)
    return rows


@unittest.skipUnless(HAVE_ML, "pandas/sklearn yok (sistem Python'u)")
class SelectModelTest(unittest.TestCase):
    def test_fastest_above_threshold(self):
        import train
        res = [{"name": "a", "macro_type_f1": 0.9, "inference_ms": 5.0},
               {"name": "b", "macro_type_f1": 0.8, "inference_ms": 1.0},
               {"name": "c", "macro_type_f1": 0.6, "inference_ms": 0.1}]
        self.assertEqual(train.select_model(res), "b")

    def test_best_when_none_pass(self):
        import train
        res = [{"name": "a", "macro_type_f1": 0.5, "inference_ms": 5.0},
               {"name": "b", "macro_type_f1": 0.7, "inference_ms": 9.0}]
        self.assertEqual(train.select_model(res), "b")

    def test_hard_runs_must_also_pass(self):
        import train
        res = [{"name": "dt", "macro_type_f1": 0.86, "hard_macro_type_f1": 0.71,
                "inference_ms": 0.6},
               {"name": "rf", "macro_type_f1": 0.92, "hard_macro_type_f1": 0.77,
                "inference_ms": 2.6},
               {"name": "xgb", "macro_type_f1": 0.93, "hard_macro_type_f1": 0.78,
                "inference_ms": 4.1}]
        self.assertEqual(train.select_model(res), "rf")

    def test_false_blocks_exclude_model(self):
        import train
        res = [{"name": "dt", "macro_type_f1": 0.81, "hard_macro_type_f1": 0.86,
                "false_blocks": 15, "inference_ms": 0.6},
               {"name": "rf", "macro_type_f1": 0.96, "hard_macro_type_f1": 0.96,
                "false_blocks": 0, "inference_ms": 5.0},
               {"name": "xgb", "macro_type_f1": 0.95, "hard_macro_type_f1": 0.95,
                "false_blocks": 0, "inference_ms": 3.6}]
        self.assertEqual(train.select_model(res), "xgb")

    def test_all_false_block_picks_fewest(self):
        import train
        res = [{"name": "a", "macro_type_f1": 0.9, "false_blocks": 5, "inference_ms": 1.0},
               {"name": "b", "macro_type_f1": 0.8, "false_blocks": 1, "inference_ms": 9.0},
               {"name": "c", "macro_type_f1": 0.5, "false_blocks": 0, "inference_ms": 0.1}]
        self.assertEqual(train.select_model(res), "b")

    def test_late_detection_excludes_model(self):
        import train
        res = [{"name": "xgb", "macro_type_f1": 0.92, "false_blocks": 1,
                "episodes_in_target": 45, "inference_ms": 5.0},
               {"name": "rf", "macro_type_f1": 0.88, "false_blocks": 4,
                "episodes_in_target": 48, "inference_ms": 7.5}]
        self.assertEqual(train.select_model(res), "rf")

    def test_none_pass_picks_best_worst_case(self):
        import train
        res = [{"name": "a", "macro_type_f1": 0.95, "hard_macro_type_f1": 0.5,
                "inference_ms": 1.0},
               {"name": "b", "macro_type_f1": 0.8, "hard_macro_type_f1": 0.7,
                "inference_ms": 9.0}]
        self.assertEqual(train.select_model(res), "b")

    def test_nan_hard_score_is_ignored(self):
        import train
        nan = float("nan")
        res = [{"name": "a", "macro_type_f1": 0.9, "hard_macro_type_f1": nan,
                "inference_ms": 5.0},
               {"name": "b", "macro_type_f1": 0.8, "hard_macro_type_f1": nan,
                "inference_ms": 1.0}]
        self.assertEqual(train.select_model(res), "b")

    def test_nan_macro_never_selected_over_valid(self):
        import train
        res = [{"name": "a", "macro_type_f1": float("nan"), "inference_ms": 0.1},
               {"name": "b", "macro_type_f1": 0.6, "inference_ms": 9.0}]
        self.assertEqual(train.select_model(res), "b")


@unittest.skipUnless(HAVE_ML, "pandas/sklearn yok (sistem Python'u)")
class HardMaskTest(unittest.TestCase):
    def test_marks_attacker_legit_runs(self):
        import train
        df = pd.DataFrame({"run_id": ["slow_udp_test-al_r1_17", "slow_udp_test_r1_17",
                                      "legit_only_v1-al_r1_18", "mixed_v1_r2_19"]})
        self.assertEqual(list(train.hard_mask(df)), [True, False, True, False])

    def test_categorical_run_id(self):
        import train
        df = pd.DataFrame({"run_id": pd.Categorical(["a_test-al_r1_1", "a_test_r1_1"])})
        self.assertEqual(list(train.hard_mask(df)), [True, False])


@unittest.skipUnless(HAVE_ML, "pandas/sklearn yok (sistem Python'u)")
class TrainMainTest(unittest.TestCase):
    def test_end_to_end_small(self):
        import train
        from detectors import MLDetector
        rng = np.random.default_rng(0)
        df = pd.DataFrame(synth_run("tr1", "train", rng) + synth_run("tr2", "train", rng)
                          + synth_run("te1", "test", rng))
        cols = ID_COLUMNS + FEATURE_COLUMNS + ["label", "attack_type", "attack_side_effect",
                                               "split", "kind", "variant"]
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, "dataset.csv.gz")
            df[cols].to_csv(data, index=False)
            raw = os.path.join(tmp, "raw")
            os.makedirs(os.path.join(raw, "te1"))
            with open(os.path.join(raw, "te1", "attack_log.csv"), "w") as fh:
                fh.write("start_ts,end_ts,attacker_ip,target_ip,attack_type,params\n")
                fh.write("1040.0,1160.0,%s,10.0.0.1,syn_pulse,\n" % H6)
            out, res = os.path.join(tmp, "models"), os.path.join(tmp, "results")
            rc = train.main(["--data", data, "--raw", raw, "--out", out, "--results", res,
                             "--models", "dt,gnb", "--search-rows", "500"])
            self.assertEqual(rc, 0)
            det = MLDetector(bundle_path=os.path.join(out, "model.joblib"))
            pred = det.predict(df[FEATURE_COLUMNS].iloc[:20])
            self.assertEqual(len(pred), 20)
            self.assertIn(det.bundle["name"], ("dt", "gnb"))
            comp = pd.read_csv(os.path.join(res, "model_comparison.csv"))
            self.assertEqual(sorted(comp["detector"]),
                             ["dt", "gnb", "threshold_flow", "threshold_volume"])
            self.assertIn("hard_macro_type_f1", comp.columns)
            eps = pd.read_csv(os.path.join(res, "episodes.csv"))
            self.assertEqual(len(eps), 4)
            self.assertTrue(os.path.exists(os.path.join(out, "thresholds.json")))
            self.assertTrue(os.path.exists(os.path.join(res, "per_type_f1.csv")))

            # iki veri dosyası, iki kök, davranış ağırlığı, çıkarılan koşu, karşılaştırma modeli
            data2 = os.path.join(tmp, "v3.csv.gz")
            extra = pd.DataFrame(synth_run("tr3", "train", rng) + synth_run("te2", "test", rng))
            extra[cols].to_csv(data2, index=False)
            args = ["--data", data, data2, "--out", os.path.join(tmp, "m3"), "--results", res,
                    "--models", "dt", "--search-rows", "500", "--weights", "behavior",
                    "--drop-train", "^tr1$", "--baseline", os.path.join(out, "model.joblib")]
            raw2 = os.path.join(tmp, "raw2")
            with self.assertRaises(SystemExit):      # te2'nin dizini yok
                train.main(args + ["--raw", raw])
            os.makedirs(os.path.join(raw2, "te2"))
            self.assertEqual(train.main(args + ["--raw", raw, raw2]), 0)
            comp = pd.read_csv(os.path.join(res, "model_comparison.csv"))
            self.assertIn("baseline", set(comp["detector"]))
            self.assertEqual(comp.loc[comp["selected"], "detector"].tolist(), ["dt"])

    def test_late_detection_counts_as_missed_in_episode_f1(self):
        import train
        df = pd.DataFrame(synth_run("te1", "test", np.random.default_rng(0)))
        ep = [{"start_ts": 1040.0, "end_ts": 1160.0, "attacker_ip": H6, "n_parts": 1,
               "target_ip": "10.0.0.1", "attack_type": "syn_pulse", "params": ""}]
        for first_ts, want in ((1040.0, 1.0), (1070.0, 0.0)):
            hit = ((df["label"] == 1) & (df["ts"] >= first_ts)).to_numpy().astype(int)
            row = train.evaluate_detector("x", lambda X: hit, None, df, {"te1": ep})[0]
            self.assertEqual(row["episodes_blocked"], "1/1")
            self.assertAlmostEqual(row["episode_f1"], want)

    def test_episode_f1(self):
        import train
        self.assertAlmostEqual(train.episode_f1(12, 12, 24), 0.5)
        self.assertAlmostEqual(train.episode_f1(15, 21, 10), 30 / 46.0)


if __name__ == "__main__":
    unittest.main()
