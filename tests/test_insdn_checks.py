import os
import sys
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "ml"))

try:
    import numpy as np
    import pandas as pd
    import insdn_checks as ck
except ImportError:
    pd = None


@unittest.skipIf(pd is None, "pandas/sklearn yok")
class InsdnChecksTest(unittest.TestCase):
    def test_first_packet_restored_in_count_and_rate(self):
        x = pd.DataFrame({"duration_s": [2.0, 1.0], "packets": [3.0, 0.0],
                          "pps": [1.5, 0.0]})
        out = ck.restore_first_packet(x)
        self.assertEqual(list(out["packets"]), [4.0, 1.0])
        self.assertEqual(list(out["pps"]), [2.0, 1.0])
        self.assertEqual(list(x["packets"]), [3.0, 0.0])   # girdi değişmez

    def test_unseen_mask_flags_only_vectors_absent_from_train(self):
        ids = np.array([7, 7, 8, 9, 9])
        got = ck.unseen_mask(ids, np.array([0, 2]), np.array([1, 3, 4]))
        self.assertEqual(list(got), [False, True, True])

    def test_vector_ids_equal_for_equal_rows(self):
        x = pd.DataFrame({"a": [1.0, 1.0, 2.0], "b": [0.1, 0.1 + 1e-12, 0.1]})
        ids = ck.vector_ids(x)
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[0], ids[2])


if __name__ == "__main__":
    unittest.main()
