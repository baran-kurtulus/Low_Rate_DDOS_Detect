import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                "experiments"))
import probe_metrics as pm  # noqa: E402


class ProbeMetricsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def test_failed_connection_is_not_zero_latency(self):
        p = self.write("s_connect.txt", "10.5 0.045 200\n11.5 0.000000 000\nNA 000\n12.5 0.2")
        self.assertEqual(pm.read_connect(p), [(10.5, 0.045), (11.5, None)])

    def test_bandwidth_skips_partial_and_total_rows(self):
        p = self.write("s_bw.txt", "\n".join([
            "100 Server listening on 5202 (test #1)",
            "101 [  5]   0.00-1.00   sec   123 KBytes  1010 Kbits/sec                  ",
            "102 [  5]   1.00-2.00   sec  0.00 Bytes  0.00 bits/sec                  ",
            "102 [  5]   2.00-2.00   sec  1.22 KBytes  25907 Kbits/sec                  ",
            "102 [  5]   0.00-2.00   sec   490 KBytes  1002 Kbits/sec                  receiver"]))
        self.assertEqual(pm.read_bandwidth(p), [(101.0, 1010.0), (102.0, 0.0)])

    def test_phases(self):
        self.write("s_connect.txt", "5 0.04 200\n12 0.7 200\n13 0 000\n25 0.05 200\n45 0.04 200\n")
        self.write("s_ping.txt", "".join(
            "[%d.0] 64 bytes from 10.0.0.1: icmp_seq=%d ttl=64 time=40.0 ms\n" % (t, q)
            for t, q in ((5, 1), (12, 2), (25, 5))))
        s = pm.summarize(self.tmp, 10, 20, 40)
        self.assertEqual((s["attack"]["connect_n"], s["attack"]["connect_fail"],
                          s["attack"]["connect_slow"]), (2, 1, 1))
        self.assertEqual(s["mitigated"]["connect_median_ms"], 50.0)
        self.assertEqual(s["mitigated"]["ping_lost"], 2)
        self.assertEqual(s["after"]["connect_n"], 1)
        self.assertEqual(pm.summarize(self.tmp, 10, None, 40)["mitigated"]["connect_n"], 0)


if __name__ == "__main__":
    unittest.main()
