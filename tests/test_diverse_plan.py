import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", d) for d in ("experiments", "traffic")]
import attack_simulator as sim  # noqa: E402
import collect_plan as plan  # noqa: E402
import diverse_plan as dp  # noqa: E402
import h9  # noqa: E402
import scenario  # noqa: E402
import stress_plan  # noqa: E402


class DiversePlanTest(unittest.TestCase):
    def test_scenarios_validate_and_parse(self):
        for kind, variant in dp.ALL:
            sc = scenario.validate_scenario(plan.scenario_dict(kind, variant))
            self.assertEqual(bool(sc["attacks"]), kind != "legit_only")
            self.assertTrue(sc["legit"]["attacker_clients"])
            for a in sc["attacks"]:
                sim.build_parser().parse_args(scenario.attack_cmd("/r", a, "/l")[2:])

    def test_exam_is_disjoint_from_everything_seen(self):
        self.assertFalse(set(dp.EXAM) & {(r.kind, r.variant) for r in plan.build_runs()})
        seen = [p for _, p in dp.RUNS.values()] + list(stress_plan.STRESS.values())
        seen += [p for v in plan.VARIANTS.values() for p in v.values()]
        seen_clients = [c for m, _ in dp.RUNS.values() for c in dp.MIX[m].values()]
        for mix, params in dp.EXAM.values():
            self.assertTrue(params is None or params not in seen)
            for c in (dp.MIX[mix] if isinstance(mix, str) else mix).values():
                if c not in (dp.NORMAL, dp.QUIET):
                    self.assertNotIn(c, seen_clients)

    def test_old_seeds_unchanged_and_new_appended(self):
        seeds = {(r.kind, r.variant, r.repeat): r.seed_base for r in plan.build_runs()}
        self.assertEqual(seeds[("low-icmp", "v2-al", 1)], 1430)
        self.assertEqual(sorted(seeds[(k, v, 1)] for k, v in dp.RUNS),
                         list(range(1440, 1520, 10)))

    def test_h9_exam_matrix(self):
        runs = h9.build(["ml"], 3, exam=True)
        self.assertEqual(len(runs), 24)
        self.assertGreaterEqual(min(s.seed_base for s, _ in runs), h9.EXAM_SEED_BASE)

    def test_client_params_reach_scenario_and_unknown_host_rejected(self):
        sc = plan.scenario_dict("legit_only", "d1")
        ok = scenario.validate_scenario(sc)
        self.assertEqual(ok["legit"]["client_params"]["h7"], {"ping_interval": 0.5})
        sc = plan.scenario_dict("legit_only", "d1")
        sc["legit"]["client_params"]["h6"] = {}
        with self.assertRaises(scenario.ScenarioError):
            scenario.validate_scenario(sc)


if __name__ == "__main__":
    unittest.main()
