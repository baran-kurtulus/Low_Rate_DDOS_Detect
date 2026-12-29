#!/usr/bin/env python3
"""InSDN deneyinin (insdn_experiment.py) sonuçlarını sınayan ek denetimler.

    .venv/bin/python ml/insdn_checks.py      # Ryu/Mininet kapalıyken

  A  aynı koşularda 9 ortak öznitelik / canlı modelin 18 özniteliği
  B  InSDN satırlarının çoğu birbirinin kopyasıdır. "unseen": her katta yalnızca
     öznitelik vektörü eğitimde hiç geçmeyen test satırları puanlanır (eğitim
     değişmez). "dedup": her vektör (etiketle birlikte) bir kez tutulur.
     "rule no_proto": eğitimsiz kural, protokol alanı 0 ise saldırı.
  C  kendi eğitim verimizde yalnızca tamamlanmış akışlar (InSDN gibi akış başına
     bir kayıt)
  D  çöküşün nedeni ilk paketin sayılmaması mı (first_pkt: iki tarafta da ilk
     paket sayılır; boyutu bilinmediği için bayt öznitelikleri çıkarılır, no_bytes
     bunun kontrolüdür), yoksa ara okumalar mı (completed)?
Çıktı: experiments/results/insdn/insdn_checks.csv, insdn_summary.png
"""

import argparse
import os
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "ml"))
sys.path.insert(0, os.path.join(REPO_DIR, "controller"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.model_selection import GroupKFold, StratifiedKFold  # noqa: E402

import insdn_common as ic  # noqa: E402
import insdn_experiment as ie  # noqa: E402
import preprocess  # noqa: E402
from features import FEATURE_COLUMNS  # noqa: E402

NO_BYTES = ["duration_s", "packets", "pps"] + ic.PROTO


def restore_first_packet(x):
    """OpenFlow sayacına girmeyen ilk paketi paket sayısına ve hıza ekler."""
    out = x.copy()
    out["packets"] = out["packets"] + 1
    out["pps"] = out["packets"] / out["duration_s"]
    return out


def vector_ids(x):
    return x.round(6).groupby(list(x.columns), sort=False).ngroup().to_numpy()


def unseen_mask(ids, train, test):
    return ~np.isin(ids[test], ids[train])


def own_data(df, x):
    return ie.Data(x.reset_index(drop=True), df["label"].to_numpy(),
                   df["attack_type"].astype(str).to_numpy())


def measure(data, score):
    """ie.metrics + tür başına satır sayısı (görülmemiş alt kümeler küçük olabilir)."""
    m = ie.metrics(data, score)
    for t in sorted(set(data.atype[data.y == 1])):
        m["n_" + t] = int((data.atype == t).sum())
    return m


def cross_val_unseen(name, data, splitter, groups=None):
    """(tüm satırların skoru, eğitimde görülmemiş satır maskesi)."""
    ids = vector_ids(data.X[ic.COMMON])
    strat = np.where(data.y == 1, data.atype, "n")
    score, unseen = np.zeros(len(data.y)), np.zeros(len(data.y), dtype=bool)
    for tr, te in splitter.split(data.X, strat, groups):
        m = np.zeros(len(data.y), dtype=bool)
        m[tr] = True
        model = ie.fit(name, data.take(m), ic.COMMON)
        score[te] = model.predict_proba(data.X[ic.COMMON].iloc[te])[:, 1]
        unseen[te] = unseen_mask(ids, tr, te)
    return score, unseen


def plot(res, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    bars = [("A own->own", "18 features", "A: bizim → bizim\n18 öznitelik"),
            ("A own->own", "common", "A: bizim → bizim\n9 ortak öznitelik"),
            ("B insdn", "random/all", "B: InSDN, rastgele\ntüm satırlar"),
            ("B insdn", "random/unseen", "B: InSDN, rastgele\ngörülmemiş satırlar"),
            ("B insdn", "time/all", "B: InSDN, zaman\ntüm satırlar"),
            ("B insdn", "time/unseen", "B: InSDN, zaman\ngörülmemiş satırlar"),
            ("C own->insdn", "common", "C: bizim → InSDN"),
            ("D insdn->own", "common", "D: InSDN → bizim")]
    r = res[res["model"] == "xgb"].groupby(["experiment", "variant"])["macro_type_f1"].mean()
    vals = [r[(e, v)] for e, v, _ in bars]
    fig, ax = plt.subplots(figsize=(8, 4.8))
    ypos = np.arange(len(bars))[::-1]
    ax.barh(ypos, vals, color="#3b6ea5", height=0.65)
    for yy, v in zip(ypos, vals):
        ax.text(v + 0.01, yy, ("%.2f" % v).replace(".", ","), va="center")
    ax.set_yticks(ypos)
    ax.set_yticklabels([b[2] for b in bars])
    ax.set_xlim(0, 1.08)
    ax.set_xlabel("Saldırı türlerinin F1 ortalaması (XGBoost)")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--insdn", default=os.path.join(REPO_DIR, "data", "raw", "insdn",
                                                   "InSDN_DatasetCSV"))
    p.add_argument("--data", default=preprocess.DEFAULT_DATASET)
    p.add_argument("--results", default=os.path.join(REPO_DIR, "experiments", "results",
                                                     "insdn"))
    p.add_argument("--models", default="xgb,rf")
    args = p.parse_args(argv)

    tr, te = preprocess.split_frames(preprocess.load_dataset(args.data))
    tr_x, te_x = ic.from_own(tr), ic.from_own(te)
    own_tr, own_te = own_data(tr, tr_x), own_data(te, te_x)
    done_tr, done_te = (tr["is_removed"] == 1).to_numpy(), (te["is_removed"] == 1).to_numpy()
    raw = ie.load_insdn(args.insdn)
    ins = ie.insdn_data(raw, *ic.from_insdn(raw))
    ins_first = ie.insdn_data(raw, *ic.from_insdn(raw, count_first=True))
    own_first = own_data(te, restore_first_packet(te_x))
    ids = vector_ids(ins.X[ic.COMMON].assign(y=ins.y))
    first = ~pd.Series(ids).duplicated().to_numpy()
    dedup = ins.take(first)
    dedup.X = dedup.X.reset_index(drop=True)
    for t in ("", "DDoS", "DoS"):
        m = ins.atype == t
        print("%-6s %7d satır, %6d farklı vektör" % (t or "Normal", m.sum(),
                                                     len(np.unique(ids[m]))))

    rows = []

    def add(exp, variant, name, seed, m):
        rows.append(dict(experiment=exp, variant=variant, model=name, seed=seed, **m))
        rec = " ".join("%s %.2f" % (k[7:], v) for k, v in m.items() if k.startswith("recall_"))
        print("%-13s %-14s %-4s s%d  F1 %.3f (hep saldırı %.3f)  tür ort. %.3f  yanlış alarm "
              "%%%.1f  | duyarlılık: %s" % (exp, variant, name, seed, m["f1"], m["f1_all_attack"],
                                           m["macro_type_f1"], 100 * m["fpr"], rec), flush=True)

    no_proto = (ins.X[ic.PROTO].sum(axis=1) == 0).to_numpy().astype(float)
    add("B insdn", "rule no_proto", "rule", 0, measure(ins, no_proto))
    for name in args.models.split(","):
        add("A own->own", "common", name, 0, ie.transfer(name, own_tr, own_te, ic.COMMON))
        add("A own->own", "18 features", name, 0, ie.transfer(
            name, own_data(tr, tr[FEATURE_COLUMNS]), own_data(te, te[FEATURE_COLUMNS]),
            FEATURE_COLUMNS))
        for split, sp, grouped in (
                ("random", StratifiedKFold(5, shuffle=True, random_state=0), False),
                ("time", GroupKFold(5), True)):
            score, unseen = cross_val_unseen(name, ins, sp, ins.group if grouped else None)
            add("B insdn", split + "/all", name, 0, measure(ins, score))
            add("B insdn", split + "/unseen", name, 0,
                measure(ins.take(unseen), score[unseen]))
            add("B insdn", split + "/dedup", name, 0, measure(dedup, ie.cross_val(
                name, dedup, ic.COMMON, sp, dedup.group if grouped else None)))
        for seed in ie.SEEDS:
            add("C own->insdn", "common", name, seed,
                ie.transfer(name, own_tr, ins, ic.COMMON, seed))
            add("C own->insdn", "completed", name, seed,
                ie.transfer(name, own_tr.take(done_tr), ins, ic.COMMON, seed))
            model = ie.fit(name, ins, ic.COMMON, seed)
            for v, d in (("common", own_te), ("completed", own_te.take(done_te))):
                add("D insdn->own", v, name, seed,
                    measure(d, model.predict_proba(d.X[ic.COMMON])[:, 1]))
            add("D insdn->own", "no_bytes", name, seed,
                ie.transfer(name, ins, own_te, NO_BYTES, seed))
            add("D insdn->own", "first_pkt", name, seed,
                ie.transfer(name, ins_first, own_first, NO_BYTES, seed))

    os.makedirs(args.results, exist_ok=True)
    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(args.results, "insdn_checks.csv"), index=False,
               float_format="%.6g")
    if "xgb" in args.models.split(","):
        plot(res, os.path.join(args.results, "insdn_summary.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
