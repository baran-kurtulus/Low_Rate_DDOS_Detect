import csv
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "experiments"))
import collect  # noqa: E402
from collect_plan import RunSpec  # noqa: E402

SPEC = RunSpec("syn-pulse", "v1", 1, "train", 1000)


class FakeProc(object):
    def __init__(self, log, name, rc=0, timeout=False, on_start=None):
        self.log, self.name, self.rc, self.timeout = log, name, rc, timeout
        self.returncode = None
        if on_start:
            on_start()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.timeout:
            self.timeout = False  # ilk bekleyişte zaman aşımı, sonra sonlanır
            raise subprocess.TimeoutExpired(self.name, timeout)
        self.returncode = self.rc
        return self.rc

    def send_signal(self, sig):
        self.log.append(("signal", self.name, sig))

    def terminate(self):
        self.log.append(("terminate", self.name))

    def kill(self):
        self.log.append(("kill", self.name))


class FakeRunner(object):
    """subprocess benzeri: Popen ve run çağrılarını kaydeder."""

    def __init__(self, scenario_rc=0, scenario_timeout=False, write_raw=True):
        self.log = []
        self.envs = []
        self.scenario_rc = scenario_rc
        self.scenario_timeout = scenario_timeout
        self.write_raw = write_raw

    def run(self, cmd, **kw):
        self.log.append(("run", cmd))
        return subprocess.CompletedProcess(cmd, 0)

    def Popen(self, cmd, **kw):
        self.log.append(("popen", cmd))
        self.envs.append(kw.get("env"))
        if "run_scenario.py" in " ".join(cmd):
            out_dir = os.path.dirname(cmd[cmd.index("--attack-log") + 1])

            def make_raw():
                if self.write_raw:
                    with open(os.path.join(out_dir, "raw_flows.csv.gz"), "wb") as fh:
                        fh.write(b"x")
            return FakeProc(self.log, "scenario", self.scenario_rc,
                            self.scenario_timeout, make_raw)
        return FakeProc(self.log, "ryu")


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_one(self, runner, **kw):
        return collect.run_one(SPEC, self.tmp, runner=runner, sleep=lambda s: None,
                               now=lambda: 1700000000.0, **kw)

    def test_make_run_id(self):
        self.assertEqual(collect.make_run_id(SPEC, 1700000000),
                         "syn_pulse_v1_r1_1700000000")

    def test_done_keys_only_ok(self):
        p = os.path.join(self.tmp, "runs.csv")
        with open(p, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=collect.RUNS_FIELDS)
            w.writeheader()
            w.writerow({"kind": "syn-pulse", "variant": "v1", "repeat": "1", "status": "ok"})
            w.writerow({"kind": "syn-pulse", "variant": "v2", "repeat": "1",
                        "status": "failed"})
        self.assertEqual(collect.done_keys(p), {("syn-pulse", "v1", 1)})

    def test_run_one_command_order_and_sudo_paths(self):
        r = FakeRunner()
        row = self.run_one(r)
        self.assertEqual(row["status"], "ok")
        kinds = [(e[0], e[1][:3] if e[0] != "signal" else e[1]) for e in r.log]
        self.assertEqual(r.log[0], ("run", ["sudo", "-n", "/usr/bin/mn", "-c"]))
        self.assertTrue(r.log[1][1][0].endswith(".venv/bin/ryu-manager"))
        scen = r.log[2][1]
        self.assertEqual(scen[:3], ["sudo", "-n", "/usr/bin/python3"])
        self.assertTrue(os.path.isabs(scen[3]) and scen[3].endswith("experiments/run_scenario.py"))
        self.assertEqual(scen[scen.index("--seed-base") + 1], "1000")
        self.assertEqual(scen[scen.index("--run-id") + 1], row["run_id"])
        self.assertIn(("signal", "ryu", signal.SIGINT), r.log)
        self.assertTrue(kinds)
        run_dir = os.path.join(self.tmp, row["run_id"])
        self.assertTrue(os.path.exists(os.path.join(run_dir, "scenario.yaml")))

    def test_ryu_env_vars(self):
        captured = {}
        r = FakeRunner()
        orig = r.Popen

        def popen(cmd, **kw):
            if "ryu-manager" in cmd[0]:
                captured.update(kw["env"])
            return orig(cmd, **kw)
        r.Popen = popen
        row = self.run_one(r)
        self.assertEqual(captured["LOWRATE_RUN_ID"], row["run_id"])
        self.assertEqual(captured["LOWRATE_OUT_DIR"], os.path.join(self.tmp, row["run_id"]))
        self.assertEqual(captured["LOWRATE_FLOW_LIMIT"], "1000")

    def test_run_one_marks_failed_when_runner_nonzero(self):
        self.assertEqual(self.run_one(FakeRunner(scenario_rc=1))["status"], "failed")

    def test_run_one_failed_when_no_raw_data(self):
        self.assertEqual(self.run_one(FakeRunner(write_raw=False))["status"], "failed")

    def test_run_one_timeout_kills_and_cleans(self):
        r = FakeRunner(scenario_timeout=True)
        row = self.run_one(r)
        self.assertEqual(row["status"], "timeout")
        self.assertIn(("terminate", "scenario"), r.log)
        mn_c = [e for e in r.log if e == ("run", ["sudo", "-n", "/usr/bin/mn", "-c"])]
        self.assertEqual(len(mn_c), 2)

    def test_duration_override_passed(self):
        r = FakeRunner()
        self.run_one(r, duration_override=260)
        scen = [e[1] for e in r.log if e[0] == "popen" and "run_scenario.py" in " ".join(e[1])][0]
        self.assertEqual(scen[scen.index("--duration") + 1], "260")

    def test_resume_skips_done(self):
        p = os.path.join(self.tmp, "runs.csv")
        with open(p, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=collect.RUNS_FIELDS)
            w.writeheader()
            w.writerow({"kind": "syn-pulse", "variant": "v1", "repeat": "1", "status": "ok"})
        buf = io.StringIO()
        with redirect_stdout(buf):
            collect.main(["--out", self.tmp, "--resume", "--dry-run"])
        out = buf.getvalue()
        self.assertNotIn("syn-pulse v1 r1", out)
        self.assertIn("syn-pulse v1 r2", out)
        self.assertIn("43 koşu", out)

    def test_only_filter(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            collect.main(["--out", self.tmp, "--only", "^low-icmp", "--dry-run"])
        self.assertIn("10 koşu", buf.getvalue())

    def test_detector_uses_ips_app_and_env(self):
        r = FakeRunner()
        self.run_one(r, detector="ml")
        ryu_cmd = [e[1] for e in r.log if e[0] == "popen"][0]
        self.assertTrue(ryu_cmd[-1].endswith("sdn_ips_controller.py"))
        self.assertEqual(r.envs[0]["LOWRATE_DETECTOR"], "ml")

    def test_no_detector_uses_collector(self):
        r = FakeRunner()
        self.run_one(r)
        ryu_cmd = [e[1] for e in r.log if e[0] == "popen"][0]
        self.assertTrue(ryu_cmd[-1].endswith("stats_collector.py"))
        self.assertNotIn("LOWRATE_DETECTOR", r.envs[0])

    def test_pilot_with_only_filters_plan(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            collect.main(["--out", self.tmp, "--pilot", "--only", "^slow-udp test-al",
                          "--detector", "ml", "--dry-run"])
        out = buf.getvalue()
        self.assertIn("slow-udp test-al r1", out)
        self.assertIn("1 koşu", out)

    def test_run_plan_passes_detector(self):
        r = FakeRunner()
        collect.run_plan([SPEC], self.tmp, runner=r, sleep=lambda s: None, pilot=True,
                         detector="threshold_flow")
        self.assertEqual(r.envs[0]["LOWRATE_DETECTOR"], "threshold_flow")

    def test_pilot_goes_to_own_dir(self):
        r = FakeRunner()
        rows = collect.run_plan([collect.PILOT_SPEC], self.tmp, runner=r,
                                sleep=lambda s: None, pilot=True)
        self.assertTrue(rows[0]["run_id"].startswith("pilot_mixed_v1_r1_"))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "pilot", "runs.csv")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "runs.csv")))

    def test_timeout_survives_permission_error_on_signal(self):
        r = FakeRunner(scenario_timeout=True)
        orig = r.Popen

        def popen(cmd, **kw):
            proc = orig(cmd, **kw)
            if proc.name == "scenario":
                def deny():
                    raise PermissionError(1, "Operation not permitted")
                proc.terminate = deny
                proc.kill = deny
            return proc
        r.Popen = popen
        row = self.run_one(r)
        self.assertEqual(row["status"], "timeout")
        mn_c = [e for e in r.log if e == ("run", ["sudo", "-n", "/usr/bin/mn", "-c"])]
        self.assertEqual(len(mn_c), 2)

    def test_run_plan_continues_after_exception(self):
        calls = []
        orig = collect.run_one

        def boom(spec, root, **kw):
            calls.append(spec)
            if len(calls) == 1:
                raise OSError("disk dolu")
            return orig(spec, root, runner=FakeRunner(), sleep=lambda s: None)
        collect.run_one = boom
        try:
            rows = collect.run_plan([SPEC, SPEC._replace(repeat=2)], self.tmp,
                                    runner=FakeRunner(), sleep=lambda s: None)
        finally:
            collect.run_one = orig
        self.assertEqual([r["status"] for r in rows], ["error", "ok"])
        with open(os.path.join(self.tmp, "runs.csv"), newline="") as fh:
            self.assertEqual([r["status"] for r in csv.DictReader(fh)], ["error", "ok"])

    def test_ryu_died_during_run_is_failed(self):
        r = FakeRunner()
        orig = r.Popen

        def popen(cmd, **kw):
            proc = orig(cmd, **kw)
            if proc.name == "scenario":
                ryu = [p for p in self._procs if p.name == "ryu"][0]
                real_wait = proc.wait

                def wait(timeout=None):
                    ryu.returncode = 1  # koşu sırasında Ryu çöktü
                    return real_wait(timeout)
                proc.wait = wait
            self._procs.append(proc)
            return proc
        self._procs = []
        r.Popen = popen
        self.assertEqual(self.run_one(r)["status"], "failed")


if __name__ == "__main__":
    unittest.main()
