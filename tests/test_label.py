import os
import sys
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "ml"))

try:
    import pandas as pd
    HAVE_PANDAS = True
except ImportError:
    HAVE_PANDAS = False

H6, H9, VIC, LEG = "10.0.0.6", "10.0.0.9", "10.0.0.1", "10.0.0.4"
ATTACKERS = frozenset({H6, H9})


def ep(atype, ip, start, end):
    return {"attack_type": atype, "attacker_ip": ip, "target_ip": VIC,
            "start_ts": start, "end_ts": end, "params": ""}


def frame(rows):
    return pd.DataFrame([{"ts": ts, "ipv4_src": s, "ipv4_dst": d, "ip_proto": p}
                         for ts, s, d, p in rows])


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class LabelTest(unittest.TestCase):
    def setUp(self):
        import label
        self.label = label

    def run_label(self, rows, episodes):
        return self.label.label_frame(frame(rows), episodes, ATTACKERS)

    def test_row_inside_window_with_matching_proto_is_attack(self):
        out = self.run_label([(101.0, H6, VIC, 6)], [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(out.loc[0, "label"], 1)
        self.assertEqual(out.loc[0, "attack_type"], "syn_pulse")

    def test_margin_includes_end_plus_14(self):
        out = self.run_label([(123.9, H6, VIC, 6), (124.1, H6, VIC, 6)],
                             [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(list(out["label"]), [1, -1])

    def test_attacker_wrong_proto_is_minus_one(self):
        out = self.run_label([(101.0, H6, VIC, 17)], [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(out.loc[0, "label"], -1)
        self.assertEqual(out.loc[0, "attack_type"], "")

    def test_legit_row_is_zero(self):
        out = self.run_label([(101.0, LEG, VIC, 6)], [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(out.loc[0, "label"], 0)
        self.assertEqual(out.loc[0, "attack_side_effect"], 0)

    def test_victim_reply_side_effect(self):
        out = self.run_label([(101.0, VIC, H6, 6), (300.0, VIC, H6, 6)],
                             [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(list(out["label"]), [0, 0])
        self.assertEqual(list(out["attack_side_effect"]), [1, 0])

    def test_two_attackers_overlap_mixed(self):
        out = self.run_label([(105.0, H6, VIC, 6), (105.0, H9, VIC, 6),
                              (105.0, H6, VIC, 17)],
                             [ep("syn_pulse", H6, 100, 110),
                              ep("table_flood", H9, 100, 110),
                              ep("slow_udp", H6, 104, 106)])
        self.assertEqual(list(out["attack_type"]), ["syn_pulse", "table_flood", "slow_udp"])
        self.assertEqual(list(out["label"]), [1, 1, 1])

    def test_open_episode_uses_last_ts(self):
        out = self.run_label([(101.0, H6, VIC, 1), (500.0, H6, VIC, 1)],
                             [ep("low_icmp", H6, 100, None)])
        self.assertEqual(list(out["label"]), [1, 1])

    def test_attacker_outside_any_window_is_minus_one(self):
        out = self.run_label([(50.0, H6, VIC, 6)], [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(out.loc[0, "label"], -1)


    def test_attacker_legit_traffic_to_other_host_is_zero(self):
        # Saldırgan hostun sunucuya (h2) meşru trafiği, saldırı penceresinde ve
        # aynı protokolde olsa bile meşrudur; pencere dışında da -1 değil 0.
        H2 = "10.0.0.2"
        out = self.run_label([(101.0, H6, H2, 6), (50.0, H6, H2, 1)],
                             [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(list(out["label"]), [0, 0])

    def test_side_effect_only_victim_replies(self):
        out = self.run_label([(101.0, "10.0.0.2", H6, 6), (101.0, VIC, H6, 6)],
                             [ep("syn_pulse", H6, 100, 110)])
        self.assertEqual(list(out["attack_side_effect"]), [0, 1])


if __name__ == "__main__":
    unittest.main()
