"""Ham kayıt dosyalarının biçimi, yazıcısı ve okuyucusu (data/raw/<run_id>/).

Saf Python, Python 3.9 uyumlu. Canlı toplayıcı (collector_core) yazar, çevrimdışı
yeniden oynatma (ml/build_features.py) okur; alan listelerini iki yerde ayrı
tutma.

Her olay artan bir `seq` taşır; yeniden oynatma bu sırayı izler. Bir poll'un
akış satırları ile anahtarlayıcı satırı aynı `seq`'i paylaşır.

.gz dosyaları her yazımda yeni bir gzip parçası (member) olarak eklenir ve
kapatılır: Ryu öldürülürse en fazla son parça yarım kalır; okuyucu yarım
parçayı atar.
"""

import csv
import gzip
import io
import os
import zlib

FLOW_FIELDS = ["seq", "ts", "poll_id", "dpid", "source", "removed_reason",
               "priority", "eth_type", "ipv4_src", "ipv4_dst", "ip_proto",
               "l4_src", "l4_dst", "duration_sec", "duration_nsec",
               "packet_count", "byte_count"]
SWITCH_FIELDS = ["seq", "ts", "poll_id", "dpid", "packet_in_total",
                 "table_full_errors_total", "flow_count", "reply_latency_ms"]
LOCATION_FIELDS = ["seq", "ts", "ipv4", "dpid", "port"]
LOAD_FIELDS = ["ts", "poll_id", "cycle_ms", "n_flows", "cpu_percent", "rss_mb",
               "infer_ms", "infer_rows"]   # son ikisi yalnızca IPS koşularında dolu

RAW_FLOWS = "raw_flows.csv.gz"
RAW_SWITCH = "raw_switch.csv.gz"
RAW_LOCATIONS = "raw_locations.csv"
CONTROLLER_LOAD = "controller_load.csv"
FEATURES_LIVE = "features_live.csv.gz"
IPS_CONFIG = "ips_config.json"   # yalnızca IPS koşuları (sdn_ips_controller)

_FLOW_RECORD_INT = ("priority", "eth_type", "ip_proto", "l4_src", "l4_dst",
                    "duration_sec", "duration_nsec", "packet_count", "byte_count")
_FLOW_RECORD_STR = ("ipv4_src", "ipv4_dst")
_SWITCH_INT = ("packet_in_total", "table_full_errors_total", "flow_count")


# ------------------------------------------------------------------- yazma
def append_rows(path, fields, rows):
    """Satırları dosyaya ekler; başlık yalnızca yeni/boş dosyada. None -> boş."""
    if not rows:
        return
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore",
                            lineterminator="\n")
    if new_file:
        writer.writeheader()
    for row in rows:
        writer.writerow(row)
    text = buf.getvalue()
    if path.endswith(".gz"):
        with gzip.open(path, "at", newline="") as fh:
            fh.write(text)
    else:
        with open(path, "a", newline="") as fh:
            fh.write(text)


# ------------------------------------------------------------------- okuma
def _read_gzip_members(path):
    with open(path, "rb") as fh:
        data = fh.read()
    out = []
    while data:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            chunk = d.decompress(data)
        except zlib.error:
            break
        if not d.eof:
            break  # yarım kalmış son parça
        out.append(chunk)
        data = d.unused_data
    return b"".join(out).decode("utf-8")


def read_rows(path):
    """Dosyayı dict listesi (str değerler) olarak okur; dosya yoksa []."""
    if not os.path.exists(path):
        return []
    if path.endswith(".gz"):
        text = _read_gzip_members(path)
    else:
        with open(path, newline="") as fh:
            text = fh.read()
        if text and not text.endswith("\n"):
            text = text[:text.rfind("\n") + 1]  # yarım kalmış son satır
    return list(csv.DictReader(io.StringIO(text)))


# ------------------------------------------------------------- ayrıştırma
def _int_or_none(v):
    return int(v) if v not in ("", None) else None


def _str_or_none(v):
    return v if v not in ("", None) else None


def parse_flow_row(row):
    """-> (seq, ts, poll_id, dpid, source, removed_reason, akış kaydı)."""
    rec = {}
    for k in _FLOW_RECORD_INT:
        rec[k] = _int_or_none(row[k])
    for k in _FLOW_RECORD_STR:
        rec[k] = _str_or_none(row[k])
    return (int(row["seq"]), float(row["ts"]), _int_or_none(row["poll_id"]),
            int(row["dpid"]), row["source"], _int_or_none(row["removed_reason"]),
            rec)


def parse_switch_row(row):
    """-> (seq, ts, poll_id, dpid, anahtarlayıcı kaydı)."""
    rec = dict((k, int(row[k])) for k in _SWITCH_INT)
    rec["reply_latency_ms"] = float(row["reply_latency_ms"])
    return (int(row["seq"]), float(row["ts"]), int(row["poll_id"]),
            int(row["dpid"]), rec)


def parse_location_row(row):
    """-> (seq, ts, ip, dpid, port)."""
    return (int(row["seq"]), float(row["ts"]), row["ipv4"], int(row["dpid"]),
            int(row["port"]))
