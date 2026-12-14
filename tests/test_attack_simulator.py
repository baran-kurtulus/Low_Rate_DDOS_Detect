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


class IcmpPayloadTest(unittest.TestCase):
    """Saldırı ICMP'si meşru ping'le aynı boyutta olmalı (56 bayt veri, 98 bayt
    çerçeve); aksi hâlde model paket boyutundan saldırıyı ezberler."""

    def test_low_icmp_default_payload_matches_ping(self):
        argv, params = hping_args(sim.attack_low_icmp, 100000, 60)
        self.assertEqual(argv[argv.index("-d") + 1], "56")
        self.assertEqual(params["data"], 56)

    def test_low_icmp_payload_cli(self):
        with mock.patch.object(sim, "attack_low_icmp") as atk, \
                mock.patch.object(sim.attack_log, "AttackLogWriter"):
            sim.main(["--attacker-ip", "10.0.0.6", "low-icmp", "--data", "0"])
        self.assertEqual(atk.call_args[0][-1], 0)


class FakeClock(object):
    """time.time/time.sleep yerine: sleep saati ilerletir, gönderim anları kaydedilir."""
    def __init__(self, send_cost=0.0):
        self.t = 1000.0
        self.send_cost = send_cost
        self.sent_at = []

    def clock(self):
        return self.t

    def sleep(self, dt):
        self.t += dt

    def send(self, _pkt):
        self.sent_at.append(self.t)
        self.t += self.send_cost


class PacedSendTest(unittest.TestCase):
    def test_count_mode_keeps_schedule(self):
        c = FakeClock(send_cost=0.0004)
        n = sim.paced_send(c.send, lambda i: i, rate=1000, count=500,
                           clock=c.clock, sleep=c.sleep)
        self.assertEqual(n, 500)
        # Gönderim maliyeti zamanlamayı kaydırmamalı: 500 paket ~0,5 s.
        self.assertAlmostEqual(c.sent_at[-1] - c.sent_at[0], 0.499, places=3)

    def test_deadline_mode_rate(self):
        c = FakeClock(send_cost=0.0001)
        n = sim.paced_send(c.send, lambda i: i, rate=300, deadline=c.t + 10,
                           clock=c.clock, sleep=c.sleep)
        self.assertEqual(n, 3000)

    def test_behind_schedule_does_not_sleep_negative(self):
        # Gönderim aralıktan pahalıysa hız düşer ama sleep negatif çağrılmaz.
        c = FakeClock(send_cost=0.01)
        sleeps = []
        n = sim.paced_send(c.send, lambda i: i, rate=1000, count=10,
                           clock=c.clock, sleep=lambda dt: sleeps.append(dt))
        self.assertEqual(n, 10)
        self.assertTrue(all(dt > 0 for dt in sleeps))

    def test_make_pkt_gets_index(self):
        c = FakeClock()
        got = []
        sim.paced_send(lambda p: got.append(p), lambda i: i * 2, rate=100, count=3,
                       clock=c.clock, sleep=c.sleep)
        self.assertEqual(got, [0, 2, 4])


if __name__ == "__main__":
    unittest.main()
