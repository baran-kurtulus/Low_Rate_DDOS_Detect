#!/usr/bin/env python3
"""H9 deney matrisi: senaryo × dedektör × tekrar (sistem Python'u, root'suz).

    python3 experiments/h9.py --dry-run                 # 7 senaryo × 4 dedektör × 5 tekrar
    python3 experiments/h9.py --resume                  # başarılı koşuları atlar
    python3 experiments/h9.py --detectors ml,none --only '^table-flood test r1$'
    python3 experiments/h9.py --detectors ml --poll-period 1   # T karşılaştırması
    python3 experiments/h9.py --stress --detectors ml --repeats 1   # zorlama deneyi
    python3 experiments/h9.py --detectors ml --al --only 'test-al' --block-mode port
                                                        # port kapatma karşılaştırması
    python3 experiments/h9.py --al                      # saldırganın meşru trafik de ürettiği senaryolar

Çıktı data/raw/h9/ altındadır (eğitim verisi data/raw/ ile karışmaz): koşu başına
bir dizin ve runs.csv. Devam anahtarı (dedektör, engelleme modu, T, süre, bant genişliği, senaryo,
varyant, tekrar). Aynı senaryo ve tekrar her dedektörde aynı trafik tohumunu
kullanır; tohumlar H5 toplamasındakilerden farklıdır. Koşular tekrar tekrar
sıralanır: yarıda kesilen toplama her hücrede benzer sayıda tekrar bırakır.
Özet: .venv/bin/python experiments/mitigation_report.py data/raw/h9/*/ --csv ...
"""

import argparse
import csv
import os
import random
import re
import subprocess
import sys
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "experiments"))
import collect  # noqa: E402
import collect_plan as plan  # noqa: E402
import diverse_plan  # noqa: E402
import final_plan  # noqa: E402
import hard_plan  # noqa: E402
import stress_plan  # noqa: E402

SCENARIOS = tuple((k, "test") for k in plan.VARIANTS) + (
    ("volumetric-udp", "v1"), ("mixed", "v1"), ("legit_only", "v1"))
AL_SCENARIOS = tuple((k, "test" + plan.AL_SUFFIX) for k in plan.VARIANTS)
DETECTORS = ("none", "threshold_volume", "threshold_flow", "ml")
SEED_BASE = 100000      # H5 tohumları 1000-1500 aralığındadır
STRESS_SCENARIOS = tuple(stress_plan.STRESS) + AL_SCENARIOS
STRESS_SEED_BASE = 200000
EXAM_SCENARIOS = tuple(diverse_plan.EXAM)   # model v2 son sınavı
EXAM_SEED_BASE = 300000
HARD_SCENARIOS = tuple(hard_plan.HARD)      # UDP yanıt kontrolünün zor sınavı
HARD_SEED_BASE = 400000
FINAL_SCENARIOS = tuple(final_plan.FINAL)   # model v3b + yanıt kontrolünün son sınavı
FINAL_SEED_BASE = 600000    # v3 toplaması 500000'i kullanır
GATE_SUFFIX = "+gate"
DURATION = 260          # 60 s ısınma + ilk saldırı penceresi + toparlanma
FIELDS = collect.RUNS_FIELDS + ["detector", "block_mode", "poll_period", "duration", "bandwidth_mbit"]
KEY = ("detector", "block_mode", "poll_period", "duration", "bandwidth_mbit", "kind",
       "variant", "repeat")


def build(detectors, repeats, al=False, stress=False, exam=False, hard=False,
          final=False):
    """[(RunSpec, dedektör)]: tekrar içinde karıştırılmış, sabit sırayla."""
    scen = STRESS_SCENARIOS if stress else SCENARIOS + AL_SCENARIOS
    base = STRESS_SEED_BASE if stress else SEED_BASE
    if exam:
        scen, base = EXAM_SCENARIOS, EXAM_SEED_BASE
    if hard:
        scen, base = HARD_SCENARIOS, HARD_SEED_BASE
    if final:
        scen, base = FINAL_SCENARIOS, FINAL_SEED_BASE
    out = []
    for rep in range(1, repeats + 1):
        block = []
        for i, (kind, variant) in enumerate(scen):
            if (kind, variant) in AL_SCENARIOS and not (al or stress):
                continue
            spec = plan.RunSpec(kind, variant, rep, "h9", base + 1000 * rep + 10 * i)
            block += [(spec, d) for d in detectors]
        random.Random(rep).shuffle(block)
        out += block
    return out


def split_gate(detector):
    """"ml-v2+gate" -> ("ml-v2", True): UDP yanıt kontrolü açık."""
    gate = detector.endswith(GATE_SUFFIX)
    return (detector[:-len(GATE_SUFFIX)] if gate else detector), gate


def model_path(detector):
    """"ml-<ad>" -> ml/models/<ad>/model.joblib (saklanan model sürümü); diğerleri None."""
    detector = split_gate(detector)[0]
    if not detector.startswith("ml-"):
        return None
    return os.path.join(REPO_DIR, "ml", "models", detector[3:], "model.joblib")


def run_key(row):
    return tuple(float(row[k]) if k in ("poll_period", "duration", "bandwidth_mbit")
                 else int(row[k]) if k == "repeat" else row[k] for k in KEY)


def done_keys(runs_csv):
    if not os.path.exists(runs_csv):
        return set()
    with open(runs_csv, newline="") as fh:
        return {run_key(r) for r in csv.DictReader(fh) if r["status"] == "ok"}


def main(argv=None, runner=subprocess, sleep=time.sleep):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", default=None, help="varsayılan data/raw/h9 (--stress: h9_stress, --exam: h9_exam)")
    p.add_argument("--stress", action="store_true",
                   help="ana matris yerine zorlama senaryoları (stress_plan.py)")
    p.add_argument("--exam", action="store_true",
                   help="model v2 son sınavı (diverse_plan.EXAM)")
    p.add_argument("--hard", action="store_true",
                   help="UDP yanıt kontrolünün zor sınavı (hard_plan.py)")
    p.add_argument("--final", action="store_true",
                   help="model v3b + UDP yanıt kontrolünün son sınavı (final_plan.py)")
    p.add_argument("--hard-pilot", action="store_true",
                   help="zor sınav altyapısının tek koşuluk denemesi (sınav senaryosu değildir)")
    p.add_argument("--detectors", default=",".join(DETECTORS),
                   help="ml-<ad>: ml/models/<ad>/model.joblib (ör. ml-v1,ml-v2); +gate eki UDP yanıt kontrolünü açar")
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--duration", type=float, default=DURATION)
    p.add_argument("--poll-period", type=float, default=3.0)
    p.add_argument("--bandwidth-mbit", type=float, default=1.0,
                   help="probe istemcisinin sabit hızlı TCP akışı; 0 = kapalı")
    p.add_argument("--block-mode", choices=("flow", "port"), default="flow",
                   help="port: yalnızca over-blocking karşılaştırması için")
    p.add_argument("--al", action="store_true")
    p.add_argument("--only", default=None, help='"<senaryo> <varyant> r<n>" üzerinde regex')
    p.add_argument("--resume", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    args.out = args.out or os.path.join(REPO_DIR, "data", "raw",
                                        "h9_exam" if args.exam else
                                        "h9_hard" if args.hard else
                                        "h9_final" if args.final else
                                        "h9_hard_pilot" if args.hard_pilot else
                                        "h9_stress" if args.stress else "h9")
    if args.exam + args.stress + args.hard + args.hard_pilot + args.final > 1:
        p.error("--exam, --stress, --hard ve --final birlikte kullanılamaz")
    detectors = [d for d in args.detectors.split(",") if d]
    unknown = sorted(d for d in set(detectors) - set(DETECTORS)
                     if not (model_path(d) and os.path.exists(model_path(d))))
    if unknown or not detectors:
        p.error("bilinmeyen dedektör: %s" % ", ".join(unknown))
    if args.poll_period <= 0 or args.repeats < 1 or args.bandwidth_mbit < 0:
        p.error("--poll-period ve --repeats pozitif, --bandwidth-mbit >= 0 olmalı")

    extra = {"block_mode": args.block_mode, "poll_period": args.poll_period, "duration": args.duration,
             "bandwidth_mbit": args.bandwidth_mbit}
    runs_csv = os.path.join(args.out, "runs.csv")
    runs = build(detectors, args.repeats, args.al, args.stress, args.exam, args.hard, args.final)
    if args.hard_pilot:
        runs = [(plan.RunSpec(k, v, 1, "pilot", 999), d) for k, v in hard_plan.PILOT
                for d in detectors]
    if args.only:
        rx = re.compile(args.only)
        runs = [r for r in runs if rx.search(collect.spec_label(r[0]))]
    if args.resume:
        done = done_keys(runs_csv)
        runs = [(s, d) for s, d in runs
                if run_key(dict(s._asdict(), detector=d, **extra)) not in done]
    for s, d in runs:
        print("  %-17s %s seed_base=%d" % (d, collect.spec_label(s), s.seed_base))
    print("%d koşu, tahmini %.1f saat"
          % (len(runs), len(runs) * (args.duration + collect.OVERHEAD_S) / 3600.0))
    if args.dry_run:
        return 0

    bad = 0
    for i, (spec, det) in enumerate(runs):
        collect._log("koşu %d/%d: %s %s" % (i + 1, len(runs), det, collect.spec_label(spec)))
        prefix = "h9_%s%s_T%g_" % (det, "_port" if args.block_mode == "port" else "",
                                   args.poll_period)
        try:
            row = collect.run_one(spec, args.out, runner=runner, sleep=sleep,
                                  duration_override=args.duration, prefix=prefix,
                                  detector=split_gate(det)[0].split("-")[0], model=model_path(det),
                                  poll_period=args.poll_period, block_mode=args.block_mode,
                                  reply_gate=split_gate(det)[1],
                                  bandwidth_mbit=args.bandwidth_mbit)
        except Exception as exc:   # saatler süren toplama tek hatada durmamalı
            collect._log("koşu hatası: %r" % exc)
            runner.run(collect.MN_CLEAN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            row = dict(spec._asdict(), run_id="", status="error")
        row = dict(row, detector=det, **extra)
        collect._append_run(runs_csv, row, FIELDS)
        collect._log("-> %s %s" % (row["run_id"], row["status"]))
        bad += row["status"] != "ok"
    collect._log("bitti: %d/%d ok" % (len(runs) - bad, len(runs)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
