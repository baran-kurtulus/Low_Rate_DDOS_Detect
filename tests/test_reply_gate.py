"""UDP yanıt kontrolü: öznitelik (features), karar (ips_core), rapor, sınav planı."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE] + [os.path.join(HERE, "..", d) for d in
                         ("controller", "experiments", "traffic", "topology", "ml")]
import attack_simulator as sim  # noqa: E402
import collect_plan as plan  # noqa: E402
import diverse_plan  # noqa: E402
import h9  # noqa: E402
import hard_plan  # noqa: E402
import scenario  # noqa: E402
import stress_plan  # noqa: E402
import traffic_generator as tg  # noqa: E402
from features import FEATURE_COLUMNS, REPLY_COLUMNS, FeatureExtractor  # noqa: E402
from test_features import flow, sw  # noqa: E402

CLI, VIC = "10.0.0.4", "10.0.0.1"


def voice(dur, n):
    return flow(src=CLI, dst=VIC, proto=17, sp=4000, dp=53, dur=dur, pkts=n, byts=n * 100)


def reply(dur, n):
    return flow(src=VIC, dst=CLI, proto=17, sp=53, dp=4000, dur=dur, pkts=n, byts=n * 200)


class ReplyFeatureTest(unittest.TestCase):
    def setUp(self):
        self.fx = FeatureExtractor(1000, 3.0)
        self.fx.reply_columns = True
        self.fx.on_location(0, CLI, 3, 1)
        self.fx.on_location(0, VIC, 2, 1)

    def poll(self, ts, *flows):
        rows = self.fx.on_poll(ts, 3, list(flows), sw())
        self.assertEqual(len(rows), 1)
        return rows[0]["flow_has_reply"], rows[0]["reply_ratio"]

    def test_model_columns_unchanged_and_off_by_default(self):
        self.assertEqual(len(FEATURE_COLUMNS), 18)
        self.assertFalse(set(REPLY_COLUMNS) & set(FEATURE_COLUMNS))
        fx = FeatureExtractor(1000, 3.0)
        fx.on_location(0, CLI, 3, 1)
        self.assertNotIn("reply_ratio", fx.on_poll(3.0, 3, [voice(2.0, 20)], sw())[0])

    def test_ratio_uses_deltas(self):
        self.assertEqual(self.poll(3.0, voice(2.0, 20), reply(2.0, 20)), (1, 1.0))
        has, r = self.poll(6.0, voice(5.0, 50), reply(5.0, 35))
        self.assertEqual(has, 1)
        self.assertAlmostEqual(r, 0.5)

    def test_no_reply_is_zero(self):
        self.assertEqual(self.poll(3.0, voice(2.0, 20)), (0, 0.0))

    def test_other_port_reply_does_not_count(self):
        other = flow(src=VIC, dst=CLI, proto=17, sp=53, dp=4001, dur=2.0, pkts=20)
        self.assertEqual(self.poll(3.0, voice(2.0, 20), other), (0, 0.0))

    def test_silence_keeps_last_ratio(self):
        self.poll(3.0, voice(2.0, 20), reply(2.0, 20))
        self.assertEqual(self.poll(6.0, voice(5.0, 20), reply(5.0, 20)), (1, 1.0))

    def test_reply_stops_while_sending(self):
        self.poll(3.0, voice(2.0, 20), reply(2.0, 20))
        self.assertEqual(self.poll(6.0, voice(5.0, 50), reply(5.0, 20))[1], 0.0)

    def test_removed_row_uses_last_ratio(self):
        self.poll(3.0, voice(2.0, 20), reply(2.0, 20))
        r = self.fx.on_flow_removed(20.0, 3, voice(19.0, 20))
        self.assertEqual((r["flow_has_reply"], r["reply_ratio"]), (1, 1.0))
        r = self.fx.on_flow_removed(21.0, 3, voice(1.0, 2))
        self.assertEqual((r["flow_has_reply"], r["reply_ratio"]), (0, 0.0))


class GateTest(unittest.TestCase):
    def core(self, gate=True):
        import ips_core
        from test_ips_core import FakeDetector
        return ips_core.IPSCore(FakeDetector(), "fake", whitelist=(VIC,),
                                reply_gate=ips_core.ReplyGate() if gate else None)

    def row(self, ts, ratio, pps=150.0, proto=17, src=CLI):
        from test_ips_core import row
        return dict(row(ts, src=src, proto=proto, pps=pps), reply_ratio=ratio,
                    flow_has_reply=int(ratio > 0))

    def events(self, c):
        return [e["event"] for e in c._log]

    def run_two(self, c, **kw):
        ratio = kw.pop("ratio", 1.0)
        return c.on_rows([self.row(100.0, ratio, **kw)]) + c.on_rows([self.row(103.0, ratio, **kw)])

    def test_answered_slow_udp_alerts_instead_of_blocking(self):
        c = self.core()
        self.assertEqual(self.run_two(c), [])
        self.assertEqual(self.events(c), ["suspect", "suspect", "alert"])

    def test_unanswered_fast_or_other_protocol_still_blocked(self):
        for kw in ({"ratio": 0.0}, {"ratio": 0.49}, {"pps": 200.0}, {"proto": 1}, {"proto": 6}):
            self.assertEqual(len(self.run_two(self.core(), **kw)), 1, kw)

    def test_gate_off_keeps_old_behaviour(self):
        self.assertEqual(len(self.run_two(self.core(gate=False))), 1)

    def test_alert_repeats_only_after_cooldown(self):
        c = self.core()
        for i in range(30):    # 90 s
            self.assertEqual(c.on_rows([self.row(100.0 + 3 * i, 1.0)]), [])
        self.assertEqual(self.events(c).count("alert"), 2)

    def test_whitelist_never_alerts(self):
        c = self.core()
        self.run_two(c, src=VIC)
        self.assertEqual(self.events(c), [])

    def test_flow_turning_unanswered_is_blocked(self):
        c = self.core()
        self.run_two(c)
        self.assertEqual(c.on_rows([self.row(106.0, 0.0)]), [])
        self.assertEqual(len(c.on_rows([self.row(109.0, 0.0)])), 1)


class ConfigTest(unittest.TestCase):
    def test_controller_config(self):
        from sdn_ips_controller import load_config
        self.assertFalse(load_config({})["reply_gate"])
        self.assertTrue(load_config({"LOWRATE_REPLY_GATE": "1"})["reply_gate"])
        with self.assertRaises(ValueError):
            load_config({"LOWRATE_REPLY_GATE": "evet"})

    def test_h9_gate_suffix(self):
        self.assertEqual(h9.split_gate("ml-v2+gate"), ("ml-v2", True))
        self.assertEqual(h9.split_gate("ml-v2"), ("ml-v2", False))
        self.assertTrue(h9.model_path("ml-v2+gate").endswith("/v2/model.joblib"))


class TrafficTest(unittest.TestCase):
    def test_talkspurt_sends_less_and_pauses(self):
        t = [0.0]

        def sleep(s):
            t[0] += max(s, 1e-4)
        kw = dict(port=9, clock=lambda: t[0], sleep=sleep)
        full = tg.udp_stream("127.0.0.1", 20, 60.0, **kw)
        t[0] = 0.0
        part = tg.udp_stream("127.0.0.1", 20, 60.0, on_s=4, off_s=5, **kw)
        self.assertAlmostEqual(full, 1200, delta=3)
        self.assertTrue(100 < part < 1000, part)


class HardPlanTest(unittest.TestCase):
    def test_scenarios_validate_and_parse(self):
        self.assertEqual(len(hard_plan.HARD), 10)
        for kind, variant in hard_plan.HARD:
            sc = scenario.validate_scenario(plan.scenario_dict(kind, variant))
            self.assertEqual(bool(sc["attacks"]), kind != "legit_only")
            self.assertEqual(sc["link_loss"], {"h1": 10} if "loss" in variant else {})
            for a in sc["attacks"]:
                sim.build_parser().parse_args(scenario.attack_cmd("/r", a, "/l")[2:])

    def test_disjoint_from_everything_seen(self):
        seen = [p for _, p in diverse_plan.ALL.values()] + list(stress_plan.STRESS.values())
        seen += [p for v in plan.VARIANTS.values() for p in v.values()]
        old = list(diverse_plan.MIX.values()) + [m for m, _ in diverse_plan.EXAM.values()
                                               if isinstance(m, dict)]
        old = [(c.get("stream_pps"), c.get("stream_len")) for m in old for c in m.values()]
        for mix, params, _ in hard_plan.HARD.values():
            self.assertTrue(params is None or params not in seen)
            for c in hard_plan.MIX[mix].values():
                if c.get("stream_pps"):
                    self.assertNotIn((c["stream_pps"], c["stream_len"]), old)

    def test_matrix_and_seeds(self):
        runs = h9.build(["ml-v2", "ml-v2+gate"], 3, hard=True)
        self.assertEqual(len(runs), 60)
        seeds = {s.seed_base for s, _ in runs}
        self.assertEqual(len(seeds), 30)
        self.assertGreaterEqual(min(seeds), h9.HARD_SEED_BASE)

    def test_bad_link_loss_rejected(self):
        for bad in ({"h1": 60}, {"h99": 5}, {"h1": "5"}):
            sc = dict(plan.scenario_dict("legit_only", "v1"), link_loss=bad)
            with self.assertRaises(scenario.ScenarioError):
                scenario.validate_scenario(sc)


if __name__ == "__main__":
    unittest.main()
