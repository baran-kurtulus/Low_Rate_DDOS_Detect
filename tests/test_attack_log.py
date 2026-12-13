import os, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "traffic"))
import attack_log as al  # noqa: E402


class AttackLogTest(unittest.TestCase):
    def test_params_roundtrip(self):
        p = {"rate": 1000, "pulse": 0.5, "gap": 7}
        self.assertEqual(al.parse_params(al.format_params(p)),
                         {"rate": "1000", "pulse": "0.5", "gap": "7"})
        self.assertEqual(al.format_params({}), "")
        self.assertEqual(al.format_params(None), "")

    def test_params_reject_bad_chars(self):
        with self.assertRaises(ValueError):
            al.format_params({"a,b": 1})
        with self.assertRaises(ValueError):
            al.format_params({"a": "1;2"})

    def test_unknown_type_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            with al.AttackLogWriter(os.path.join(d, "a.csv")) as log:
                with self.assertRaises(ValueError):
                    log.start("bogus", "10.0.0.6", "10.0.0.1")

    def test_write_and_read(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "attack_log.csv")  # klasör yoksa açılmalı
            with al.AttackLogWriter(path) as log:
                ep = log.start(al.SYN_PULSE, "10.0.0.6", "10.0.0.1",
                               {"rate": 1000}, start_ts=100.0)
                log.end(ep, end_ts=105.5)
                log.start(al.TABLE_FLOOD, "10.0.0.9", "10.0.0.1", start_ts=200.0)
                # ikinci dilim end() çağrılmadan context çıkışında kapanmalı
            eps = al.read_episodes(path)
            self.assertEqual(len(eps), 2)
            self.assertEqual(eps[0]["attack_type"], "syn_pulse")
            self.assertEqual(eps[0]["start_ts"], 100.0)
            self.assertEqual(eps[0]["end_ts"], 105.5)
            self.assertEqual(al.parse_params(eps[0]["params"]), {"rate": "1000"})
            self.assertEqual(eps[1]["attack_type"], "table_flood")
            self.assertIsNotNone(eps[1]["end_ts"])

    def test_append_keeps_single_header(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.csv")
            for _ in range(2):
                with al.AttackLogWriter(path) as log:
                    log.end(log.start(al.LOW_ICMP, "10.0.0.6", "10.0.0.1"))
            with open(path) as fh:
                lines = [ln for ln in fh if ln.strip()]
            self.assertEqual(lines[0].strip(), ",".join(al.FIELDNAMES))
            self.assertEqual(len(lines), 3)  # 1 başlık + 2 satır


class EndExtraParamsTest(unittest.TestCase):
    def test_end_merges_extra_params(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "log.csv")
            with al.AttackLogWriter(path) as log:
                ep = log.start(al.TABLE_FLOOD, "10.0.0.9", "10.0.0.1", {"rate": 300})
                log.end(ep, extra_params={"sent": 2997})
            rows = list(al.read_episodes(path))
        self.assertEqual(al.parse_params(rows[0]["params"]), {"rate": "300", "sent": "2997"})


if __name__ == "__main__":
    unittest.main()
