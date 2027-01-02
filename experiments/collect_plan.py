"""H5 veri toplama koşu planı: varyantlar, senaryo sözlükleri ve 52 koşuluk liste
(31 ana + 13 "-al" ek koşu + 8 çeşitlendirilmiş koşu, diverse_plan.py).

Saf Python (Mininet/Ryu import etmez); sistem Python'unda collect.py kullanır.
Spec: docs/superpowers/specs/2026-12-13-h5-veri-toplama-design.md, Bölüm 6.

Her koşu 720 s: 60 s ısınma, 3 saldırı penceresi × 120 s (60, 270, 480),
aralarında 90 s yalnızca meşru trafik, sonda meşru kuyruk. Test varyantı eğitim
aralığının ortasındadır ve yalnızca teste ayrılır.
"""

import random
from collections import namedtuple

import diverse_plan
import final_plan
import hard_plan
import stress_plan
import v3_plan

RUN_DURATION = 720
WINDOW_STARTS = (60, 270, 480)
WINDOW_LEN = 120
VOLUMETRIC_WINDOW_LEN = 60
MIXED_BLOCK_STARTS = (60, 390)

VARIANTS = {
    "syn-pulse": {
        "v1": {"rate": 400, "pulse": 0.5, "gap": 5, "dport": 80},
        "v2": {"rate": 1200, "pulse": 0.3, "gap": 10, "dport": 80},
        "test": {"rate": 800, "pulse": 0.5, "gap": 7, "dport": 80},
    },
    "table-flood": {
        "v1": {"rate": 100, "ports": 65000},
        "v2": {"rate": 300, "ports": 65000},
        "test": {"rate": 200, "ports": 65000},
    },
    "slow-udp": {
        "v1": {"dport": 53, "interval_us": 50000},
        "v2": {"dport": 53, "interval_us": 100000},
        "test": {"dport": 53, "interval_us": 70000},
    },
    "low-icmp": {
        "v1": {"interval_us": 100000},
        "v2": {"interval_us": 200000},
        "test": {"interval_us": 150000},
    },
}
VOLUMETRIC_PARAMS = {"dport": 53}

# saldırı türü -> (saldırgan host, probe istemcisi: saldırganla aynı anahtarlayıcı)
ATTACK_HOST = {
    "syn-pulse": ("h6", "h4"),
    "slow-udp": ("h6", "h4"),
    "low-icmp": ("h6", "h4"),
    "table-flood": ("h9", "h7"),
    "volumetric-udp": ("h9", "h7"),
}
PROBE_TARGET = "h1"
LEGIT = {"clients": ["h3", "h4", "h5", "h7", "h8"], "targets": ["h1", "h2"]}

# Karışık blok: (tür, varyant, blok başından ofset, süre). Yalnızca eğitim
# varyantları; test parametreleri eğitime sızmasın.
MIXED_BLOCK = (("syn-pulse", "v1", 0, 120), ("table-flood", "v2", 60, 100),
               ("slow-udp", "v1", 130, 40))

KINDS = tuple(VARIANTS) + ("volumetric-udp", "mixed", "legit_only")

RunSpec = namedtuple("RunSpec", "kind variant repeat split seed_base")

# Ek toplama (H6-H7 spec, "Ek toplama"): "-al" sonekli varyantlarda saldırgan
# hostlar saldırının yanında sunucuya (h2) meşru trafik de üretir. Böylece
# "az akışı olan kaynak saldırgandır" emülasyon izi kırılır.
AL_SUFFIX = "-al"
AL_TARGETS = ["h2"]
# İkinci ek toplama: modelin en zayıf olduğu yavaş UDP ve düşük oranlı ICMP için
# 2'şer "-al" eğitim koşusu daha (v1-al ikinci tekrar + v2-al).
AL_EXTRA_TRAIN = (("slow-udp", "v1" + AL_SUFFIX, 2), ("slow-udp", "v2" + AL_SUFFIX, 1),
                  ("low-icmp", "v1" + AL_SUFFIX, 2), ("low-icmp", "v2" + AL_SUFFIX, 1))


def variants_of(kind):
    if kind in VARIANTS:
        return ("v1", "v2", "test", "v1" + AL_SUFFIX, "v2" + AL_SUFFIX,
                "test" + AL_SUFFIX)
    if kind == "legit_only":
        return ("v1", "v1" + AL_SUFFIX)
    return ("v1",)


def _attack(atype, host, start, duration, params):
    return {"host": host, "type": atype, "start": start, "duration": duration,
            "params": dict(params)}


def scenario_dict(kind, variant):
    if variant.endswith(AL_SUFFIX):
        sc = scenario_dict(kind, variant[:-len(AL_SUFFIX)])
        sc["name"] = "%s_%s" % (kind, variant)
        sc["description"] += " + saldırgan hostlarda meşru trafik"
        hosts = sorted({a["host"] for a in sc["attacks"]}) or sorted(
            {h for h, _ in ATTACK_HOST.values()})
        sc["legit"]["attacker_clients"] = hosts
        sc["legit"]["attacker_targets"] = list(AL_TARGETS)
        return sc
    if (kind, variant) in diverse_plan.ALL:
        return diverse_plan.apply(scenario_dict(kind, "v1" + AL_SUFFIX), kind, variant)
    if (kind, variant) in hard_plan.ALL:
        return hard_plan.apply(scenario_dict(kind, "v1" + AL_SUFFIX), kind, variant)
    if (kind, variant) in final_plan.FINAL:
        return final_plan.apply(scenario_dict(kind, "v1" + AL_SUFFIX), kind, variant)
    if (kind, variant) in v3_plan.RUNS:
        return v3_plan.apply(scenario_dict(kind, "v1" + AL_SUFFIX), kind, variant)
    if (kind, variant) in stress_plan.STRESS:
        return stress_plan.apply(scenario_dict(kind, "v1"), kind, variant)
    sc = {"name": "%s_%s" % (kind, variant),
          "description": "H5 toplama: %s, varyant %s" % (kind, variant),
          "duration": RUN_DURATION, "flow_limit": 1000,
          "controller_rate_limit": 100, "warmup": WINDOW_STARTS[0],
          "legit": {"clients": list(LEGIT["clients"]),
                    "targets": list(LEGIT["targets"])},
          "probe": {"client": "h4", "target": PROBE_TARGET},
          "attacks": []}
    if kind == "legit_only":
        return sc
    if kind == "mixed":
        for block in MIXED_BLOCK_STARTS:
            for atype, var, offset, dur in MIXED_BLOCK:
                sc["attacks"].append(_attack(atype, ATTACK_HOST[atype][0],
                                             block + offset, dur,
                                             VARIANTS[atype][var]))
        sc["attacks"].sort(key=lambda a: a["start"])
        return sc
    host, probe_client = ATTACK_HOST[kind]
    sc["probe"]["client"] = probe_client
    if kind == "volumetric-udp":
        params, length = VOLUMETRIC_PARAMS, VOLUMETRIC_WINDOW_LEN
    else:
        params, length = VARIANTS[kind][variant], WINDOW_LEN
    sc["attacks"] = [_attack(kind, host, s, length, params) for s in WINDOW_STARTS]
    return sc


def build_runs(shuffle_seed=0):
    ordered = []
    for kind in VARIANTS:
        for variant in ("v1", "v2", "test"):
            split = "test" if variant == "test" else "train"
            for repeat in (1, 2):
                ordered.append((kind, variant, repeat, split))
    for repeat in (1, 2, 3):
        ordered.append(("legit_only", "v1", repeat, "test" if repeat == 3 else "train"))
    for kind in ("volumetric-udp", "mixed"):
        for repeat in (1, 2):
            ordered.append((kind, "v1", repeat, "test" if repeat == 2 else "train"))
    # Ek toplama koşuları sona eklenir: ilk 31 koşunun seed_base'i değişmez.
    for kind in VARIANTS:
        ordered.append((kind, "v1" + AL_SUFFIX, 1, "train"))
        ordered.append((kind, "test" + AL_SUFFIX, 1, "test"))
    ordered.append(("legit_only", "v1" + AL_SUFFIX, 1, "test"))
    for kind, variant, repeat in AL_EXTRA_TRAIN:
        ordered.append((kind, variant, repeat, "train"))
    ordered.extend(diverse_plan.COLLECT)
    runs = [RunSpec(k, v, r, s, 1000 + 10 * i)
            for i, (k, v, r, s) in enumerate(ordered)]
    random.Random(shuffle_seed).shuffle(runs)
    return runs


def build_v3_runs():
    """Model v3 ek toplaması (v3_plan.py); ana 52 koşuluk listeden ayrıdır."""
    return [RunSpec(*r) for r in v3_plan.ordered_runs()]
