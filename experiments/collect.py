#!/usr/bin/env python3
"""H5 gözetimsiz veri toplama sürücüsü (sistem Python'u, root'suz).

    python3 experiments/collect.py              # 52 koşunun tamamı (~11 saat)
    python3 experiments/collect.py --resume     # başarılı koşuları atla
    python3 experiments/collect.py --dry-run    # planı ve tahmini süreyi göster
    python3 experiments/collect.py --only '^syn-pulse'   # "<kind> <variant> r<n>" üzerinde regex
    python3 experiments/collect.py --plan v3    # model v3 ek toplaması -> data/raw/v3/
    python3 experiments/collect.py --pilot      # kısa karışık deneme (data/raw/pilot/)

Her koşu: sudo mn -c -> Ryu (stats_collector) başlat -> run_scenario.py (sudo)
-> Ryu'yu SIGINT ile durdur -> runs.csv'ye satır. Hatalı koşu loglanır, sürücü
devam eder. Root komutları sudoers'ın izin verdiği mutlak yollarla çağrılır.
Mininet hostları PID ad alanını paylaştığı için burada `pkill -f` kullanılmaz;
süreçler PID ile durdurulur. Tekrarlı dedektör deneyleri için: experiments/h9.py.
"""

import argparse
import csv
import os
import re
import signal
import subprocess
import sys
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "experiments"))
import collect_plan as plan  # noqa: E402

RYU_MANAGER = os.path.join(REPO_DIR, ".venv", "bin", "ryu-manager")
COLLECTOR_APP = os.path.join(REPO_DIR, "controller", "stats_collector.py")
IPS_APP = os.path.join(REPO_DIR, "controller", "sdn_ips_controller.py")
DETECTORS = ("ml", "threshold_volume", "threshold_flow", "none")
RUN_SCENARIO = os.path.join(REPO_DIR, "experiments", "run_scenario.py")
MN_CLEAN = ["sudo", "-n", "/usr/bin/mn", "-c"]
SUDO_PY = ["sudo", "-n", "/usr/bin/python3"]

RYU_STARTUP_S = 5
RYU_STOP_TIMEOUT_S = 10
SCENARIO_GRACE_S = 180
OVERHEAD_S = 45           # mn -c, Ryu açılış, net kur/kapat (tahmin)
PILOT_DURATION = 260
PILOT_SPEC = plan.RunSpec("mixed", "v1", 1, "pilot", 999)

RUNS_FIELDS = ["run_id", "kind", "variant", "repeat", "split", "seed_base",
               "start_ts", "end_ts", "status", "flow_limit",
               "controller_rate_limit", "git_commit"]


def _log(msg):
    print("[collect] %s %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def make_run_id(spec, ts):
    return "%s_%s_r%d_%d" % (spec.kind.replace("-", "_"), spec.variant,
                             spec.repeat, int(ts))


def spec_label(spec):
    return "%s %s r%d" % (spec.kind, spec.variant, spec.repeat)


def done_keys(runs_csv):
    if not os.path.exists(runs_csv):
        return set()
    with open(runs_csv, newline="") as fh:
        return {(r["kind"], r["variant"], int(r["repeat"]))
                for r in csv.DictReader(fh) if r["status"] == "ok"}


def _git_commit():
    try:
        return subprocess.run(["git", "-C", REPO_DIR, "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def _append_run(runs_csv, row, fields=None):
    new = not os.path.exists(runs_csv)
    os.makedirs(os.path.dirname(runs_csv), exist_ok=True)
    with open(runs_csv, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields or RUNS_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def _write_scenario(path, sc):
    import yaml
    with open(path, "w") as fh:
        yaml.safe_dump(sc, fh, sort_keys=False, allow_unicode=True)


def _signal(proc, fn, name):
    """Sinyal gönderir; izin yoksa (sudo ile başlayan root süreci) loglar."""
    try:
        fn()
        return True
    except OSError as exc:
        _log("%s'e sinyal gönderilemedi (%s); temizliği mn -c yapacak" % (name, exc))
        return False


def _stop(proc, sig, timeout, name):
    if proc.poll() is not None:
        return
    if sig == signal.SIGTERM:
        sent = _signal(proc, proc.terminate, name)
    else:
        sent = _signal(proc, lambda: proc.send_signal(sig), name)
    if not sent:
        return
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _log("%s kapanmadı, öldürülüyor" % name)
        if _signal(proc, proc.kill, name):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def run_one(spec, out_root, runner=subprocess, sleep=time.sleep, now=time.time,
            duration_override=None, prefix="", detector=None, poll_period=None,
            bandwidth_mbit=0, block_mode=None, model=None, reply_gate=None):
    sc = plan.scenario_dict(spec.kind, spec.variant)
    if bandwidth_mbit:
        sc["probe"]["bandwidth_mbit"] = bandwidth_mbit
    run_id = prefix + make_run_id(spec, now())
    out_dir = os.path.join(out_root, run_id)
    duration = duration_override or sc["duration"]
    row = {"run_id": run_id, "kind": spec.kind, "variant": spec.variant,
           "repeat": spec.repeat, "split": spec.split, "seed_base": spec.seed_base,
           "start_ts": "%.3f" % now(), "end_ts": "", "status": "failed",
           "flow_limit": sc["flow_limit"],
           "controller_rate_limit": sc["controller_rate_limit"],
           "git_commit": _git_commit()}

    runner.run(MN_CLEAN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.makedirs(out_dir, exist_ok=True)
    scenario_path = os.path.join(out_dir, "scenario.yaml")
    _write_scenario(scenario_path, sc)

    env = dict(os.environ, LOWRATE_RUN_ID=run_id, LOWRATE_OUT_DIR=out_dir,
               LOWRATE_FLOW_LIMIT=str(sc["flow_limit"]))
    app = COLLECTOR_APP
    if detector is not None:   # H8: canlı tespit ve engelleme
        env["LOWRATE_DETECTOR"] = detector
        if model is not None:
            env["LOWRATE_MODEL"] = model
        app = IPS_APP
    if poll_period is not None:
        env["LOWRATE_POLL_PERIOD"] = "%g" % poll_period
    if block_mode is not None:
        env["LOWRATE_BLOCK_MODE"] = block_mode
    if reply_gate is not None:
        env["LOWRATE_REPLY_GATE"] = "1" if reply_gate else "0"
    with open(os.path.join(out_dir, "ryu.log"), "w") as ryu_log, \
            open(os.path.join(out_dir, "run.log"), "w") as run_log:
        ryu = runner.Popen([RYU_MANAGER, app], env=env, cwd=REPO_DIR,
                           stdout=ryu_log, stderr=subprocess.STDOUT)
        try:
            sleep(RYU_STARTUP_S)
            if ryu.poll() is not None:
                _log("Ryu başlamadı (%s)" % run_id)
                return row
            cmd = SUDO_PY + [RUN_SCENARIO, "--scenario", scenario_path,
                             "--run-id", run_id, "--seed-base", str(spec.seed_base),
                             "--attack-log", os.path.join(out_dir, "attack_log.csv"),
                             "--results-dir", out_dir]
            if duration_override:
                cmd += ["--duration", "%g" % duration_override]
            scen = runner.Popen(cmd, cwd=REPO_DIR, stdout=run_log,
                                stderr=subprocess.STDOUT)
            try:
                rc = scen.wait(timeout=duration + SCENARIO_GRACE_S)
            except subprocess.TimeoutExpired:
                _log("zaman aşımı: %s" % run_id)
                _stop(scen, signal.SIGTERM, 15, "run_scenario")
                runner.run(MN_CLEAN, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
                row["status"] = "timeout"
                return row
            raw = os.path.join(out_dir, "raw_flows.csv.gz")
            ryu_alive = ryu.poll() is None
            if not ryu_alive:
                _log("Ryu koşu sırasında kapandı (%s); veri eksik" % run_id)
            if (rc == 0 and ryu_alive and os.path.exists(raw)
                    and os.path.getsize(raw) > 0):
                row["status"] = "ok"
            else:
                _log("başarısız: %s (çıkış=%s)" % (run_id, rc))
            return row
        finally:
            _stop(ryu, signal.SIGINT, RYU_STOP_TIMEOUT_S, "ryu-manager")
            row["end_ts"] = "%.3f" % now()


def run_plan(specs, out_root, runner=subprocess, sleep=time.sleep, pilot=False,
             detector=None):
    root = os.path.join(out_root, "pilot") if pilot else out_root
    runs_csv = os.path.join(root, "runs.csv")
    rows = []
    for i, spec in enumerate(specs):
        _log("koşu %d/%d: %s (%s)" % (i + 1, len(specs), spec_label(spec), spec.split))
        try:
            row = run_one(spec, root, runner=runner, sleep=sleep,
                          duration_override=PILOT_DURATION if pilot else None,
                          prefix="pilot_" if pilot else "", detector=detector)
        except Exception as exc:  # 6,5 saatlik koşu tek hatada durmamalı
            _log("koşu hatası (%s): %r" % (spec_label(spec), exc))
            runner.run(MN_CLEAN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            row = {"run_id": "", "kind": spec.kind, "variant": spec.variant,
                   "repeat": spec.repeat, "split": spec.split,
                   "seed_base": spec.seed_base, "status": "error",
                   "git_commit": _git_commit()}
        _append_run(runs_csv, row)
        _log("-> %s %s" % (row["run_id"], row["status"]))
        rows.append(row)
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", default=os.path.join(REPO_DIR, "data", "raw"))
    p.add_argument("--plan", choices=("h5", "v3"), default="h5",
                   help="v3: model v3 ek toplaması (v3_plan.py), varsayılan çıktı data/raw/v3")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--only", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--pilot", action="store_true",
                   help="kısa koşu (%d s); --only verilirse eşleşen plan koşuları" % PILOT_DURATION)
    p.add_argument("--detector", choices=DETECTORS, default=None,
                   help="verilirse Ryu uygulaması sdn_ips_controller (canlı engelleme)")
    args = p.parse_args(argv)
    if args.plan == "v3" and args.out == p.get_default("out"):
        args.out = os.path.join(args.out, "v3")

    if (args.detector and not args.pilot and args.plan == "v3") or (
            args.detector and not args.pilot
            and os.path.realpath(args.out) == os.path.realpath(p.get_default("out"))):
        p.error("--detector ile koşular eğitim verisine (data/raw) yazılamaz; "
                "experiments/h9.py kullanın ya da --out verin")
    if args.pilot and not args.only:
        specs = [PILOT_SPEC]
    else:
        specs = plan.build_v3_runs() if args.plan == "v3" else plan.build_runs()
        if args.resume and not args.pilot:
            done = done_keys(os.path.join(args.out, "runs.csv"))
            specs = [s for s in specs if (s.kind, s.variant, s.repeat) not in done]
        if args.only:
            rx = re.compile(args.only)
            specs = [s for s in specs if rx.search(spec_label(s))]
    per_run = (PILOT_DURATION if args.pilot else plan.RUN_DURATION) + OVERHEAD_S

    for s in specs:
        print("  %s [%s] seed_base=%d" % (spec_label(s), s.split, s.seed_base))
    print("%d koşu, tahmini %.1f saat" % (len(specs), len(specs) * per_run / 3600.0))
    if args.dry_run or not specs:
        return 0
    rows = run_plan(specs, args.out, pilot=args.pilot, detector=args.detector)
    bad = [r["run_id"] for r in rows if r["status"] != "ok"]
    _log("bitti: %d/%d ok%s" % (len(rows) - len(bad), len(rows),
                                (", başarısız: " + ", ".join(bad)) if bad else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
