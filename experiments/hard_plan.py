"""Zor sınav: UDP yanıt kontrolünü bilerek zorlayan senaryolar (h9.py --hard).

Değerler hiçbir sonuç görülmeden sabitlendi; sonuç görüldükten sonra
değiştirilmez ve eğitim ya da ayar için kullanılmaz. v2 ve v2+gate aynı
tohumlarla karşılaştırılır.

Kural "yanıt alan düşük hızlı UDP engellenmez, alarm verilir" der. Zayıf yanları:
  answered*   saldırı port 53'e gider ve yanıt alır: kural engeli kaldırır,
              saldırı en iyi durumda yalnızca alarm üretir
  oneway      meşru ses akışının karşı tarafı hiç yanıt vermez (SINK_PORT):
              kural bu akışı koruyamaz
  *loss       kurbanın çıkışında %10 paket kaybı: yanıt oranı düşer
  talkspurt   konuşma arası sessizlik (stream_on / stream_off)

Saf Python; Mininet/Ryu import etmez.
"""

from diverse_plan import NORMAL, QUIET, quiet, stream

SINK_PORT = 5004     # traffic_generator.SINK_PORT: dinler, yanıt vermez
CLOSED_PORT = 9000   # hizmet yok
LOSS = {"h1": 10}    # yüzde

MIX = {
    # bütün ses akışları yanıt alır; h8 konuşma aralarında susar
    "z1": {"h3": stream(17, 110), "h4": NORMAL, "h5": quiet(ping_interval=0.55),
           "h7": stream(28, 180, **QUIET),
           "h8": stream(15, 130, stream_on=4, stream_off=5)},
    # h4 ve h8'in ses akışları tek yönlüdür
    "z2": {"h3": stream(19, 150), "h4": stream(13, 100, stream_port=SINK_PORT),
           "h5": NORMAL, "h7": quiet(),
           "h8": stream(24, 80, stream_port=SINK_PORT, **QUIET)},
}

# (tür, varyant) -> (istemci karışımı, saldırı ayarları, bağlantı kaybı)
HARD = {
    ("legit_only", "z-talkspurt"): ("z1", None, {}),
    ("legit_only", "z-oneway"): ("z2", None, {}),
    ("legit_only", "z-loss"): ("z1", None, LOSS),
    ("slow-udp", "z-answered"): ("z1", {"dport": 53, "interval_us": 65000, "size_min": 60,
                                        "size_max": 140, "jitter": 0.3}, {}),
    # sabit boyut ve aralık: ses akışının birebir benzeri
    ("slow-udp", "z-answered-voice"): ("z2", {"dport": 53, "interval_us": 55000,
                                              "size_min": 110, "size_max": 110}, {}),
    ("slow-udp", "z-closed"): ("z1", {"dport": CLOSED_PORT, "interval_us": 75000,
                                      "size_min": 50, "size_max": 350, "jitter": 0.4}, {}),
    ("slow-udp", "z-silent-loss"): ("z2", {"dport": SINK_PORT, "interval_us": 85000,
                                           "size_min": 80, "size_max": 260, "jitter": 0.2},
                                    LOSS),
    ("low-icmp", "z"): ("z1", {"interval_us": 140000, "size_min": 30, "size_max": 250,
                               "jitter": 0.3}, {}),
    ("syn-pulse", "z"): ("z1", {"rate": 700, "pulse": 0.4, "gap": 8, "dport": 80,
                                "jitter": 0.4}, {}),
    ("table-flood", "z"): ("z1", {"rate": 130, "ports": 65000, "jitter": 0.4,
                                  "random_ports": 1}, {}),
}

# Altyapı denemesi (h9.py --hard-pilot): eğitimde görülmüş ses ayarları, sınavdan
# ayrı; paket kaybı, tek yönlü akış, sessizlik ve alarm yolunu birlikte sınar.
MIX["pilot"] = {"h3": stream(10, 64), "h4": stream(14, 64, stream_port=SINK_PORT),
                "h7": stream(20, 64, stream_on=4, stream_off=5, **QUIET)}
PILOT = {("slow-udp", "z-pilot"): ("pilot", {"dport": 53, "interval_us": 70000,
                                             "size_min": 64, "size_max": 64}, LOSS)}
ALL = {**HARD, **PILOT}


def apply(sc, kind, variant):
    """"v1-al" senaryosunu zor sınav ayarlarıyla değiştirir."""
    mix, params, loss = ALL[(kind, variant)]
    sc["name"] = "%s_%s" % (kind, variant)
    sc["description"] = "Zor sınav: %s, %s" % (kind, variant)
    sc["legit"]["client_params"] = {h: dict(p) for h, p in MIX[mix].items() if p}
    if loss:
        sc["link_loss"] = dict(loss)
    for a in sc["attacks"]:
        a["params"] = dict(params)
    return sc
