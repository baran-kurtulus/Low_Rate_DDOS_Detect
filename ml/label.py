#!/usr/bin/env python3
"""Öznitelik satırlarını attack_log.csv ile etiketler (sonradan, ayrı betik).

    python ml/label.py <features.csv.gz> <attack_log.csv> -o <out.csv.gz>

Kurallar (spec Bölüm 5):
  label=1, attack_type=<tür>: ipv4_src o dilimin saldırganı, ip_proto saldırı
      türünün protokolü ve ts ∈ [start_ts, end_ts + 14]. Pay: darbe dilimleri
      kısa, ama akış kaydı sonraki sorguda (≤ 3 s) veya FlowRemoved ile
      (idle_timeout 10 s sonra) gelir: 10 + 3 + 1 = 14 s.
      Ayrıca ipv4_dst saldırının hedefi (kurban) olmalı.
  label=-1: saldırgandan kurbana giden ve hiçbir uygun pencereye düşmeyen satır
      (beklenmeyen durum; sayılır ve raporlanır). Saldırgan hostun başka
      hostlara meşru trafiği (ek toplama, "-al" koşuları) label 0'dır.
  attack_side_effect=1: kurbandan saldırgana giden satır ve ts o saldırganın
      penceresinde (kurbanın yanıtları); label 0 kalır.
"""

import argparse
import os
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "traffic"))
sys.path.insert(0, os.path.join(REPO_DIR, "topology"))

ATTACK_PROTO = {"syn_pulse": 6, "table_flood": 6, "slow_udp": 17,
                "volumetric_udp": 17, "low_icmp": 1}
LABEL_MARGIN_S = 14.0


def label_frame(df, episodes, attacker_ips, victim_ips=("10.0.0.1",)):
    out = df.copy()
    out["label"] = 0
    out["attack_type"] = ""
    out["attack_side_effect"] = 0
    if out.empty:
        return out
    last_ts = out["ts"].max()
    targets = {e["target_ip"] for e in episodes} or set(victim_ips)
    out.loc[out["ipv4_src"].isin(list(attacker_ips))
            & out["ipv4_dst"].isin(list(targets)), "label"] = -1
    for e in episodes:
        end = e["end_ts"] if e["end_ts"] is not None else last_ts
        in_win = (out["ts"] >= e["start_ts"]) & (out["ts"] <= end + LABEL_MARGIN_S)
        atk = (in_win & (out["ipv4_src"] == e["attacker_ip"])
               & (out["ipv4_dst"] == e["target_ip"])
               & (out["ip_proto"] == ATTACK_PROTO[e["attack_type"]]))
        out.loc[atk, "label"] = 1
        out.loc[atk, "attack_type"] = e["attack_type"]
        side = (in_win & (out["ipv4_src"] == e["target_ip"])
                & (out["ipv4_dst"] == e["attacker_ip"]))
        out.loc[side, "attack_side_effect"] = 1
    return out


def main(argv=None):
    import pandas as pd
    import attack_log
    import roles

    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("features")
    p.add_argument("attack_log")
    p.add_argument("-o", "--out", required=True)
    args = p.parse_args(argv)

    df = pd.read_csv(args.features)
    episodes = attack_log.read_episodes(args.attack_log) \
        if os.path.exists(args.attack_log) else []
    out = label_frame(df, episodes, roles.ATTACKER_IPS, (roles.VICTIM_IP,))
    out.to_csv(args.out, index=False)
    print("satır: %d" % len(out))
    print(out["label"].value_counts().sort_index().to_string())
    print(out[out["label"] == 1]["attack_type"].value_counts().to_string())
    print("label=-1: %d, attack_side_effect: %d"
          % ((out["label"] == -1).sum(), out["attack_side_effect"].sum()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
