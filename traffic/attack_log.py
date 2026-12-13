"""attack_log.csv biçiminin tek kaynağı.

Saldırı betikleri her saldırı dilimini (episode) başında ve sonunda buraya yazar;
etiketleme betiği ve mitigation latency ölçümü bu dosyayı okur. Biçimi
değiştirirsen hem saldırı betiğini hem etiketleme betiğini güncelle
(CLAUDE.md > Deneyler). Saf Python: Mininet veya Ryu import etmez, bu yüzden
sistem Python'unda (3.14) ve .venv'de (3.9) aynı çalışır.

Zamanlar Unix zaman damgası (saniye, float). Her şey aynı makinede koştuğu için
kontrolcü logları ile saat senkrondur.

Satır biçimi (bir saldırı dilimi = bir satır):
    start_ts, end_ts, attacker_ip, target_ip, attack_type, params
params: "k=v;k=v" biçiminde, virgülsüz (CSV'yi bozmasın diye).
"""

import csv
import os
import time

FIELDNAMES = ["start_ts", "end_ts", "attacker_ip", "target_ip",
              "attack_type", "params"]

# Saldırı türleri. detectors ve etiketleme bu adları kullanır; serbest metin yazma.
SYN_PULSE = "syn_pulse"
SLOW_UDP = "slow_udp"
LOW_ICMP = "low_icmp"
TABLE_FLOOD = "table_flood"
VOLUMETRIC_UDP = "volumetric_udp"

ATTACK_TYPES = frozenset({SYN_PULSE, SLOW_UDP, LOW_ICMP, TABLE_FLOOD,
                          VOLUMETRIC_UDP})


def format_params(params):
    """Sözlüğü 'k=v;k=v' dizgisine çevirir; anahtar sırası sabit (sorted)."""
    if not params:
        return ""
    parts = []
    for key in sorted(params):
        k = str(key)
        v = str(params[key])
        if ";" in k or "=" in k or ";" in v or "," in v or "," in k:
            raise ValueError("params alanında ; = , kullanılamaz: %r" % ((k, v),))
        parts.append("%s=%s" % (k, v))
    return ";".join(parts)


def parse_params(text):
    """'k=v;k=v' dizgisini sözlüğe çevirir (etiketleme için)."""
    out = {}
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        k, _, v = part.partition("=")
        out[k] = v
    return out


class AttackLogWriter:
    """attack_log.csv'ye saldırı dilimi yazar. Dosya yoksa başlık satırını açar.

    Kullanım:
        with AttackLogWriter("data/raw/attack_log.csv") as log:
            ep = log.start("syn_pulse", "10.0.0.6", "10.0.0.1", {"rate": 1000})
            ...  # saldırı
            log.end(ep)
    start() başlangıç zamanını hemen diske yazar; end() satırı bitiş zamanıyla
    tamamlar. Böylece saldırı yarıda kesilse de başlangıç kaydı kaybolmaz.
    """

    def __init__(self, path):
        self.path = path
        self._fh = None
        self._writer = None
        # Henüz kapanmamış dilimler: episode_id -> satır sözlüğü.
        self._open = {}
        self._next_id = 0

    def __enter__(self):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        new_file = not os.path.exists(self.path) or os.path.getsize(self.path) == 0
        self._fh = open(self.path, "a", newline="")
        self._writer = csv.DictWriter(self._fh, fieldnames=FIELDNAMES)
        if new_file:
            self._writer.writeheader()
            self._fh.flush()
        return self

    def __exit__(self, *exc):
        # Kapatılmadan kalan dilimleri şimdiki zamanla kapat.
        for ep in list(self._open):
            self.end(ep)
        if self._fh is not None:
            self._fh.close()
        return False

    def start(self, attack_type, attacker_ip, target_ip, params=None, start_ts=None):
        if attack_type not in ATTACK_TYPES:
            raise ValueError("bilinmeyen saldırı türü: %r" % (attack_type,))
        ep = self._next_id
        self._next_id += 1
        self._open[ep] = {
            "start_ts": "%.6f" % (time.time() if start_ts is None else start_ts),
            "attacker_ip": attacker_ip,
            "target_ip": target_ip,
            "attack_type": attack_type,
            "params": format_params(params),
        }
        return ep

    def end(self, episode_id, end_ts=None, extra_params=None):
        """Dilimi kapatır. extra_params (ör. gerçekten gönderilen paket sayısı
        sent=N) başlangıç parametrelerine eklenir; gerçek hız
        sent / (end_ts - start_ts) ile hesaplanabilir."""
        row = self._open.pop(episode_id)
        if extra_params:
            merged = parse_params(row["params"])
            merged.update(extra_params)
            row["params"] = format_params(merged)
        row["end_ts"] = "%.6f" % (time.time() if end_ts is None else end_ts)
        self._writer.writerow(row)
        self._fh.flush()


def read_episodes(path):
    """attack_log.csv'yi okur; her satırı sayısal zamanlarla sözlük döndürür."""
    episodes = []
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            row["start_ts"] = float(row["start_ts"])
            row["end_ts"] = float(row["end_ts"]) if row["end_ts"] else None
            episodes.append(row)
    return episodes
