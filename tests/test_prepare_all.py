import csv
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "controller"))
sys.path.insert(0, os.path.join(HERE, "..", "ml"))
sys.path.insert(0, os.path.join(HERE, "..", "traffic"))
sys.path.insert(0, HERE)

try:
    import pandas as pd
    HAVE_PANDAS = True
except ImportError:
    HAVE_PANDAS = False

import raw_schema as rs  # noqa: E402
from collector_core import LIVE_FIELDS, CollectorCore  # noqa: E402
from test_build_features import ATK, drive  # noqa: E402
import attack_log  # noqa: E402

RUNS_FIELDS = ["run_id", "kind", "variant", "repeat", "split", "seed_base",
               "start_ts", "end_ts", "status", "flow_limit",
               "controller_rate_limit", "git_commit"]


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class PrepareAllTest(unittest.TestCase):
    def setUp(self):
        import prepare_all
        self.prepare_all = prepare_all
        self.raw = tempfile.mkdtemp()
        self.out = tempfile.mkdtemp()
        self.live = {}
        for run_id, status in (("r1", "ok"), ("r2", "ok"), ("r3", "failed")):
            d = os.path.join(self.raw, run_id)
            self.live[run_id] = drive(CollectorCore(d, run_id, 1000, 3.0))
            with attack_log.AttackLogWriter(os.path.join(d, "attack_log.csv")) as log:
                ep = log.start("syn_pulse", ATK, "10.0.0.1", {}, start_ts=2.0)
                log.end(ep, end_ts=3.0)
            self._run_row(run_id, status)

    def tearDown(self):
        shutil.rmtree(self.raw)
        shutil.rmtree(self.out)

    def _run_row(self, run_id, status):
        p = os.path.join(self.raw, "runs.csv")
        new = not os.path.exists(p)
        with open(p, "a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=RUNS_FIELDS)
            if new:
                w.writeheader()
            w.writerow({"run_id": run_id, "kind": "syn-pulse", "variant": "v1",
                        "repeat": 1, "split": "train" if run_id == "r1" else "test",
                        "seed_base": 1000, "status": status, "flow_limit": 1000,
                        "controller_rate_limit": 100})

    def test_prepare_builds_dataset_and_summary(self):
        summary = self.prepare_all.prepare(self.raw, self.out)
        ds = pd.read_csv(os.path.join(self.out, "dataset.csv.gz"))
        for col in ("label", "split", "kind", "variant", "attack_type", "run_id"):
            self.assertIn(col, ds.columns)
        n = len(self.live["r1"])
        self.assertEqual(len(ds), 2 * n)
        self.assertEqual(set(ds["run_id"]), {"r1", "r2"})
        self.assertEqual(set(summary["run_id"]), {"r1", "r2"})
        r1 = summary.set_index("run_id").loc["r1"]
        n_tcp_atk = sum(1 for r in self.live["r1"] if r["ipv4_src"] == ATK and r["ip_proto"] == 6)
        n_udp_atk = sum(1 for r in self.live["r1"] if r["ipv4_src"] == ATK and r["ip_proto"] == 17)
        self.assertEqual(r1["n_rows"], n)
        self.assertEqual(r1["n_attack"], n_tcp_atk)
        self.assertEqual(r1["n_minus1"], n_udp_atk)
        self.assertEqual(r1["n_legit"], n - n_tcp_atk - n_udp_atk)
        self.assertFalse(r1["mismatch"])
        self.assertAlmostEqual(r1["cpu_max"], 1.0)
        self.assertTrue(os.path.exists(os.path.join(self.out, "collection_summary.csv")))

    def test_ips_run_never_enters_training_data(self):
        with open(os.path.join(self.raw, "r2", rs.IPS_CONFIG), "w") as fh:
            fh.write("{}")
        self.prepare_all.prepare(self.raw, self.out)
        ds = pd.read_csv(os.path.join(self.out, "dataset.csv.gz"))
        self.assertEqual(set(ds["run_id"]), {"r1"})

    def test_mismatch_run_excluded(self):
        p = os.path.join(self.raw, "r2", rs.FEATURES_LIVE)
        rows = rs.read_rows(p)
        rows[0]["pps"] = "999.0"
        os.remove(p)
        rs.append_rows(p, LIVE_FIELDS, rows)
        summary = self.prepare_all.prepare(self.raw, self.out)
        ds = pd.read_csv(os.path.join(self.out, "dataset.csv.gz"))
        self.assertEqual(set(ds["run_id"]), {"r1"})
        self.assertTrue(summary.set_index("run_id").loc["r2", "mismatch"])


if __name__ == "__main__":
    unittest.main()
