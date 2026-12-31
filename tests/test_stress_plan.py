import os
import random
import socket
import sys
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", d) for d in ("experiments", "traffic")]
import attack_simulator as sim  # noqa: E402
import collect_plan as plan  # noqa: E402
import h9  # noqa: E402
import scenario  # noqa: E402
import stress_plan  # noqa: E402
import traffic_generator as tg  # noqa: E402


class StressPlanTest(unittest.TestCase):
    def test_not_in_training_plan(self):
        planned = {(r.kind, r.variant) for r in plan.build_runs()}
        self.assertFalse(planned & set(stress_plan.STRESS))

    def test_commands_parse_with_the_real_cli(self):
        for kind, variant in stress_plan.STRESS:
            sc = scenario.validate_scenario(plan.scenario_dict(kind, variant))
            self.assertEqual(sc["name"], "%s_%s" % (kind, variant))
            for a in sc["attacks"]:
                args = sim.build_parser().parse_args(scenario.attack_cmd("/r", a, "/l")[2:])
                for k, v in stress_plan.STRESS[(kind, variant)].items():
                    self.assertEqual(getattr(args, k), v)
            if kind == "legit_only":
                cmd = scenario.client_cmd("/r", ["h1"], 10, 1, sc["legit"]["params"])
                with mock.patch.object(tg, "run_client") as run:
                    tg.main(cmd[2:])
                cfg = run.call_args[0][2]
                self.assertEqual(cfg, dict(tg.DEFAULTS, **stress_plan.LEGIT[(kind, variant)]))

    def test_slow_variants_are_below_training_range(self):
        def load(kind, p):
            if "interval_us" in p:
                return 1e6 / p["interval_us"]
            return p["rate"] * p["pulse"] if kind == "syn-pulse" else p["rate"]
        for kind in plan.VARIANTS:
            low = min(load(kind, plan.VARIANTS[kind][v]) for v in ("v1", "v2"))
            slow, slower = (load(kind, stress_plan.STRESS[(kind, v)])
                            for v in ("x-slow", "x-slower"))
            self.assertTrue(slower < slow < low, kind)

    def test_h9_stress_matrix(self):
        runs = h9.build(["ml"], 2, stress=True)
        self.assertEqual(len(runs), 2 * (16 + 4))
        seeds = [s.seed_base for s, _ in runs]
        self.assertEqual(len(set(seeds)), len(runs))
        self.assertGreaterEqual(min(seeds), h9.STRESS_SEED_BASE)

    def test_unknown_legit_param_rejected(self):
        sc = plan.scenario_dict("legit_only", "x-busy")
        sc["legit"]["params"] = {"http_gap": 1}
        with self.assertRaises(scenario.ScenarioError):
            scenario.validate_scenario(sc)

    def test_default_client_command_unchanged(self):
        self.assertNotIn("--http-parallel", scenario.client_cmd("/r", ["h1"], 10, 1))


class SendersTest(unittest.TestCase):
    def test_jitter_varies_gaps_and_keeps_mean_rate(self):
        random.seed(1)
        t = {"now": 0.0}
        times = []
        n = sim.paced_send(lambda p: times.append(t["now"]), lambda i: i, 10, deadline=100,
                           clock=lambda: t["now"], jitter=0.6,
                           sleep=lambda s: t.__setitem__("now", t["now"] + s))
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertAlmostEqual(n / 100.0, 10, delta=0.5)
        self.assertLess(min(gaps), 0.05)
        self.assertGreater(max(gaps), 0.15)

    def test_varied_udp_sends_variable_sizes_from_fixed_port(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(rx.close)
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(1)
        log = mock.Mock()
        with mock.patch.object(sim, "UDP_ATTACK_SPORT", 0):
            sim.attack_slow_udp("127.0.0.1", "127.0.0.1", log, rx.getsockname()[1],
                                10000, 0.4, size_min=20, size_max=400, jitter=0.6)
        got = [rx.recvfrom(2048) for _ in range(20)]
        self.assertGreater(len({len(d) for d, _ in got}), 5)
        self.assertEqual(len({a for _, a in got}), 1)
        log.end.assert_called_once()

    def test_udp_stream_is_one_flow_at_requested_rate(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        stop = threading.Event()
        th = threading.Thread(target=tg.udp_echo_serve, args=(rx, stop))
        th.start()
        try:
            import time
            n = tg.udp_stream("127.0.0.1", 20, time.time() + 1, port=rx.getsockname()[1])
        finally:
            stop.set()
            th.join(2)
            rx.close()
        self.assertAlmostEqual(n, 20, delta=2)


if __name__ == "__main__":
    unittest.main()
