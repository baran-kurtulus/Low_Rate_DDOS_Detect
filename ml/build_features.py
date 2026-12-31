#!/usr/bin/env python3
"""Ham kayıttan öznitelikleri yeniden üretir (çevrimdışı yeniden oynatma).

    python ml/build_features.py data/raw/<run_id> [--out PATH] [--check] [--flow-limit N]

Ham dosyalardaki olaylar `seq` sırasıyla controller/features.FeatureExtractor'a
canlı toplayıcıyla aynı çağrı sırasıyla verilir. --check canlı yazılan
features_live.csv.gz ile karşılaştırır; fark varsa çıkış kodu 1.
"""

import argparse
import json
import os
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "controller"))
import raw_schema as rs  # noqa: E402
from collector_core import LIVE_FIELDS  # noqa: E402
from features import FeatureExtractor  # noqa: E402

DEFAULT_FLOW_LIMIT = 1000
# IPS kontrolcüsünün koşu dizinine yazdığı yapılandırma; varsa oynatma, canlı
# taraf gibi silme nedenli FlowRemoved'ları öznitelikten çıkarır.
IPS_CONFIG = rs.IPS_CONFIG
POLL_PERIOD = 3.0
MAX_DIFFS = 20


def _events(run_dir):
    """seq -> olay. Olay: ("loc", args) | ("poll", ts, dpid, flows, switch) |
    ("removed", ts, dpid, flow, reason)."""
    events = {}
    for row in rs.read_rows(os.path.join(run_dir, rs.RAW_LOCATIONS)):
        seq, ts, ip, dpid, port = rs.parse_location_row(row)
        events[seq] = ("loc", ts, ip, dpid, port)
    polls = {}
    for row in rs.read_rows(os.path.join(run_dir, rs.RAW_SWITCH)):
        seq, ts, _poll_id, dpid, rec = rs.parse_switch_row(row)
        polls[seq] = [ts, dpid, [], rec]
    for row in rs.read_rows(os.path.join(run_dir, rs.RAW_FLOWS)):
        seq, ts, _poll_id, dpid, source, reason, rec = rs.parse_flow_row(row)
        if source == "removed":
            events[seq] = ("removed", ts, dpid, rec, reason)
        elif seq in polls:
            polls[seq][2].append(rec)
        # anahtarlayıcı satırı yarım kalmış poll (flush kesildi): atlanır
    for seq, (ts, dpid, flows, rec) in polls.items():
        events[seq] = ("poll", ts, dpid, flows, rec)
    return events


def is_ips_run(run_dir):
    return os.path.exists(os.path.join(run_dir, IPS_CONFIG))


def poll_period_of(run_dir):
    """IPS koşusunun kayıtlı sorgu periyodu; kayıt yoksa 3 s (H5 toplaması)."""
    path = os.path.join(run_dir, IPS_CONFIG)
    if not os.path.exists(path):
        return POLL_PERIOD
    with open(path) as fh:
        return float(json.load(fh).get("poll_period", POLL_PERIOD))


def replay(run_dir, run_id, flow_limit, poll_period=None,
           return_extractor=False):
    if poll_period is None:
        poll_period = poll_period_of(run_dir)
    fx = FeatureExtractor(flow_limit, poll_period, run_id=run_id,
                          ignore_deleted=is_ips_run(run_dir))
    rows = []
    events = _events(run_dir)
    for seq in sorted(events):
        ev = events[seq]
        if ev[0] == "loc":
            fx.on_location(*ev[1:])
        elif ev[0] == "poll":
            rows.extend(fx.on_poll(*ev[1:]))
        else:
            r = fx.on_flow_removed(*ev[1:])
            if r is not None:
                rows.append(r)
    if return_extractor:
        return rows, fx
    return rows


def _norm(v):
    return "" if v is None else v


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def compare(live, replayed, tol=1e-9):
    """Fark açıklamaları listesi; boşsa eşit."""
    if len(live) != len(replayed):
        return ["satır sayısı farklı: canlı=%d oynatma=%d" % (len(live), len(replayed))]
    diffs = []
    for i, (a, b) in enumerate(zip(live, replayed)):
        for col in sorted(set(a) | set(b)):
            x, y = _norm(a.get(col)), _norm(b.get(col))
            nx, ny = _num(x), _num(y)
            if nx is not None and ny is not None:
                same = abs(nx - ny) <= tol * max(1.0, abs(nx), abs(ny))
            else:
                same = str(x) == str(y)
            if not same:
                diffs.append("satır %d sütun %s: canlı=%s oynatma=%s" % (i, col, x, y))
                if len(diffs) >= MAX_DIFFS:
                    return diffs
    return diffs


def compare_frames(live, replayed, tol=1e-9):
    """compare() ile aynı anlam, pandas DataFrame üzerinde (büyük koşularda
    dict listesinden çok daha az bellek). Boş hücre = NaN = None."""
    import numpy as np
    import pandas as pd
    if len(live) != len(replayed):
        return ["satır sayısı farklı: canlı=%d oynatma=%d" % (len(live), len(replayed))]
    live = live.reset_index(drop=True)
    replayed = replayed.reset_index(drop=True)
    diffs = []
    for col in sorted(set(live.columns) | set(replayed.columns)):
        if col not in live.columns or col not in replayed.columns:
            diffs.append("sütun %s yalnızca bir tarafta" % col)
            continue
        a, b = live[col], replayed[col]
        an = pd.to_numeric(a, errors="coerce")
        bn = pd.to_numeric(b, errors="coerce")
        num = an.notna() & bn.notna()
        close = np.isclose(an.to_numpy(dtype=float), bn.to_numpy(dtype=float),
                           rtol=tol, atol=tol)
        bad_num = num.to_numpy() & ~close
        sa = a.where(a.notna(), "").astype(str)
        sb = b.where(b.notna(), "").astype(str)
        bad_str = (~num).to_numpy() & (sa != sb).to_numpy()
        for i in np.flatnonzero(bad_num | bad_str):
            diffs.append("satır %d sütun %s: canlı=%s oynatma=%s" % (i, col, a[i], b[i]))
            if len(diffs) >= MAX_DIFFS:
                return diffs
    return diffs


def _flow_limit_from_scenario(run_dir):
    path = os.path.join(run_dir, "scenario.yaml")
    if not os.path.exists(path):
        return DEFAULT_FLOW_LIMIT
    import yaml
    with open(path) as fh:
        return int((yaml.safe_load(fh) or {}).get("flow_limit", DEFAULT_FLOW_LIMIT))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dir")
    p.add_argument("--out", default=None)
    p.add_argument("--check", action="store_true")
    p.add_argument("--flow-limit", type=int, default=None)
    args = p.parse_args(argv)

    run_dir = args.run_dir.rstrip("/")
    run_id = os.path.basename(run_dir)
    flow_limit = args.flow_limit or _flow_limit_from_scenario(run_dir)
    out = args.out or os.path.join(REPO_DIR, "data", "processed",
                                   "%s_features.csv.gz" % run_id)
    rows = replay(run_dir, run_id, flow_limit)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    rs.append_rows(out, LIVE_FIELDS, rows)
    print("%s: %d satır -> %s" % (run_id, len(rows), out))

    if args.check:
        live = rs.read_rows(os.path.join(run_dir, rs.FEATURES_LIVE))
        diffs = compare(live, rows)
        if diffs:
            print("UYUŞMAZLIK (%d+ fark):" % len(diffs))
            for d in diffs:
                print("  " + d)
            return 1
        print("kontrol: canlı = oynatma (%d satır)" % len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
