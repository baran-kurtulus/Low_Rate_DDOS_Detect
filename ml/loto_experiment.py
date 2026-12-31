#!/usr/bin/env python3
"""Bir saldırı türünü eğitimden çıkarma deneyi (leave-one-type-out).

    .venv/bin/python ml/loto_experiment.py      # Ryu/Mininet kapalıyken

Her tür için: seçili modelin hiperparametreleriyle, o türün satırları eğitimden
çıkarılarak yeniden eğitilir ve aynı test kümesinde değerlendirilir. Soru: model
hiç görmediği saldırı TÜRÜNÜ yakalıyor mu? "none" satırı karşılaştırma için hiçbir
türün çıkarılmadığı eğitimdir. ml/models/ altındaki dosyalar DEĞİŞMEZ.
Sınır: hiperparametreler bütün türler varken seçilmişti.
Çıktı: experiments/results/ml/loto.csv (çıkarılan tür × test türü).
"""

import argparse
import os
import sys

import pandas as pd
import sklearn

import train
from train import detectors, evaluate, preprocess, roles


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=preprocess.DEFAULT_DATASET)
    p.add_argument("--raw", default=os.path.join(train.REPO_DIR, "data", "raw"))
    p.add_argument("--model", default=os.path.join(train.REPO_DIR, "ml", "models",
                                                   "model.joblib"))
    p.add_argument("--out", default=os.path.join(train.REPO_DIR, "experiments", "results",
                                                 "ml", "loto.csv"))
    args = p.parse_args(argv)
    kept = detectors.MLDetector(bundle_path=args.model).bundle
    train_df, test_df = preprocess.split_frames(preprocess.load_dataset(args.data))
    episodes = train._episodes(args.raw, sorted(test_df["run_id"].unique()))
    X_test, _ = preprocess.xy(test_df)
    types = sorted(train_df.loc[train_df["label"] == 1, "attack_type"].astype(str).unique())
    rows = []
    for held in ["none"] + types:
        sub = train_df[~((train_df["label"] == 1) & (train_df["attack_type"] == held))]
        est = train._fit(kept["name"], sklearn.base.clone(kept["model"]), sub, 0)
        det = detectors.MLDetector(bundle=detectors.make_bundle(est, kept["name"],
                                                                kept["threshold"]))
        pred = det.predict(X_test)
        eps, fb = evaluate.episode_eval(test_df, pred, episodes, roles.ATTACKER_IPS,
                                        whitelist=roles.WHITELIST_IPS)
        for t in types:
            m = ((test_df["label"] == 1) & (test_df["attack_type"] == t)).to_numpy()
            e = eps[eps["attack_type"] == t]
            rows.append({"held_out": held, "test_type": t, "test_rows": int(m.sum()),
                         "row_recall": float(pred[m].mean()), "attacks": len(e),
                         "blocked": int(e["blocked"].sum()),
                         "latency_median_s": float(e["latency_s"].median()),
                         "false_blocks_all_types": len(fb)})
        shown = [r for r in rows if r["held_out"] == held and held in ("none", r["test_type"])]
        print(pd.DataFrame(shown).to_string(index=False), flush=True)
    pd.DataFrame(rows).to_csv(args.out, index=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
