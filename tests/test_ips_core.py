import csv
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "controller"))

try:
    import pandas  # noqa: F401
    HAVE_PANDAS = True
except ImportError:
    HAVE_PANDAS = False

from features import FEATURE_COLUMNS  # noqa: E402

ATT, VICTIM, OTHER = "10.0.0.6", "10.0.0.1", "10.0.0.2"


class FakeDetector(object):
    """pps > 100 ise saldırı; skor pps/1000."""

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def predict(self, X):
        self.calls += 1
        if self.fail:
            raise RuntimeError("bozuk")
        return (X["pps"] > 100).astype(int).to_numpy()

    def score(self, X):
        return (X["pps"] / 1000.0).to_numpy()


def row(ts, src=ATT, proto=17, pps=500.0, dst=VICTIM):
    r = {c: 0.0 for c in FEATURE_COLUMNS}
    r.update(ts=ts, ipv4_src=src, ipv4_dst=dst, ip_proto=proto, dpid=3, pps=pps)
    return r


@unittest.skipUnless(HAVE_PANDAS, "pandas yok (sistem Python'u)")
class IPSCoreTest(unittest.TestCase):
    def setUp(self):
        import ips_core
        self.m = ips_core
        self.det = FakeDetector()
        self.core = ips_core.IPSCore(self.det, "fake", whitelist=(VICTIM,))
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def read_log(self):
        self.core.flush(self.tmp)
        path = os.path.join(self.tmp, self.m.MITIGATION_LOG)
        if not os.path.exists(path):
            return []
        with open(path, newline="") as fh:
            return list(csv.DictReader(fh))

    def block(self):
        self.core.on_rows([row(100.0)])
        b = self.core.on_rows([row(103.0)])[0]
        self.core.mark_blocked(b, dpid=3)
        return b

    def test_single_predict_call_per_batch(self):
        self.core.on_rows([row(100.0 + i, pps=50.0) for i in range(5)])
        self.assertEqual(self.det.calls, 1)

    def test_empty_rows(self):
        self.assertEqual(self.core.on_rows([]), [])
        self.assertEqual(self.det.calls, 0)

    def test_blocks_after_two_detections_distinct_ts(self):
        self.assertEqual(self.core.on_rows([row(100.0)]), [])
        out = self.core.on_rows([row(103.0)])
        self.assertEqual([(b.src, b.dst, b.proto, b.ts) for b in out],
                         [(ATT, VICTIM, 17, 103.0)])
        self.assertAlmostEqual(out[0].score, 0.5)
        self.assertEqual(self.core.on_rows([row(104.0)]), [])

    def test_same_ts_counts_once(self):
        self.assertEqual(self.core.on_rows([row(100.0), row(100.0)]), [])

    def test_whitelist_never_blocked(self):
        for ts in (100.0, 103.0, 106.0):
            self.assertEqual(self.core.on_rows([row(ts, src=VICTIM)]), [])

    def test_key_is_src_and_proto(self):
        self.assertEqual(self.core.on_rows([row(100.0, proto=17)]), [])
        self.assertEqual(self.core.on_rows([row(103.0, proto=6)]), [])

    def test_key_includes_dst(self):
        # saldırganın kurbana ve başka bir hosta giden akışları ayrı sayılır
        self.assertEqual(self.core.on_rows([row(100.0, dst=VICTIM)]), [])
        self.assertEqual(self.core.on_rows([row(103.0, dst=OTHER)]), [])
        self.assertEqual(len(self.core.on_rows([row(106.0, dst=VICTIM)])), 1)
        self.assertTrue(self.core.is_blocked(ATT, VICTIM, 17))
        self.assertFalse(self.core.is_blocked(ATT, OTHER, 17))

    def test_detect_logged_once_per_key_per_batch(self):
        self.core.on_rows([row(100.0, pps=200.0), row(100.0, pps=900.0),
                           row(100.0, pps=300.0)])
        log = [r for r in self.read_log() if r["event"] == "detect"]
        self.assertEqual(len(log), 1)
        self.assertAlmostEqual(float(log[0]["score"]), 0.9)
        self.assertEqual((log[0]["ipv4_src"], log[0]["ipv4_dst"], log[0]["ip_proto"],
                          log[0]["detector"]), (ATT, VICTIM, "17", "fake"))

    def test_block_is_logged(self):
        self.block()
        ev = [r["event"] for r in self.read_log()]
        self.assertIn("block", ev)
        self.assertTrue(self.core.is_blocked(ATT, VICTIM, 17))

    def test_unblock_when_counter_idle(self):
        b = self.block()
        self.core.on_drop_stats(110.0, b.src, b.dst, b.proto, 5)
        self.core.on_drop_stats(113.0, b.src, b.dst, b.proto, 9)
        self.assertEqual(self.core.on_drop_removed(163.0, b.src, b.dst, b.proto, 9), "unblock")
        self.assertFalse(self.core.is_blocked(ATT, VICTIM, 17))

    def test_renew_when_counter_grew_recently(self):
        b = self.block()
        self.core.on_drop_stats(110.0, b.src, b.dst, b.proto, 5)
        self.core.on_drop_stats(113.0, b.src, b.dst, b.proto, 9)
        self.assertEqual(self.core.on_drop_removed(120.0, b.src, b.dst, b.proto, 9), "renew")
        self.assertTrue(self.core.is_blocked(ATT, VICTIM, 17))

    def test_renew_when_final_count_exceeds_last_seen(self):
        b = self.block()
        self.core.on_drop_stats(113.0, b.src, b.dst, b.proto, 9)
        self.assertEqual(self.core.on_drop_removed(170.0, b.src, b.dst, b.proto, 12), "renew")

    def test_unblock_allows_reblock(self):
        b = self.block()
        self.assertEqual(self.core.on_drop_removed(200.0, b.src, b.dst, b.proto, 0), "unblock")
        self.assertEqual(self.core.on_rows([row(210.0)]), [])
        self.assertEqual(len(self.core.on_rows([row(213.0)])), 1)

    def test_drop_counts_tracked_per_switch(self):
        b = self.block()
        self.core.on_drop_stats(120.0, b.src, b.dst, b.proto, 5, dpid=3)
        self.core.on_drop_stats(121.0, b.src, b.dst, b.proto, 0, dpid=1)
        # dpid 3'ün son sayacı 5; başka anahtarlayıcının 0'ı onu sıfırlamamalı
        self.assertEqual(self.core.on_drop_removed(170.0, b.src, b.dst, b.proto, 5, dpid=3),
                         "unblock")

    def test_unknown_drop_removed(self):
        self.assertEqual(self.core.on_drop_removed(100.0, ATT, VICTIM, 17, 3), "unknown")

    def test_detector_exception_is_logged(self):
        core = self.m.IPSCore(FakeDetector(fail=True), "fake")
        self.assertEqual(core.on_rows([row(100.0)]), [])
        core.flush(self.tmp)
        with open(os.path.join(self.tmp, self.m.MITIGATION_LOG), newline="") as fh:
            self.assertEqual([r["event"] for r in csv.DictReader(fh)], ["error"])


if __name__ == "__main__":
    unittest.main()
