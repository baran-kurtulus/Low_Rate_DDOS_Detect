"""topology/roles.py tutarlılık testleri (karar 13). Çalıştırma:
    .venv/bin/python -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "topology"))
import roles  # noqa: E402


class RolesTest(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(len(roles.hosts_with_role(roles.VICTIM)), 1)
        self.assertEqual(len(roles.hosts_with_role(roles.ATTACKER)), 2)
        self.assertEqual(len(roles.hosts_with_role(roles.LEGIT)), 5)

    def test_no_attacker_on_victim_switch(self):
        victim_sw = roles.HOSTS["h1"]["switch"]
        for h in roles.hosts_with_role(roles.ATTACKER):
            self.assertNotEqual(roles.HOSTS[h]["switch"], victim_sw)

    def test_every_attacker_shares_switch_with_legit(self):
        for h in roles.hosts_with_role(roles.ATTACKER):
            sw = roles.HOSTS[h]["switch"]
            legit = [x for x in roles.hosts_with_role(roles.LEGIT)
                     if roles.HOSTS[x]["switch"] == sw]
            self.assertTrue(legit, h)

    def test_whitelist_excludes_attackers(self):
        self.assertFalse(roles.WHITELIST_IPS & roles.ATTACKER_IPS)
        self.assertIn(roles.VICTIM_IP, roles.WHITELIST_IPS)

    def test_addresses_unique(self):
        ips = [h["ip"] for h in roles.HOSTS.values()]
        macs = [h["mac"] for h in roles.HOSTS.values()]
        self.assertEqual(len(set(ips)), len(ips))
        self.assertEqual(len(set(macs)), len(macs))
        self.assertEqual(roles.HOSTS["h9"]["ip"], "10.0.0.9")


if __name__ == "__main__":
    unittest.main()
