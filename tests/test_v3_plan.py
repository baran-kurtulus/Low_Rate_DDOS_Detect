import os
import socket
import sys
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", d) for d in ("experiments", "traffic")]
import attack_simulator as sim  # noqa: E402
import collect  # noqa: E402
import collect_plan as plan  # noqa: E402
import diverse_plan as dp  # noqa: E402
import hard_plan as hp  # noqa: E402
import scenario  # noqa: E402
import traffic_generator as tg  # noqa: E402
import v3_plan as v3  # noqa: E402


class V3PlanTest(unittest.TestCase):
    def test_scenarios_validate_and_parse(self):
        for kind, variant in v3.RUNS:
            sc = scenario.validate_scenario(plan.scenario_dict(kind, variant))
            self.assertEqual(sc["name"], "%s_%s" % (kind, variant))
            self.assertEqual(bool(sc["attacks"]), kind != "legit_only")
            self.assertTrue(sc["legit"]["attacker_clients"])
            for a in sc["attacks"]:
                sim.build_parser().parse_args(scenario.attack_cmd("/r", a, "/l")[2:])

    def test_runs_unique_split_and_seeds(self):
        runs = plan.build_v3_runs()
        self.assertEqual(len(runs), 16)
        self.assertEqual(sum(r.split == "test" for r in runs), 6)
        self.assertEqual(len({r.seed_base for r in runs}), 16)
        self.assertEqual(len({(r.kind, r.variant, r.repeat) for r in runs}), 16)
        for r in runs:
            self.assertEqual(r.split == "test", r.variant.startswith("t-"))
        h5 = {(r.kind, r.variant) for r in plan.build_runs()}
        self.assertFalse(h5 & set(v3.RUNS))

    def test_exam_values_do_not_leak(self):
        exam_attacks, exam_clients = [], []
        for plan_, mixes in ((dp.EXAM, dp.MIX), (hp.HARD, hp.MIX)):
            for entry in plan_.values():
                mix, params = entry[0], entry[1]
                exam_attacks.append(params)
                exam_clients += (mixes[mix] if isinstance(mix, str) else mix).values()
        pairs = {(c["stream_pps"], c["stream_len"]) for c in exam_clients if "stream_pps" in c}
        for mix, params, _, _ in v3.RUNS.values():
            self.assertTrue(params is None or params not in exam_attacks)
            for c in v3.MIX[mix].values():
                if "stream_pps" in c:
                    self.assertNotIn((c["stream_pps"], c["stream_len"]), pairs)

    def test_mimic_only_in_test(self):
        for (_, variant), (_, params, _, split) in v3.RUNS.items():
            if params and params.get("jitter") == 0.0:
                self.assertEqual((variant, split), ("t-mimic", "test"))

    def test_ports_match_server(self):
        self.assertEqual(v3.VOICE_PORT, tg.VOICE_PORT)
        self.assertEqual(hp.SINK_PORT, tg.SINK_PORT)

    def test_collect_default_out_is_separate(self):
        with mock.patch.object(collect, "done_keys", return_value=set()) as done:
            self.assertEqual(collect.main(["--plan", "v3", "--resume", "--dry-run"]), 0)
        self.assertTrue(done.call_args[0][0].endswith(os.path.join("raw", "v3", "runs.csv")))


class VoiceEchoTest(unittest.TestCase):
    def test_voice_reply_has_same_size(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        srv.bind(("127.0.0.1", 0))
        stop = threading.Event()
        t = threading.Thread(target=tg.udp_echo_serve, args=(srv, stop, (0, 0)), daemon=True)
        t.start()
        try:
            sent, got = tg.dns_query("127.0.0.1", port=srv.getsockname()[1])
            self.assertEqual(sent, got)
        finally:
            stop.set()
            t.join(2)
            srv.close()


if __name__ == "__main__":
    unittest.main()
