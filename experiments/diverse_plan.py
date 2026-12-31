"""Çeşitlendirilmiş koşular (model v2): meşru trafiğin eksik örnekleri.

Zorlama deneyi (stress_plan.py) v1 modelinin üç kısayol öğrendiğini gösterdi:
sürekli düşük hızlı UDP, saniyede 1'den hızlı ping ve başka trafiği olmayan
("sessiz") istemci saldırı sayılıyordu. Buradaki koşularda her istemci farklı
davranır. Meşru akışların bir kısmı saldırıyla aynı paket boyutundadır (64 bayt
veri = 106 bayt çerçeve), saldırı boyutları da değişkendir; böylece model paket
boyutunu ezberleyemez.

  RUNS   veri toplama: d1-d3 eğitim, dt test (collect_plan.build_runs)
  EXAM   canlı son sınav (h9.py --exam). Değerler v2 eğitilmeden ÖNCE sabitlendi;
         sonuç görüldükten sonra eğitim için kullanılmaz ve değiştirilmez.

Bilinen sınır: saniyede 5 ve üzeri ping, düşük oranlı ICMP saldırısıyla aynı hız
ve boyuttadır. Meşru örnekler bu yüzden saniyede en çok 3 ping'dir.

Saf Python; Mininet/Ryu import etmez.
"""

NORMAL = {}
OFF = 1e6    # ortalama aralık (s): koşu boyunca pratikte hiç istek yok
QUIET = {"http_mean_gap": OFF, "iperf_mean_gap": OFF, "dns_mean_gap": OFF}


def quiet(**kw):
    return dict(QUIET, **kw)


def stream(pps, size, **kw):
    return dict({"stream_pps": pps, "stream_len": size}, **kw)


MIX = {
    "d1": {"h3": quiet(), "h4": stream(10, 64), "h5": stream(25, 160),
           "h7": {"ping_interval": 0.5}, "h8": quiet(ping_interval=0.4)},
    "d2": {"h3": stream(16, 200), "h4": quiet(), "h5": quiet(ping_interval=0.5),
           "h7": stream(20, 64, **QUIET), "h8": {"ping_interval": 0.33}},
    "d3": {"h3": {"ping_interval": 0.33}, "h4": stream(12, 100, **QUIET),
           "h5": quiet(), "h7": stream(33, 40), "h8": quiet()},
    "dt": {"h3": quiet(ping_interval=0.6), "h4": stream(18, 120), "h5": quiet(),
           "h7": stream(14, 64, **QUIET), "h8": {"ping_interval": 0.4}},
    "y": {"h3": stream(22, 90), "h4": NORMAL, "h5": quiet(ping_interval=0.45),
          "h7": quiet(), "h8": stream(11, 140, **QUIET)},
}

# (tür, varyant) -> (istemci karışımı, saldırı ayarları). Saldırgan host meşru
# trafik de üretir. Port 4000/6000/7000'de hizmet yoktur: akış yanıtsız kalır.
RUNS = {
    ("legit_only", "d1"): ("d1", None),
    ("legit_only", "d2"): ("d2", None),
    ("legit_only", "d3"): ("d3", None),
    ("legit_only", "dt"): ("dt", None),
    ("slow-udp", "d1"): ("d1", {"dport": 4000, "interval_us": 80000, "size_min": 40,
                                "size_max": 300, "jitter": 0.4}),
    ("low-icmp", "d2"): ("d2", {"interval_us": 120000, "size_min": 20, "size_max": 200,
                                "jitter": 0.4}),
    ("syn-pulse", "d3"): ("d3", {"rate": 500, "pulse": 0.5, "gap": 8, "dport": 80,
                                 "jitter": 0.3}),
    ("slow-udp", "dt"): ("dt", {"dport": 6000, "interval_us": 60000, "size_min": 30,
                                "size_max": 500, "jitter": 0.5}),
}
EXAM = {
    ("legit_only", "y-mix"): ("y", None),
    ("legit_only", "y-stream"): ({h: stream(22, 240) for h in ("h3", "h4", "h5", "h7", "h8")},
                                 None),
    ("legit_only", "y-quiet"): ({h: quiet() for h in ("h3", "h4", "h5", "h7", "h8")}, None),
    ("legit_only", "y-ping"): ({h: {"ping_interval": 0.45}
                                for h in ("h3", "h4", "h5", "h7", "h8")}, None),
    ("slow-udp", "y"): ("y", {"dport": 7000, "interval_us": 90000, "size_min": 100,
                              "size_max": 600, "jitter": 0.5}),
    ("low-icmp", "y"): ("y", {"interval_us": 170000, "size_min": 10, "size_max": 300,
                              "jitter": 0.5}),
    ("syn-pulse", "y"): ("y", {"rate": 600, "pulse": 0.4, "gap": 9, "dport": 80,
                               "jitter": 0.5}),
    ("table-flood", "y"): ("y", {"rate": 150, "ports": 65000, "jitter": 0.5,
                                 "random_ports": 1}),
}
# Sona eklenir; önceki koşuların seed_base'i değişmez.
COLLECT = tuple((k, v, 1, "test" if v == "dt" else "train") for k, v in RUNS)
ALL = {**RUNS, **EXAM}


def apply(sc, kind, variant):
    """"v1-al" senaryosunu istemci karışımı ve saldırı ayarlarıyla değiştirir."""
    mix, params = ALL[(kind, variant)]
    sc["name"] = "%s_%s" % (kind, variant)
    sc["description"] = "Çeşitlendirilmiş meşru trafik: %s, %s" % (kind, variant)
    mix = MIX[mix] if isinstance(mix, str) else mix
    sc["legit"]["client_params"] = {h: dict(p) for h, p in mix.items() if p}
    for a in sc["attacks"]:
        a["params"] = dict(params)
    return sc
