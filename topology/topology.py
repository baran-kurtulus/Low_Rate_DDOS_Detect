#!/usr/bin/env python3
"""Proje topolojisi: derinlik 2, dallanma 3 ağaç, TCAM sınırlı OVS.

Kullanım (depo kökünden, kontrolcü önceden açık olmalı):
    sudo mn -c
    sudo python3 topology/topology.py              # Mininet CLI açılır
    sudo python3 topology/topology.py --test       # pingall + kontrol, sonra çıkar

Alternatif (yalnızca `mn` için şifresiz sudo tanımlıysa):
    sudo mn --custom topology/topology.py --topo lowrate --link tc \
        --controller=remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13
    Bu yolda TCAM sınırı otomatik uygulanmaz; ağ açıldıktan sonra:
    sudo python3 topology/topology.py --apply-flow-limit-only   (veya ovs-vsctl, bkz. apply_flow_limit)
    Bu seçenek kontrol kanalı hız sınırını da uygular (karar 15). ovs-vsctl ile elle:
    for u in $(sudo ovs-vsctl --bare --columns=_uuid list Controller); do
        sudo ovs-vsctl set Controller $u controller_rate_limit=100 controller_burst_limit=25; done

Host rolleri ve yerleşim: topology/roles.py, gerekçe: PROJE_PLANI.md karar 13.
"""

import argparse
import os
import subprocess
import sys

from mininet.cli import CLI
from mininet.link import TCLink
from mininet.log import info, setLogLevel
from mininet.net import Mininet
from mininet.node import OVSSwitch, RemoteController
from mininet.topo import Topo


def _this_dir():
    # `mn --custom` dosyayı exec ile yükler ve __file__ tanımlamaz.
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        argv = sys.argv
        for i, arg in enumerate(argv):
            if arg == "--custom" and i + 1 < len(argv):
                return os.path.dirname(os.path.abspath(argv[i + 1]))
            if arg.startswith("--custom="):
                return os.path.dirname(os.path.abspath(arg.split("=", 1)[1]))
        return os.path.abspath("topology")


sys.path.insert(0, _this_dir())
import ovs_config  # noqa: E402
import roles  # noqa: E402

DEFAULT_FLOW_LIMIT = 1000


class LowRateTopo(Topo):
    """s1 çekirdek; s2, s3, s4 kenar. Hostlar roles.HOSTS'a göre bağlanır."""

    def build(self, bw=roles.LINK_BW_MBIT, delay=roles.LINK_DELAY,
              max_queue=roles.LINK_MAX_QUEUE):
        link_opts = {"bw": bw, "delay": delay, "max_queue_size": max_queue}
        switches = {}
        for name, dpid in roles.SWITCH_DPIDS.items():
            switches[name] = self.addSwitch(
                name, dpid="%016x" % dpid, protocols="OpenFlow13")
        for edge in roles.EDGE_SWITCHES:
            self.addLink(switches[edge], switches[roles.CORE_SWITCH], **link_opts)
        for name in sorted(roles.HOSTS, key=lambda h: int(h[1:])):
            host = roles.HOSTS[name]
            self.addHost(name, ip=host["ip"] + "/24", mac=host["mac"])
            self.addLink(name, switches[host["switch"]], **link_opts)


# `sudo mn --custom topology/topology.py --topo lowrate` için
topos = {"lowrate": LowRateTopo}


def apply_flow_limit(switch_names, limit):
    """TCAM emülasyonu: tablo 0'a flow_limit koy, dolunca yeni kuralı reddet.

    limit <= 0 ise sınır kaldırılır (yalnızca karşılaştırma deneyleri için).
    """
    for sw in switch_names:
        if limit > 0:
            cmd = ["ovs-vsctl", "--", "--id=@ft", "create", "Flow_Table",
                   "flow_limit=%d" % limit, "overflow_policy=refuse",
                   "--", "set", "Bridge", sw, "flow_tables=0=@ft"]
        else:
            cmd = ["ovs-vsctl", "clear", "Bridge", sw, "flow_tables"]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def read_flow_limit(switch_name):
    """Anahtarlayıcının tablo 0 sınırını döndürür; sınır yoksa None."""
    ft = subprocess.run(
        ["ovs-vsctl", "get", "Bridge", switch_name, "flow_tables"],
        check=True, capture_output=True, text=True).stdout.strip()
    if ft in ("{}", ""):
        return None
    uuid = ft.strip("{}").split("=", 1)[1]
    val = subprocess.run(
        ["ovs-vsctl", "get", "Flow_Table", uuid, "flow_limit"],
        check=True, capture_output=True, text=True).stdout.strip()
    return int(val) if val.isdigit() else None


def _controller_uuids(switch_name):
    out = subprocess.run(["ovs-vsctl", "get", "Bridge", switch_name, "controller"],
                         check=True, capture_output=True, text=True).stdout
    return ovs_config.parse_uuid_list(out)


def apply_controller_rate_limit(switch_names, rate, burst):
    """Kontrol kanalı darboğazı emülasyonu (karar 15): PacketIn hızını sınırla.

    Köprünün tüm Controller satırlarına uygulanır (Mininet uzak kontrolcünün
    yanına bir ptcp dinleyici de ekler). Controller satırları ancak ağ
    başladıktan sonra var olduğu için net.start()'tan sonra çağrılmalı.
    rate <= 0 ise sınır kaldırılır.
    """
    for sw in switch_names:
        uuids = _controller_uuids(sw)
        if not uuids:
            raise RuntimeError("%s köprüsünde Controller satırı yok" % sw)
        for cmd in ovs_config.controller_rate_limit_cmds(uuids, rate, burst):
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def read_controller_rate_limits(switch_name):
    """Köprünün Controller satırlarındaki controller_rate_limit değerleri."""
    vals = []
    for u in _controller_uuids(switch_name):
        val = subprocess.run(
            ["ovs-vsctl", "get", "Controller", u, "controller_rate_limit"],
            check=True, capture_output=True, text=True).stdout.strip()
        vals.append(int(val) if val.isdigit() else None)
    return vals


def build_net(controller_ip, controller_port, bw, delay):
    topo = LowRateTopo(bw=bw, delay=delay)
    return Mininet(
        topo=topo,
        switch=OVSSwitch,
        link=TCLink,
        controller=lambda name: RemoteController(
            name, ip=controller_ip, port=controller_port),
        autoSetMacs=False,
        waitConnected=True,
    )


def run_checks(net, flow_limit, controller_rate_limit):
    """Kurulum doğrulaması: TCAM sınırı, kontrol kanalı sınırı ve tam bağlantı."""
    ok = True
    for sw in roles.SWITCH_DPIDS:
        got = read_flow_limit(sw)
        expected = flow_limit if flow_limit > 0 else None
        status = "OK" if got == expected else "HATA"
        ok &= got == expected
        info("*** %s flow_limit=%s (beklenen %s) %s\n" % (sw, got, expected, status))
        got = read_controller_rate_limits(sw)
        expected = controller_rate_limit if controller_rate_limit > 0 else None
        good = bool(got) and all(v == expected for v in got)
        ok &= good
        info("*** %s controller_rate_limit=%s (beklenen %s) %s\n"
             % (sw, got, expected, "OK" if good else "HATA"))
    net.pingAll()  # ilk turda MAC/IP öğrenimi sırasında kayıp olabilir
    loss = net.pingAll()
    ok &= loss == 0
    info("*** İkinci pingall kaybı: %%%s\n" % loss)
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--controller-ip", default="127.0.0.1")
    parser.add_argument("--controller-port", type=int, default=6653)
    parser.add_argument("--flow-limit", type=int, default=DEFAULT_FLOW_LIMIT,
                        help="Anahtarlayıcı başına kural sınırı; 0 = sınırsız")
    parser.add_argument("--controller-rate-limit", type=int,
                        default=ovs_config.DEFAULT_CONTROLLER_RATE_LIMIT,
                        help="PacketIn/s sınırı (karar 15); 0 = sınırsız, aksi hâlde >= 100")
    parser.add_argument("--controller-burst-limit", type=int,
                        default=ovs_config.DEFAULT_CONTROLLER_BURST_LIMIT)
    parser.add_argument("--bw", type=float, default=roles.LINK_BW_MBIT,
                        help="Bağlantı bant genişliği (Mbit/s)")
    parser.add_argument("--delay", default=roles.LINK_DELAY,
                        help="Bağlantı başına gecikme, ör. 5ms")
    parser.add_argument("--test", action="store_true",
                        help="Doğrulamayı çalıştır ve çık (CLI açılmaz)")
    parser.add_argument("--apply-flow-limit-only", action="store_true",
                        help="Ağ kurmadan, açık anahtarlayıcılara yalnızca sınırları "
                             "(flow_limit ve controller_rate_limit) uygula")
    args = parser.parse_args()

    if os.geteuid() != 0:
        sys.exit("Root gerekli: sudo python3 topology/topology.py")

    setLogLevel("info")

    if args.apply_flow_limit_only:
        apply_flow_limit(roles.SWITCH_DPIDS, args.flow_limit)
        apply_controller_rate_limit(roles.SWITCH_DPIDS, args.controller_rate_limit,
                                    args.controller_burst_limit)
        info("*** flow_limit=%d, controller_rate_limit=%d uygulandı\n"
             % (args.flow_limit, args.controller_rate_limit))
        return

    net = build_net(args.controller_ip, args.controller_port, args.bw, args.delay)
    ok = True
    try:
        net.start()
        apply_flow_limit(roles.SWITCH_DPIDS, args.flow_limit)
        info("*** TCAM emülasyonu: flow_limit=%d, overflow_policy=refuse\n"
             % args.flow_limit)
        apply_controller_rate_limit(roles.SWITCH_DPIDS, args.controller_rate_limit,
                                    args.controller_burst_limit)
        info("*** Kontrol kanalı: controller_rate_limit=%d/s, burst=%d\n"
             % (args.controller_rate_limit, args.controller_burst_limit))
        if args.test:
            ok = run_checks(net, args.flow_limit, args.controller_rate_limit)
            info("*** Doğrulama %s\n" % ("BAŞARILI" if ok else "BAŞARISIZ"))
        else:
            CLI(net)
    finally:
        net.stop()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
