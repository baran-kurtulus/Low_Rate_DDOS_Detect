import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", d) for d in ("experiments", "traffic")]
import attack_simulator as sim  # noqa: E402
import collect_plan as plan  # noqa: E402
import diverse_plan as dp  # noqa: E402
import final_plan as fp  # noqa: E402
import h9  # noqa: E402
import hard_plan as hp  # noqa: E402
import scenario  # noqa: E402
import stress_plan  # noqa: E402
import v3_plan as v3  # noqa: E402


class FinalPlanTest(unittest.TestCase):
    def test_scenarios_validate_and_parse(self):
        for kind, variant in fp.FINAL:
            sc = scenario.validate_scenario(plan.scenario_dict(kind, variant))
            self.assertEqual(sc["name"], "%s_%s" % (kind, variant))
            self.assertTrue(sc["attacks"])
            self.assertTrue(sc["legit"]["attacker_clients"])
            for a in sc["attacks"]:
                sim.build_parser().parse_args(scenario.attack_cmd("/r", a, "/l")[2:])

    def test_same_structure_as_hard_exam(self):
        def shape(table):
            return sorted((k, v[2:], mix[1:], loss.get("h1")) for (k, v), (mix, _, loss)
                          in ((key, e) for key, e in table.items() if key[0] != "legit_only"))
        self.assertEqual(shape(fp.FINAL),
                         shape(hp.HARD))

    def test_values_are_new(self):
        seen, pairs = [], set()
        tables = [(dp.ALL, dp.MIX), (hp.ALL, hp.MIX), (v3.RUNS, v3.MIX)]
        for table, mixes in tables:
            clients = list(mixes.values())
            for e in table.values():
                seen.append(e[1])
                if not isinstance(e[0], str):
                    clients.append(e[0])
            pairs |= {(c["stream_pps"], c["stream_len"]) for m in clients
                      for c in m.values() if "stream_pps" in c}
        seen += list(stress_plan.STRESS.values())
        intervals = {p["interval_us"] for p in seen if p and "interval_us" in p}
        for _, params, _ in fp.FINAL.values():
            self.assertNotIn(params, seen)
            self.assertNotIn(params.get("interval_us"), intervals)
        for mix in fp.MIX.values():
            for c in mix.values():
                if "stream_pps" in c:
                    self.assertNotIn((c["stream_pps"], c["stream_len"]), pairs)

    def test_matrix(self):
        runs = h9.build(["ml-v2", "ml-v2+gate", "ml-v3b+gate"], 3, final=True)
        self.assertEqual(len(runs), 63)
        by_det = {}
        for spec, det in runs:
            by_det.setdefault(det, set()).add((spec.kind, spec.variant, spec.repeat,
                                               spec.seed_base))
        self.assertEqual(len({frozenset(v) for v in by_det.values()}), 1)
        seeds = {s.seed_base for s, _ in runs}
        self.assertEqual(len(seeds), 21)
        for kw in ({}, {"exam": True}, {"hard": True}, {"stress": True}):
            self.assertFalse(seeds & {s.seed_base for s, _ in h9.build(["ml"], 5, **kw)})


if __name__ == "__main__":
    unittest.main()
