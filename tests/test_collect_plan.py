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

    def test_attacker_legit_variant(self):
        sc = cp.scenario_dict("slow-udp", "test-al")
        self.assertEqual(sc["legit"]["attacker_clients"], ["h6"])
        self.assertEqual(sc["legit"]["attacker_targets"], ["h2"])
        self.assertEqual(sc["attacks"][0]["params"], {"dport": 53, "interval_us": 70000})
        self.assertNotIn("attacker_clients", cp.scenario_dict("slow-udp", "test")["legit"])
        lo = cp.scenario_dict("legit_only", "v1-al")
        self.assertEqual(lo["legit"]["attacker_clients"], ["h6", "h9"])
        self.assertEqual(lo["attacks"], [])

    def test_attacker_legit_runs_appended(self):
        runs = cp.build_runs()
        al = sorted((r.kind, r.variant, r.split) for r in runs if r.variant.endswith("-al"))
        self.assertEqual(al, sorted(
            [(k, "v1-al", "train") for k in cp.VARIANTS]
            + [(k, "test-al", "test") for k in cp.VARIANTS]
            + [("legit_only", "v1-al", "test")]
            + [("slow-udp", "v1-al", "train"), ("slow-udp", "v2-al", "train"),
               ("low-icmp", "v1-al", "train"), ("low-icmp", "v2-al", "train")]))
        old = {(r.kind, r.variant, r.repeat): r.seed_base for r in runs
               if not r.variant.endswith("-al")}
        self.assertEqual(old[("syn-pulse", "v1", 1)], 1000)
        self.assertEqual(old[("mixed", "v1", 2)], 1300)
        seeds = {(r.kind, r.variant, r.repeat): r.seed_base for r in runs}
        self.assertEqual(seeds[("legit_only", "v1-al", 1)], 1390)
        self.assertEqual(sorted(seeds[k] for k in cp.AL_EXTRA_TRAIN),
                         [1400, 1410, 1420, 1430])

    def test_v2_al_variant_uses_v2_params(self):
        self.assertIn("v2-al", cp.variants_of("low-icmp"))
        sc = cp.scenario_dict("low-icmp", "v2-al")
        self.assertEqual(sc["attacks"][0]["params"], {"interval_us": 200000})
        self.assertEqual(sc["legit"]["attacker_clients"], ["h6"])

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
        self.assertEqual(len(runs), 44)
        self.assertEqual(sum(r.split == "test" for r in runs), 16)
        self.assertEqual(len({r.seed_base for r in runs}), 44)
        self.assertEqual(len({(r.kind, r.variant, r.repeat) for r in runs}), 44)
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
