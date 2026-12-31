"""Etiketli veri setini model eğitimine hazırlar (spec:
docs/superpowers/specs/2026-12-14-h6-h7-model-egitimi-design.md, kararlar 1-3).

- label=-1 (saldırganın beklenmeyen yanıtları) ve attack_side_effect=1
  (kurbanın saldırgana yanıtları) satırları atılır.
- Train'de table_flood ve syn_pulse saldırı satırları koşu başına %20'ye
  indirilir; test'e dokunulmaz.
- Örnek ağırlığı: her saldırı türü eşit toplam ağırlık, saldırı toplamı =
  meşru toplamı.
Model girdisi yalnızca features.FEATURE_COLUMNS'tur.
"""

import os
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "controller"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from features import FEATURE_COLUMNS  # noqa: E402

ATTACK_TYPES = ("syn_pulse", "table_flood", "slow_udp", "low_icmp", "volumetric_udp")
DENSE_TYPES = ("table_flood", "syn_pulse")
LABEL_COLUMNS = ["label", "attack_type", "attack_side_effect", "split"]
# Değerlendirme için gereken tanımlayıcılar; geri kalanı belleği boşa harcar.
KEY_COLUMNS = ["ts", "run_id", "ipv4_src", "ipv4_dst", "ip_proto"]
_CATEGORICAL = ("run_id", "ipv4_src", "ipv4_dst", "attack_type", "split")
DEFAULT_DATASET = os.path.join(REPO_DIR, "data", "processed", "dataset.csv.gz")


def load_dataset(path=DEFAULT_DATASET, chunksize=200000):
    """Parça parça okunur, metin sütunları category'ye çevrilir: 2,1 milyon
    satır tek seferde okunursa ayrıştırma tepe belleği VM'yi zorlar."""
    chunks = []
    for ch in pd.read_csv(path, usecols=KEY_COLUMNS + FEATURE_COLUMNS + LABEL_COLUMNS,
                          dtype={c: str for c in _CATEGORICAL}, chunksize=chunksize):
        ch["attack_type"] = ch["attack_type"].fillna("")
        for c in _CATEGORICAL:
            ch[c] = ch[c].astype("category")
        chunks.append(ch)
    for c in _CATEGORICAL:
        cats = sorted(set().union(*(set(ch[c].cat.categories) for ch in chunks)))
        for ch in chunks:
            ch[c] = ch[c].cat.set_categories(cats)
    return pd.concat(chunks, ignore_index=True)


def clean(df):
    keep = (df["label"] != -1) & (df["attack_side_effect"] != 1)
    return df[keep]


def downsample(df, types=DENSE_TYPES, frac=0.2, seed=0):
    dense = (df["label"] == 1) & df["attack_type"].isin(list(types))
    sampled = df[dense].groupby(["run_id", "attack_type"], observed=True).sample(
        frac=frac, random_state=seed)
    return pd.concat([df[~dense], sampled]).sort_index()


def sample_weights(df):
    label = df["label"].to_numpy()
    atype = df["attack_type"].astype(str).to_numpy()
    w = np.zeros(len(df), dtype=float)
    legit = label == 0
    n_legit = int(legit.sum())
    if n_legit:
        w[legit] = 1.0
    present = [t for t in ATTACK_TYPES if ((label == 1) & (atype == t)).any()]
    # Saldırı toplamı = meşru toplamı (meşru yoksa satır sayısı kadar).
    attack_total = float(n_legit) if n_legit else float((label == 1).sum())
    for t in present:
        m = (label == 1) & (atype == t)
        w[m] = attack_total / len(present) / m.sum()
    return w


def split_frames(df):
    df = clean(df)
    train = downsample(df[df["split"] == "train"])
    test = df[df["split"] == "test"]
    return train, test


def xy(df):
    return df[FEATURE_COLUMNS], df["label"].to_numpy().astype(int)
