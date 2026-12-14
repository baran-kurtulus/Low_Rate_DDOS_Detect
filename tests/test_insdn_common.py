import os
import sys
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "ml"))

try:
    import numpy as np
    import pandas as pd
    import insdn_common as ic
except ImportError:
    pd = None


def _row(label="Normal", src="1.1.1.1", dst="2.2.2.2", fwd=3, bwd=2, lf=300, lb=100,
         hf=60, hb=40, dur=2e6, proto=6):
    return {"Label": label, "Src IP": src, "Dst IP": dst, "Tot Fwd Pkts": fwd,
            "Tot Bwd Pkts": bwd, "TotLen Fwd Pkts": lf, "TotLen Bwd Pkts": lb,
            "Fwd Header Len": hf, "Bwd Header Len": hb, "Flow Duration": dur,
            "Protocol": proto}


@unittest.skipIf(pd is None, "pandas yok")
class InsdnCommonTest(unittest.TestCase):
    def test_normal_gives_both_directions_with_frame_bytes(self):
        x, row = ic.from_insdn(pd.DataFrame([_row()]), count_first=True)
        self.assertEqual(list(row), [0, 0])
        self.assertEqual(list(x["packets"]), [3, 2])
        self.assertEqual(list(x["bytes"]), [300 + 60 + 3 * 34, 100 + 40 + 2 * 34])
        self.assertEqual(list(x["pps"]), [1.5, 1.0])

    def test_first_packet_not_counted(self):
        x, _ = ic.from_insdn(pd.DataFrame([_row(fwd=1, bwd=0, lf=10, hf=8)]))
        self.assertEqual(x["packets"].iloc[0], 0)
        self.assertEqual(x["bytes"].iloc[0], 0)
        self.assertEqual(x["bytes_per_pkt"].iloc[0], 0)

    def test_attack_uses_attacker_direction_only(self):
        a = ic.INSDN_ATTACKERS[0]
        df = pd.DataFrame([_row("DoS", src=a), _row("DoS", dst=a)])
        x, row = ic.from_insdn(df, count_first=True)
        got = dict(zip(row, x["packets"]))
        self.assertEqual(got, {0: 3, 1: 2})

    def test_ddos_with_empty_forward_uses_backward(self):
        x, _ = ic.from_insdn(pd.DataFrame([_row("DDoS", fwd=0, bwd=2, proto=0)]),
                             count_first=True)
        self.assertEqual(list(x["packets"]), [2])
        self.assertEqual(int(x[ic.PROTO].to_numpy().sum()), 0)

    def test_own_removed_row_drops_idle_timeout(self):
        df = pd.DataFrame({"duration_s": [14.0, 14.0, 10.1], "is_removed": [1, 0, 1],
                           "packet_count": [8, 8, 0], "byte_count": [800, 800, 0],
                           "proto_tcp": [1, 1, 1], "proto_udp": 0, "proto_icmp": 0})
        x = ic.from_own(df)
        np.testing.assert_allclose(x["duration_s"], [4.0, 14.0, 1.0])
        self.assertAlmostEqual(x["pps"].iloc[0], 2.0)

    def test_weights_balance_types_and_classes(self):
        w = ic.class_weights([0, 0, 1, 1, 1], ["", "", "a", "b", "b"])
        self.assertAlmostEqual(w[2], w[3] + w[4])
        self.assertAlmostEqual(w[2:].sum(), w[:2].sum())


if __name__ == "__main__":
    unittest.main()
