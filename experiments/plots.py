#!/usr/bin/env python3
"""H9 grafikleri: özet CSV'lerden ve ham koşulardan (PNG).

    .venv/bin/python experiments/plots.py          # experiments/results/h9/fig_*.png
    .venv/bin/python experiments/plots.py --report docs/rapor/sekiller   # rapor (PDF, tek sütun)

Önce mitigation_report.py --csv çalışmış olmalı. Zaman serileri ham koşu
dizinlerini (data/raw/h9) ister; yoksa yalnızca CSV grafikleri çizilir.
Dedektör adı "ml" ilk modeldir (v1, XGBoost), "ml-v2" dondurulan modeldir.
"""

import argparse
import csv
import glob
import os
import statistics
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "experiments"))
sys.path.insert(0, os.path.join(REPO_DIR, "controller"))
import probe_metrics  # noqa: E402
import raw_schema as rs  # noqa: E402

INK, MUTED, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
# Renk dedektöre bağlıdır, sıraya değil.
COLOR = {"ml-v2": "#257de0", "none": "#f47230", "threshold_flow": "#00b894",
         "threshold_volume": "#f2a600"}
NAME = {"ml-v2": "ML (v2)", "none": "Savunmasız", "threshold_flow": "Akış eşiği",
        "threshold_volume": "Hacim eşiği", "ml-v1": "ML (v1)"}
ATTACKS = [("syn_pulse", "SYN darbesi"), ("table_flood", "Tablo şişirme"),
           ("slow_udp", "Yavaş UDP"), ("low_icmp", "Düşük oranlı\nICMP"),
           ("volumetric_udp", "Volumetrik UDP\n(kontrol)")]
TARGET_S = 10.0
T_FROM, T_TO = -45, 175      # saldırı başlangıcına göre çizilen aralık (s)


# ------------------------------------------------------------- saf yardımcılar
def read_csv(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def pick(rows, detector, poll=3.0, mode="flow", al=False):
    """Bir dedektörün koşu/saldırı satırları; al: "-al" senaryoları mı."""
    return [r for r in rows if r["detector"] == detector and float(r["poll_period"]) == poll
            and r["block_mode"] == mode and r["scenario"].endswith("-al") == al]


def latencies(rows, attack_type=None):
    return [float(r["latency_s"]) for r in rows if r["latency_s"] != ""
            and attack_type in (None, r["attack_type"])]


def detection_cell(rows, attack_type):
    """(engellenen, 10 s içinde engellenen, toplam)"""
    eps = [r for r in rows if r["attack_type"] == attack_type]
    lat = latencies(eps)
    return len(lat), sum(v < TARGET_S for v in lat), len(eps)


def binned(series, width, lo=T_FROM, hi=T_TO):
    """[[(t, değer)]] (tekrar başına bir liste) -> [(kutu ortası, medyan, en az, en çok)].

    Önce tekrar içinde medyan alınır; her tekrar eşit ağırlıklıdır. Boş kutu atlanır."""
    out = []
    t = lo
    while t < hi:
        reps = []
        for s in series:
            v = [y for x, y in s if t <= x < t + width and y is not None]
            if v:
                reps.append(statistics.median(v))
        if reps:
            out.append((t + width / 2.0, statistics.median(reps), min(reps), max(reps)))
        t += width
    return out


def peak_per_poll(rows):
    """raw_switch satırları -> [(ts, anahtarlayıcılar arasındaki en yüksek kural sayısı)]"""
    polls = {}
    for r in rows:
        if r.get("flow_count") not in (None, ""):
            ts, n = polls.get(r["poll_id"], (float(r["ts"]), 0.0))
            polls[r["poll_id"]] = (ts, max(n, float(r["flow_count"])))
    return sorted(polls.values())


def comma(v, digits=1):
    return ("%.*f" % (digits, v)).replace(".", ",")


def shift(points, t0):
    return [(x - t0, y) for x, y in points]


# --------------------------------------------------------------- ham koşular
def load_runs(raw, scenario, detector, episodes):
    """[{connect, rtt, bw, table, cpu, block}] zaman ekseni saldırı başlangıcına göre."""
    eps = {}
    for r in pick(episodes, detector):
        if r["scenario"] == scenario:
            eps[r["run_id"]] = r
    out = []
    for run_id, ep in sorted(eps.items()):
        d, t0 = os.path.join(raw, run_id), float(ep["start_ts"])

        def one(suffix):
            return sorted(glob.glob(os.path.join(d, "*_%s.txt" % suffix)))[0]
        load = rs.read_rows(os.path.join(d, rs.CONTROLLER_LOAD))
        out.append({
            "connect": shift([(t, None if v is None else v * 1000)
                              for t, v in probe_metrics.read_connect(one("connect"))], t0),
            "rtt": shift([(t, v) for t, _s, v in probe_metrics.read_ping(one("ping"))], t0),
            "bw": shift(probe_metrics.read_bandwidth(one("bw")), t0),
            "table": shift(peak_per_poll(rs.read_rows(os.path.join(d, rs.RAW_SWITCH))), t0),
            "cpu": shift([(float(r["ts"]), float(r["cpu_percent"])) for r in load
                          if r["cpu_percent"] not in (None, "")], t0),
            "block": float(ep["latency_s"]) if ep["latency_s"] != "" else None,
            "end": float(ep["end_ts"]) - t0})
    return out


# -------------------------------------------------------------------- çizim
def setup():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.size": 9, "text.color": INK, "axes.labelcolor": MUTED, "axes.edgecolor": AXIS,
        "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False,
        "axes.spines.right": False, "axes.grid": True, "axes.grid.axis": "y",
        "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
        "axes.titlesize": 9.5, "axes.titlelocation": "left", "legend.frameon": False,
        "figure.dpi": 100, "lines.linewidth": 2, "savefig.dpi": 200, "lines.solid_capstyle": "round"})
    return plt


def save(plt, fig, out, name):
    path = os.path.join(out, "fig_%s.png" % name)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("yazıldı:", path)


def ref_line(ax, y, text):
    ax.axhline(y, color=MUTED, lw=1.5, ls=(0, (4, 3)), zorder=1)
    ax.annotate(text, (1, y), xycoords=("axes fraction", "data"), xytext=(0, 3),
                textcoords="offset points", ha="right", color=MUTED, fontsize=8)


def fig_detection(plt, out, episodes):
    from matplotlib.colors import LinearSegmentedColormap
    dets = ["threshold_volume", "threshold_flow", "ml-v2"]
    cmap = LinearSegmentedColormap.from_list("b", ["#f3f7fc", "#84b9f3", "#1b64be"])
    fig, ax = plt.subplots(figsize=(7, 2.5))
    grid = [[detection_cell(pick(episodes, d), a) for a, _n in ATTACKS] for d in dets]
    ax.imshow([[b / n for b, _t, n in row] for row in grid], cmap=cmap, vmin=0, vmax=1,
              aspect="auto")
    for i, row in enumerate(grid):
        for j, (b, t, n) in enumerate(row):
            text = "%d/%d" % (b, n) + ("\n(%d'i < 10 s)" % t if t < b else "")
            ax.text(j, i, text, ha="center", va="center", color="white" if b / n > .6 else INK)
    ax.set_xticks(range(len(ATTACKS)), [n for _a, n in ATTACKS])
    ax.set_yticks(range(len(dets)), [NAME[d] for d in dets])
    ax.set_xticks([x - .5 for x in range(1, len(ATTACKS))], minor=True)
    ax.set_yticks([.5, 1.5], minor=True)
    ax.grid(False)
    ax.grid(True, which="minor", axis="both", color="white", lw=2)
    ax.tick_params(which="both", length=0)
    ax.spines[:].set_visible(False)
    ax.set_title("Canlı engellenen saldırı / toplam saldırı (T = 3 s, 5 tekrar, karışık koşular dahil)")
    save(plt, fig, out, "detection")


def _box(ax, groups, labels):
    ax.boxplot(groups, widths=.45, showfliers=False, medianprops={"color": INK, "lw": 1.5},
               boxprops={"color": COLOR["ml-v2"]}, whiskerprops={"color": COLOR["ml-v2"]},
               capprops={"color": COLOR["ml-v2"]})
    for i, g in enumerate(groups, 1):
        k = len(g)
        ax.scatter([i + (.3 * (j / (k - 1.0) - .5) if k > 1 else 0) for j in range(k)], g, s=20,
                   color=COLOR["ml-v2"], edgecolor="white", lw=.7, zorder=3)
    ax.set_xticks(range(1, len(groups) + 1),
                  ["%s\nn = %d" % (n, len(g)) for n, g in zip(labels, groups)], fontsize=8)
    ax.set_ylim(0, 11)
    ref_line(ax, TARGET_S, "hedef: 10 s")


def fig_latency(plt, out, episodes):
    fig, (a, b) = plt.subplots(1, 2, figsize=(9.5, 3.4), sharey=True,
                               gridspec_kw={"width_ratios": [5, 3], "wspace": .08})
    v2 = pick(episodes, "ml-v2") + pick(episodes, "ml-v2", al=True)
    _box(a, [latencies(v2, t) for t, _n in ATTACKS], [n for _t, n in ATTACKS])
    a.set_ylabel("saldırı başlangıcı → DROP (s)")
    a.set_title("Saldırı türüne göre, T = 3 s")
    _box(b, [latencies(pick(episodes, "ml-v2", p)) for p in (1., 3., 5.)],
         ["T = 1 s", "T = 3 s", "T = 5 s"])
    b.set_title("Sorgu periyoduna göre (ortak senaryolar)")
    save(plt, fig, out, "latency")


def _line(ax, series, det, width, dots=False):
    import matplotlib
    b = binned(series, width)
    x = [r[0] for r in b]
    if dots:
        for s in series:
            p = [(t, y) for t, y in s if T_FROM <= t < T_TO and y is not None]
            ax.scatter([t for t, _y in p], [y for _t, y in p], s=7, color=COLOR[det], alpha=.55,
                       lw=0)
    else:
        ax.fill_between(x, [r[2] for r in b], [r[3] for r in b], color=COLOR[det], alpha=.15, lw=0)
    ax.plot(x, [r[1] for r in b], color=COLOR[det], lw=matplotlib.rcParams["lines.linewidth"], label=NAME[det])


def _marks(ax, runs, text=False):
    """Saldırı aralığı ve ortalama engelleme anı."""
    blocks = [r["block"] for r in runs if r["block"] is not None]
    marks = [(0, "saldırı başı", -3, "right"), (statistics.median([r["end"] for r in runs]), "saldırı sonu", 3, "left")]
    if blocks:
        marks.append((statistics.mean(blocks), "ML engeli (ort. %s s)"
                      % comma(statistics.mean(blocks)), 3, "left"))
    for x, label, dx, ha in marks:
        ax.axvline(x, color=INK if "ML" in label else MUTED, lw=1,
                   ls="-" if "ML" in label else (0, (4, 3)), zorder=1)
        if text:
            ax.annotate(label, (x, 1), xycoords=("data", "axes fraction"), xytext=(dx, 2),
                        textcoords="offset points", ha=ha, fontsize=8, color=MUTED)
    ax.set_xlim(T_FROM, T_TO)


def fig_recovery(plt, out, name, title, data):
    fig, axes = plt.subplots(3, 1, figsize=(7.5, 6), sharex=True, gridspec_kw={"hspace": .22})
    rows = [("connect", "yeni TCP\nbağlantısı (ms)", True), ("rtt", "ping RTT (ms)", False),
            ("bw", "bant genişliği\n(kbit/s)", False)]
    for ax, (key, label, dots) in zip(axes, rows):
        for det in ("none", "ml-v2"):
            _line(ax, [r[key] for r in data[det]], det, 5, dots)
        ax.set_ylabel(label)
        _marks(ax, data["ml-v2"], text=ax is axes[0])
    axes[0].set_yscale("log")
    axes[0].set_yticks([50, 100, 1000], ["50", "100", "1.000"])
    axes[0].minorticks_off()
    for ax in axes[1:]:
        ax.set_ylim(bottom=0)
    axes[1].set_ylim(top=max(60, axes[1].get_ylim()[1]))
    axes[2].set_ylim(top=max(1300, axes[2].get_ylim()[1]))
    axes[-1].set_xlabel("saldırı başlangıcından itibaren süre (s)")
    fig.suptitle("%s, 5 tekrar (çizgi: 5 s'lik medyan,\nüstte nokta: tek ölçüm, altta alan: en az–en çok)" % title, x=.125, y=.99, ha="left",
                 fontsize=10)
    h, lab = axes[0].get_legend_handles_labels()
    fig.legend(h, lab, loc="upper right", ncol=2, bbox_to_anchor=(.9, .985))
    save(plt, fig, out, name)


def fig_report(plt, out, flood, syn, exam):
    """IEEE raporu için 3,5 inçlik tek sütun şekiller (PDF)."""
    plt.rcParams.update({"font.size": 7, "axes.titlesize": 7, "lines.linewidth": 1.3,
                         "pdf.fonttype": 42, "font.family": "sans-serif"})

    def done(fig, name):
        path = os.path.join(out, name + ".pdf")
        fig.savefig(path, bbox_inches="tight", pad_inches=.02, metadata={"CreationDate": None})
        plt.close(fig)
        print("yazıldı:", path)

    def legend(fig, ax, y):
        fig.legend(*ax.get_legend_handles_labels(), loc="lower center", ncol=3,
                   bbox_to_anchor=(.5, y))

    fig, axes = plt.subplots(2, 1, figsize=(3.4, 2.7), sharex=True, gridspec_kw={"hspace": .3})
    for ax, data, title in zip(axes, (flood, syn), ("Tablo şişirme", "SYN darbesi")):
        for det in ("none", "ml-v2"):
            _line(ax, [r["connect"] for r in data[det]], det, 5, dots=True)
        _marks(ax, data["ml-v2"])
        ax.set_yscale("log")
        ax.set_yticks([50, 100, 1000], ["50", "100", "1000"])
        ax.minorticks_off()
        ax.set_title(title)
        ax.set_ylabel("bağlantı süresi (ms)")
    axes[1].set_xlabel("saldırı başlangıcından itibaren süre (s)")
    legend(fig, axes[0], -.1)
    done(fig, "baglanti")

    fig, axes = plt.subplots(2, 1, figsize=(3.4, 2.7), sharex=True, gridspec_kw={"hspace": .2})
    for ax, key in zip(axes, ("table", "cpu")):
        for det in ("none", "threshold_flow", "ml-v2"):
            _line(ax, [r[key] for r in flood[det]], det, 3)
        _marks(ax, flood["ml-v2"])
        ax.set_ylim(bottom=0)
    axes[0].set_ylabel("tablodaki kural")
    axes[1].set_ylabel("kontrolcü CPU (%)")
    axes[1].set_xlabel("saldırı başlangıcından itibaren süre (s)")
    legend(fig, axes[0], -.1)
    done(fig, "tablo_cpu")

    sc = [("legit_only_y-stream", "sürekli\nUDP"), ("legit_only_y-mix", "karışık"),
          ("legit_only_y-ping", "sık\nping"), ("legit_only_y-quiet", "sessiz\nistemci"),
          ("", "karışık +\nsaldırı")]
    fig, ax = plt.subplots(figsize=(3.4, 1.8))
    _bars(ax, [[[float(r["fp"]) for r in exam if r["detector"] == d and
                 (r["scenario"] == s if s else int(r["attacks"]) > 0)] for s, _n in sc]
               for d in ("ml-v1", "ml-v2")], [AXIS, COLOR["ml-v2"]],
          [NAME["ml-v1"], NAME["ml-v2"]], [n for _s, n in sc], 1)
    for t in ax.texts:
        t.set_fontsize(6.5)
    ax.set_ylabel("yanlış engel / koşu")
    ax.set_ylim(0, 10.5)
    ax.legend(loc="upper right", ncol=2)
    done(fig, "sinav")


def fig_load(plt, out, data):
    fig, (a, b) = plt.subplots(2, 1, figsize=(7.5, 5), sharex=True, gridspec_kw={"hspace": .2})
    for det in ("none", "threshold_flow", "ml-v2"):
        _line(a, [r["table"] for r in data[det]], det, 3)
        _line(b, [r["cpu"] for r in data[det]], det, 3)
    a.set_ylim(0, 1150)
    ref_line(a, 1000, "flow_limit = 1000")
    a.set_ylabel("en dolu tablodaki\nkural sayısı")
    b.set_ylabel("kontrolcü CPU (%)")
    b.set_ylim(bottom=0)
    b.set_xlabel("saldırı başlangıcından itibaren süre (s)")
    _marks(a, data["ml-v2"], text=True)
    _marks(b, data["ml-v2"])
    fig.suptitle("Tablo şişirme: medyan ve en az–en çok, 5 tekrar", x=.125, y=.99, ha="left",
                 fontsize=10)
    fig.legend(*a.get_legend_handles_labels(), loc="lower center", ncol=3,
               bbox_to_anchor=(.5, -.04))
    save(plt, fig, out, "table_cpu")


def _bars(ax, groups, colors, names, labels, digits=0):
    """groups[seri][kategori] = tekrar değerleri; sütun ortalama, nokta tekrar."""
    w = .36
    for i, (g, color, name) in enumerate(zip(groups, colors, names)):
        for j, vals in enumerate(g):
            x, m = j + (i - .5) * (w + .03), statistics.mean(vals)
            ax.bar(x, m, w, color=color, label=name if j == 0 else None)
            ax.scatter([x] * len(vals), vals, s=14, color=INK, edgecolor="white", lw=.6, zorder=3)
            ax.annotate(comma(m, digits), (x, max(vals)), xytext=(0, 4), textcoords="offset points",
                        ha="center", fontsize=8)
    ax.set_xticks(range(len(labels)), labels)


def fig_port(plt, out, runs):
    fig, ax = plt.subplots(figsize=(6, 3.2))
    phases = [("before", "saldırı öncesi"), ("mitigated", "engel sürerken"),
              ("after", "saldırı sonrası")]
    g = [[[float(r["%s_attacker_legit_flows_per_min" % p])
           for r in pick(runs, "ml-v2", mode=m, al=True)] for p, _n in phases]
         for m in ("flow", "port")]
    _bars(ax, g, [COLOR["ml-v2"], COLOR["none"]], ["akış bazlı engel", "port kapatma"],
          [n for _p, n in phases])
    ax.set_ylabel("meşru akış / dakika")
    ax.set_title("Saldırgan hostun kurban dışına açtığı meşru akışlar (mod başına 12 koşu)")
    ax.set_ylim(0, 58)
    ax.legend(loc="upper right", ncol=2)
    save(plt, fig, out, "overblocking")


def fig_exam(plt, out, exam):
    sc = [("legit_only_y-stream", "5 istemcide\nUDP akışı"), ("legit_only_y-mix", "karışık\nmeşru"),
          ("legit_only_y-ping", "sık ping"), ("legit_only_y-quiet", "sessiz\nistemci"),
          ("ATTACK", "karışık meşru\n+ saldırı")]

    def vals(det, name):
        return [float(r["fp"]) for r in exam if r["detector"] == det and
                (r["scenario"] == name if name != "ATTACK" else int(r["attacks"]) > 0)]
    fig, ax = plt.subplots(figsize=(7, 3.2))
    _bars(ax, [[vals(d, s) for s, _n in sc] for d in ("ml-v1", "ml-v2")],
          [AXIS, COLOR["ml-v2"]], [NAME["ml-v1"], NAME["ml-v2"]], [n for _s, n in sc], 1)
    ax.set_ylabel("yanlış engel / koşu")
    ax.set_title("Bağımsız sınavda yanlış engellenen meşru (kaynak, hedef, protokol) üçlüleri")
    ax.legend(loc="upper right", ncol=2, bbox_to_anchor=(1, 1.02))
    ax.set_ylim(0, 11)
    save(plt, fig, out, "exam_false_blocks")


def fig_models(plt, out, models):
    names = {"rf": "Random Forest (seçilen)", "xgb": "XGBoost", "dt": "Decision Tree", "knn": "KNN",
             "lr": "Logistic Regression", "gnb": "Gaussian NB", "linsvc": "Linear SVM",
             "threshold_flow": "Akış eşiği", "threshold_volume": "Hacim eşiği"}
    rows = sorted(models, key=lambda r: float(r["macro_type_f1"]))
    fig, ax = plt.subplots(figsize=(6.5, 3.3))
    v = [float(r["macro_type_f1"]) for r in rows]
    ax.barh(range(len(rows)), v, .6,
            color=[COLOR["ml-v2"] if r["detector"] == "rf" else "#9dc8f7" for r in rows])
    for i, x in enumerate(v):
        ax.annotate(comma(x, 2), (x, i), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=8,
                    bbox={"fc": "white", "ec": "none", "pad": 1})
    ax.axvline(.75, color=MUTED, lw=1.5, ls=(0, (4, 3)))
    ax.annotate("hedef: 0,75", (.75, 1), xycoords=("data", "axes fraction"), xytext=(3, 2),
                textcoords="offset points", color=MUTED, fontsize=8)
    ax.set_yticks(range(len(rows)), [names[r["detector"]] for r in rows])
    ax.set_xlim(0, 1.05)
    ax.grid(False)
    ax.set_xlabel("saldırı türü bazında F1 ortalaması (çevrimdışı test, tek bölme)")
    save(plt, fig, out, "models")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    res = os.path.join(REPO_DIR, "experiments", "results")
    p.add_argument("--raw", default=os.path.join(REPO_DIR, "data", "raw", "h9"))
    p.add_argument("--results", default=os.path.join(res, "h9"))
    p.add_argument("--models", default=os.path.join(res, "ml", "model_comparison.csv"))
    p.add_argument("--report", metavar="DIR", help="yalnızca rapor şekillerini bu dizine yaz")
    args = p.parse_args(argv)
    out = args.results
    episodes = read_csv(os.path.join(out, "h9_episodes.csv"))
    plt = setup()
    if args.report:
        os.makedirs(args.report, exist_ok=True)
        flood = {d: load_runs(args.raw, "table-flood_test", d, episodes)
                 for d in ("none", "threshold_flow", "ml-v2")}
        syn = {d: load_runs(args.raw, "syn-pulse_test", d, episodes) for d in ("none", "ml-v2")}
        fig_report(plt, args.report, flood, syn, read_csv(os.path.join(out, "exam_runs.csv")))
        return
    fig_detection(plt, out, episodes)
    fig_latency(plt, out, episodes)
    fig_port(plt, out, read_csv(os.path.join(out, "h9_runs.csv")))
    fig_exam(plt, out, read_csv(os.path.join(out, "exam_runs.csv")))
    fig_models(plt, out, read_csv(args.models))
    if not os.path.isdir(args.raw):
        print("ham koşular yok (%s): zaman serileri atlandı" % args.raw)
        return
    for sc, name, title in (("table-flood_test", "recovery_table_flood", "Tablo şişirme"),
                            ("syn-pulse_test", "recovery_syn_pulse", "SYN darbesi"),
                            ("volumetric-udp_v1", "recovery_volumetric", "Volumetrik UDP")):
        data = {d: load_runs(args.raw, sc, d, episodes) for d in ("none", "ml-v2")}
        fig_recovery(plt, out, name, title, data)
        if sc == "table-flood_test":
            data["threshold_flow"] = load_runs(args.raw, sc, "threshold_flow", episodes)
            fig_load(plt, out, data)


if __name__ == "__main__":
    main()
