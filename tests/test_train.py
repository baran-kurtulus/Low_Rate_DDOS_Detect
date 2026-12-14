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
            eps = pd.read_csv(os.path.join(res, "episodes.csv"))
            self.assertEqual(len(eps), 4)
            self.assertTrue(os.path.exists(os.path.join(out, "thresholds.json")))
            self.assertTrue(os.path.exists(os.path.join(res, "per_type_f1.csv")))


if __name__ == "__main__":
    unittest.main()
