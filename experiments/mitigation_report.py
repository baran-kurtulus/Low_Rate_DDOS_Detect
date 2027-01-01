#!/usr/bin/env python3
"""Canlı koşu özeti: attack_log.csv + mitigation_log.csv -> saldırı başına
engellendi mi, gecikme (saldırı başlangıcı -> DROP), yanlış engellemeler.

    .venv/bin/python experiments/mitigation_report.py data/raw/<koşu_dizini> [...]

Tanımlar çevrimdışı değerlendirmeyle (ml/evaluate.py) aynıdır: SYN darbeleri
merge_episodes ile tek saldırı sayılır; saldırı, saldırgandan hedefe saldırı
protokolündeki ilk `block` olayıyla [start, end + 14 s] içinde engellenmiş
sayılır. Hedef sütunu olmayan eski günlüklerde (H8 öncesi duman testleri) olay
her hedefe sayılır. Saldırı başladığında önceki pencereden kalan engel hâlâ açıksa
(block/renew sonrası unblock yok) gecikme 0'dır. Kurban/sunucu ve saldırgan
dışındaki kaynakların `block` olayları yanlış engellemedir. Reddedilen DROP
(`drop_rejected`) engel sayılmaz; gecikme kabul edilen denemeye (`drop_retry`)
kadar ölçülür. Saldırganın kurban dışındaki hosta giden meşru akışına konan
engel ayrı sayılır: yan etki. Saldırgandan kurbana başka protokoldeki engel (ör.
yavaş UDP yanıtlarına dönen ICMP) saldırının parçasıdır: related_blocks; eğitimde
de label -1 ile dışarıda bırakılır, F1'e girmez.

--csv PREFIX üç dosya yazar: PREFIX_episodes.csv (saldırı başına), PREFIX_runs.csv
(koşu başına; yanlış engeller, canlı F1, probe evreleri), PREFIX_summary.csv
(dedektör × senaryo: ortalama ve standart sapma). Canlı F1'in birimi koşudaki
(kaynak, hedef, protokol) üçlüsüdür; satır F1'i ile karşılaştırılamaz. Saldırı da
engel de olmayan koşuda F1 tanımsızdır (boş).
"""

import argparse
import csv
import json
import os
import statistics
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("experiments", "ml", "controller", "traffic", "topology"):
    sys.path.insert(0, os.path.join(REPO_DIR, sub))

import attack_log  # noqa: E402
import probe_metrics  # noqa: E402
import raw_schema as rs  # noqa: E402
import roles  # noqa: E402
from evaluate import merge_episodes  # noqa: E402
from label import ATTACK_PROTO, LABEL_MARGIN_S  # noqa: E402

TARGET_LATENCY_S = 10.0    # başarı ölçütü
OPEN_EVENTS = ("block", "renew", "drop_retry")


def read_events(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            if r["event"] in OPEN_EVENTS + ("unblock", "drop_rejected"):
                out.append({"ts": float(r["ts"]), "event": r["event"],
                            "ipv4_src": r["ipv4_src"], "ipv4_dst": r.get("ipv4_dst") or None,
                            "ip_proto": int(r["ip_proto"])})
    return sorted(out, key=lambda e: e["ts"])


def read_alerts(path):
    """UDP yanıt kontrolünün alarmları (ips_core.ReplyGate); engel değildir."""
    if not os.path.exists(path):
        return []
    with open(path, newline="") as fh:
        return [{"ts": float(r["ts"]), "ipv4_src": r["ipv4_src"], "ipv4_dst": r["ipv4_dst"],
                 "ip_proto": int(r["ip_proto"])}
                for r in csv.DictReader(fh) if r["event"] == "alert"]


def mark_outcomes(episodes, alerts, margin=LABEL_MARGIN_S):
    """outcome: blocked | alert (yalnızca alarm) | missed. F1'de alarm kaçırma sayılır."""
    for e in episodes:
        end = (e["end_ts"] if e["end_ts"] is not None else float("inf")) + margin
        hit = any((a["ipv4_src"], a["ipv4_dst"], a["ip_proto"])
                  == (e["attacker_ip"], e["target_ip"], e["ip_proto"])
                  and e["start_ts"] <= a["ts"] <= end for a in alerts)
        e["outcome"] = "blocked" if e["blocked"] else "alert" if hit else "missed"


def legit_keys(run_dir):
    """Koşuda görülen meşru (kaynak, hedef, protokol) üçlüleri; yanlış engel
    oranının paydası. Saldırgandan kurbana giden her şey dışarıdadır."""
    out = set()
    for r in rs.read_rows(os.path.join(run_dir, rs.FEATURES_LIVE)):
        src, dst = r["ipv4_src"], r["ipv4_dst"]
        if src not in roles.WHITELIST_IPS and not (src in roles.ATTACKER_IPS
                                                   and dst == roles.VICTIM_IP):
            out.add((src, dst, int(r["ip_proto"])))
    return out


def _accepted(events):
    """Tek anahtarın olayları: hemen ardından reddedilen kurulumlar çıkarılır."""
    out = []
    for e in events:
        if e["event"] == "drop_rejected":
            if out and out[-1]["event"] in OPEN_EVENTS:
                out.pop()
        else:
            out.append(e)
    return out


def _open_at(events, t):
    """t anında engel açık mı (son olay block/renew ve t'den önce)."""
    state = False
    for e in events:
        if e["ts"] >= t:
            break
        state = e["event"] in OPEN_EVENTS
    return state


def summarize(attack_log_path, mitigation_log_path, attacker_ips, whitelist,
              margin=LABEL_MARGIN_S, block_mode="flow"):
    events = read_events(mitigation_log_path)
    by_key = {}
    for e in events:
        by_key.setdefault((e["ipv4_src"], e["ipv4_dst"], e["ip_proto"]), []).append(e)
    raw = attack_log.read_episodes(attack_log_path)
    target = {(e["attacker_ip"], e["attack_type"], e["start_ts"]): e.get("target_ip")
              for e in raw}
    episodes = []
    for ep in merge_episodes(raw, margin):
        dst = target.get((ep["attacker_ip"], ep["attack_type"], ep["start_ts"]))
        proto = ATTACK_PROTO[ep["attack_type"]]
        evs = (by_key.get((ep["attacker_ip"], dst, proto), [])
               + by_key.get((ep["attacker_ip"], None, proto), []))
        if block_mode == "port":   # port kapalıysa kaynağın her saldırısı kesilir
            evs = [e for e in events if e["ipv4_src"] == ep["attacker_ip"]]
        evs = _accepted(sorted(evs, key=lambda e: e["ts"]))
        end = ep["end_ts"] if ep["end_ts"] is not None else float("inf")
        latency = None
        if _open_at(evs, ep["start_ts"]):
            latency = 0.0
        else:
            for e in evs:
                if (e["event"] in ("block", "drop_retry") and ep["start_ts"] <= e["ts"] <= end + margin):
                    latency = e["ts"] - ep["start_ts"]
                    break
        episodes.append({"attack_type": ep["attack_type"],
                         "attacker_ip": ep["attacker_ip"], "target_ip": dst,
                         "ip_proto": proto, "start_ts": ep["start_ts"],
                         "end_ts": ep["end_ts"],
                         "n_parts": ep["n_parts"], "blocked": latency is not None,
                         "latency_s": latency})
    skip = set(attacker_ips) | set(whitelist)
    false_blocks = [{"ts": e["ts"], "ipv4_src": e["ipv4_src"], "ipv4_dst": e["ipv4_dst"],
                     "ip_proto": e["ip_proto"]}
                    for e in events if e["event"] == "block" and e["ipv4_src"] not in skip]
    return episodes, false_blocks


def side_blocks(events, episodes, attacker_ips, victim_ip=roles.VICTIM_IP):
    """(yan etki, saldırıyla ilgili): saldırganın saldırı üçlüsü dışındaki engelleri,
    hedefi kurban olmayanlar ve olanlar."""
    attacks = {(e["attacker_ip"], e["target_ip"], e["ip_proto"]) for e in episodes}
    other = [e for e in events if e["event"] == "block" and e["ipv4_src"] in attacker_ips
             and e["ipv4_dst"] is not None
             and (e["ipv4_src"], e["ipv4_dst"], e["ip_proto"]) not in attacks]
    return ([e for e in other if e["ipv4_dst"] != victim_ip],
            [e for e in other if e["ipv4_dst"] == victim_ip])


def live_scores(episodes, false_blocks, side):
    """Koşudaki (kaynak, hedef, protokol) üçlüleri üzerinden (tp, fp, fn, f1)."""
    def key(e):
        return e["ipv4_src"], e["ipv4_dst"], e["ip_proto"]
    attacks = {}
    for e in episodes:
        k = (e["attacker_ip"], e["target_ip"], e["ip_proto"])
        attacks[k] = attacks.get(k, False) or e["blocked"]
    tp = sum(attacks.values())
    fn = len(attacks) - tp
    fp = len({key(e) for e in false_blocks} | {key(e) for e in side})
    total = 2 * tp + fp + fn
    return tp, fp, fn, (2.0 * tp / total if total else None)


def detector_label(cfg):
    """Saklanan model sürümü (ml/models/<ad>/model.joblib) "ml-<ad>" olarak ayrılır."""
    det = cfg.get("detector", "")
    folder = os.path.basename(os.path.dirname(cfg.get("model") or ""))
    name = "%s-%s" % (det, folder) if det == "ml" and folder not in ("", "models") else det
    return name + "+gate" if cfg.get("reply_gate") else name


def analyze_run(run_dir):
    """(koşu satırı, saldırı satırları, yanlış engeller, yan etkiler)"""
    run_id = os.path.basename(os.path.normpath(run_dir))
    cfg, sc = {}, {}
    if os.path.exists(os.path.join(run_dir, rs.IPS_CONFIG)):
        with open(os.path.join(run_dir, rs.IPS_CONFIG)) as fh:
            cfg = json.load(fh)
    if os.path.exists(os.path.join(run_dir, "scenario.yaml")):
        import yaml
        with open(os.path.join(run_dir, "scenario.yaml")) as fh:
            sc = yaml.safe_load(fh) or {}
    a = os.path.join(run_dir, "attack_log.csv")
    m = os.path.join(run_dir, "mitigation_log.csv")
    if not os.path.exists(a) and any(x.get("start", 0) < 60.5 for x in sc.get("attacks", [])):
        print("UYARI %s: senaryoda saldırı var ama attack_log.csv yok" % run_id)
    if os.path.exists(a):
        eps, fb = summarize(a, m, roles.ATTACKER_IPS, roles.WHITELIST_IPS,
                            block_mode=cfg.get("block_mode", "flow"))
    else:   # yalnızca meşru trafik
        eps = []
        skip = roles.ATTACKER_IPS | roles.WHITELIST_IPS
        fb = [e for e in read_events(m) if e["event"] == "block" and e["ipv4_src"] not in skip]
    events = read_events(m)
    side, related = side_blocks(events, eps, roles.ATTACKER_IPS)
    tp, fp, fn, f1 = live_scores(eps, fb, side)
    alerts = read_alerts(m)
    mark_outcomes(eps, alerts)
    legit = legit_keys(run_dir)
    wrong = {(e["ipv4_src"], e["ipv4_dst"], e["ip_proto"]) for e in fb + side}
    warned = {(a["ipv4_src"], a["ipv4_dst"], a["ip_proto"]) for a in alerts}
    head = {"run_id": run_id, "scenario": sc.get("name", ""),
            "detector": detector_label(cfg), "block_mode": cfg.get("block_mode", "flow"),
            "poll_period": cfg.get("poll_period", 3.0)}
    row = dict(head, attacks=len(eps), blocked=sum(e["blocked"] for e in eps),
               blocked_in_target=_in_target(eps), false_blocks=len(fb), false_block_keys=len({(e["ipv4_src"], e["ipv4_dst"],
                                                           e["ip_proto"]) for e in fb}),
               side_blocks=len(side), related_blocks=len(related), drop_rejected=sum(e["event"] == "drop_rejected"
                                                        for e in events),
               tp=tp, fp=fp, fn=fn, live_f1=f1,
               alert_only=sum(e["outcome"] == "alert" for e in eps),
               missed=sum(e["outcome"] == "missed" for e in eps),
               legit_keys=len(legit | wrong), legit_blocked=len(wrong),
               legit_udp_keys=sum(k[2] == 17 for k in legit | wrong),
               legit_udp_blocked=sum(k[2] == 17 for k in wrong),
               legit_alerted=len(warned & legit))
    # Ölçüm akışları (TCP, ICMP) engellendiyse probe değerleri saldırı etkisi değildir.
    pr = sc.get("probe")
    row["probe_blocked"] = int(bool(pr) and any(
        e["ipv4_src"] == roles.HOSTS[pr["client"]]["ip"]
        and e["ipv4_dst"] == roles.HOSTS[pr["target"]]["ip"] and e["ip_proto"] in (1, 6)
        for e in fb))
    row.update(_load_stats(run_dir))
    if eps:
        first = min(eps, key=lambda e: e["start_ts"])
        block = (None if first["latency_s"] is None else first["start_ts"] + first["latency_s"])
        end = max(e["end_ts"] or float("inf") for e in eps)
        for ph, vals in probe_metrics.summarize(run_dir, first["start_ts"], block, end).items():
            row.update({"%s_%s" % (ph, k): v for k, v in vals.items()})
        if (sc.get("legit") or {}).get("attacker_clients"):
            row.update(attacker_legit_flows(run_dir, first["start_ts"], block, end))
    return row, [dict(head, **e) for e in eps], fb, side


def attacker_legit_flows(run_dir, start, block, end):
    """Over-blocking ölçütü: saldırgan hostların kurban dışına dakikada açtığı
    farklı IPv4 akış sayısı, evre başına (yalnızca "-al" senaryoları)."""
    seen, t0, t1 = {}, None, None
    for r in rs.read_rows(os.path.join(run_dir, rs.RAW_FLOWS)):
        ts = float(r["ts"])
        t0, t1 = ts if t0 is None else min(t0, ts), ts if t1 is None else max(t1, ts)
        if (r["ipv4_src"] in roles.ATTACKER_IPS and r["ipv4_dst"] != roles.VICTIM_IP
                and r["priority"] == "10" and r["source"] == "stats"
                and int(r["dpid"]) == roles.HOSTS[roles.IP_TO_HOST[r["ipv4_src"]]]["dpid"]):
            ph = probe_metrics.phase(ts, start, block, end)
            seen.setdefault(ph, set()).add((r["ipv4_src"], r["ipv4_dst"], r["ip_proto"],
                                            r["l4_src"], r["l4_dst"]))
    if t0 is None:
        return {}
    cut = end if block is None else block
    length = {"before": start - t0, "attack": cut - start,
              "mitigated": 0 if block is None else end - block, "after": t1 - end}
    return {"%s_attacker_legit_flows_per_min" % ph: len(seen.get(ph, ())) * 60.0 / sec
            for ph, sec in length.items() if sec > 0}


def _load_stats(run_dir):
    def col(rows, name):
        return [float(r[name]) for r in rows if r.get(name) not in (None, "")]
    load = rs.read_rows(os.path.join(run_dir, rs.CONTROLLER_LOAD))
    sw = rs.read_rows(os.path.join(run_dir, rs.RAW_SWITCH))
    cpu, rss, inf, fl = (col(load, "cpu_percent"), col(load, "rss_mb"), col(load, "infer_ms"),
                         col(sw, "flow_count"))
    return {"cpu_mean": statistics.mean(cpu) if cpu else None,
            "rss_max_mb": max(rss) if rss else None,
            "infer_ms_mean": statistics.mean(inf) if inf else None,
            "infer_ms_max": max(inf) if inf else None,
            "max_table_flows": max(fl) if fl else None}


def _in_target(eps):
    return sum(e["latency_s"] is not None and e["latency_s"] < TARGET_LATENCY_S for e in eps)


def aggregate(run_rows, episode_rows):
    """Dedektör × engelleme modu × T × senaryo: ortalama ve standart sapma (n >= 2)."""
    groups = {}
    for r in run_rows:
        k = (r["detector"], r.get("block_mode", "flow"), r["poll_period"], r["scenario"])
        groups.setdefault(k, ([], []))[0].append(r)
    for e in episode_rows:
        groups[(e["detector"], e.get("block_mode", "flow"), e["poll_period"],
                e["scenario"])][1].append(e)
    skip = {"run_id", "scenario", "detector", "block_mode", "poll_period", "attacks", "blocked",
            "blocked_in_target"}
    metrics = []
    for r in run_rows:
        metrics += [c for c in r if c not in skip and c not in metrics]
    out = []
    for k, (runs, eps) in sorted(groups.items()):
        row = {"detector": k[0], "block_mode": k[1], "poll_period": k[2], "scenario": k[3],
               "runs": len(runs),
               "attacks": len(eps), "blocked": sum(e["blocked"] for e in eps),
               "blocked_in_target": _in_target(eps)}
        lat = [e["latency_s"] for e in eps if e["latency_s"] is not None]
        cols = [("latency_s", lat)] + [
            (c, [r[c] for r in runs if r.get(c) is not None]) for c in metrics]
        for name, v in cols:
            row[name + "_mean"] = statistics.mean(v) if v else None
            row[name + "_std"] = statistics.stdev(v) if len(v) > 1 else None
        row["latency_s_max"] = max(lat) if lat else None
        out.append(row)
    return out


def write_csv(path, rows):
    fields = []
    for r in rows:
        fields += [c for c in r if c not in fields]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({c: ("%.6g" % v if isinstance(v, float) and "ts" not in c.split("_")
                            else v) for c, v in r.items()})


def failed_runs(run_dirs):
    """Üst dizindeki runs.csv'de durumu ok olmayan koşu kimlikleri."""
    bad = set()
    for parent in {os.path.dirname(os.path.normpath(d)) for d in run_dirs}:
        p = os.path.join(parent, "runs.csv")
        if os.path.exists(p):
            with open(p, newline="") as fh:
                bad |= {r["run_id"] for r in csv.DictReader(fh) if r["status"] != "ok"}
    return bad


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dirs", nargs="+")
    p.add_argument("--csv", default=None, metavar="PREFIX")
    args = p.parse_args(argv)
    bad = failed_runs(args.run_dirs)
    runs, episodes = [], []
    for d in args.run_dirs:
        name = os.path.basename(os.path.normpath(d))
        if not os.path.isdir(d):
            continue
        if name in bad:
            print("%s: runs.csv'de başarısız, atlandı" % name)
            continue
        row, eps, fb, side = analyze_run(d)
        runs.append(row)
        episodes += eps
        print("== %s [%s]" % (name, row["detector"] or "?"))
        for e in eps:
            print("  %-15s %-10s parça=%d engellendi=%s gecikme=%s"
                  % (e["attack_type"], e["attacker_ip"], e["n_parts"], e["blocked"],
                     "-" if e["latency_s"] is None else "%.1f s" % e["latency_s"]))
        for title, items in (("YANLIŞ ENGEL", fb), ("YAN ETKİ (saldırganın meşru akışı)", side)):
            for f in items:
                print("  %s: %s -> %s proto=%d t=%.3f"
                      % (title, f["ipv4_src"], f["ipv4_dst"] or "?", f["ip_proto"], f["ts"]))
        if row["drop_rejected"]:
            print("  reddedilen DROP: %d" % row["drop_rejected"])
    lat = [e["latency_s"] for e in episodes if e["latency_s"] is not None]
    print("toplam: %d/%d saldırı engellendi, gecikme medyan %s, en uzun %s, "
          "yanlış engel %d, yan etki %d"
          % (len(lat), len(episodes), "%.1f s" % statistics.median(lat) if lat else "-",
             "%.1f s" % max(lat) if lat else "-", sum(r["false_blocks"] for r in runs),
             sum(r["side_blocks"] for r in runs)))
    if args.csv and runs:
        os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
        write_csv(args.csv + "_runs.csv", runs)
        write_csv(args.csv + "_episodes.csv", episodes)
        write_csv(args.csv + "_summary.csv", aggregate(runs, episodes))
        print("yazıldı: %s_{runs,episodes,summary}.csv" % args.csv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
