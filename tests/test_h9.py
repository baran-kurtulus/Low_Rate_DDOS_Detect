import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "experiments")]
import collect_plan  # noqa: E402
import h9  # noqa: E402
import scenario  # noqa: E402
from test_collect import FakeRunner  # noqa: E402


def call(*argv, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = h9.main(list(argv), **kw)
    return rc, buf.getvalue()


class H9Test(unittest.TestCase):
    def test_matrix_size_and_paired_seeds(self):
        runs = h9.build(h9.DETECTORS, 5)
        self.assertEqual(len(runs), 7 * 4 * 5)
        seeds = {}
        for s, _ in runs:
            seeds.setdefault((s.kind, s.variant, s.repeat), set()).add(s.seed_base)
        self.assertTrue(all(len(v) == 1 for v in seeds.values()))
        self.assertEqual(len(set.union(*seeds.values())), 35)
        old = {s.seed_base for s in collect_plan.build_runs()}
        self.assertFalse(old & set.union(*seeds.values()))

    def test_partial_batch_is_balanced(self):
        self.assertEqual({s.repeat for s, _ in h9.build(h9.DETECTORS, 5)[:28]}, {1})

    def test_resume_is_per_detector_and_period(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ("--out", tmp, "--repeats", "1", "--only", "^slow-udp test r1$")
            r = FakeRunner()
            rc, _ = call(*base, "--detectors", "ml", runner=r, sleep=lambda s: None)
            self.assertEqual(rc, 0)
            self.assertEqual((r.envs[0]["LOWRATE_DETECTOR"], r.envs[0]["LOWRATE_POLL_PERIOD"]),
                             ("ml", "3"))
            _, out = call(*base, "--detectors", "ml,none", "--resume", "--dry-run")
            self.assertIn("1 koşu", out)
            self.assertIn("none", out)
            _, out = call(*base, "--detectors", "ml", "--poll-period", "1", "--resume",
                          "--dry-run")
            self.assertIn("1 koşu", out)

    def test_block_mode_passed_and_part_of_resume_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ("--out", tmp, "--repeats", "1", "--al", "--only", "^slow-udp test-al r1$",
                    "--detectors", "ml")
            r = FakeRunner()
            call(*base, runner=r, sleep=lambda s: None)
            self.assertEqual(r.envs[0]["LOWRATE_BLOCK_MODE"], "flow")
            _, out = call(*base, "--block-mode", "port", "--resume", "--dry-run")
            self.assertIn("1 koşu", out)

    def test_named_model_reaches_controller(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(h9, "model_path", lambda d: __file__ if d == "ml-v1" else None):
            r = FakeRunner()
            rc, _ = call("--out", tmp, "--repeats", "1", "--only", "^slow-udp test r1$",
                         "--detectors", "ml-v1", runner=r, sleep=lambda s: None)
            self.assertEqual(rc, 0)
            self.assertEqual((r.envs[0]["LOWRATE_DETECTOR"], r.envs[0]["LOWRATE_MODEL"]),
                             ("ml", __file__))
            self.assertTrue(any(d.startswith("h9_ml-v1_T3_") for d in os.listdir(tmp)))

    def test_missing_named_model_refused(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            call("--detectors", "ml-yok", "--dry-run")

    def test_failed_run_repeated_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ("--out", tmp, "--repeats", "1", "--only", "^slow-udp test r1$",
                    "--detectors", "ml")
            rc, _ = call(*base, runner=FakeRunner(scenario_rc=1), sleep=lambda s: None)
            self.assertEqual(rc, 1)
            self.assertIn("1 koşu", call(*base, "--resume", "--dry-run")[1])

    def test_bandwidth_probe_reaches_scenario_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            call("--out", tmp, "--repeats", "1", "--only", "^slow-udp test r1$",
                 "--detectors", "ml", runner=FakeRunner(), sleep=lambda s: None)
            run = [d for d in os.listdir(tmp) if d.startswith("h9_ml_T3_")][0]
            sc = scenario.load_scenario(os.path.join(tmp, run, "scenario.yaml"))
            self.assertEqual(sc["probe"]["bandwidth_mbit"], 1.0)

    def test_bandwidth_must_stay_below_link(self):
        sc = collect_plan.scenario_dict("slow-udp", "test")
        sc["probe"]["bandwidth_mbit"] = 10
        with self.assertRaises(scenario.ScenarioError):
            scenario.validate_scenario(sc)


if __name__ == "__main__":
    unittest.main()
