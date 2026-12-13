"""topology/ovs_config.py testleri (kontrol kanalı hız sınırı). Çalıştırma:
    .venv/bin/python -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "topology"))
import ovs_config  # noqa: E402


class ParseUuidListTest(unittest.TestCase):
    def test_two_controllers(self):
        # Mininet her köprüye uzak kontrolcü + ptcp dinleyici ekler.
        self.assertEqual(ovs_config.parse_uuid_list("[aaa, bbb]\n"), ["aaa", "bbb"])

    def test_empty(self):
        self.assertEqual(ovs_config.parse_uuid_list("[]"), [])
        self.assertEqual(ovs_config.parse_uuid_list(""), [])

    def test_single_without_brackets(self):
        self.assertEqual(ovs_config.parse_uuid_list("aaa"), ["aaa"])


class ControllerRateLimitCmdsTest(unittest.TestCase):
    def test_one_command_per_controller(self):
        cmds = ovs_config.controller_rate_limit_cmds(["u1", "u2"], 100, 25)
        self.assertEqual(cmds, [
            ["ovs-vsctl", "set", "Controller", "u1",
             "controller_rate_limit=100", "controller_burst_limit=25"],
            ["ovs-vsctl", "set", "Controller", "u2",
             "controller_rate_limit=100", "controller_burst_limit=25"],
        ])

    def test_zero_clears_limit(self):
        cmds = ovs_config.controller_rate_limit_cmds(["u1"], 0, 25)
        self.assertEqual(cmds, [["ovs-vsctl", "clear", "Controller", "u1",
                                 "controller_rate_limit", "controller_burst_limit"]])

    def test_below_ovs_minimum_rejected(self):
        # OVS 100'ün altındaki değerleri sessizce 100'e yükseltir; açıkça reddet.
        with self.assertRaises(ValueError):
            ovs_config.controller_rate_limit_cmds(["u1"], 50, 25)
        with self.assertRaises(ValueError):
            ovs_config.controller_rate_limit_cmds(["u1"], 100, 10)

    def test_defaults(self):
        self.assertEqual(ovs_config.DEFAULT_CONTROLLER_RATE_LIMIT, 100)
        self.assertEqual(ovs_config.DEFAULT_CONTROLLER_BURST_LIMIT, 25)


if __name__ == "__main__":
    unittest.main()
