#!/usr/bin/env python3
"""InSDN karşılaştırma deneyi: ortak özniteliklerle dört eğitim -> test yönü.

    python ml/insdn_experiment.py            # data/raw/insdn/InSDN_DatasetCSV/*.csv gerekir

  A own->own      bizim eğitim koşuları -> bizim test koşuları (kontrol)
  B insdn->insdn  üç bölme: random (literatürdeki gibi, iyimser), time (10 dakikalık
                  bloklarla GroupKFold), target (OVS saldırılarıyla eğit,
                  metasploitable-2'de test et ve tersi; normal trafik zamanla ikiye)
  C own->insdn    D insdn->own (bizim test koşuları)

Hiperparametreler H7'de seçilenlerle aynıdır; InSDN üzerinde ayar yapılmaz. C ve D
üç tohumla tekrarlanır. "hep saldırı" satırı, sınıf oranından bedavaya gelen F1'dir.
Çıktı: experiments/results/insdn/insdn_results.csv
"""

import argparse
import os
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "ml"))
sys.path.insert(0, os.path.join(REPO_DIR, "controller"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.ensemble import RandomForestClassifier  # noqa: E402
from sklearn.metrics import f1_score, roc_auc_score  # noqa: E402
from sklearn.model_selection import GroupKFold, StratifiedKFold  # noqa: E402

import insdn_common as ic  # noqa: E402
import preprocess  # noqa: E402

FILES = ("Normal_data", "OVS", "metasploitable-2")
TYPES = ("DoS", "DDoS")
SEEDS = (0, 1, 2)


def make_model(name, seed):
    if name == "rf":
        return RandomForestClassifier(n_estimators=100, max_depth=12, min_samples_leaf=20,
                                      n_jobs=-1, random_state=seed)
    from xgboost import XGBClassifier
    return XGBClassifier(n_estimators=200, max_depth=4, learning_rate=0.05, subsample=0.8,
                         tree_method="hist", eval_metric="logloss", n_jobs=-1,
                         random_state=seed)


def load_insdn(root):
    parts = []
    for f in FILES:
        x = pd.read_csv(os.path.join(root, f + ".csv"), low_memory=False)
        x.columns = x.columns.str.strip()
        x["Label"] = x["Label"].str.strip()
        x["file"] = f
        parts.append(x[x["Label"].isin(("Normal",) + TYPES)])
    df = pd.concat(parts, ignore_index=True)
    df["time"] = pd.to_datetime(df["Timestamp"], dayfirst=True, format="mixed")
    return df


class Data(object):
    """X, y, tür ve (yalnızca InSDN) bölme bilgisi."""

    def __init__(self, X, y, atype, group=None, part=None):
        self.X, self.y, self.atype = X, np.asarray(y), np.asarray(atype)
        self.group, self.part = group, part

    def take(self, m):
        return Data(self.X[m], self.y[m], self.atype[m],
                    None if self.group is None else self.group[m],
                    None if self.part is None else self.part[m])


def insdn_data(df, X, row):
    src = df.loc[row]
    label = src["Label"].to_numpy()
    y = (label != "Normal").astype(int)
    block = src["time"].dt.floor("10min").astype(str).to_numpy()
    group = np.char.add(np.char.add(src["file"].to_numpy().astype(str), "|"),
                        block.astype(str))
    normal_time = df.loc[df["Label"] == "Normal", "time"]
    late = (src["time"] > normal_time.median()).to_numpy()
    part = np.where(y == 0, np.where(late, "n2", "n1"), src["file"].to_numpy())
    return Data(X.reset_index(drop=True), y, np.where(y == 1, label, ""), group, part)


def fit(name, data, cols, seed=0):
    return make_model(name, seed).fit(data.X[cols], data.y,
                                      sample_weight=ic.class_weights(data.y, data.atype))


def metrics(data, score):
    pred = score >= 0.5
    y, at = data.y, data.atype
    out = {"n_test": len(y), "f1": f1_score(y, pred), "fpr": float(pred[y == 0].mean()),
           "auc": roc_auc_score(y, score), "f1_all_attack": f1_score(y, np.ones(len(y)))}
    f1s = []
    for t in sorted(set(at[y == 1])):
        m = (y == 0) | (at == t)
        f1s.append(f1_score(y[m], pred[m]))
        out["f1_" + t], out["recall_" + t] = f1s[-1], float(pred[at == t].mean())
    out["macro_type_f1"] = float(np.mean(f1s))
    return out


def cross_val(name, data, cols, splitter, groups=None):
    score = np.zeros(len(data.y))
    strat = np.where(data.y == 1, data.atype, "n")
    for tr, te in splitter.split(data.X, strat, groups):
        m = np.zeros(len(data.y), dtype=bool)
        m[tr] = True
        score[te] = fit(name, data.take(m), cols).predict_proba(data.X[cols].iloc[te])[:, 1]
    return score


def transfer(name, train, test, cols, seed=0):
    return metrics(test, fit(name, train, cols, seed).predict_proba(test.X[cols])[:, 1])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--insdn", default=os.path.join(REPO_DIR, "data", "raw", "insdn",
                                                   "InSDN_DatasetCSV"))
    p.add_argument("--data", default=preprocess.DEFAULT_DATASET)
    p.add_argument("--results", default=os.path.join(REPO_DIR, "experiments", "results",
                                                     "insdn"))
    p.add_argument("--models", default="rf,xgb")
    args = p.parse_args(argv)

    tr, te = preprocess.split_frames(preprocess.load_dataset(args.data))
    own_tr, own_te = (Data(ic.from_own(d).reset_index(drop=True), d["label"].to_numpy(),
                           d["attack_type"].astype(str).to_numpy()) for d in (tr, te))
    raw = load_insdn(args.insdn)
    ins = insdn_data(raw, *ic.from_insdn(raw))
    ins_first = insdn_data(raw, *ic.from_insdn(raw, count_first=True))
    cic = insdn_data(raw, raw[ic.CIC_FEATURES], raw.index.to_numpy())
    print("bizim: %d eğitim, %d test; InSDN: %d akış -> %d tek yönlü kayıt"
          % (len(own_tr.y), len(own_te.y), len(raw), len(ins.y)))

    rows = []

    def add(exp, variant, name, seed, m):
        rows.append(dict(experiment=exp, variant=variant, model=name, seed=seed, **m))
        print("%-13s %-22s %-3s s%d  F1 %.3f  tür ort. %.3f  yanlış alarm %%%.1f  AUC %.3f"
              % (exp, variant, name, seed, m["f1"], m["macro_type_f1"], 100 * m["fpr"],
                 m["auc"]), flush=True)

    no_proto = [c for c in ic.COMMON if c not in ic.PROTO]
    for name in args.models.split(","):
        add("A own->own", "common", name, 0, transfer(name, own_tr, own_te, ic.COMMON))
        for label, data, cols in (("common", ins, ic.COMMON), ("no_proto", ins, no_proto),
                                  ("cicflow", cic, ic.CIC_FEATURES)):
            add("B insdn", "random/" + label, name, 0, metrics(data, cross_val(
                name, data, cols, StratifiedKFold(5, shuffle=True, random_state=0))))
            add("B insdn", "time/" + label, name, 0, metrics(data, cross_val(
                name, data, cols, GroupKFold(5), data.group)))
            for a, b in (("OVS", "metasploitable-2"), ("metasploitable-2", "OVS")):
                m = transfer(name, data.take(np.isin(data.part, ["n1", a])),
                             data.take(np.isin(data.part, ["n2", b])), cols)
                add("B insdn", "target>%s/%s" % (b[:4], label), name, 0, m)
        for label, data, cols in (("common", ins, ic.COMMON), ("no_proto", ins, no_proto),
                                  ("count_first", ins_first, ic.COMMON)):
            for seed in SEEDS:
                add("C own->insdn", label, name, seed, transfer(name, own_tr, data, cols, seed))
                add("D insdn->own", label, name, seed, transfer(name, data, own_te, cols, seed))

    os.makedirs(args.results, exist_ok=True)
    pd.DataFrame(rows).to_csv(os.path.join(args.results, "insdn_results.csv"), index=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
