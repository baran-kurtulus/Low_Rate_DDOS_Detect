import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))

try:
    from ryu.ofproto import ofproto_v1_3 as ofp
    from ryu.ofproto import ofproto_v1_3_parser as parser
    HAVE_RYU = True
except ImportError:
    HAVE_RYU = False

ATT = "10.0.0.6"


class FakeDP(object):
    def __init__(self, dpid):
        self.id = dpid
        self.ofproto = ofp
        self.ofproto_parser = parser
        self.sent = []

    def send_msg(self, msg):
        self.sent.append(msg)


def match_dict(m):
    return dict(m.items())


@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class FlowModTest(unittest.TestCase):
    def test_drop_mod_fields(self):
        from base_switch import drop_mod, PRIORITY_DROP
        m = drop_mod(FakeDP(3), ATT, 17, 60)
        self.assertEqual(PRIORITY_DROP, 100)
        self.assertEqual((m.priority, m.instructions, m.hard_timeout, m.idle_timeout),
                         (100, [], 60, 0))
        self.assertEqual(m.flags, ofp.OFPFF_SEND_FLOW_REM)
        self.assertEqual(m.command, ofp.OFPFC_ADD)
        self.assertEqual(match_dict(m.match),
                         {"eth_type": 0x0800, "ipv4_src": ATT, "ip_proto": 17})

    def test_delete_source_mod_fields(self):
        from base_switch import delete_source_mod
        m = delete_source_mod(FakeDP(1), ATT, 6)
        self.assertEqual((m.command, m.table_id, m.out_port, m.out_group),
                         (ofp.OFPFC_DELETE, ofp.OFPTT_ALL, ofp.OFPP_ANY, ofp.OFPG_ANY))
        self.assertEqual(match_dict(m.match),
                         {"eth_type": 0x0800, "ipv4_src": ATT, "ip_proto": 6})



@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class HookTest(unittest.TestCase):
    def make(self):
        from stats_collector import StatsCollector

        class Rec(StatsCollector):
            def _on_poll_rows(self, dpid, flows, rows):
                self.calls.append(("poll", dpid, flows, rows))

            def _on_removed_row(self, row, flow, reason):
                self.calls.append(("removed_row", row, reason))

            def _on_flow_removed_raw(self, dpid, flow, msg):
                self.calls.append(("removed_raw", dpid, flow["priority"]))

        c = Rec.__new__(Rec)
        c.calls = []
        c._parts, c._sent_at, c._cycle = {}, {}, None
        c.packet_in_count, c.table_full_errors = {}, {}
        c.ip_to_location, c._known_ips = {}, set()
        c.core = SimpleNamespace(poll_complete=lambda *a: ["r"],
                                 flow_removed=lambda ts, dpid, flow, reason:
                                 ("row" if flow["priority"] == 10 else None),
                                 location=lambda *a: None)
        c.logger = SimpleNamespace(exception=lambda *a, **k: self.fail(a))
        return c

    def test_poll_hook_receives_rows(self):
        c = self.make()
        ev = SimpleNamespace(msg=SimpleNamespace(datapath=FakeDP(3), body=[], flags=0))
        c.flow_stats_reply_handler(ev)
        self.assertEqual(c.calls, [("poll", 3, [], ["r"])])

    def removed_ev(self, prio):
        m = parser.OFPMatch(eth_type=0x0800, ipv4_src=ATT, ip_proto=17)
        msg = SimpleNamespace(datapath=FakeDP(3), match=m, priority=prio,
                              duration_sec=60, duration_nsec=0, packet_count=4,
                              byte_count=400, reason=1)
        return SimpleNamespace(msg=msg)

    def test_removed_hooks_for_normal_rule(self):
        c = self.make()
        c.flow_removed_handler(self.removed_ev(10))
        self.assertEqual(c.calls, [("removed_raw", 3, 10), ("removed_row", "row", 1)])

    def test_removed_raw_hook_for_drop_rule(self):
        c = self.make()
        c.flow_removed_handler(self.removed_ev(100))
        self.assertEqual(c.calls, [("removed_raw", 3, 100)])


if __name__ == "__main__":
    unittest.main()
