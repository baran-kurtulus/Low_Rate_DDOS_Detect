"""Son sınav: model v3b + UDP yanıt kontrolü (h9.py --final).

Yapı, zor sınavın (hard_plan.HARD) saldırılı 7 senaryosuyla aynıdır: aynı saldırı
türleri, aynı zayıf yanlar (yanıt alan saldırı, tek yönlü meşru ses, paket kaybı,
konuşma arası sessizlik). Hız, boyut ve aralık değerlerinin hepsi yenidir; önceki
hiçbir eğitim, test veya sınav koşusunda kullanılmadı. Böylece senaryo seçimi
sonucu kolaylaştırmaz ve sayı zor sınavla aynı tanımda kalır.

Değerler hiçbir sonuç görülmeden sabitlendi; sonuç görüldükten sonra
değiştirilmez ve eğitim ya da ayar için kullanılmaz.

Saf Python; Mininet/Ryu import etmez.
"""

from diverse_plan import NORMAL, QUIET, quiet, stream
from hard_plan import LOSS, SINK_PORT

CLOSED_PORT = 9500   # hizmet yok

MIX = {
    # bütün ses akışları yanıt alır; h8 konuşma aralarında susar
    "w1": {"h3": stream(21, 135), "h4": NORMAL, "h5": quiet(ping_interval=0.6),
           "h7": stream(32, 190, **QUIET),
           "h8": stream(14, 115, stream_on=5, stream_off=4)},
    # h4 ve h8'in ses akışları tek yönlüdür
    "w2": {"h3": stream(18, 125), "h4": stream(15, 95, stream_port=SINK_PORT),
           "h5": NORMAL, "h7": quiet(),
           "h8": stream(27, 85, stream_port=SINK_PORT, **QUIET)},
}

# (tür, varyant) -> (istemci karışımı, saldırı ayarları, bağlantı kaybı)
FINAL = {
    ("slow-udp", "w-answered"): ("w1", {"dport": 53, "interval_us": 72000, "size_min": 55,
                                        "size_max": 170, "jitter": 0.35}, {}),
    # sabit boyut ve aralık: ses akışının birebir benzeri
    ("slow-udp", "w-answered-voice"): ("w2", {"dport": 53, "interval_us": 62000,
                                              "size_min": 125, "size_max": 125}, {}),
    ("slow-udp", "w-closed"): ("w1", {"dport": CLOSED_PORT, "interval_us": 68000,
                                      "size_min": 45, "size_max": 330, "jitter": 0.45}, {}),
    ("slow-udp", "w-silent-loss"): ("w2", {"dport": SINK_PORT, "interval_us": 78000,
                                           "size_min": 75, "size_max": 280, "jitter": 0.3},
                                    LOSS),
    ("low-icmp", "w"): ("w1", {"interval_us": 155000, "size_min": 20, "size_max": 270,
                               "jitter": 0.35}, {}),
    ("syn-pulse", "w"): ("w1", {"rate": 650, "pulse": 0.5, "gap": 9, "dport": 80,
                                "jitter": 0.35}, {}),
    ("table-flood", "w"): ("w1", {"rate": 145, "ports": 65000, "jitter": 0.45,
                                  "random_ports": 1}, {}),
}


def apply(sc, kind, variant):
    """"v1-al" senaryosunu son sınav ayarlarıyla değiştirir."""
    mix, params, loss = FINAL[(kind, variant)]
    sc["name"] = "%s_%s" % (kind, variant)
    sc["description"] = "Son sınav: %s, %s" % (kind, variant)
    sc["legit"]["client_params"] = {h: dict(p) for h, p in MIX[mix].items() if p}
    if loss:
        sc["link_loss"] = dict(loss)
    for a in sc["attacks"]:
        a["params"] = dict(params)
    return sc
