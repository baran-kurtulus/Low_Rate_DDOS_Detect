import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "controller"))
sys.path.insert(0, os.path.join(HERE, "..", "ml"))
sys.path.insert(0, HERE)
import raw_schema as rs  # noqa: E402
from collector_core import LIVE_FIELDS, CollectorCore  # noqa: E402
import build_features as bf  # noqa: E402
from test_features import flow, sw, table_miss  # noqa: E402

ATK, VIC, LEG = "10.0.0.6", "10.0.0.1", "10.0.0.4"


def drive(core):
    """Sentetik koşu: konumlar, s3 ve s1 poll'ları, FlowRemoved'lar, yeniden kurulum."""
    live = []
    core.location(1.0, ATK, 3, 3)
    core.location(1.1, VIC, 2, 1)
    core.location(1.2, LEG, 3, 1)
    l2 = flow(prio=1, eth_type=0x0806, proto=None, sp=None, dp=None)
    live += core.poll_complete(3.0001, 3, 1, [table_miss(3.0, 30), l2,
                                              flow(sp=1, dur=2.0, pkts=10),
                                              flow(src=LEG, sp=5, dp=80, dur=2.5),
                                              flow(src=VIC, dst=ATK, sp=80, dp=1)],
                               sw(pin=40, flow_count=5))
    live += core.poll_complete(3.0002, 1, 1, [table_miss(3.0, 5), flow(sp=1)], sw(pin=3))
    core.flush({"ts": 3.0, "poll_id": 1, "cycle_ms": 1.0, "n_flows": 7,
                "cpu_percent": 1.0, "rss_mb": 40.0})
    r = core.flow_removed(4.2, 3, flow(sp=7, dp=22, dur=0.4, pkts=1, byts=60), 0)
    live.append(r)
    r = core.flow_removed(5.0, 3, flow(sp=1, dur=4.0, pkts=30, byts=1800), 0)
    live.append(r)
    # IPS silmesi (OFPRR_DELETE): ham kayda girer, öznitelik üretmez
    live.append(core.flow_removed(5.5, 3, flow(sp=8, dp=23, dur=0.2, pkts=1, byts=60), 2))
    live += core.poll_complete(6.0003, 3, 2, [table_miss(6.0, 330),
                                              flow(src=LEG, sp=5, dp=80, dur=1.0, pkts=3),
                                              flow(sp=2, dp=81, dur=1.5, pkts=1),
                                              flow(proto=17, sp=40000, dp=53, dur=2.0)],
                               sw(pin=400, flow_count=4))
    live += core.poll_complete(9.0, 3, 3, [table_miss(9.0, 400),
                                           flow(proto=17, sp=40000, dp=53, dur=5.0, pkts=70)],
                               sw(pin=450))
    core.flush(None)
    return [x for x in live if x is not None]


def read_live(d):
    return rs.read_rows(os.path.join(d, rs.FEATURES_LIVE))


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.tmp = os.path.join(self.root, "r1")  # run_id dizin adından gelir

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_replay_equals_live_on_synthetic_run(self):
        live = drive(CollectorCore(self.tmp, "r1", 1000, 3.0))
        replayed = bf.replay(self.tmp, "r1", 1000)
        self.assertEqual(len(replayed), len(live))
        self.assertGreater(len(live), 5)
        self.assertEqual(bf.compare(read_live(self.tmp), replayed), [])
        self.assertEqual(bf.compare(live, replayed), [])

    def test_replay_equals_live_on_ips_run(self):
        # IPS koşusu: kontrolcü ips_config.json yazar, silme nedenli FlowRemoved
        # öznitelik üretmez; oynatma bu dosyadan aynı kuralı uygular
        live = drive(CollectorCore(self.tmp, "r1", 1000, 3.0, ignore_deleted=True))
        with open(os.path.join(self.tmp, bf.IPS_CONFIG), "w") as fh:
            fh.write('{"detector": "ml", "ignore_deleted": true}')
        replayed = bf.replay(self.tmp, "r1", 1000)
        self.assertEqual(len(replayed), len(live))
        self.assertEqual(bf.compare(read_live(self.tmp), replayed), [])

    def test_ips_run_drops_delete_rows(self):
        plain = drive(CollectorCore(self.tmp, "r1", 1000, 3.0))
        other = os.path.join(self.root, "r2")
        ips = drive(CollectorCore(other, "r2", 1000, 3.0, ignore_deleted=True))
        self.assertEqual(len(plain), len(ips) + 1)

    def test_replay_returns_extractor_on_request(self):
        drive(CollectorCore(self.tmp, "r1", 1000, 3.0))
        rows, fx = bf.replay(self.tmp, "r1", 1000, return_extractor=True)
        self.assertEqual(fx.skipped_unknown_location, 0)

    def test_compare_reports_cell_difference(self):
        a = [{"pps": 1.0, "ts": 3.0}]
        b = [{"pps": 1.5, "ts": 3.0}]
        diffs = bf.compare(a, b)
        self.assertEqual(len(diffs), 1)
        self.assertIn("pps", diffs[0])

    def test_compare_reports_row_count(self):
        self.assertTrue(bf.compare([{"a": 1}], []))

    def test_compare_none_equals_empty_string(self):
        self.assertEqual(bf.compare([{"l4_src": ""}], [{"l4_src": None}]), [])

    def test_check_cli_exit_code_on_mismatch(self):
        drive(CollectorCore(self.tmp, "r1", 1000, 3.0))
        out = os.path.join(self.root, "out.csv.gz")
        self.assertEqual(bf.main([self.tmp, "--check", "--out", out]), 0)
        rows = read_live(self.tmp)
        rows[2]["pps"] = "999.0"
        os.remove(os.path.join(self.tmp, rs.FEATURES_LIVE))
        rs.append_rows(os.path.join(self.tmp, rs.FEATURES_LIVE), LIVE_FIELDS, rows)
        self.assertEqual(bf.main([self.tmp, "--check", "--out", out]), 1)
        self.assertEqual(len(rs.read_rows(out)), len(rows))


try:
    import pandas as pd
    HAVE_PANDAS = True
except ImportError:
    HAVE_PANDAS = False


@unittest.skipUnless(HAVE_PANDAS, "pandas yok")
class CompareFramesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.tmp = os.path.join(self.root, "r1")

    def tearDown(self):
        shutil.rmtree(self.root)

    def frames(self):
        drive(CollectorCore(self.tmp, "r1", 1000, 3.0))
        live = pd.read_csv(os.path.join(self.tmp, rs.FEATURES_LIVE))
        rep = pd.DataFrame(bf.replay(self.tmp, "r1", 1000), columns=LIVE_FIELDS)
        return live, rep

    def test_equal_frames_have_no_diff(self):
        live, rep = self.frames()
        self.assertEqual(bf.compare_frames(live, rep), [])

    def test_numeric_cell_difference_reported(self):
        live, rep = self.frames()
        live.loc[2, "pps"] = 999.0
        diffs = bf.compare_frames(live, rep)
        self.assertEqual(len(diffs), 1)
        self.assertIn("satır 2 sütun pps", diffs[0])

    def test_string_cell_difference_reported(self):
        live, rep = self.frames()
        live.loc[0, "source"] = "removed" if rep.loc[0, "source"] == "stats" else "stats"
        self.assertIn("source", bf.compare_frames(live, rep)[0])

    def test_row_count_difference_reported(self):
        live, rep = self.frames()
        self.assertIn("satır sayısı", bf.compare_frames(live.iloc[:-1], rep)[0])


if __name__ == "__main__":
    unittest.main()
