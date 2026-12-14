"""Senaryo dosyalarının yüklenmesi, doğrulanması ve komut kurulumu.

Burası saf Python'dur (Mininet/Ryu import etmez), böylece root olmadan test
edilebilir. run_scenario.py bu modülü kullanarak ağı kurar ve zaman çizelgesini
işletir; komut dizgilerini de buradaki kurucular üretir, böylece hem koşucu hem
testler aynı komutları görür.

Senaryo biçimi (YAML), traffic/scenarios/ altında. Örnek:

    name: syn_pulse
    description: meşru trafik + düşük oranlı SYN darbesi
    duration: 180          # toplam saniye
    flow_limit: 1000       # anahtarlayıcı başına kural sınırı (0 = sınırsız)
    controller_rate_limit: 100  # PacketIn/s sınırı (0 = sınırsız; isteğe bağlı)
    warmup: 60             # saldırıdan önce yalnızca meşru trafik (bilgi amaçlı)
    legit:
      clients: [h3, h4, h5, h7, h8]
      targets: [h1, h2]    # meşru trafiğin hedef sunucuları
    probe:                 # savunmasız etki ölçümü (isteğe bağlı)
      client: h4           # saldırganla aynı anahtarlayıcıda olmalı
      target: h1
    attacks:
      - host: h6
        type: syn-pulse    # attack_simulator alt komutu
        start: 60          # deney başından saniye
        duration: 120
        params: {rate: 800, pulse: 0.5, gap: 7}

Host adları roles.py'den çözülür; roller doğrulanır (saldırgan host ATTACKER,
istemci host LEGIT olmalı).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "topology"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "traffic"))
import attack_log  # noqa: E402
import roles  # noqa: E402

# attack_simulator alt komutu -> attack_log tür sabiti (tutarlılık doğrulaması).
ATTACK_SUBCOMMANDS = {
    "syn-pulse": attack_log.SYN_PULSE,
    "table-flood": attack_log.TABLE_FLOOD,
    "slow-udp": attack_log.SLOW_UDP,
    "low-icmp": attack_log.LOW_ICMP,
    "volumetric-udp": attack_log.VOLUMETRIC_UDP,
}

REQUIRED_KEYS = ("name", "duration")


class ScenarioError(ValueError):
    """Senaryo dosyası geçersiz."""


def load_scenario(path):
    """YAML dosyasını okur, doğrular ve normalleştirilmiş sözlük döndürür."""
    import yaml
    with open(path) as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ScenarioError("%s: üst düzey sözlük bekleniyor" % path)
    return validate_scenario(data, source=path)


def validate_scenario(data, source="<veri>"):
    for key in REQUIRED_KEYS:
        if key not in data:
            raise ScenarioError("%s: '%s' alanı eksik" % (source, key))

    sc = dict(data)
    sc.setdefault("description", "")
    sc.setdefault("flow_limit", 1000)
    sc.setdefault("controller_rate_limit", 100)
    sc.setdefault("warmup", 0)
    sc.setdefault("legit", {})
    sc.setdefault("attacks", [])
    sc.setdefault("probe", None)

    duration = sc["duration"]
    if not isinstance(duration, (int, float)) or duration <= 0:
        raise ScenarioError("%s: duration pozitif olmalı" % source)

    crl = sc["controller_rate_limit"]
    if not isinstance(crl, int) or (crl != 0 and crl < 100):
        raise ScenarioError("%s: controller_rate_limit 0 (kapalı) veya >= 100 "
                            "olmalı (OVS alt sınırı)" % source)

    legit = sc["legit"] or {}
    clients = list(legit.get("clients", []))
    targets = list(legit.get("targets", []))
    for h in clients:
        _require_role(h, roles.LEGIT, source, "legit.clients")
    for h in targets:
        if h not in roles.HOSTS:
            raise ScenarioError("%s: bilinmeyen host %r" % (source, h))
    # Saldırgan hostların meşru trafiği (ek toplama): yalnızca kurban dışı
    # hedeflere; etiketleme saldırgan -> kurban akışlarını saldırı sayar.
    a_clients = list(legit.get("attacker_clients", []))
    a_targets = list(legit.get("attacker_targets", [h for h in roles.HOSTS
                                                   if roles.HOSTS[h]["role"] == roles.SERVER]))
    for h in a_clients:
        _require_role(h, roles.ATTACKER, source, "legit.attacker_clients")
    for h in a_targets:
        if h not in roles.HOSTS:
            raise ScenarioError("%s: bilinmeyen host %r" % (source, h))
        if roles.HOSTS[h]["role"] == roles.VICTIM:
            raise ScenarioError("%s: legit.attacker_targets kurbanı içeremez (%s)"
                                % (source, h))
    sc["legit"] = {"clients": clients, "targets": targets,
                   "attacker_clients": a_clients, "attacker_targets": a_targets}

    for i, atk in enumerate(sc["attacks"]):
        where = "%s: attacks[%d]" % (source, i)
        for key in ("host", "type", "start", "duration"):
            if key not in atk:
                raise ScenarioError("%s: '%s' eksik" % (where, key))
        if atk["type"] not in ATTACK_SUBCOMMANDS:
            raise ScenarioError("%s: bilinmeyen saldırı türü %r (geçerli: %s)"
                                % (where, atk["type"],
                                   ", ".join(sorted(ATTACK_SUBCOMMANDS))))
        _require_role(atk["host"], roles.ATTACKER, source, "attacks.host")
        if atk["start"] < 0 or atk["duration"] <= 0:
            raise ScenarioError("%s: start >= 0 ve duration > 0 olmalı" % where)
        if atk["start"] + atk["duration"] > duration:
            raise ScenarioError(
                "%s: saldırı (start=%s + duration=%s) senaryo süresini (%s) aşıyor"
                % (where, atk["start"], atk["duration"], duration))
        atk.setdefault("params", {})
        atk.setdefault("target", roles.VICTIM_IP)

    probe = sc["probe"]
    if probe is not None:
        for key in ("client", "target"):
            if key not in probe:
                raise ScenarioError("%s: probe.%s eksik" % (source, key))
        if probe["client"] not in roles.HOSTS:
            raise ScenarioError("%s: probe.client bilinmeyen host" % source)
    return sc


def _require_role(host, role, source, field):
    if host not in roles.HOSTS:
        raise ScenarioError("%s: %s bilinmeyen host %r" % (source, field, host))
    if roles.HOSTS[host]["role"] != role:
        raise ScenarioError("%s: %s=%r rolü %r, beklenen %r"
                            % (source, field, host, roles.HOSTS[host]["role"], role))


# ----------------------------------------------------- komut kurucuları
def server_cmd(repo_dir):
    return ["python3", os.path.join(repo_dir, "traffic", "traffic_generator.py"),
            "server"]


def client_cmd(repo_dir, targets, duration, seed=None):
    """targets: host adları; roles'tan IP'ye çevrilir."""
    ips = ",".join(roles.HOSTS[h]["ip"] for h in targets)
    cmd = ["python3", os.path.join(repo_dir, "traffic", "traffic_generator.py"),
           "client", "--targets", ips, "--duration", "%g" % duration]
    if seed is not None:
        cmd += ["--seed", str(seed)]
    return cmd


def attack_cmd(repo_dir, attack, log_path):
    """attack: doğrulanmış saldırı sözlüğü. attack_simulator komutunu kurar."""
    sim = os.path.join(repo_dir, "traffic", "attack_simulator.py")
    cmd = ["python3", sim, "--target", attack["target"], "--log", log_path,
           "--duration", "%g" % attack["duration"], attack["type"]]
    for key in sorted(attack.get("params", {})):
        cmd += ["--%s" % str(key).replace("_", "-"), str(attack["params"][key])]
    return cmd
