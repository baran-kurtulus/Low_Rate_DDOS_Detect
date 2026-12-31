#!/usr/bin/env python3
"""Tüm başarılı koşular için: yeniden oynat -> canlıyla karşılaştır -> etiketle
-> birleştir; koşu başına özet yaz.

    python ml/prepare_all.py [--raw data/raw] [--out data/processed]

Çıktılar:
  <out>/dataset.csv.gz           tüm koşuların etiketli satırları (+ run_id,
                                 split, kind, variant)
  <out>/collection_summary.csv   koşu başına satır sayıları, sınıf dengesi,
                                 kontrolcü yükü, uyuşmazlık bayrağı
Canlı ve oynatma satırları uyuşmayan koşu birleştirmeye alınmaz.
"""

import argparse
import csv
import os
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "ml"))
sys.path.insert(0, os.path.join(REPO_DIR, "controller"))
sys.path.insert(0, os.path.join(REPO_DIR, "traffic"))
sys.path.insert(0, os.path.join(REPO_DIR, "topology"))

import pandas as pd  # noqa: E402

import attack_log  # noqa: E402
import build_features  # noqa: E402
import label  # noqa: E402
import raw_schema as rs  # noqa: E402
import roles  # noqa: E402
from collector_core import LIVE_FIELDS  # noqa: E402


def _ok_runs(raw_root):
    path = os.path.join(raw_root, "runs.csv")
    if not os.path.exists(path):
        return []
    with open(path, newline="") as fh:
        return [r for r in csv.DictReader(fh) if r["status"] == "ok"]


def _load_stats(run_dir):
    p = os.path.join(run_dir, rs.CONTROLLER_LOAD)
    if not os.path.exists(p):
        return {"cpu_mean": None, "cpu_max": None, "cycle_ms_p95": None}
    load = pd.read_csv(p)
    return {"cpu_mean": load["cpu_percent"].mean(), "cpu_max": load["cpu_percent"].max(),
            "cycle_ms_p95": load["cycle_ms"].quantile(0.95)}


def prepare(raw_root, out_dir):
    """Koşular tek tek işlenir ve dataset.csv.gz'ye eklenir; bellekte yalnızca
    o anki koşu ve özet satırları tutulur (31 koşu VM belleğine sığmaz)."""
    os.makedirs(out_dir, exist_ok=True)
    dataset = os.path.join(out_dir, "dataset.csv.gz")
    if os.path.exists(dataset):
        os.remove(dataset)
    wrote_header = False
    summary = []
    for run in _ok_runs(raw_root):
        run_id = run["run_id"]
        run_dir = os.path.join(raw_root, run_id)
        if build_features.is_ips_run(run_dir):   # engelleme açıkken toplanan veri eğitime girmez
            print("atlandı (IPS koşusu): %s" % run_id)
            continue
        flow_limit = int(run.get("flow_limit") or build_features.DEFAULT_FLOW_LIMIT)
        rows, fx = build_features.replay(run_dir, run_id, flow_limit,
                                         return_extractor=True)
        df = pd.DataFrame(rows, columns=LIVE_FIELDS)
        del rows
        live = pd.read_csv(os.path.join(run_dir, rs.FEATURES_LIVE))
        diffs = build_features.compare_frames(live, df)
        del live
        info = {"run_id": run_id, "split": run["split"], "n_rows": len(df),
                "skipped_unknown_location": fx.skipped_unknown_location,
                "mismatch": bool(diffs)}
        info.update(_load_stats(run_dir))
        if diffs:
            print("UYUŞMAZLIK %s: %s" % (run_id, diffs[0]))
            summary.append(info)
            continue
        log_path = os.path.join(run_dir, "attack_log.csv")
        episodes = attack_log.read_episodes(log_path) if os.path.exists(log_path) else []
        df = label.label_frame(df, episodes, roles.ATTACKER_IPS, (roles.VICTIM_IP,))
        df["split"], df["kind"], df["variant"] = run["split"], run["kind"], run["variant"]
        info.update(n_attack=int((df["label"] == 1).sum()),
                    n_legit=int((df["label"] == 0).sum()),
                    n_minus1=int((df["label"] == -1).sum()),
                    n_side_effect=int(df["attack_side_effect"].sum()))
        summary.append(info)
        df.to_csv(dataset, mode="a", header=not wrote_header, index=False,
                  compression="gzip")
        wrote_header = True
        del df

    cols = ["run_id", "split", "n_rows", "n_attack", "n_legit", "n_minus1",
            "n_side_effect", "skipped_unknown_location", "cpu_mean", "cpu_max",
            "cycle_ms_p95", "mismatch"]
    summary_df = pd.DataFrame(summary, columns=cols)
    summary_df.to_csv(os.path.join(out_dir, "collection_summary.csv"), index=False)
    return summary_df


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--raw", default=os.path.join(REPO_DIR, "data", "raw"))
    p.add_argument("--out", default=os.path.join(REPO_DIR, "data", "processed"))
    args = p.parse_args(argv)
    summary = prepare(args.raw, args.out)
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(summary.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
