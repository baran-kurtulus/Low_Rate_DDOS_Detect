#!/usr/bin/env python3
"""Deneme: "bu akışa yanıt geliyor mu?" özniteliği (yalnızca kayıtlı veri).

    .venv/bin/python ml/reply_experiment.py      # Ryu/Mininet kapalıyken

Soru: ters yöndeki kuralın varlığı ve hızı, yavaş UDP saldırısını sürekli meşru
UDP akışından ayırır mı? Kontrolcünün öznitelik kümesi (controller/features.py)
DEĞİŞMEZ; ReplyExtractor onu genişletir, 18 öznitelik aynı koddan gelir.

  flow_has_reply  aynı anahtarlayıcıda ters 5'li kural var mı (0/1)
  reply_ratio     ters akış pps / akış pps (en çok 10)

Değerlendirme: (1) asıl train/test ayrımı, (2) meşru karışımlardan (d1, d2, d3,
dt) her biri sırayla dışarıda bırakılır. Hiperparametreler v2 eğitimindekilerle
aynı, ayar yapılmaz. Canlı son sınav (data/raw/h9_exam) bilerek kullanılmaz.
Çıktı: experiments/results/ml/reply_experiment.csv
"""

import csv
import os
import sys
import time

import numpy as np
import pandas as pd
import sklearn

import build_features
import train
from features import FeatureExtractor, _is_ip_rule, _rates, duration_s, flow_key
from train import detectors, evaluate, preprocess, roles

EXTRA = ["flow_has_reply", "reply_ratio"]
MIXES = ("d1", "d2", "d3", "dt")
RAW = os.path.join(train.REPO_DIR, "data", "raw")
OUT = os.path.join(train.REPO_DIR, "experiments", "results", "ml", "reply_experiment.csv")


class ReplyExtractor(FeatureExtractor):
    def __init__(self, *args, **kwargs):
        super(ReplyExtractor, self).__init__(*args, **kwargs)
        self._all = {}     # dpid -> {anahtar: (ts, süre, paket, bayt)}, iki yön de
        self._reply = {}   # (dpid, anahtar) -> son EXTRA değerleri

    @staticmethod
    def _key(dpid, row):
        return tuple([dpid] + [row[c] for c in ("ipv4_src", "ipv4_dst", "ip_proto",
                                                "l4_src", "l4_dst")])

    def on_poll(self, ts, dpid, flows, switch):
        old, mem, pps = self._all.get(dpid, {}), {}, {}
        for rec in flows:
            if _is_ip_rule(rec):
                k = flow_key(dpid, rec)
                pps[k] = _rates(old.get(k), ts, rec)[0]
                mem[k] = (ts, duration_s(rec), rec["packet_count"], rec["byte_count"])
        self._all[dpid] = mem
        rows = super(ReplyExtractor, self).on_poll(ts, dpid, flows, switch)
        for r in rows:
            k = self._key(dpid, r)
            rev = pps.get((k[0], k[2], k[1], k[3], k[5], k[4]))
            r["flow_has_reply"] = int(rev is not None)
            r["reply_ratio"] = min(rev / r["pps"], 10.0) if rev and r["pps"] > 0 else 0.0
            self._reply[k] = (r["flow_has_reply"], r["reply_ratio"])
        return rows

    def on_flow_removed(self, ts, dpid, flow, reason=None):
        r = super(ReplyExtractor, self).on_flow_removed(ts, dpid, flow, reason)
        if r is not None:
            r["flow_has_reply"], r["reply_ratio"] = self._reply.pop(self._key(dpid, r), (0, 0.0))
        return r


def extra_columns(run_ids):
    """Koşu başına (ts, EXTRA) dizileri; satır sırası dataset.csv.gz ile aynıdır."""
    build_features.FeatureExtractor = ReplyExtractor
    out = {}
    for rid in run_ids:
        rows = build_features.replay(os.path.join(RAW, rid), rid, 1000)
        out[rid] = np.array([[r["ts"]] + [r[c] for c in EXTRA] for r in rows], dtype=np.float64)
    return out


def load():
    df = preprocess.load_dataset()
    rid = df["run_id"].astype(str).to_numpy()
    order = list(dict.fromkeys(rid))
    ex = extra_columns(order)
    for c in EXTRA:
        df[c] = np.zeros(len(df), dtype=np.float32)
    for r in order:
        m = np.flatnonzero(rid == r)
        assert len(m) == len(ex[r]) and np.allclose(df["ts"].to_numpy()[m], ex[r][:, 0]), r
        for i, c in enumerate(EXTRA):
            df.iloc[m, df.columns.get_loc(c)] = ex[r][:, i + 1].astype(np.float32)
    return df


def variants():
    with open(os.path.join(RAW, "runs.csv"), newline="") as fh:
        return {r["run_id"]: r["variant"] for r in csv.DictReader(fh)}


def run_case(case, name, model, cols, tr, te, episodes):
    est = sklearn.base.clone(model).set_params(n_jobs=2)
    t0 = time.time()
    est.fit(tr[cols], tr["label"].astype(int), sample_weight=preprocess.sample_weights(tr))
    pred = (est.predict_proba(te[cols])[:, 1] >= 0.5).astype(int)
    eps, fb = evaluate.episode_eval(te, pred, episodes, roles.ATTACKER_IPS,
                                    whitelist=roles.WHITELIST_IPS)
    ok = eps["latency_s"] < train.TARGET_LATENCY_S
    row = {"case": case, "model": name, "features": len(cols), "attacks": len(eps),
           "in_10s": int(ok.sum()), "false_blocks": len(fb),
           "false_udp": int((fb["ip_proto"].astype(int) == 17).sum()) if len(fb) else 0}
    for t, g in eps.groupby(eps["attack_type"].astype(str)):
        row[t] = "%d/%d" % ((g["latency_s"] < train.TARGET_LATENCY_S).sum(), len(g))
    print(" ".join("%s=%s" % kv for kv in row.items()), "(%.0f s)" % (time.time() - t0),
          flush=True)
    return row


def main():
    df = load()
    udp = df[(df["ip_proto"] == 17) & (df["pps"] > 1) & (df["duration_s"] > 5)
             & ~df["ipv4_src"].isin(list(roles.WHITELIST_IPS))]
    kind = np.where(udp["label"] == 1, udp["attack_type"].astype(str), "meşru")
    desc = udp.groupby([udp["run_id"].astype(str).str.replace(r"_\d+$", "", regex=True), kind])
    print(desc[EXTRA].median().round(2).to_string(), flush=True)
    var = variants()
    v = df["run_id"].astype(str).map(var)
    df = preprocess.clean(df)
    v = v.loc[df.index]
    is_test = df["split"].astype(str) == "test"
    base = list(preprocess.FEATURE_COLUMNS)
    cand = os.path.join(train.REPO_DIR, "ml", "models", "candidates")
    models = {n: detectors.MLDetector(bundle_path=os.path.join(cand, n + ".joblib")).model
              for n in ("rf", "xgb")}
    cases = [("asıl test", ~is_test, is_test)]
    # Dışarıda bırakma: dt de eğitime girebilir; diğer test koşuları hiçbir zaman girmez.
    cases += [("%s dışarıda" % m, (~is_test | (v == "dt")) & (v != m), v == m) for m in MIXES]
    out = []
    for case, tr_m, te_m in cases:
        tr, te = preprocess.downsample(df[tr_m]), df[te_m]
        episodes = train._episodes(RAW, sorted(te["run_id"].astype(str).unique()))
        for name, model in models.items():
            for cols in (base, base + EXTRA):
                out.append(run_case(case, name, model, cols, tr, te, episodes))
        pd.DataFrame(out).to_csv(OUT, index=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
