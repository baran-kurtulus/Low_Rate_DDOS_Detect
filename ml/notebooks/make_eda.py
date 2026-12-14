#!/usr/bin/env python3
"""01_eda.ipynb'yi üretir (hücre içeriği tek kaynak burada; notebook'u elle
düzenlemek yerine bunu değiştirip yeniden üretin).

    .venv/bin/python ml/notebooks/make_eda.py
    .venv/bin/jupyter nbconvert --to notebook --execute --inplace ml/notebooks/01_eda.ipynb
"""

import os

import nbformat as nbf

HERE = os.path.dirname(os.path.abspath(__file__))

CELLS = [
    ("md", """# 01 — Keşifsel veri analizi (H6)

Veri: `data/processed/dataset.csv.gz` (31 koşu; `ml/prepare_all.py`). Ön işleme
`ml/preprocess.py` ile aynıdır: label=−1 ve attack_side_effect satırları atılır.
Grafikler için meşru ve yoğun saldırı türlerinden örneklem alınır; seyrek
türler (slow_udp, low_icmp, volumetric_udp) tam kalır."""),
    ("code", """import os, sys
REPO = os.path.abspath(os.path.join(os.getcwd(), "..", "..")) if os.getcwd().endswith("notebooks") else os.getcwd()
for sub in ("ml", "controller"):
    sys.path.insert(0, os.path.join(REPO, sub))
import numpy as np, pandas as pd, matplotlib.pyplot as plt, seaborn as sns
import preprocess
from features import FEATURE_COLUMNS
df = preprocess.clean(preprocess.load_dataset(os.path.join(REPO, "data", "processed", "dataset.csv.gz")))
df["sinif"] = np.where(df["label"] == 1, df["attack_type"].astype(str), "meşru")
print(len(df), "satır")
df.groupby(["split", "sinif"], observed=True).size().unstack(0)"""),
    ("md", "## Örneklem\nMeşru ve yoğun türlerden en fazla 20 bin satır; seyrek türler tamamı."),
    ("code", """parts = []
for s, g in df.groupby("sinif"):
    parts.append(g.sample(n=min(len(g), 20000), random_state=0))
sm = pd.concat(parts)
order = ["meşru", "syn_pulse", "table_flood", "slow_udp", "low_icmp", "volumetric_udp"]
sm["sinif"].value_counts()"""),
    ("md", """## Öznitelik dağılımları (log ölçek)
Düşük oranlı türlerin (slow_udp, low_icmp) akış başına `pps`/`bps` değerleri meşru
trafikle aynı aralıktadır: hacim eşiği bunları ayıramaz. Ayırt edici bilgi bağlam
özniteliklerindedir (kaynak başına akış sayısı, yeni akış hızı, tablo doluluğu)."""),
    ("code", """cols = ["pps", "bps", "bytes_per_pkt", "duration_s", "src_flow_count",
        "src_new_flow_rate", "src_single_pkt_ratio", "sw_table_occupancy"]
fig, axes = plt.subplots(2, 4, figsize=(18, 8))
for ax, c in zip(axes.ravel(), cols):
    sns.boxplot(data=sm, x="sinif", y=np.log10(sm[c] + 1e-3), order=order, ax=ax, showfliers=False)
    ax.set_title("log10(%s)" % c); ax.set_xlabel(""); ax.tick_params(axis="x", rotation=45)
fig.tight_layout()"""),
    ("md", "## Eşik neden susar: pps örtüşmesi"),
    ("code", """fig, ax = plt.subplots(figsize=(8, 4))
bins = np.logspace(-2, 4, 60)
for s in ["meşru", "slow_udp", "low_icmp", "volumetric_udp"]:
    ax.hist(sm.loc[sm["sinif"] == s, "pps"] + 1e-2, bins=bins, density=True, histtype="step", lw=2, label=s)
ax.set_xscale("log"); ax.set_xlabel("pps (akış başına)"); ax.set_ylabel("yoğunluk"); ax.legend()
legit_p999 = df.loc[df["label"] == 0, "pps"].quantile(0.999)
ax.axvline(legit_p999, color="k", ls="--"); ax.set_title("Meşru p99,9 = %.1f pps" % legit_p999)"""),
    ("md", "## Korelasyon matrisi"),
    ("code", """corr = sm[FEATURE_COLUMNS].corr(method="spearman")
plt.figure(figsize=(11, 9))
sns.heatmap(corr, cmap="vlag", center=0, square=True)
plt.title("Spearman korelasyonu")"""),
    ("md", "## Öznitelik önemi (seçilen/RF aday modeli)"),
    ("code", """import joblib
path = os.path.join(REPO, "ml", "models", "candidates", "rf.joblib")
if os.path.exists(path):
    rf = joblib.load(path)["model"]
    imp = pd.Series(rf.feature_importances_, index=FEATURE_COLUMNS).sort_values()
    imp.plot.barh(figsize=(7, 6), title="Random Forest öznitelik önemi")
else:
    print("Önce ml/train.py çalıştırılmalı.")"""),
]


def main():
    nb = nbf.v4.new_notebook()
    nb["cells"] = [nbf.v4.new_markdown_cell(src) if kind == "md" else nbf.v4.new_code_cell(src)
                   for kind, src in CELLS]
    nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nbf.write(nb, os.path.join(HERE, "01_eda.ipynb"))


if __name__ == "__main__":
    main()
