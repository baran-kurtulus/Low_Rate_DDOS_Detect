#!/usr/bin/env python3
"""Eşik dedektörlerini ve ML modellerini eğitir, aynı test kümesinde
karşılaştırır, seçilen modeli kaydeder.

    .venv/bin/python ml/train.py [--models rf,xgb,dt,lr,knn,gnb,linsvc]

Spec: docs/superpowers/specs/2026-12-14-h6-h7-model-egitimi-design.md.
Çıktılar:
  <out>/thresholds.json, <out>/model.joblib (seçilen), <out>/candidates/*.joblib
  <results>/model_comparison.csv, per_type_f1.csv, episodes.csv,
  false_blocks.csv, confusion_matrix.png, roc.png
Eğitim kontrolcüyle aynı .venv'de yapılmalı (joblib uyumu). Mininet ve Ryu
kapalıyken çalıştırın (bellek).
"""

import argparse
import os
import shutil
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("ml", "controller", "traffic", "topology"):
    sys.path.insert(0, os.path.join(REPO_DIR, sub))

import joblib  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import sklearn  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import f1_score, make_scorer  # noqa: E402
from sklearn.model_selection import GroupKFold, RandomizedSearchCV  # noqa: E402
from sklearn.naive_bayes import GaussianNB  # noqa: E402
from sklearn.neighbors import KNeighborsClassifier  # noqa: E402
from sklearn.pipeline import Pipeline  # noqa: E402
from sklearn.preprocessing import FunctionTransformer, StandardScaler  # noqa: E402
from sklearn.svm import LinearSVC  # noqa: E402
from sklearn.tree import DecisionTreeClassifier  # noqa: E402
from sklearn.ensemble import RandomForestClassifier  # noqa: E402

import attack_log  # noqa: E402
import detectors  # noqa: E402
import evaluate  # noqa: E402
import preprocess  # noqa: E402
import roles  # noqa: E402

SELECT_MIN_F1 = 0.75
TARGET_LATENCY_S = 10.0    # başarı ölçütü: saldırı başlangıcı -> engel
HARD_RUN_MARK = "-al_r"
DEFAULT_MODELS = "rf,xgb,dt,lr,knn,gnb,linsvc"


def _scaled(clf):
    # Sayaç ve hız öznitelikleri birkaç büyüklük mertebesine yayılır: log1p + ölçek.
    return Pipeline([("log", FunctionTransformer(np.log1p)),
                     ("scale", StandardScaler()), ("clf", clf)])


def model_specs(seed=0):
    from xgboost import XGBClassifier
    return {
        "rf": (RandomForestClassifier(n_jobs=2, random_state=seed),
               {"n_estimators": [50, 100, 200], "max_depth": [8, 12, 16, None],
                "min_samples_leaf": [1, 5, 20]}, 8, None),
        "xgb": (XGBClassifier(tree_method="hist", n_jobs=2, random_state=seed,
                              eval_metric="logloss"),
                {"n_estimators": [100, 200, 400], "max_depth": [4, 6, 8],
                 "learning_rate": [0.05, 0.1, 0.2], "subsample": [0.8, 1.0]}, 8, None),
        "dt": (DecisionTreeClassifier(random_state=seed),
               {"max_depth": [6, 10, 16, None], "min_samples_leaf": [1, 5, 20, 100]}, 8, None),
        "lr": (_scaled(LogisticRegression(max_iter=1000)),
               {"clf__C": [0.01, 0.1, 1.0, 10.0]}, 4, None),
        "knn": (_scaled(KNeighborsClassifier()),
                {"clf__n_neighbors": [3, 5, 11, 21], "clf__weights": ["uniform", "distance"]},
                4, 50000),
        "gnb": (GaussianNB(), {"var_smoothing": [1e-9, 1e-7, 1e-5, 1e-3]}, 4, None),
        "linsvc": (_scaled(LinearSVC(dual=False, random_state=seed)),
                   {"clf__C": [0.01, 0.1, 1.0, 10.0]}, 4, None),
    }


def _accepts_weight(name):
    return name != "knn"


def _final_step(est):
    return est.steps[-1][1] if isinstance(est, Pipeline) else est


def _search_sample(train_df, rows, seed):
    """Seyrek saldırı türleri tam kalır; diğer satırlar koşu başına aynı oranla."""
    if len(train_df) <= rows:
        return train_df
    rare = (train_df["label"] == 1) & ~train_df["attack_type"].isin(list(preprocess.DENSE_TYPES))
    rest = train_df[~rare]
    frac = max(0.0, min(1.0, (rows - rare.sum()) / float(len(rest))))
    sampled = rest.groupby("run_id", observed=True).sample(frac=frac, random_state=seed)
    return pd.concat([train_df[rare], sampled]).sort_index()


def _weighted_sample(df, rows, seed, weights="type"):
    """sample_weight kabul etmeyen model için ağırlıkla orantılı örnek."""
    if len(df) <= rows:
        return df
    w = preprocess.sample_weights(df, weights)
    idx = np.random.default_rng(seed).choice(len(df), size=rows, replace=False, p=w / w.sum())
    return df.iloc[np.sort(idx)]


def _fit(name, est, df, seed, max_rows=None, weights="type"):
    if _accepts_weight(name):
        X, y = preprocess.xy(df)
        kw = {"clf__sample_weight" if isinstance(est, Pipeline) else "sample_weight":
              preprocess.sample_weights(df, weights)}
        return est.fit(X, y, **kw)
    sub = _weighted_sample(df, max_rows or len(df), seed, weights)
    X, y = preprocess.xy(sub)
    return est.fit(X, y)


def search_and_fit(name, spec, train_df, search_rows=200000, seed=0, weights="type"):
    est, params, n_iter, max_rows = spec
    rows = min(search_rows, max_rows) if max_rows else search_rows
    sub = _search_sample(train_df, rows, seed)
    if not _accepts_weight(name):
        sub = _weighted_sample(sub, rows, seed, weights)
    X, y = preprocess.xy(sub)
    groups = sub["run_id"].to_numpy()
    n_grid = int(np.prod([len(v) for v in params.values()]))
    cv = GroupKFold(n_splits=min(5, len(np.unique(groups))))
    with sklearn.config_context(enable_metadata_routing=True):
        scorer = make_scorer(f1_score, zero_division=0)
        if _accepts_weight(name):
            scorer = scorer.set_score_request(sample_weight=True)
            _final_step(est).set_fit_request(sample_weight=True)
            if isinstance(est, Pipeline):
                est.named_steps["scale"].set_fit_request(sample_weight=False)
        search = RandomizedSearchCV(est, params, n_iter=min(n_iter, n_grid), scoring=scorer,
                                    cv=cv, random_state=seed, n_jobs=1, refit=False)
        kw = {"groups": groups}
        if _accepts_weight(name):
            kw["sample_weight"] = preprocess.sample_weights(sub, weights)
        search.fit(X, y, **kw)
    best = sklearn.base.clone(est).set_params(**search.best_params_)
    print("  %s en iyi: %s (CV F1 %.3f)" % (name, search.best_params_, search.best_score_))
    with sklearn.config_context(enable_metadata_routing=False):
        return _fit(name, best, train_df, seed, max_rows, weights)


def evaluate_detector(name, predict_fn, score_fn, test_df, episodes_by_run):
    X, y = preprocess.xy(test_df)
    pred = predict_fn(X)
    score = score_fn(X) if score_fn else None
    row = {"detector": name}
    row.update(evaluate.row_metrics(y, pred, score))
    types = evaluate.per_type_f1(test_df, pred)
    row["macro_type_f1"] = types["macro_type_f1"]
    hard = hard_mask(test_df)
    row["hard_macro_type_f1"] = (evaluate.per_type_f1(test_df[hard], np.asarray(pred)[hard])
                                 ["macro_type_f1"] if hard.any() else float("nan"))
    row["inference_ms"] = evaluate.inference_ms(predict_fn, X)
    eps, fb = evaluate.episode_eval(test_df, pred, episodes_by_run, roles.ATTACKER_IPS,
                                    whitelist=roles.WHITELIST_IPS)
    row["episodes_blocked"] = "%d/%d" % (int(eps["blocked"].sum()), len(eps))
    row["episodes_in_target"] = int((eps["latency_s"] < TARGET_LATENCY_S).sum())
    row["latency_median_s"] = float(eps["latency_s"].median()) if len(eps) else float("nan")
    row["latency_max_s"] = float(eps["latency_s"].max()) if len(eps) else float("nan")
    row["false_blocks"] = len(fb)
    row["episode_f1"] = episode_f1(row["episodes_in_target"], len(eps), len(fb))
    row["attacker_side_blocks"] = len(evaluate.side_blocks(test_df, pred, roles.ATTACKER_IPS))
    eps.insert(0, "detector", name)
    fb.insert(0, "detector", name)
    types = dict(types, detector=name)
    return row, types, eps, fb, pred, score


def episode_f1(blocked, attacks, false_blocks):
    """Saldırı bölümleri ve yanlış engeller üzerinden F1. blocked: TARGET_LATENCY_S
    içinde yakalananlar; saldırı bittikten sonra gelen tespit kaçırılmış sayılır."""
    denom = blocked + attacks + false_blocks
    return 2.0 * blocked / denom if denom else float("nan")


def hard_mask(df):
    """Zor test koşuları: saldırganın meşru trafik de ürettiği "-al" koşuları."""
    return df["run_id"].astype(str).str.contains(HARD_RUN_MARK, regex=False).to_numpy()


def _worst_f1(r):
    """Tüm test ve zor koşulardaki tür F1 ortalamalarının küçüğü; NaN yok sayılır,
    ikisi de NaN ise -1 (hiç seçilmesin)."""
    vals = [v for v in (r.get("macro_type_f1"), r.get("hard_macro_type_f1"))
            if v is not None and not np.isnan(v)]
    return min(vals) if vals else -1.0


def select_model(results):
    """Tüm testte ve zor koşularda macro_type_f1 >= SELECT_MIN_F1 olanlardan önce
    en çok saldırıyı TARGET_LATENCY_S içinde yakalayanlar kalır (saldırı bittikten
    sonra gelen tespit işe yaramaz); onların hiç yanlış engelleme yapmayan en hızlısı. F1'i geçen ama hepsi yanlış
    engelleyen durumda en az yanlış engelleyen (eşitlikte en hızlı); F1'i geçen
    yoksa en kötü durumu en iyi olan."""
    passing = [r for r in results if _worst_f1(r) >= SELECT_MIN_F1]
    most = max((r.get("episodes_in_target", 0) for r in passing), default=0)
    passing = [r for r in passing if r.get("episodes_in_target", 0) == most]
    ok = [r for r in passing if r.get("false_blocks", 0) == 0]
    if ok:
        return min(ok, key=lambda r: r["inference_ms"])["name"]
    if passing:
        return min(passing, key=lambda r: (r.get("false_blocks", 0),
                                           r["inference_ms"]))["name"]
    return max(results, key=_worst_f1)["name"]


def _episodes(raw_roots, run_ids):
    """Koşu dizini hiçbir kökte yoksa hata: sessizce "saldırı yok" sayılırsa
    kaçan saldırılar sonuçta görünmez."""
    roots = [raw_roots] if isinstance(raw_roots, str) else raw_roots
    out, missing = {}, []
    for rid in run_ids:
        dirs = [d for d in (os.path.join(r, rid) for r in roots) if os.path.isdir(d)]
        if not dirs:
            missing.append(rid)
            continue
        p = os.path.join(dirs[0], "attack_log.csv")
        out[rid] = attack_log.read_episodes(p) if os.path.exists(p) else []
    if missing:
        raise SystemExit("koşu dizini bulunamadı (--raw): %s" % ", ".join(missing))
    return out


def _plots(results_dir, y, preds, scores, selected):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import ConfusionMatrixDisplay, RocCurveDisplay

    fig, ax = plt.subplots(figsize=(4, 4))
    ConfusionMatrixDisplay.from_predictions(y, preds[selected], ax=ax,
                                            display_labels=["meşru", "saldırı"])
    ax.set_title("Confusion matrix: %s" % selected)
    fig.tight_layout()
    fig.savefig(os.path.join(results_dir, "confusion_matrix.png"), dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 5))
    for name, s in scores.items():
        if s is not None:
            RocCurveDisplay.from_predictions(y, s, ax=ax, name=name)
    ax.set_title("ROC (test)")
    fig.tight_layout()
    fig.savefig(os.path.join(results_dir, "roc.png"), dpi=120)
    plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", nargs="+", default=[preprocess.DEFAULT_DATASET],
                   help="bir veya daha çok veri seti; birleştirilir")
    p.add_argument("--raw", nargs="+", default=[os.path.join(REPO_DIR, "data", "raw")],
                   help="test koşularının attack_log.csv dosyalarının aranacağı kökler")
    p.add_argument("--weights", choices=preprocess.WEIGHT_MODES, default="type")
    p.add_argument("--drop-train", default=None,
                   help="run_id'si bu regex'e uyan koşular yalnızca eğitimden çıkarılır")
    p.add_argument("--baseline", default=None,
                   help="aynı testte karşılaştırılacak kayıtlı model; seçime girmez")
    p.add_argument("--out", default=os.path.join(REPO_DIR, "ml", "models"))
    p.add_argument("--results", default=os.path.join(REPO_DIR, "experiments", "results", "ml"))
    p.add_argument("--models", default=DEFAULT_MODELS)
    p.add_argument("--search-rows", type=int, default=200000)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--evaluate-only", action="store_true",
                   help="eğitme; kayıtlı eşikleri ve adayları yeniden değerlendir "
                        "(model dosyaları ve seçim değişmez)")
    p.add_argument("--reselect", action="store_true",
                   help="--evaluate-only ile: seçim kuralını kayıtlı adaylara yeniden "
                        "uygula ve model.joblib'i değiştir")
    args = p.parse_args(argv)
    if args.reselect and not args.evaluate_only:
        p.error("--reselect yalnızca --evaluate-only ile")

    os.makedirs(os.path.join(args.out, "candidates"), exist_ok=True)
    os.makedirs(args.results, exist_ok=True)
    train_df, test_df = preprocess.split_frames(preprocess.load_dataset(args.data))
    if args.drop_train:
        drop = train_df["run_id"].astype(str).str.contains(args.drop_train, regex=True)
        if not drop.any():
            p.error("--drop-train hiçbir eğitim koşusuna uymuyor")
        print("eğitimden çıkarılan: %s" % ", ".join(
            sorted(train_df.loc[drop, "run_id"].astype(str).unique())))
        train_df = train_df[~drop]
    print("train %d satır, test %d satır" % (len(train_df), len(test_df)))
    episodes = _episodes(args.raw, sorted(test_df["run_id"].unique()))
    _, y_test = preprocess.xy(test_df)

    rows, types, eps_all, fb_all, preds, scores = [], [], [], [], {}, {}
    X_legit = preprocess.xy(train_df[train_df["label"] == 0])[0]
    thresholds = {"threshold_volume": detectors.VolumeThresholdDetector().fit(X_legit),
                  "threshold_flow": detectors.FlowThresholdDetector().fit(X_legit)}
    if args.evaluate_only:
        thresholds = detectors.load_thresholds(os.path.join(args.out, "thresholds.json"))
    else:
        detectors.save_thresholds(os.path.join(args.out, "thresholds.json"), thresholds)
    for name, det in thresholds.items():
        print("%s: %s" % (name, det.to_dict()))
        r, t, e, f, _, _ = evaluate_detector(name, det.predict, None, test_df, episodes)
        rows.append(r), types.append(t), eps_all.append(e), fb_all.append(f)

    if args.baseline:
        det = detectors.MLDetector(bundle_path=args.baseline)
        r, t, e, f, _, _ = evaluate_detector("baseline", det.predict, det.score,
                                             test_df, episodes)
        rows.append(r), types.append(t), eps_all.append(e), fb_all.append(f)

    specs = model_specs(args.seed)
    ml_results = []
    for name in args.models.split(","):
        print("model: %s" % name)
        path = os.path.join(args.out, "candidates", "%s.joblib" % name)
        if args.evaluate_only:
            det = detectors.MLDetector(bundle_path=path)
        else:
            est = search_and_fit(name, specs[name], train_df, args.search_rows, args.seed,
                                 args.weights)
            threshold = 0.5 if hasattr(est, "predict_proba") else 0.0
            det = detectors.MLDetector(bundle=detectors.make_bundle(est, name, threshold))
        r, t, e, f, pred, score = evaluate_detector(name, det.predict, det.score,
                                                    test_df, episodes)
        if not args.evaluate_only:
            det.bundle["metrics"] = dict(r, per_type=t)
            joblib.dump(det.bundle, path)
        r["model_kb"] = os.path.getsize(path) / 1024.0
        print("  F1 %.3f, macro_type_f1 %.3f (zor koşular %.3f), 1000 satır %.2f ms"
              % (r["f1"], r["macro_type_f1"], r["hard_macro_type_f1"], r["inference_ms"]))
        rows.append(r), types.append(t), eps_all.append(e), fb_all.append(f)
        preds[name], scores[name] = pred, score
        ml_results.append({"name": name, "macro_type_f1": r["macro_type_f1"],
                           "hard_macro_type_f1": r["hard_macro_type_f1"],
                           "false_blocks": r["false_blocks"],
                           "episodes_in_target": r["episodes_in_target"],
                           "inference_ms": r["inference_ms"]})

    selected = select_model(ml_results) if ml_results else None
    if args.evaluate_only and selected and not args.reselect:
        kept = joblib.load(os.path.join(args.out, "model.joblib"))["name"]
        if kept != selected:
            print("UYARI: bu değerlendirmede %s seçilirdi; kayıtlı seçim %s korunuyor"
                  % (selected, kept))
        selected = kept
    comp = pd.DataFrame(rows)
    comp["selected"] = comp["detector"] == selected
    comp.to_csv(os.path.join(args.results, "model_comparison.csv"), index=False)
    pd.DataFrame(types).to_csv(os.path.join(args.results, "per_type_f1.csv"), index=False)
    eps = pd.concat(eps_all)
    eps.to_csv(os.path.join(args.results, "episodes.csv"), index=False)
    summary = eps.groupby(["detector", "attack_type"]).agg(
        attacks=("blocked", "size"), blocked=("blocked", "sum"),
        latency_median_s=("latency_s", "median"), latency_max_s=("latency_s", "max"))
    summary.reset_index().to_csv(os.path.join(args.results, "episode_summary.csv"), index=False)
    pd.concat(fb_all).to_csv(os.path.join(args.results, "false_blocks.csv"), index=False)
    if selected:
        if not args.evaluate_only or args.reselect:
            shutil.copyfile(os.path.join(args.out, "candidates", "%s.joblib" % selected),
                            os.path.join(args.out, "model.joblib"))
        _plots(args.results, y_test, preds, scores, selected)
        best = [r for r in ml_results if r["name"] == selected][0]
        note = "" if best["false_blocks"] == 0 else \
            " (UYARI: F1 ölçütünü geçen her model meşru kaynak engelledi)"
        note = note if _worst_f1(best) >= SELECT_MIN_F1 else \
            " (UYARI: hiçbir model tüm testte ve zor koşularda macro_type_f1 >= %.2f" \
            " sağlamadı)" % SELECT_MIN_F1
        print("seçilen model: %s%s" % (selected, note))
    print(comp.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
