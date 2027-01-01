#!/usr/bin/env python3
"""Senaryo koşucu iskeleti: topolojiyi kurar ve senaryo zaman çizelgesini işletir.

Root gerekir (Mininet). Kontrolcü ÖNCEDEN açık olmalı; bu betik yönetmez:

    # 1. terminal (.venv etkin):  savunmasız ölçüm için base_switch
    ryu-manager controller/base_switch.py
    # 2. terminal:
    sudo mn -c
    sudo python3 experiments/run_scenario.py --scenario traffic/scenarios/02_syn_pulse.yaml

Yaptığı: ağı kurar, flow_limit ve controller_rate_limit uygular -> kurban/sunuculara (legit.targets)
hizmetleri açar -> meşru istemcileri başlatır -> her saldırıyı start anında
başlatır -> varsa probe ile (iperf3 + ping) savunmasız etkiyi kaydeder -> süre
dolunca durdurur. Saldırı dilimleri attack_log.csv'ye yazılır (attacker host'un
namespace'inde attack_simulator çalışır). Dedektör seçimi ve tekrarlar
experiments/h9.py'dedir.
"""

import argparse
import os
import subprocess
import sys
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "experiments"))
sys.path.insert(0, os.path.join(REPO_DIR, "topology"))
import scenario as scenario_mod  # noqa: E402
import roles  # noqa: E402


def _log(msg):
    print("[run] %.3f %s" % (time.time(), msg), flush=True)


def run(sc, net, repo_dir, attack_log_path, results_dir, duration_override=None,
        seed_base=0):
    """net başlatılmış olarak gelir. Zaman çizelgesini işletir."""
    duration = duration_override or sc["duration"]
    hosts = {h: net.get(h) for h in roles.HOSTS}
    legit = sc["legit"]
    procs = []  # (ad, Popen)

    for h, pct in sc["link_loss"].items():
        intf = hosts[h].defaultIntf()
        intf.config(bw=roles.LINK_BW_MBIT, delay=roles.LINK_DELAY,
                    max_queue_size=roles.LINK_MAX_QUEUE, loss=pct)
        qdisc = hosts[h].cmd("tc qdisc show dev %s" % intf).strip()
        if "loss %g%%" % pct not in qdisc:
            raise RuntimeError("paket kaybı uygulanamadı: %s: %s" % (h, qdisc))
        _log("paket kaybı: %s çıkışı %%%g" % (h, pct))

    # 1. Sunucu hizmetleri (legit.targets).
    for h in legit["targets"]:
        node = hosts[h]
        procs.append(("server:%s" % h,
                      node.popen(scenario_mod.server_cmd(repo_dir))))
        _log("sunucu açıldı: %s (%s)" % (h, roles.HOSTS[h]["ip"]))
    time.sleep(2)

    # 2. Probe (savunmasız etki): HAFİF ölçüm, hatta yük bindirmez. Yükü meşru
    #    istemciler üretir; probe yalnızca bir meşru istemcinin deneyimini ölçer.
    #    - ping: gecikme (volumetrik etkiyi RTT sıçraması olarak gösterir)
    #    - curl connect süresi: yeni akış kurma gecikmesi (tablo şişirmenin ölçütü)
    #    - iperf3 (isteğe bağlı, probe.bandwidth_mbit): sabit düşük hızlı TCP
    #      akışının sunucuda ölçülen saniyelik hızı (_bw.txt)
    os.makedirs(results_dir, exist_ok=True)
    if sc["probe"]:
        pc, pt = sc["probe"]["client"], sc["probe"]["target"]
        tip = roles.HOSTS[pt]["ip"]
        base = os.path.join(results_dir, sc["name"])
        # -D: her satır "[<unix_ts>] 64 bytes ... time=X ms"; attack_log.csv ile
        # hizalamak için gerekli (saldırı pencereleri Unix zaman damgasıyla).
        procs.append(("probe-ping", hosts[pc].popen(
            ["ping", "-D", "-i", "1", "-w", str(int(duration)), tip],
            stdout=open(base + "_ping.txt", "w"))))
        procs.append(("probe-connect", hosts[pc].popen(
            scenario_mod.connect_probe_cmd(tip),
            stdout=open(base + "_connect.txt", "w"))))
        if sc["probe"]["bandwidth_mbit"]:
            procs.append(("probe-bw-server", hosts[pt].popen(
                scenario_mod.bandwidth_server_cmd(), stdout=open(base + "_bw.txt", "w"))))
            time.sleep(1)
            procs.append(("probe-bw-client", hosts[pc].popen(
                scenario_mod.bandwidth_client_cmd(tip, sc["probe"]["bandwidth_mbit"], duration),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
        _log("probe başladı: %s -> %s (%s_ping.txt, _connect.txt)" % (pc, pt, base))

    # 3. Meşru istemciler (tüm süre boyunca).
    for i, h in enumerate(legit["clients"]):
        # Tohum koşu başına değişir (seed_base, collect.py verir); varsayılan 0
        # ile eski davranış (i + 1) korunur.
        cmd = scenario_mod.client_cmd(repo_dir, legit["targets"], duration,
                                      seed=seed_base + i + 1,
                                      params=dict(legit.get("params") or {},
                                                  **legit.get("client_params", {}).get(h, {})))
        procs.append(("client:%s" % h, hosts[h].popen(cmd)))
    _log("meşru istemciler başladı: %s" % ",".join(legit["clients"]))
    for j, h in enumerate(legit.get("attacker_clients", [])):
        # Tohumlar meşru istemcilerden sonra gelir (seed_base aralığı 10).
        cmd = scenario_mod.client_cmd(repo_dir, legit["attacker_targets"], duration,
                                      seed=seed_base + len(legit["clients"]) + j + 1)
        procs.append(("client:%s" % h, hosts[h].popen(cmd)))
    if legit.get("attacker_clients"):
        _log("saldırgan hostlarda meşru trafik: %s -> %s"
             % (",".join(legit["attacker_clients"]), ",".join(legit["attacker_targets"])))

    # 4. Saldırıları start anına göre sırala ve zamanında başlat.
    t0 = time.time()
    pending = sorted(sc["attacks"], key=lambda a: a["start"])
    never = [a for a in pending if a["start"] >= duration]
    if never:
        _log("UYARI: şu saldırılar koşu süresinden (%ss) sonra başlıyor, "
             "tetiklenmeyecek: %s. --duration değerini büyüt."
             % (duration, ", ".join("%s@%ss" % (a["type"], a["start"])
                                     for a in never)))
    idx = 0
    while time.time() - t0 < duration:
        now = time.time() - t0
        while idx < len(pending) and pending[idx]["start"] <= now:
            atk = pending[idx]
            cmd = scenario_mod.attack_cmd(repo_dir, atk, attack_log_path)
            procs.append(("attack:%s:%s" % (atk["host"], atk["type"]),
                          hosts[atk["host"]].popen(cmd)))
            _log("saldırı başladı: %s %s (start=%ss dur=%ss)"
                 % (atk["host"], atk["type"], atk["start"], atk["duration"]))
            idx += 1
        time.sleep(0.5)

    _log("süre doldu, süreçler durduruluyor")
    for name, p in procs:
        if p.poll() is None:
            p.terminate()
    time.sleep(1)
    for name, p in procs:
        if p.poll() is None:
            p.kill()
    # Host namespace'lerinde kalan alt süreçleri temizle.
    to_clean = set(legit["targets"]) | {a["host"] for a in sc["attacks"]}
    if sc["probe"]:
        to_clean.add(sc["probe"]["client"])
    for h in to_clean:
        hosts[h].cmd("pkill -f traffic_generator; pkill -f attack_simulator; "
                     "pkill -f 'iperf3 -s'; pkill -f 'iperf3 -c'; pkill -f http.server; pkill -f socat")


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--controller-ip", default="127.0.0.1")
    parser.add_argument("--controller-port", type=int, default=6653)
    parser.add_argument("--attack-log", default="data/raw/attack_log.csv")
    parser.add_argument("--results-dir", default="experiments/results")
    parser.add_argument("--duration", type=float, default=None,
                        help="senaryo süresini geçersiz kıl (hızlı deneme için)")
    parser.add_argument("--run-id", default="",
                        help="koşu kimliği (collect.py verir; yalnızca loglanır)")
    parser.add_argument("--seed-base", type=int, default=0,
                        help="meşru istemci tohumu = seed_base + i + 1")
    return parser


def main(argv=None):
    args = build_arg_parser().parse_args(argv)

    sc = scenario_mod.load_scenario(args.scenario)
    _log("senaryo: %s — %s (run_id=%s seed_base=%d)"
         % (sc["name"], sc["description"], args.run_id or "-", args.seed_base))

    if os.geteuid() != 0:
        sys.exit("Root gerekli: sudo python3 experiments/run_scenario.py ...")

    # Mininet'i geç import et: scenario doğrulaması root'suz da yapılabilsin.
    from mininet.log import setLogLevel
    sys.path.insert(0, os.path.join(REPO_DIR, "topology"))
    import topology
    setLogLevel("info")

    net = topology.build_net(args.controller_ip, args.controller_port,
                             roles.LINK_BW_MBIT, roles.LINK_DELAY)
    try:
        net.start()
        topology.apply_flow_limit(roles.SWITCH_DPIDS, sc["flow_limit"])
        topology.apply_controller_rate_limit(
            roles.SWITCH_DPIDS, sc["controller_rate_limit"],
            topology.ovs_config.DEFAULT_CONTROLLER_BURST_LIMIT)
        _log("ağ hazır, flow_limit=%s controller_rate_limit=%s"
             % (sc["flow_limit"], sc["controller_rate_limit"]))
        run(sc, net, REPO_DIR, args.attack_log, args.results_dir, args.duration,
            seed_base=args.seed_base)
    finally:
        net.stop()
    _log("bitti")


if __name__ == "__main__":
    main()
