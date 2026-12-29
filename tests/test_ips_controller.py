import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ml"))

try:
    from ryu.ofproto import ofproto_v1_3 as ofp
    from ryu.ofproto import ofproto_v1_3_parser as parser
    HAVE_RYU = True
except ImportError:
    HAVE_RYU = False

ATT, VICTIM, OTHER = "10.0.0.6", "10.0.0.1", "10.0.0.2"


class FakeDP(object):
    def __init__(self, dpid):
        self.id = dpid
        self.ofproto = ofp
        self.ofproto_parser = parser
        self.sent = []

    def send_msg(self, msg):
        self.sent.append(msg)

    def set_xid(self, msg):
        msg.xid = 1000 + len(self.sent)
        return msg.xid


def match_dict(m):
    return dict(m.items())


@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class FlowModTest(unittest.TestCase):
    def test_drop_mod_fields(self):
        from base_switch import drop_mod, PRIORITY_DROP
        m = drop_mod(FakeDP(3), ATT, VICTIM, 17, 60)
        self.assertEqual(PRIORITY_DROP, 100)
        self.assertEqual((m.priority, m.instructions, m.hard_timeout, m.idle_timeout),
                         (100, [], 60, 0))
        self.assertEqual(m.flags, ofp.OFPFF_SEND_FLOW_REM)
        self.assertEqual(m.command, ofp.OFPFC_ADD)
        self.assertEqual(match_dict(m.match),
                         {"eth_type": 0x0800, "ipv4_src": ATT, "ipv4_dst": VICTIM,
                          "ip_proto": 17})

    def test_delete_source_mod_fields(self):
        from base_switch import delete_source_mod
        m = delete_source_mod(FakeDP(1), ATT, VICTIM, 6)
        self.assertEqual((m.command, m.table_id, m.out_port, m.out_group),
                         (ofp.OFPFC_DELETE, ofp.OFPTT_ALL, ofp.OFPP_ANY, ofp.OFPG_ANY))
        self.assertEqual(match_dict(m.match),
                         {"eth_type": 0x0800, "ipv4_src": ATT, "ipv4_dst": VICTIM,
                          "ip_proto": 6})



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


@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class ConfigTest(unittest.TestCase):
    def test_load_config_defaults(self):
        from sdn_ips_controller import load_config
        cfg = load_config({})
        self.assertEqual(cfg["detector"], "ml")
        self.assertTrue(cfg["model"].endswith(os.path.join("ml", "models", "model.joblib")))
        self.assertTrue(cfg["thresholds"].endswith("thresholds.json"))
        self.assertEqual((cfg["window_s"], cfg["min_detections"], cfg["drop_timeout"],
                          cfg["renew_window_s"]), (30.0, 2, 60, 10.0))

    def test_load_config_env_overrides(self):
        from sdn_ips_controller import load_config
        cfg = load_config({"LOWRATE_DETECTOR": "threshold_flow",
                           "LOWRATE_CONFIRM_MIN": "3", "LOWRATE_CONFIRM_WINDOW": "20",
                           "LOWRATE_DROP_TIMEOUT": "30", "LOWRATE_RENEW_WINDOW": "5"})
        self.assertEqual((cfg["detector"], cfg["min_detections"], cfg["window_s"],
                          cfg["drop_timeout"], cfg["renew_window_s"]),
                         ("threshold_flow", 3, 20.0, 30, 5.0))

    def test_ips_run_ignores_deleted_and_writes_config(self):
        import json
        import tempfile
        import build_features
        from sdn_ips_controller import SDNIPSController, load_config, write_ips_config
        self.assertTrue(SDNIPSController.IGNORE_DELETED)
        with tempfile.TemporaryDirectory() as tmp:
            write_ips_config(tmp, load_config({"LOWRATE_DETECTOR": "none"}))
            self.assertTrue(build_features.is_ips_run(tmp))
            with open(os.path.join(tmp, build_features.IPS_CONFIG)) as fh:
                cfg = json.load(fh)
        self.assertEqual((cfg["detector"], cfg["ignore_deleted"], cfg["poll_period"]),
                         ("none", True, 3.0))

    def test_unknown_detector_rejected(self):
        from sdn_ips_controller import load_config
        with self.assertRaises(ValueError):
            load_config({"LOWRATE_DETECTOR": "svm"})

    def test_make_detector_none_and_thresholds(self):
        import tempfile
        from detectors import FlowThresholdDetector, save_thresholds
        from sdn_ips_controller import load_config, make_detector
        self.assertIsNone(make_detector(load_config({"LOWRATE_DETECTOR": "none"})))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.json")
            save_thresholds(path, {"threshold_flow": FlowThresholdDetector(
                flow_count=5.0, new_flow_rate=2.0)})
            det = make_detector(load_config({"LOWRATE_DETECTOR": "threshold_flow",
                                             "LOWRATE_THRESHOLDS": path}))
        self.assertIsInstance(det, FlowThresholdDetector)


@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class ControllerTest(unittest.TestCase):
    def make(self, location=None):
        import ips_core
        from sdn_ips_controller import SDNIPSController, load_config
        c = SDNIPSController.__new__(SDNIPSController)
        c.cfg = load_config({})
        c.datapaths = {1: FakeDP(1), 3: FakeDP(3)}
        c.ip_to_location = location if location is not None else {ATT: (3, 3)}
        c.blocked_sources = set()
        c.table_full_errors = {}
        c._drop_xids = {}
        c._rejected = set()
        c._infer = [0.0, 0]
        c._port_keys = {}
        c.ips = ips_core.IPSCore(None, "ml")
        c.detector = None
        c.logger = SimpleNamespace(info=lambda *a, **k: None,
                                   warning=lambda *a, **k: None,
                                   exception=lambda *a, **k: self.fail(a))
        return c, ips_core

    def kinds(self, dp):
        return [("del" if m.command == ofp.OFPFC_DELETE else "drop") for m in dp.sent]

    def test_block_sends_delete_on_all_then_drop_on_edge(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 17, 100.0, 0.9))
        self.assertEqual(self.kinds(c.datapaths[1]), ["del"])
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"])
        self.assertIn((ATT, VICTIM, 17), c.blocked_sources)
        self.assertTrue(c.ips.is_blocked(ATT, VICTIM, 17))

    def test_block_unknown_location_drops_everywhere(self):
        c, m = self.make(location={})
        c._apply_block(m.Block(ATT, VICTIM, 17, 100.0, 0.9))
        self.assertEqual(self.kinds(c.datapaths[1]), ["del", "drop"])
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"])
        self.assertEqual(c.ips._log[-1]["detail"], "location_unknown")

    def drop_removed(self, c, ts_count, reason=None, dpid=3):
        flow = {"priority": 100, "ipv4_src": ATT, "ipv4_dst": VICTIM, "ip_proto": 17,
                "packet_count": ts_count}
        reason = ofp.OFPRR_HARD_TIMEOUT if reason is None else reason
        c._on_flow_removed_raw(dpid, flow, SimpleNamespace(reason=reason))

    def test_delete_reason_drop_removed_ignored(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 17, 100.0, 0.9))
        c.ips.on_drop_stats(100.0, ATT, VICTIM, 17, 2, dpid=3)
        self.drop_removed(c, 50, reason=ofp.OFPRR_DELETE)
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"])
        self.assertIn((ATT, VICTIM, 17), c.blocked_sources)
        self.assertIn((ATT, VICTIM, 17), c.ips._drops)

    def test_unknown_location_renew_does_not_storm(self):
        c, m = self.make(location={})
        c._apply_block(m.Block(ATT, VICTIM, 17, 100.0, 0.9))
        c.ips.on_drop_stats(100.0, ATT, VICTIM, 17, 3, dpid=1)
        self.drop_removed(c, 9, dpid=1)                     # süre doldu, sayaç arttı -> yenile
        self.drop_removed(c, 0, reason=ofp.OFPRR_DELETE, dpid=3)  # yenilemenin sildiği kural
        self.assertEqual(self.kinds(c.datapaths[1]), ["del", "drop", "del", "drop"])
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop", "del", "drop"])

    def test_drop_xids_pruned_on_renew(self):
        c, m = self.make()
        for i in range(5):
            c._apply_block(m.Block(ATT, VICTIM, 17, 100.0 + i, None), renew=i > 0)
        self.assertEqual(len(c._drop_xids), 1)

    def reject(self, c, dpid=3):
        xid = [m.xid for m in c.datapaths[dpid].sent if m.command == ofp.OFPFC_ADD][-1]
        msg = SimpleNamespace(datapath=c.datapaths[dpid], xid=xid,
                              type=ofp.OFPET_FLOW_MOD_FAILED, code=ofp.OFPFMFC_TABLE_FULL)
        c.error_msg_handler(SimpleNamespace(msg=msg))

    def test_rejected_drop_retried_until_accepted(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 6, 100.0, 0.9))
        self.reject(c)
        c._retry_rejected()
        self.reject(c)          # ikinci deneme de reddedildi
        c._retry_rejected()
        c._retry_rejected()     # kabul edildi: yeni mesaj yok
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"] * 3)
        self.assertEqual([e["event"] for e in c.ips._log],
                         ["block", "drop_rejected", "drop_retry", "drop_rejected",
                          "drop_retry"])

    def test_rejected_drop_not_retried_after_unblock(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 6, 100.0, 0.9))
        self.reject(c)
        c.blocked_sources.clear()
        c._retry_rejected()
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"])

    def test_infer_stats_accumulate_and_reset(self):
        c, m = self.make()
        c.detector = object()
        c.ips = SimpleNamespace(on_rows=lambda rows: [])
        c._classify([1, 2])
        c._classify([3])
        ms, n = c._take_infer_stats()
        self.assertEqual(n, 3)
        self.assertGreaterEqual(ms, 0.0)
        self.assertEqual(c._take_infer_stats()[1], 0)

    def test_default_mode_is_flow(self):
        from sdn_ips_controller import load_config
        self.assertEqual(load_config({})["block_mode"], "flow")
        with self.assertRaises(ValueError):
            load_config({"LOWRATE_BLOCK_MODE": "vlan"})

    def port_removed(self, c, count):
        flow = {"priority": 100, "ipv4_src": None, "ipv4_dst": None, "ip_proto": None,
                "in_port": 3, "packet_count": count}
        c._on_flow_removed_raw(3, flow, SimpleNamespace(reason=ofp.OFPRR_HARD_TIMEOUT))

    def test_port_mode_blocks_edge_port_once_per_host(self):
        c, m = self.make()
        c.cfg["block_mode"] = "port"
        c._apply_block(m.Block(ATT, VICTIM, 17, 100.0, 0.9))
        c._apply_block(m.Block(ATT, OTHER, 6, 101.0, 0.9))    # port zaten kapalı
        self.assertEqual(self.kinds(c.datapaths[1]), ["del"])
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"])
        self.assertEqual(match_dict(c.datapaths[3].sent[0].match),
                         {"eth_type": 0x0800, "ipv4_src": ATT})
        self.assertEqual(match_dict(c.datapaths[3].sent[1].match), {"in_port": 3})
        self.assertFalse(c.ips.is_blocked(ATT, OTHER, 6))

    def test_port_mode_renew_then_unblock(self):
        c, m = self.make()
        c.cfg["block_mode"] = "port"
        c._apply_block(m.Block(ATT, VICTIM, 17, 0.0, 0.9))
        c._on_poll_rows(3, [{"priority": 100, "ipv4_src": None, "ipv4_dst": None,
                             "ip_proto": None, "in_port": 3, "packet_count": 7}], [])
        self.assertEqual(c.ips._drops[(ATT, VICTIM, 17)]["counts"][3], 7)
        self.port_removed(c, 50)
        self.assertEqual(c.ips._log[-1]["event"], "renew")
        self.assertEqual(c._port_keys, {(3, 3): (ATT, VICTIM, 17)})
        c.ips._drops[(ATT, VICTIM, 17)]["last_grow_ts"] = 0.0
        self.port_removed(c, 0)
        self.assertEqual(c.ips._log[-1]["event"], "unblock")
        self.assertEqual((c._port_keys, c.blocked_sources), ({}, set()))

    def test_drop_removed_renew(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 17, 100.0, 0.9))
        c.ips.on_drop_stats(100.0, ATT, VICTIM, 17, 2)
        self.drop_removed(c, 50)   # son görülenden fazla -> yenile
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop", "del", "drop"])
        self.assertIn((ATT, VICTIM, 17), c.blocked_sources)
        self.assertEqual(c.ips._log[-1]["event"], "renew")

    def test_drop_removed_unblock(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 17, 0.0, 0.9))  # eski blok: sayaç hiç artmadı
        self.drop_removed(c, 0)
        self.assertNotIn((ATT, VICTIM, 17), c.blocked_sources)
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"])
        self.drop_removed(c, 0)    # ikinci/bilinmeyen FlowRemoved: sessiz
        self.assertEqual(self.kinds(c.datapaths[3]), ["del", "drop"])

    def test_block_does_not_cover_other_destination(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 17, 100.0, 0.9))
        self.assertNotIn((ATT, OTHER, 17), c.blocked_sources)
        self.assertFalse(c.ips.is_blocked(ATT, OTHER, 17))

    def test_poll_rows_feed_drop_stats(self):
        c, m = self.make()
        c._apply_block(m.Block(ATT, VICTIM, 17, 0.0, 0.9))
        c._on_poll_rows(3, [{"priority": 100, "ipv4_src": ATT, "ipv4_dst": VICTIM,
                             "ip_proto": 17, "packet_count": 7}], [])
        self.assertEqual(c.ips._drops[(ATT, VICTIM, 17)]["counts"][3], 7)


@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class EventletPredictTest(unittest.TestCase):
    def test_ml_predict_under_eventlet(self):
        import subprocess
        repo = os.path.join(os.path.dirname(__file__), "..")
        model = os.path.join(repo, "ml", "models", "model.joblib")
        if not os.path.exists(model):
            self.skipTest("model.joblib yok")
        code = (
            "import eventlet; eventlet.monkey_patch()\n"
            "import sys, time; sys.path.insert(0, 'controller')\n"
            "import numpy as np, pandas as pd\n"
            "from detectors import MLDetector\n"
            "d = MLDetector(bundle_path=%r)\n"
            "X = pd.DataFrame(np.random.rand(1000, len(d.bundle['feature_columns'])),"
            " columns=d.bundle['feature_columns'])\n"
            "d.predict(X); t = time.perf_counter(); d.predict(X)\n"
            "print((time.perf_counter() - t) * 1000)\n" % model)
        out = subprocess.run([sys.executable, "-c", code], cwd=repo, timeout=120,
                             capture_output=True, text=True, check=True)
        self.assertLess(float(out.stdout.strip().splitlines()[-1]), 50.0)


if __name__ == "__main__":
    unittest.main()
