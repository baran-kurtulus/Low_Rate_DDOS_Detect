import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "controller"))

try:
    import numpy as np
    import pandas as pd
    HAVE_PANDAS = True
except ImportError:
    HAVE_PANDAS = False

from features import FEATURE_COLUMNS  # noqa: E402


def frame(**cols):
    n = len(next(iter(cols.values())))
    data = {c: np.zeros(n) for c in FEATURE_COLUMNS}
    data.update({k: np.asarray(v, dtype=float) for k, v in cols.items()})
    return pd.DataFrame(data)[FEATURE_COLUMNS]


class ProbaModel:
    """pps > 10 ise saldırı olasılığı 0,9."""
    classes_ = np.array([0, 1])

    def predict_proba(self, X):
        p = np.where(X["pps"].to_numpy() > 10, 0.9, 0.1)
        return np.column_stack([1 - p, p])


class MarginModel:
    """predict_proba yok; karar fonksiyonu pps - bps."""

    def decision_function(self, X):
        return X["pps"].to_numpy() - X["bps"].to_numpy()


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class ThresholdTest(unittest.TestCase):
    def setUp(self):
        import detectors
        self.d = detectors

    def test_volume_fit_and_predict(self):
        legit = frame(pps=np.arange(1001), bps=np.arange(1001) * 100)
        det = self.d.VolumeThresholdDetector().fit(legit)
        self.assertAlmostEqual(det.pps, 999.0)
        self.assertAlmostEqual(det.bps, 99900.0)
        pred = det.predict(frame(pps=[999, 1000, 0], bps=[0, 0, 99901]))
        self.assertEqual(list(pred), [0, 1, 1])
        self.assertEqual(pred.dtype.kind, "i")

    def test_flow_fit_and_predict(self):
        legit = frame(src_flow_count=np.arange(1001), src_new_flow_rate=np.arange(1001) / 10)
        det = self.d.FlowThresholdDetector().fit(legit)
        pred = det.predict(frame(src_flow_count=[1000, 5], src_new_flow_rate=[0, 100.0]))
        self.assertEqual(list(pred), [1, 1])
        self.assertEqual(list(det.predict(frame(src_flow_count=[3], src_new_flow_rate=[3]))), [0])

    def test_thresholds_json_roundtrip(self):
        vol = self.d.VolumeThresholdDetector(pps=5.0, bps=50.0)
        flow = self.d.FlowThresholdDetector(flow_count=7.0, new_flow_rate=2.0)
        X = frame(pps=[1, 6, 1], bps=[0, 0, 60], src_flow_count=[8, 0, 0],
                  src_new_flow_rate=[0, 0, 3])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.json")
            self.d.save_thresholds(path, {"threshold_volume": vol, "threshold_flow": flow})
            loaded = self.d.load_thresholds(path)
        self.assertEqual(list(loaded["threshold_volume"].predict(X)), list(vol.predict(X)))
        self.assertEqual(list(loaded["threshold_flow"].predict(X)), list(flow.predict(X)))


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class MLDetectorTest(unittest.TestCase):
    def setUp(self):
        import detectors
        self.d = detectors

    def test_proba_model(self):
        bundle = self.d.make_bundle(ProbaModel(), "fake", 0.5)
        det = self.d.MLDetector(bundle=bundle)
        X = frame(pps=[1, 20])
        self.assertEqual(list(det.predict(X)), [0, 1])
        self.assertEqual(list(det.score(X)), [0.1, 0.9])

    def test_reordered_columns(self):
        det = self.d.MLDetector(bundle=self.d.make_bundle(ProbaModel(), "fake", 0.5))
        X = frame(pps=[1, 20])
        rev = X[list(reversed(FEATURE_COLUMNS))]
        self.assertEqual(list(det.predict(rev)), [0, 1])

    def test_decision_function_model(self):
        det = self.d.MLDetector(bundle=self.d.make_bundle(MarginModel(), "svm", 0.0))
        self.assertEqual(list(det.predict(frame(pps=[5, 1], bps=[1, 5]))), [1, 0])

    def test_bundle_file(self):
        import joblib
        bundle = self.d.make_bundle(ProbaModel(), "fake", 0.5, metrics={"f1": 1.0})
        self.assertEqual(bundle["feature_columns"], FEATURE_COLUMNS)
        for k in ("sklearn_version", "git_commit", "trained_at", "name"):
            self.assertIn(k, bundle)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.joblib")
            joblib.dump(bundle, path)
            det = self.d.MLDetector(bundle_path=path)
        self.assertEqual(list(det.predict(frame(pps=[20]))), [1])


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class SingleThreadTest(unittest.TestCase):
    """Ryu eventlet altında joblib iş parçacığı havuzu kilitlenir: n_jobs=1."""

    def test_loaded_model_forced_single_thread(self):
        import detectors
        from sklearn.ensemble import RandomForestClassifier
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        X = frame(pps=[1, 20, 2, 30])
        rf = RandomForestClassifier(n_estimators=3, n_jobs=2, random_state=0).fit(X, [0, 1, 0, 1])
        det = detectors.MLDetector(bundle=detectors.make_bundle(rf, "rf", 0.5))
        self.assertEqual(det.model.n_jobs, 1)
        pipe = Pipeline([("scale", StandardScaler()),
                         ("clf", RandomForestClassifier(n_estimators=3, n_jobs=2))]).fit(X, [0, 1, 0, 1])
        self.assertEqual(detectors.force_single_thread(pipe).named_steps["clf"].n_jobs, 1)


class ConfirmWindowTest(unittest.TestCase):
    def setUp(self):
        import detectors
        self.cw = detectors.ConfirmWindow(window_s=30.0, min_detections=2)

    def test_same_ts_counts_once(self):
        for _ in range(100):
            self.assertFalse(self.cw.observe("a", 100.0))
        self.assertTrue(self.cw.observe("a", 110.0))
        self.assertFalse(self.cw.observe("a", 112.0))
        self.assertEqual(self.cw.blocked, {"a"})

    def test_window_expires(self):
        self.assertFalse(self.cw.observe("a", 0.0))
        self.assertFalse(self.cw.observe("a", 31.0))
        self.assertTrue(self.cw.observe("a", 40.0))

    def test_unblock_allows_reblock(self):
        self.cw.observe("a", 0.0)
        self.assertTrue(self.cw.observe("a", 3.0))
        self.cw.unblock("a")
        self.assertEqual(self.cw.blocked, set())
        self.assertFalse(self.cw.observe("a", 70.0))
        self.assertTrue(self.cw.observe("a", 73.0))

    def test_sources_independent(self):
        self.assertFalse(self.cw.observe("a", 0.0))
        self.assertFalse(self.cw.observe("b", 1.0))
        self.assertTrue(self.cw.observe("b", 2.0))
        self.assertEqual(self.cw.blocked, {"b"})


if __name__ == "__main__":
    unittest.main()
