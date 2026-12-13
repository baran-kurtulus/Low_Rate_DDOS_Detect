"""attack_simulator hping3 argüman testleri. Çalıştırma:
    .venv/bin/python -m unittest discover -s tests

UDP saldırılarında kaynak port sabit olmalı (-s <port> -k). Aksi hâlde hping3
her pakette kaynak portu artırır; her paket yeni bir 5'li akış ve PacketIn olur,
kontrol kanalı sınırı (karar 15) trafiği kenar anahtarlayıcıda düşürür ve
volumetrik saldırı bağlantıya hiç ulaşmaz (H4 koşusu, Aralık 2026).
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "traffic"))
import attack_simulator as sim  # noqa: E402


def hping_args(func, *args):
    with mock.patch.object(sim, "_run_hping") as run:
        func("10.0.0.1", "10.0.0.9", None, *args)
    return run.call_args[0][0], run.call_args[0][4]


class FixedSourcePortTest(unittest.TestCase):
    def assert_fixed_sport(self, argv):
        self.assertIn("-k", argv)
        self.assertEqual(argv[argv.index("-s") + 1], str(sim.UDP_ATTACK_SPORT))

    def test_volumetric_udp_single_flow(self):
        argv, params = hping_args(sim.attack_volumetric_udp, 53, 60)
        self.assertIn("--flood", argv)
        self.assert_fixed_sport(argv)
        self.assertEqual(params["sport"], sim.UDP_ATTACK_SPORT)

    def test_slow_udp_single_flow(self):
        argv, params = hping_args(sim.attack_slow_udp, 53, 50000, 60)
        self.assert_fixed_sport(argv)
        self.assertEqual(params["sport"], sim.UDP_ATTACK_SPORT)

    def test_low_icmp_has_no_ports(self):
        argv, _ = hping_args(sim.attack_low_icmp, 100000, 60)
        self.assertNotIn("-s", argv)


if __name__ == "__main__":
    unittest.main()
