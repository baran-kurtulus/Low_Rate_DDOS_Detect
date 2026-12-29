"""Probe dosyalarının (ping, bağlantı, bant genişliği) okunması ve evre özeti.

Evreler ilk saldırı başlangıcına (start), engele (block) ve saldırı sonuna (end)
göredir: before [ilk ölçüm, start), attack [start, block ya da end), mitigated
[block, end), after [end, son). Engelsiz koşuda mitigated boştur; attack bütün
saldırıyı kapsar. Saf Python.
"""

import glob
import os
import re
import statistics

SLOW_CONNECT_S = 0.1
PHASES = ("before", "attack", "mitigated", "after")
_PING = re.compile(r"^\[(\d+\.\d+)\].*icmp_seq=(\d+).*time=([\d.]+) ms")
_BW = re.compile(r"^(\d+)\s+\[\s*\d+\]\s+([\d.]+)-([\d.]+)\s+sec\s+\S+\s+\S+\s+([\d.]+) (K?)bits/sec")


def read_connect(path):
    """[(ts, süre_s ya da None)]; None = bağlantı kurulamadı (HTTP kodu 000)."""
    out = []
    with open(path) as fh:
        for line in fh:
            p = line.split()
            if len(p) != 3 or p[0] == "NA":   # eski dosyalardaki "NA 000" ek satırı
                continue
            try:
                out.append((float(p[0]), None if p[2] == "000" else float(p[1])))
            except ValueError:
                continue
    return out


def read_ping(path):
    """[(ts, sıra no, rtt_ms)]"""
    with open(path) as fh:
        return [(float(m.group(1)), int(m.group(2)), float(m.group(3)))
                for m in map(_PING.match, fh) if m]


def read_bandwidth(path):
    """[(ts, kbit/s)]: iperf3 sunucusunun saniyelik satırları; toplam satırları atlanır."""
    out = []
    with open(path) as fh:
        for line in fh:
            m = _BW.match(line)
            if not m or "receiver" in line or "sender" in line:
                continue
            # Test sonundaki kırpık aralık (ör. 4.00-4.00) anlamsız hız verir.
            if 0.5 <= float(m.group(3)) - float(m.group(2)) <= 1.5:
                out.append((float(m.group(1)),
                            float(m.group(4)) / (1.0 if m.group(5) else 1000.0)))
    return out


def phase(ts, start, block, end):
    if ts < start:
        return "before"
    if ts >= end:
        return "after"
    return "mitigated" if block is not None and ts >= block else "attack"


def _median(v):
    return statistics.median(v) if v else None


def summarize(run_dir, start, block, end):
    """{evre: {connect_n, connect_fail, connect_slow, connect_median_ms,
    rtt_median_ms, ping_lost, bw_mean_kbit}}"""
    raw = {p: {"c": [], "r": [], "lost": 0, "b": []} for p in PHASES}

    def find(suffix):
        f = sorted(glob.glob(os.path.join(run_dir, "*_%s.txt" % suffix)))
        return f[0] if f else None

    if find("connect"):
        for ts, v in read_connect(find("connect")):
            raw[phase(ts, start, block, end)]["c"].append(v)
    if find("ping"):
        prev = None
        for ts, seq, rtt in read_ping(find("ping")):
            ph = raw[phase(ts, start, block, end)]
            ph["r"].append(rtt)
            if prev is not None:   # boşluk, sonraki yanıtın evresine yazılır
                ph["lost"] += max(0, seq - prev - 1)
            prev = seq
    if find("bw"):
        for ts, kbit in read_bandwidth(find("bw")):
            raw[phase(ts, start, block, end)]["b"].append(kbit)
    out = {}
    for ph, d in raw.items():
        ok = [v for v in d["c"] if v is not None]
        med = _median(ok)
        out[ph] = {"connect_n": len(d["c"]), "connect_fail": len(d["c"]) - len(ok),
                   "connect_slow": sum(v > SLOW_CONNECT_S for v in ok),
                   "connect_median_ms": None if med is None else med * 1000.0,
                   "rtt_median_ms": _median(d["r"]), "ping_lost": d["lost"],
                   "bw_mean_kbit": statistics.mean(d["b"]) if d["b"] else None}
    return out
