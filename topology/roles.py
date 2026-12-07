"""Topolojinin sabit tanımı: anahtarlayıcılar, hostlar ve host rolleri.

Tek kaynak budur: topology.py ağı bundan kurar; etiketleme betiği ve kontrolcü
(beyaz liste) rolleri buradan okur. Mininet'i import etmez, bu yüzden hem sistem
Python'unda (3.14) hem .venv'de (3.9) çalışır. Yerleşimin gerekçesi:
PROJE_PLANI.md, Bölüm 1, karar 13. Rolleri değiştirirsen etiketleme betiğini de
kontrol et.
"""

VICTIM = "victim"
SERVER = "server"
LEGIT = "legit"
ATTACKER = "attacker"

LINK_BW_MBIT = 10
LINK_DELAY = "5ms"
# Bağlantı kuyruğu üst sınırı (paket). Sınırsız netem kuyruğu (~1000 paket) tek
# bir doyuran TCP akışında saniyelerce bufferbloat üretir ve etki ölçümünü
# anlamsız kılar. ~100 paket, 10 Mbit/s'te ~120 ms üst sınır verir (gerçekçi).
LINK_MAX_QUEUE = 100

CORE_SWITCH = "s1"
EDGE_SWITCHES = ("s2", "s3", "s4")

# Anahtarlayıcı adı -> datapath kimliği (dpid). Kontrolcü dpid'yi görür.
SWITCH_DPIDS = {"s1": 1, "s2": 2, "s3": 3, "s4": 4}

# Host adı -> (bağlı olduğu kenar anahtarlayıcı, rol). IP ve MAC host
# numarasından türetilir: hN -> 10.0.0.N, 00:00:00:00:00:0N.
_HOST_TABLE = (
    ("h1", "s2", VICTIM),
    ("h2", "s2", SERVER),
    ("h3", "s2", LEGIT),
    ("h4", "s3", LEGIT),
    ("h5", "s3", LEGIT),
    ("h6", "s3", ATTACKER),
    ("h7", "s4", LEGIT),
    ("h8", "s4", LEGIT),
    ("h9", "s4", ATTACKER),
)


def _host_number(name):
    return int(name[1:])


def host_ip(name):
    return "10.0.0.%d" % _host_number(name)


def host_mac(name):
    return "00:00:00:00:00:%02x" % _host_number(name)


HOSTS = {
    name: {
        "switch": switch,
        "dpid": SWITCH_DPIDS[switch],
        "role": role,
        "ip": host_ip(name),
        "mac": host_mac(name),
    }
    for name, switch, role in _HOST_TABLE
}


def hosts_with_role(role):
    """Verilen roldeki host adları, numara sırasıyla."""
    return [name for name, _, r in _HOST_TABLE if r == role]


def ips_with_role(role):
    return [HOSTS[name]["ip"] for name in hosts_with_role(role)]


VICTIM_IP = ips_with_role(VICTIM)[0]
ATTACKER_IPS = frozenset(ips_with_role(ATTACKER))
# Kontrolcü bu adresleri hiçbir koşulda engellemez.
WHITELIST_IPS = frozenset(ips_with_role(VICTIM) + ips_with_role(SERVER))

IP_TO_HOST = {info["ip"]: name for name, info in HOSTS.items()}
