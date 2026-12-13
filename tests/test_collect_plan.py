import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "experiments"))
import collect_plan as cp  # noqa: E402
import scenario  # noqa: E402


class CollectPlanTest(unittest.TestCase):
    def test_all_scenarios_validate(self):
        for kind in cp.KINDS:
            for v in cp.variants_of(kind):
                sc = scenario.validate_scenario(cp.scenario_dict(kind, v))
                self.assertEqual(sc["duration"], 720)
                self.assertEqual(sc["name"], "%s_%s" % (kind, v))

    def test_windows_and_duration(self):
        sc = cp.scenario_dict("slow-udp", "v1")
        self.assertEqual([(a["start"], a["duration"]) for a in sc["attacks"]],
                         [(60, 120), (270, 120), (480, 120)])
        self.assertEqual({a["host"] for a in sc["attacks"]}, {"h6"})
        self.assertEqual(sc["probe"], {"client": "h4", "target": "h1"})
        self.assertEqual(sc["attacks"][0]["params"], {"dport": 53, "interval_us": 50000})

    def test_table_flood_uses_h9_and_h7_probe(self):
        sc = cp.scenario_dict("table-flood", "test")
        self.assertEqual({a["host"] for a in sc["attacks"]}, {"h9"})
        self.assertEqual(sc["probe"]["client"], "h7")
        self.assertEqual(sc["attacks"][0]["params"], {"rate": 200, "ports": 65000})

    def test_variant_values_from_spec(self):
        v = cp.VARIANTS
        self.assertEqual(v["syn-pulse"]["v1"], {"rate": 400, "pulse": 0.5, "gap": 5, "dport": 80})
        self.assertEqual(v["syn-pulse"]["v2"], {"rate": 1200, "pulse": 0.3, "gap": 10, "dport": 80})
        self.assertEqual(v["syn-pulse"]["test"], {"rate": 800, "pulse": 0.5, "gap": 7, "dport": 80})
        self.assertEqual([v["low-icmp"][k]["interval_us"] for k in ("v1", "v2", "test")],
                         [100000, 200000, 150000])
        self.assertEqual([v["slow-udp"][k]["interval_us"] for k in ("v1", "v2", "test")],
                         [50000, 100000, 70000])
        self.assertEqual([v["table-flood"][k]["rate"] for k in ("v1", "v2", "test")],
                         [100, 300, 200])

    def test_volumetric_windows_are_60s(self):
        sc = cp.scenario_dict("volumetric-udp", "v1")
        self.assertEqual([(a["start"], a["duration"]) for a in sc["attacks"]],
                         [(60, 60), (270, 60), (480, 60)])

    def test_legit_only_has_no_attacks(self):
        sc = cp.scenario_dict("legit_only", "v1")
        self.assertEqual(sc["attacks"], [])
        self.assertEqual(sc["probe"]["client"], "h4")

    def test_mixed_uses_no_test_params(self):
        atks = cp.scenario_dict("mixed", "v1")["attacks"]
        self.assertEqual(len(atks), 6)
        self.assertEqual(sorted(a["start"] for a in atks), [60, 120, 190, 390, 450, 520])
        for a in atks:
            self.assertNotEqual(a["params"], cp.VARIANTS[a["type"]]["test"])

    def test_build_runs_counts_and_splits(self):
        runs = cp.build_runs()
        self.assertEqual(len(runs), 31)
        self.assertEqual(sum(r.split == "test" for r in runs), 11)
        self.assertEqual(len({r.seed_base for r in runs}), 31)
        self.assertEqual(len({(r.kind, r.variant, r.repeat) for r in runs}), 31)
        tests = {(r.kind, r.variant, r.repeat) for r in runs if r.split == "test"}
        self.assertIn(("legit_only", "v1", 3), tests)
        self.assertIn(("mixed", "v1", 2), tests)
        self.assertIn(("syn-pulse", "test", 1), tests)

    def test_build_runs_deterministic_and_shuffled(self):
        self.assertEqual(cp.build_runs(0), cp.build_runs(0))
        kinds = [r.kind for r in cp.build_runs(0)]
        self.assertNotEqual(kinds, sorted(kinds))


if __name__ == "__main__":
    unittest.main()
