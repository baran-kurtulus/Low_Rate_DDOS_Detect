"""OVS ayar komutlarının saf (Mininet'siz) kurucuları; root'suz test edilebilir.

Kontrol kanalı hız sınırı (PROJE_PLANI.md karar 15): gerçek anahtarlayıcıda
kontrolcüye giden yol (PacketIn) anahtarlayıcının CPU'su ile sınırlıdır. OVS'de
bu sınır yoktur; tablo dolduğunda kuralı yazılamayan meşru akışlar kontrolcünün
PacketOut'uyla kayıpsız iletilir ve tablo şişirme saldırısı etkisiz kalır.
`controller_rate_limit` bu darboğazı emüle eder. OVS 100 paket/s ve 25 paketlik
patlamanın altına inmez; daha küçük değerler sessizce yükseltildiği için burada
reddedilir.
"""

DEFAULT_CONTROLLER_RATE_LIMIT = 100   # PacketIn/s, kontrolcü bağlantısı başına
DEFAULT_CONTROLLER_BURST_LIMIT = 25   # paket
OVS_MIN_CONTROLLER_RATE = 100
OVS_MIN_CONTROLLER_BURST = 25


def parse_uuid_list(text):
    """`ovs-vsctl get Bridge sX controller` çıktısını UUID listesine çevirir."""
    text = text.strip().strip("[]").strip()
    if not text:
        return []
    return [u.strip() for u in text.split(",") if u.strip()]


def controller_rate_limit_cmds(controller_uuids, rate, burst):
    """Her Controller satırı için ovs-vsctl komutu. rate <= 0 sınırı kaldırır."""
    if rate <= 0:
        return [["ovs-vsctl", "clear", "Controller", u,
                 "controller_rate_limit", "controller_burst_limit"]
                for u in controller_uuids]
    if rate < OVS_MIN_CONTROLLER_RATE or burst < OVS_MIN_CONTROLLER_BURST:
        raise ValueError(
            "controller_rate_limit >= %d ve controller_burst_limit >= %d olmalı "
            "(verilen %s, %s)" % (OVS_MIN_CONTROLLER_RATE, OVS_MIN_CONTROLLER_BURST,
                                 rate, burst))
    return [["ovs-vsctl", "set", "Controller", u,
             "controller_rate_limit=%d" % rate, "controller_burst_limit=%d" % burst]
            for u in controller_uuids]
