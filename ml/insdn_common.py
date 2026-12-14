"""InSDN (CICFlowMeter) ile kendi verimizi ortak özniteliklere indirger.

Canlı kontrolcüde KULLANILMAZ; yalnızca InSDN karşılaştırma deneyi içindir.
Canlı özniteliklerin tek kaynağı controller/features.py olarak kalır.

İki kaynak farklı ölçer; ortak tanım tek yönlü akış kaydıdır:
  - Yön: InSDN satırı iki yönlüdür. Normal akışın iki yönü ayrı kayıt olur (bizde
    de sunucu yanıtları ayrı akıştır). Saldırıda yalnızca saldırgandan çıkan yön
    alınır (bizde kurbanın yanıtları eğitime girmez). O yönün sayacı sıfırsa dolu
    olan yön kullanılır: InSDN DDoS satırlarında iki paket de "bwd" yazılıdır.
  - Bayt: CICFlowMeter yük baytını sayar, OpenFlow çerçeveyi. Çerçeve =
    yük + L4 başlığı (Header Len) + 34 (Ethernet 14 + IP 20).
  - İlk paket: kontrolcüye giden ilk paket PacketOut ile iletilir ve OpenFlow
    sayacına girmez; InSDN'den de bir paket düşülür (count_first=True: düşülmez).
  - Süre: bizde silinen akışın süresi 10 s idle_timeout içerir, çıkarılır. Silinme
    anındaki oynama nedeniyle iki kaynakta da süre en az 1 s sayılır.
IP adresleri yalnızca yön seçimi ve bölme için kullanılır, model girdisi değildir.
"""

import numpy as np
import pandas as pd

COMMON = ["duration_s", "packets", "bytes", "pps", "bps", "bytes_per_pkt",
          "proto_tcp", "proto_udp", "proto_icmp"]
PROTO = ["proto_tcp", "proto_udp", "proto_icmp"]
# Planın "InSDN -> InSDN" listesi (PROJE_PLANI Adım 6.3), CICFlowMeter adlarıyla.
CIC_FEATURES = ["Flow Duration", "Tot Fwd Pkts", "Tot Bwd Pkts", "TotLen Fwd Pkts",
                "TotLen Bwd Pkts", "Flow Pkts/s", "Flow Byts/s", "Pkt Len Mean"]
INSDN_ATTACKERS = ("200.175.2.130",)
FRAME_OVERHEAD = 34
IDLE_TIMEOUT = 10.0
MIN_DURATION = 1.0
ICMP, TCP, UDP = 1, 6, 17


def _common(duration, packets, nbytes, proto):
    dur = np.maximum(np.asarray(duration, dtype=float), MIN_DURATION)
    pk = np.asarray(packets, dtype=float)
    by = np.asarray(nbytes, dtype=float)
    proto = np.asarray(proto)
    return pd.DataFrame({
        "duration_s": dur, "packets": pk, "bytes": by, "pps": pk / dur,
        "bps": by * 8.0 / dur,
        "bytes_per_pkt": np.divide(by, pk, out=np.zeros_like(by), where=pk > 0),
        "proto_tcp": (proto == TCP).astype(int), "proto_udp": (proto == UDP).astype(int),
        "proto_icmp": (proto == ICMP).astype(int)})


def from_own(df):
    """dataset.csv.gz satırları -> ortak öznitelikler (aynı satır sırası)."""
    dur = df["duration_s"].to_numpy(dtype=float) - IDLE_TIMEOUT * df["is_removed"].to_numpy()
    proto = (df["proto_tcp"] * TCP + df["proto_udp"] * UDP + df["proto_icmp"] * ICMP)
    out = _common(dur, df["packet_count"], df["byte_count"], proto.to_numpy())
    out.index = df.index
    return out


def from_insdn(df, count_first=False):
    """InSDN satırları -> (ortak öznitelikler, kaynak satırın index'i)."""
    fwd = df["Tot Fwd Pkts"].to_numpy()
    bwd = df["Tot Bwd Pkts"].to_numpy()
    normal = (df["Label"] == "Normal").to_numpy()
    from_dst = df["Dst IP"].isin(INSDN_ATTACKERS).to_numpy()
    use_bwd = np.where(from_dst, bwd > 0, fwd == 0)
    parts = []
    for side, mask in (("Fwd", (normal & (fwd > 0)) | (~normal & ~use_bwd)),
                       ("Bwd", (normal & (bwd > 0)) | (~normal & use_bwd))):
        s = df[mask]
        pk = s["Tot %s Pkts" % side].to_numpy(dtype=float)
        by = (s["TotLen %s Pkts" % side].to_numpy(dtype=float)
              + s["%s Header Len" % side].to_numpy(dtype=float) + FRAME_OVERHEAD * pk)
        if not count_first:
            kept = np.maximum(pk - 1, 0)
            by = np.where(pk > 0, by * kept / np.maximum(pk, 1), 0.0)
            pk = kept
        c = _common(s["Flow Duration"].to_numpy(dtype=float) / 1e6, pk, by,
                    s["Protocol"].to_numpy())
        c["row"] = s.index.to_numpy()
        parts.append(c)
    out = pd.concat(parts, ignore_index=True)
    return out[COMMON], out["row"].to_numpy()


def class_weights(label, atype):
    """preprocess.sample_weights kuralı: türler eşit, saldırı toplamı = meşru."""
    label, atype = np.asarray(label), np.asarray(atype)
    w = np.zeros(len(label))
    w[label == 0] = 1.0
    types = sorted(set(atype[label == 1]))
    for t in types:
        m = (label == 1) & (atype == t)
        w[m] = float((label == 0).sum()) / len(types) / m.sum()
    return w
