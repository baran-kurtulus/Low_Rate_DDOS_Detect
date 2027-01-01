"""Model v3 veri toplama planı: eksik UDP örnekleri (collect.py --plan v3).

Neden: v2 iki sınavda ses benzeri meşru UDP akışlarını engelledi. Eğitimdeki ses
akışlarının hepsi DNS portundaydı, hepsi yanıt alıyordu ve kesintisizdi; yavaş
UDP saldırıları da çoğunlukla aynı porta aynı boyutta paket yolluyordu. Burada:

  ses      kendi portunda (VOICE_PORT, yanıtlı) veya tek yönlü (SINK_PORT);
           bir kısmı konuşma arasında susar
  saldırı  yanıt alan ve almayan hedefler, değişken boyut ve aralık

Bölme: a* ve l* eğitim, t* test. "t-mimic" ses akışının birebir taklididir ve
yalnızca testtedir: aynı görünen iki akışa zıt etiket vermek modeli şaşırtır.
Bu senaryonun kaçırılması beklenir, ama sonucu raporlanır.

Değerler bağımsız sınavların (diverse_plan.EXAM, hard_plan.HARD) değerlerinden
farklıdır; sınav değerleri eğitime eklenmez. Saf Python.
"""

import random

from diverse_plan import NORMAL, QUIET, quiet, stream
from hard_plan import SINK_PORT

VOICE_PORT = 16384   # traffic_generator.VOICE_PORT: ses/RTP yankısı
CLOSED_PORT = 4500   # hizmet yok
SEED_BASE = 500000   # H5 1000-1519, h9 100000-499999


def voice(pps, size, **kw):
    return stream(pps, size, stream_port=VOICE_PORT, **kw)


def oneway(pps, size, **kw):
    return stream(pps, size, stream_port=SINK_PORT, **kw)


MIX = {
    "m1": {"h3": voice(12, 160), "h4": NORMAL, "h5": quiet(ping_interval=0.5),
           "h7": voice(30, 160, **QUIET), "h8": oneway(20, 90)},
    "m2": {"h3": oneway(26, 64, **QUIET), "h4": voice(14, 200, stream_on=3, stream_off=4),
           "h5": NORMAL, "h7": quiet(), "h8": voice(21, 120)},
    "m3": {"h3": quiet(), "h4": voice(35, 170),
           "h5": oneway(10, 75, stream_on=5, stream_off=3, **QUIET),
           "h7": {"ping_interval": 0.4}, "h8": voice(16, 64, **QUIET)},
    "mt": {"h3": voice(18, 145), "h4": NORMAL, "h5": oneway(23, 105, **QUIET),
           "h7": voice(11, 175, stream_on=4, stream_off=4), "h8": quiet()},
}


def _udp(dport, interval_us, size_min, size_max, jitter):
    return {"dport": dport, "interval_us": interval_us, "size_min": size_min,
            "size_max": size_max, "jitter": jitter}


# (tür, varyant) -> (istemci karışımı, saldırı ayarları, tekrar, bölme)
RUNS = {
    ("legit_only", "l1"): ("m1", None, 1, "train"),
    ("legit_only", "l2"): ("m2", None, 1, "train"),
    ("legit_only", "l3"): ("m3", None, 1, "train"),
    ("slow-udp", "a-dns1"): ("m1", _udp(53, 60000, 40, 200, 0.3), 1, "train"),
    ("slow-udp", "a-dns2"): ("m2", _udp(53, 110000, 80, 320, 0.4), 1, "train"),
    ("slow-udp", "a-voice"): ("m3", _udp(VOICE_PORT, 45000, 50, 400, 0.5), 1, "train"),
    ("slow-udp", "a-sink"): ("m1", _udp(SINK_PORT, 70000, 50, 300, 0.3), 1, "train"),
    ("slow-udp", "a-closed"): ("m3", _udp(CLOSED_PORT, 50000, 64, 180, 0.2), 1, "train"),
    ("low-icmp", "a-v3"): ("m2", {"interval_us": 130000, "size_min": 25, "size_max": 220,
                                  "jitter": 0.3}, 1, "train"),
    ("syn-pulse", "a-v3"): ("m1", {"rate": 550, "pulse": 0.5, "gap": 6, "dport": 80,
                                   "jitter": 0.3}, 1, "train"),
    ("legit_only", "t-legit"): ("mt", None, 2, "test"),
    ("slow-udp", "t-dns"): ("mt", _udp(53, 80000, 60, 260, 0.35), 1, "test"),
    ("slow-udp", "t-sink"): ("mt", _udp(SINK_PORT, 58000, 70, 240, 0.25), 1, "test"),
    ("slow-udp", "t-mimic"): ("mt", _udp(VOICE_PORT, 52000, 160, 160, 0.0), 1, "test"),
    ("table-flood", "t-v3"): ("mt", {"rate": 140, "ports": 65000, "jitter": 0.4,
                                     "random_ports": 1}, 1, "test"),
}


def apply(sc, kind, variant):
    """"v1-al" senaryosunu v3 istemci karışımı ve saldırı ayarlarıyla değiştirir."""
    mix, params, _, _ = RUNS[(kind, variant)]
    sc["name"] = "%s_%s" % (kind, variant)
    sc["description"] = "Model v3 toplaması: %s, %s" % (kind, variant)
    sc["legit"]["client_params"] = {h: dict(p) for h, p in MIX[mix].items() if p}
    for a in sc["attacks"]:
        a["params"] = dict(params)
    return sc


def ordered_runs():
    """(tür, varyant, tekrar, bölme, tohum) listesi; sabit tohumla karıştırılmış."""
    out = [(k, v, r, split) for (k, v), (_, _, reps, split) in RUNS.items()
           for r in range(1, reps + 1)]
    out = [(k, v, r, s, SEED_BASE + 10 * i) for i, (k, v, r, s) in enumerate(out)]
    random.Random(0).shuffle(out)
    return out
