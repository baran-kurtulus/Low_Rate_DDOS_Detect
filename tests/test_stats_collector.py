import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))

try:
    from ryu.ofproto import ofproto_v1_3_parser as parser
    HAVE_RYU = True
except ImportError:
    HAVE_RYU = False


def stat(prio=10):
    return SimpleNamespace(priority=prio, duration_sec=2, duration_nsec=5,
                           packet_count=3, byte_count=180)


@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class FlowRecordTest(unittest.TestCase):
    def setUp(self):
        from stats_collector import flow_record
        self.flow_record = flow_record

    def test_tcp_match_maps_l4(self):
        m = parser.OFPMatch(eth_type=0x0800, ipv4_src="10.0.0.6",
                            ipv4_dst="10.0.0.1", ip_proto=6, tcp_src=1234, tcp_dst=80)
        r = self.flow_record(m.get, stat())
        self.assertEqual((r["l4_src"], r["l4_dst"], r["ip_proto"]), (1234, 80, 6))
        self.assertEqual((r["ipv4_src"], r["eth_type"]), ("10.0.0.6", 0x0800))
        self.assertEqual((r["duration_sec"], r["duration_nsec"], r["packet_count"],
                          r["byte_count"], r["priority"]), (2, 5, 3, 180, 10))

    def test_udp_match_maps_l4(self):
        m = parser.OFPMatch(eth_type=0x0800, ipv4_src="10.0.0.6",
                            ipv4_dst="10.0.0.1", ip_proto=17, udp_src=40000, udp_dst=53)
        r = self.flow_record(m.get, stat())
        self.assertEqual((r["l4_src"], r["l4_dst"]), (40000, 53))

    def test_icmp_has_no_l4(self):
        m = parser.OFPMatch(eth_type=0x0800, ipv4_src="10.0.0.6",
                            ipv4_dst="10.0.0.1", ip_proto=1)
        r = self.flow_record(m.get, stat())
        self.assertIsNone(r["l4_src"])
        self.assertIsNone(r["l4_dst"])

    def test_empty_match_table_miss(self):
        r = self.flow_record(parser.OFPMatch().get, stat(prio=0))
        self.assertIsNone(r["ipv4_src"])
        self.assertIsNone(r["eth_type"])
        self.assertEqual(r["priority"], 0)


if __name__ == "__main__":
    unittest.main()
