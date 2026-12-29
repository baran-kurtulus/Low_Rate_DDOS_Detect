"""Dedektör değerlendirmesi: satır düzeyi, saldırı türü düzeyi ve bölüm düzeyi
(spec: docs/superpowers/specs/2026-12-14-h6-h7-model-egitimi-design.md, karar 7).

Bölüm düzeyi: her saldırı bölümü kendi penceresinde [start, end + margin]
ayrı bir ConfirmWindow ile değerlendirilir. Anahtar canlı IPS ile aynıdır:
(kaynak IP, hedef IP, protokol). Saldırı yalnızca saldırgan -> hedef satırlarıyla
engellenmiş sayılır; saldırganın başka hosta meşru trafiğinin tespiti sayılmaz.
Meşru kaynaklar tüm koşu boyunca izlenir; engellenenler yanlış engellemedir.
side_blocks: saldırgan hostların meşru (label 0) akışlarında oluşacak engeller.
"""

import os
import sys
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "controller"))
sys.path.insert(0, os.path.join(REPO_DIR, "ml"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.metrics import (accuracy_score, f1_score, precision_score,  # noqa: E402
                             recall_score, roc_auc_score)

from detectors import ConfirmWindow  # noqa: E402
from label import ATTACK_PROTO, LABEL_MARGIN_S  # noqa: E402
from preprocess import ATTACK_TYPES  # noqa: E402

WINDOW_S = 30.0
MIN_DETECTIONS = 2


def row_metrics(y, pred, score=None):
    m = {"f1": f1_score(y, pred, zero_division=0),
         "precision": precision_score(y, pred, zero_division=0),
         "recall": recall_score(y, pred, zero_division=0),
         "accuracy": accuracy_score(y, pred)}
    if score is None or len(np.unique(y)) < 2:
        m["roc_auc"] = float("nan")
    else:
        m["roc_auc"] = roc_auc_score(y, score)
    return m


def per_type_f1(df, pred):
    label = df["label"].to_numpy()
    atype = df["attack_type"].astype(str).to_numpy()
    pred = np.asarray(pred)
    out = {}
    for t in ATTACK_TYPES:
        if not ((label == 1) & (atype == t)).any():
            continue
        m = (label == 0) | (atype == t)
        out[t] = f1_score(label[m], pred[m], zero_division=0)
    out["macro_type_f1"] = float(np.mean(list(out.values()))) if out else float("nan")
    return out


def _first_block(ts, keys, window_s, min_detections):
    """(ts, anahtar) dizisini sırayla besler; anahtar -> ilk engel ts'si."""
    cw = ConfirmWindow(window_s, min_detections)
    blocks = {}
    for t, k in zip(ts, keys):
        if cw.observe(k, t):
            blocks[k] = t
    return blocks


def merge_episodes(episodes, margin=LABEL_MARGIN_S):
    """Aynı saldırganın aynı türdeki, etiket pencereleri örtüşen bölümlerini
    (ör. SYN darbeleri) tek saldırıya birleştirir; gecikme ilk darbeden ölçülür.
    Aksi hâlde her darbe önceki darbenin satırlarıyla "engellenir" ve gecikme
    gerçek dışı küçük çıkar."""
    merged = []
    for e in sorted(episodes, key=lambda e: (e["attacker_ip"], e["attack_type"], e["start_ts"])):
        last = merged[-1] if merged else None
        if (last is not None and last["attacker_ip"] == e["attacker_ip"]
                and last["attack_type"] == e["attack_type"]
                and (last["end_ts"] is None or e["start_ts"] <= last["end_ts"] + margin)):
            if last["end_ts"] is not None:
                last["end_ts"] = None if e["end_ts"] is None else max(last["end_ts"], e["end_ts"])
            last["n_parts"] += 1
            continue
        merged.append({"attacker_ip": e["attacker_ip"], "attack_type": e["attack_type"],
                       "start_ts": e["start_ts"], "end_ts": e["end_ts"], "n_parts": 1,
                       "target_ip": e.get("target_ip")})
    return sorted(merged, key=lambda e: e["start_ts"])


def episode_eval(df, pred, episodes_by_run, attacker_ips, margin=LABEL_MARGIN_S,
                 whitelist=(), window_s=WINDOW_S, min_detections=MIN_DETECTIONS):
    pos = df.loc[np.asarray(pred) == 1,
                 ["run_id", "ts", "ipv4_src", "ipv4_dst", "ip_proto"]].astype(
        {"run_id": str, "ipv4_src": str, "ipv4_dst": str})
    pos = pos.sort_values(["run_id", "ts"], kind="mergesort")
    ep_rows, fb_rows = [], []
    skip = set(attacker_ips) | set(whitelist)
    for run_id, eps in episodes_by_run.items():
        rp = pos[pos["run_id"] == run_id]
        for e in merge_episodes(eps, margin):
            end = e["end_ts"] if e["end_ts"] is not None else rp["ts"].max()
            proto = ATTACK_PROTO[e["attack_type"]]
            sel = rp[(rp["ipv4_src"] == e["attacker_ip"]) & (rp["ip_proto"] == proto)
                     & (rp["ts"] >= e["start_ts"]) & (rp["ts"] <= end + margin)]
            if e["target_ip"]:
                sel = sel[sel["ipv4_dst"] == e["target_ip"]]
            blocks = _first_block(sel["ts"].to_numpy(), [0] * len(sel), window_s,
                                  min_detections)
            bts = blocks.get(0)
            ep_rows.append({"run_id": run_id, "attack_type": e["attack_type"],
                            "attacker_ip": e["attacker_ip"], "start_ts": e["start_ts"],
                            "end_ts": e["end_ts"], "n_parts": e["n_parts"],
                            "blocked": bts is not None,
                            "latency_s": (bts - e["start_ts"]) if bts is not None
                            else float("nan")})
        legit = rp[~rp["ipv4_src"].isin(list(skip))]
        keys = list(zip(legit["ipv4_src"], legit["ipv4_dst"], legit["ip_proto"]))
        for (src, dst, proto), bts in _first_block(legit["ts"].to_numpy(), keys, window_s,
                                                   min_detections).items():
            fb_rows.append({"run_id": run_id, "ipv4_src": src, "ipv4_dst": dst,
                            "ip_proto": proto, "block_ts": bts})
    eps_df = pd.DataFrame(ep_rows, columns=["run_id", "attack_type", "attacker_ip",
                                            "start_ts", "end_ts", "n_parts", "blocked",
                                            "latency_s"])
    fb_df = pd.DataFrame(fb_rows, columns=["run_id", "ipv4_src", "ipv4_dst", "ip_proto",
                                           "block_ts"])
    return eps_df, fb_df


def side_blocks(df, pred, attacker_ips, window_s=WINDOW_S, min_detections=MIN_DETECTIONS):
    """Saldırgan hostların meşru akışlarında oluşacak (koşu, kaynak, hedef,
    protokol) engelleri: engelleme yan etkisi, meşru kaynak engeli değildir."""
    m = ((np.asarray(pred) == 1) & (df["label"] == 0).to_numpy()
         & df["ipv4_src"].astype(str).isin(list(attacker_ips)).to_numpy())
    p = df.loc[m, ["run_id", "ts", "ipv4_src", "ipv4_dst", "ip_proto"]].sort_values(
        "ts", kind="mergesort")
    keys = list(zip(p["run_id"], p["ipv4_src"], p["ipv4_dst"], p["ip_proto"]))
    return sorted(_first_block(p["ts"].to_numpy(), keys, window_s, min_detections))


def inference_ms(predict_fn, X, n=1000, repeats=20):
    batch = X.iloc[np.resize(np.arange(len(X)), n)]
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        predict_fn(batch)
        times.append((time.perf_counter() - t0) * 1000.0)
    return float(np.median(times))
