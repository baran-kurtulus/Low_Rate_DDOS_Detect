"""traffic_generator DNS benzeri UDP testleri (localhost, root gerekmez). Çalıştırma:
    .venv/bin/python -m unittest discover -s tests

Meşru trafikte düşük hızlı UDP olmazsa model "düşük hızlı her UDP akışı
saldırıdır" kuralını öğrenir; yavaş UDP için F1 yapay olarak yükselir.
"""
import os
import socket
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "traffic"))
import traffic_generator as tg  # noqa: E402


class DnsLikeUdpTest(unittest.TestCase):
    def setUp(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.th = threading.Thread(target=tg.udp_echo_serve, args=(self.sock, self.stop))
        self.th.start()

    def tearDown(self):
        self.stop.set()
        self.th.join(2)
        self.sock.close()

    def test_query_gets_larger_reply(self):
        sent, got = tg.dns_query("127.0.0.1", port=self.port, timeout=1.0)
        self.assertGreater(sent, 0)
        self.assertGreater(got, sent)  # DNS yanıtı sorgudan büyük olur

    def test_each_query_uses_new_source_port(self):
        # Gerçek DNS istemcileri her sorguda rastgele kaynak port kullanır:
        # her sorgu ayrı, kısa ömürlü bir akış olmalı.
        ports = {tg.dns_query("127.0.0.1", port=self.port, timeout=1.0,
                              return_sport=True)[2] for _ in range(5)}
        self.assertEqual(len(ports), 5)

    def test_timeout_without_server(self):
        free = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        sent, got = tg.dns_query("127.0.0.1", port=port, timeout=0.2)
        self.assertEqual(got, 0)

    def test_client_defaults_include_dns(self):
        self.assertIn("dns_mean_gap", tg.DEFAULTS)


if __name__ == "__main__":
    unittest.main()
