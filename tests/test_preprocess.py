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

from features import FEATURE_COLUMNS  # noqa: E402


def make_rows(run_id, n, label, atype="", side=0, split="train"):
    rows = []
    for i in range(n):
        r = {c: float(i) for c in FEATURE_COLUMNS}
        r.update(ts=float(i), run_id=run_id, label=label, attack_type=atype,
                 attack_side_effect=side, split=split, ipv4_src="10.0.0.6")
        rows.append(r)
    return rows


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class PreprocessTest(unittest.TestCase):
    def setUp(self):
        import preprocess
        self.pp = preprocess

    def test_clean_drops_minus1_and_side_effect(self):
        df = pd.DataFrame(make_rows("r1", 3, 0) + make_rows("r1", 2, -1)
                          + make_rows("r1", 4, 0, side=1)
                          + make_rows("r1", 5, 1, "syn_pulse"))
        out = self.pp.clean(df)
        self.assertEqual(len(out), 8)
        self.assertFalse((out["label"] == -1).any())
        self.assertEqual(out["attack_side_effect"].sum(), 0)

    def test_downsample_per_run_only_dense_types(self):
        df = pd.DataFrame(make_rows("r1", 100, 1, "table_flood")
                          + make_rows("r2", 50, 1, "table_flood")
                          + make_rows("r1", 30, 0)
                          + make_rows("r1", 7, 1, "slow_udp"))
        out = self.pp.downsample(df)
        tf = out[out["attack_type"] == "table_flood"]
        self.assertEqual((tf["run_id"] == "r1").sum(), 20)
        self.assertEqual((tf["run_id"] == "r2").sum(), 10)
        self.assertEqual((out["label"] == 0).sum(), 30)
        self.assertEqual((out["attack_type"] == "slow_udp").sum(), 7)
        again = self.pp.downsample(df)
        self.assertEqual(list(out.index), list(again.index))

    def test_sample_weights_balance_types_and_classes(self):
        df = pd.DataFrame(make_rows("r1", 1000, 0) + make_rows("r1", 300, 1, "table_flood")
                          + make_rows("r1", 10, 1, "low_icmp")
                          + make_rows("r1", 40, 1, "syn_pulse"))
        w = self.pp.sample_weights(df)
        self.assertEqual(len(w), len(df))
        by_type = {t: w[(df["attack_type"] == t).to_numpy()].sum()
                   for t in ("table_flood", "low_icmp", "syn_pulse")}
        vals = list(by_type.values())
        for v in vals:
            self.assertAlmostEqual(v, vals[0])
        legit = w[(df["label"] == 0).to_numpy()].sum()
        self.assertAlmostEqual(sum(vals), legit)
        self.assertTrue(np.all(w > 0))

    def test_sample_weights_single_type(self):
        df = pd.DataFrame(make_rows("r1", 10, 0) + make_rows("r1", 5, 1, "slow_udp"))
        w = self.pp.sample_weights(df)
        self.assertTrue(np.all(np.isfinite(w)))
        self.assertAlmostEqual(w[(df["label"] == 1).to_numpy()].sum(),
                               w[(df["label"] == 0).to_numpy()].sum())

    def test_split_frames_and_xy(self):
        df = pd.DataFrame(make_rows("r1", 100, 1, "syn_pulse") + make_rows("r1", 10, 0)
                          + make_rows("t1", 100, 1, "syn_pulse", split="test")
                          + make_rows("t1", 3, -1, split="test"))
        train, test = self.pp.split_frames(df)
        self.assertEqual(len(train), 30)
        self.assertEqual(len(test), 100)
        X, y = self.pp.xy(test)
        self.assertEqual(list(X.columns), FEATURE_COLUMNS)
        self.assertEqual(y.dtype.kind, "i")
        self.assertEqual(int(y.sum()), 100)


if __name__ == "__main__":
    unittest.main()
