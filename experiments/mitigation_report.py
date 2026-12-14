#!/usr/bin/env python3
"""Canlı koşu özeti: attack_log.csv + mitigation_log.csv -> saldırı başına
engellendi mi, gecikme (saldırı başlangıcı -> DROP), yanlış engellemeler.

    .venv/bin/python experiments/mitigation_report.py data/raw/<koşu_dizini> [...]

Tanımlar çevrimdışı değerlendirmeyle (ml/evaluate.py) aynıdır: SYN darbeleri
merge_episodes ile tek saldırı sayılır; saldırı, saldırgandan hedefe saldırı
protokolündeki ilk `block` olayıyla [start, end + 14 s] içinde engellenmiş
sayılır. Hedef sütunu olmayan eski günlüklerde (H8 öncesi duman testleri) olay
her hedefe sayılır. Saldırı başladığında önceki pencereden kalan engel hâlâ açıksa
(block/renew sonrası unblock yok) gecikme 0'dır. Kurban/sunucu ve saldırgan
dışındaki kaynakların `block` olayları yanlış engellemedir.
"""

import argparse
import csv
import os
import statistics
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("ml", "controller", "traffic", "topology"):
    sys.path.insert(0, os.path.join(REPO_DIR, sub))

import attack_log  # noqa: E402
import roles  # noqa: E402
from evaluate import merge_episodes  # noqa: E402
from label import ATTACK_PROTO, LABEL_MARGIN_S  # noqa: E402

OPEN_EVENTS = ("block", "renew")


def read_events(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            if r["event"] in OPEN_EVENTS + ("unblock",):
                out.append({"ts": float(r["ts"]), "event": r["event"],
                            "ipv4_src": r["ipv4_src"], "ipv4_dst": r.get("ipv4_dst") or None,
                            "ip_proto": int(r["ip_proto"])})
    return sorted(out, key=lambda e: e["ts"])


def _open_at(events, t):
    """t anında engel açık mı (son olay block/renew ve t'den önce)."""
    state = False
    for e in events:
        if e["ts"] >= t:
            break
        state = e["event"] in OPEN_EVENTS
    return state


def summarize(attack_log_path, mitigation_log_path, attacker_ips, whitelist,
              margin=LABEL_MARGIN_S):
    events = read_events(mitigation_log_path)
    by_key = {}
    for e in events:
        by_key.setdefault((e["ipv4_src"], e["ipv4_dst"], e["ip_proto"]), []).append(e)
    raw = attack_log.read_episodes(attack_log_path)
    target = {(e["attacker_ip"], e["attack_type"], e["start_ts"]): e.get("target_ip")
              for e in raw}
    episodes = []
    for ep in merge_episodes(raw, margin):
        dst = target.get((ep["attacker_ip"], ep["attack_type"], ep["start_ts"]))
        proto = ATTACK_PROTO[ep["attack_type"]]
        evs = (by_key.get((ep["attacker_ip"], dst, proto), [])
               + by_key.get((ep["attacker_ip"], None, proto), []))
        evs.sort(key=lambda e: e["ts"])
        end = ep["end_ts"] if ep["end_ts"] is not None else float("inf")
        latency = None
        if _open_at(evs, ep["start_ts"]):
            latency = 0.0
        else:
            for e in evs:
                if (e["event"] == "block" and ep["start_ts"] <= e["ts"] <= end + margin):
                    latency = e["ts"] - ep["start_ts"]
                    break
        episodes.append({"attack_type": ep["attack_type"],
                         "attacker_ip": ep["attacker_ip"], "start_ts": ep["start_ts"],
                         "n_parts": ep["n_parts"], "blocked": latency is not None,
                         "latency_s": latency})
    skip = set(attacker_ips) | set(whitelist)
    false_blocks = [{"ts": e["ts"], "ipv4_src": e["ipv4_src"], "ipv4_dst": e["ipv4_dst"],
                     "ip_proto": e["ip_proto"]}
                    for e in events if e["event"] == "block" and e["ipv4_src"] not in skip]
    return episodes, false_blocks


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dirs", nargs="+")
    args = p.parse_args(argv)
    lat, n_eps, n_blocked, n_fb = [], 0, 0, 0
    for d in args.run_dirs:
        a = os.path.join(d, "attack_log.csv")
        if not os.path.exists(a):
            print("%s: attack_log.csv yok, atlandı" % d)
            continue
        eps, fb = summarize(a, os.path.join(d, "mitigation_log.csv"),
                            roles.ATTACKER_IPS, roles.WHITELIST_IPS)
        print("== %s" % os.path.basename(os.path.normpath(d)))
        for e in eps:
            print("  %-15s %-10s parça=%d engellendi=%s gecikme=%s"
                  % (e["attack_type"], e["attacker_ip"], e["n_parts"], e["blocked"],
                     "-" if e["latency_s"] is None else "%.1f s" % e["latency_s"]))
        for f in fb:
            print("  YANLIŞ ENGEL: %s -> %s proto=%d t=%.3f"
                  % (f["ipv4_src"], f["ipv4_dst"] or "?", f["ip_proto"], f["ts"]))
        n_eps += len(eps)
        n_blocked += sum(e["blocked"] for e in eps)
        lat += [e["latency_s"] for e in eps if e["latency_s"] is not None]
        n_fb += len(fb)
    print("toplam: %d/%d saldırı engellendi, gecikme medyan %s, en uzun %s, "
          "yanlış engel %d" % (n_blocked, n_eps,
                               "%.1f s" % statistics.median(lat) if lat else "-",
                               "%.1f s" % max(lat) if lat else "-", n_fb))
    return 0


if __name__ == "__main__":
    sys.exit(main())
