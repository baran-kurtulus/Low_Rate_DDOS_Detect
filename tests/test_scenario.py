import glob, os, sys, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "experiments"))
import scenario as sc  # noqa: E402


def base():
    return {"name": "t", "duration": 100,
            "legit": {"clients": ["h4"], "targets": ["h1"]}, "attacks": []}


class ScenarioValidateTest(unittest.TestCase):
    def test_defaults(self):
        s = sc.validate_scenario(base())
        self.assertEqual(s["flow_limit"], 1000)
        self.assertEqual(s["controller_rate_limit"], 100)
        self.assertIsNone(s["probe"])

    def test_controller_rate_limit_below_ovs_minimum(self):
        d = base(); d["controller_rate_limit"] = 50  # OVS alt sınırı 100
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario(d)

    def test_controller_rate_limit_zero_disables(self):
        d = base(); d["controller_rate_limit"] = 0
        self.assertEqual(sc.validate_scenario(d)["controller_rate_limit"], 0)

    def test_missing_required(self):
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario({"name": "x"})

    def test_client_must_be_legit(self):
        d = base(); d["legit"]["clients"] = ["h6"]  # saldırgan
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario(d)

    def test_attack_host_must_be_attacker(self):
        d = base(); d["attacks"] = [{"host": "h4", "type": "syn-pulse",
                                     "start": 0, "duration": 10}]
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario(d)

    def test_unknown_attack_type(self):
        d = base(); d["attacks"] = [{"host": "h6", "type": "nuke",
                                     "start": 0, "duration": 10}]
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario(d)

    def test_attack_window_within_duration(self):
        d = base(); d["attacks"] = [{"host": "h6", "type": "syn-pulse",
                                     "start": 60, "duration": 60}]  # 120 > 100
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario(d)

    def test_attacker_clients_default_to_server_target(self):
        d = base(); d["legit"]["attacker_clients"] = ["h6"]
        s = sc.validate_scenario(d)
        self.assertEqual(s["legit"]["attacker_clients"], ["h6"])
        self.assertEqual(s["legit"]["attacker_targets"], ["h2"])

    def test_attacker_clients_must_be_attackers(self):
        d = base(); d["legit"]["attacker_clients"] = ["h4"]
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario(d)

    def test_attacker_targets_exclude_victim(self):
        # Etiketleme saldırgan -> kurban akışlarını saldırı sayar; saldırganın
        # meşru trafiği kurbana gidemez.
        d = base(); d["legit"]["attacker_clients"] = ["h6"]
        d["legit"]["attacker_targets"] = ["h1"]
        with self.assertRaises(sc.ScenarioError):
            sc.validate_scenario(d)

    def test_no_attacker_clients_by_default(self):
        s = sc.validate_scenario(base())
        self.assertEqual(s["legit"]["attacker_clients"], [])

    def test_attack_default_target_is_victim(self):
        d = base(); d["attacks"] = [{"host": "h6", "type": "syn-pulse",
                                     "start": 0, "duration": 10}]
        s = sc.validate_scenario(d)
        self.assertEqual(s["attacks"][0]["target"], sc.roles.VICTIM_IP)

    def test_subcommands_match_attack_log_types(self):
        self.assertEqual(set(sc.ATTACK_SUBCOMMANDS.values()),
                         set(sc.attack_log.ATTACK_TYPES))


class CommandBuilderTest(unittest.TestCase):
    def test_client_cmd_resolves_ips(self):
        cmd = sc.client_cmd("/repo", ["h1", "h2"], 120, seed=3)
        self.assertIn("--targets", cmd)
        self.assertEqual(cmd[cmd.index("--targets") + 1], "10.0.0.1,10.0.0.2")
        self.assertEqual(cmd[cmd.index("--seed") + 1], "3")

    def test_attack_cmd_params(self):
        atk = {"host": "h6", "type": "syn-pulse", "start": 0, "duration": 30,
               "target": "10.0.0.1", "params": {"rate": 800, "pulse": 0.5}}
        cmd = sc.attack_cmd("/repo", atk, "data/raw/attack_log.csv")
        self.assertIn("syn-pulse", cmd)
        self.assertIn("--rate", cmd); self.assertIn("800", cmd)
        self.assertIn("--pulse", cmd)
        self.assertEqual(cmd[cmd.index("--target") + 1], "10.0.0.1")


class RealScenarioFilesTest(unittest.TestCase):
    def test_all_scenario_files_valid(self):
        files = glob.glob(os.path.join(HERE, "..", "traffic", "scenarios", "*.yaml"))
        self.assertEqual(len(files), 7)
        for f in files:
            sc.load_scenario(f)  # hata atmamalı


class RunScenarioArgsTest(unittest.TestCase):
    def test_run_scenario_seed_base_and_run_id_args(self):
        import run_scenario
        a = run_scenario.build_arg_parser().parse_args(
            ["--scenario", "x", "--seed-base", "1010", "--run-id", "r"])
        self.assertEqual((a.seed_base, a.run_id), (1010, "r"))

    def test_run_scenario_defaults_keep_old_seeds(self):
        import run_scenario
        a = run_scenario.build_arg_parser().parse_args(["--scenario", "x"])
        self.assertEqual((a.seed_base, a.run_id), (0, ""))


if __name__ == "__main__":
    unittest.main()
