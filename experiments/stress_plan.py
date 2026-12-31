"""Zorlama deneyi: modelin eğitimde görmediği ayarlar (H9 ek deneyi).

Amaç kusursuz sonuç değil, sınırı bulmaktır. Değerler hiçbir sonuç görülmeden
seçildi; model bu koşulara göre ayarlanırsa artık bağımsız test sayılmazlar.
Bu senaryolar eğitim planına (collect_plan.build_runs) girmez.

  x-slow, x-slower  aynı saldırı, eğitim aralığının altında hız
  x-shape           hız eğitim aralığında; boyut, zamanlama ve port farklı
  legit_only x-*    saldırıya benzeyen meşru trafik (yanlış engel sınavı)

Saldırgan hostun meşru trafik de ürettiği "test-al" koşuları h9.py'de eklenir.
Yavaşlayan saldırının zararı da azalır: ör. saniyede 50 yeni akış, 10 s
idle_timeout ile yaklaşık 500 kural tutar ve 1000'lik tabloyu dolduramaz.

Saf Python; Mininet/Ryu import etmez.
"""

ATTACKS = {
    # eğitim: rate 400-1200, gap 5-10 -> darbe başına 200-360 SYN
    ("syn-pulse", "x-slow"): {"rate": 100, "pulse": 0.5, "gap": 12, "dport": 80},
    ("syn-pulse", "x-slower"): {"rate": 40, "pulse": 0.5, "gap": 20, "dport": 80},
    ("syn-pulse", "x-shape"): {"rate": 800, "pulse": 0.5, "gap": 7, "dport": 8080,
                               "jitter": 0.6},
    # eğitim: 100-300 akış/s
    ("table-flood", "x-slow"): {"rate": 50, "ports": 65000},
    ("table-flood", "x-slower"): {"rate": 15, "ports": 65000},
    ("table-flood", "x-shape"): {"rate": 200, "ports": 65000, "jitter": 0.6,
                                 "random_ports": 1},
    # eğitim: 10-20 paket/s, 64 bayt veri, port 53
    ("slow-udp", "x-slow"): {"dport": 53, "interval_us": 200000},
    ("slow-udp", "x-slower"): {"dport": 53, "interval_us": 500000},
    ("slow-udp", "x-shape"): {"dport": 5000, "interval_us": 70000, "size_min": 20,
                              "size_max": 400, "jitter": 0.6},
    # eğitim: 5-10 paket/s; meşru ping 1 paket/s
    ("low-icmp", "x-slow"): {"interval_us": 400000},
    ("low-icmp", "x-slower"): {"interval_us": 800000},
    ("low-icmp", "x-shape"): {"interval_us": 150000, "size_min": 20, "size_max": 400,
                              "jitter": 0.6},
}
LEGIT = {
    # istekler 4-8 kat sık
    ("legit_only", "x-busy"): {"http_mean_gap": 0.5, "dns_mean_gap": 0.5,
                               "iperf_mean_gap": 10},
    # her turda 20 paralel bağlantı: SYN darbesine benzer
    ("legit_only", "x-burst"): {"http_mean_gap": 5, "http_parallel": 20},
    # sürekli iki yönlü 14 paket/s UDP: yavaş UDP saldırısına benzer
    ("legit_only", "x-stream"): {"stream_pps": 14},
    # saniyede 5 ping: düşük oranlı ICMP saldırısıyla aynı hız ve boyut
    ("legit_only", "x-ping"): {"ping_interval": 0.2},
}
STRESS = {**ATTACKS, **LEGIT}


def apply(sc, kind, variant):
    """v1 senaryosunu zorlama ayarlarıyla değiştirir."""
    params = STRESS[(kind, variant)]
    sc["name"] = "%s_%s" % (kind, variant)
    sc["description"] = "Zorlama deneyi: %s, %s" % (kind, variant)
    if kind == "legit_only":
        sc["legit"]["params"] = dict(params)
    for a in sc["attacks"]:
        a["params"] = dict(params)
    return sc
