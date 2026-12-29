"""IP/protokol bazlı kural yazan temel anahtarlama (OpenFlow 1.3, Ryu 4.34).

Çalıştırma (depo kökünden, .venv etkin):
    ryu-manager controller/base_switch.py

Kural eşlemesi (PROJE_PLANI.md karar 3):
  - TCP/UDP: ipv4_src, ipv4_dst, ip_proto, L4 kaynak ve hedef port (5'li)
  - ICMP ve diğer IPv4: ipv4_src, ipv4_dst, ip_proto
  - ARP ve IPv4 dışı: in_port, eth_src, eth_dst, eth_type (L2)
L2 kurala eth_type eklenir; eklenmezse IPv4 paketleri de L2 kurala takılır ve
5'li kurallar hiç yazılmaz.

Normal kurallar: idle_timeout=10, hard_timeout=0, OFPFF_SEND_FLOW_REM, öncelik
1-10. Öncelik 100 DROP kurallarına ayrılmıştır (sdn_ips_controller).

sdn_ips_controller bu sınıfı genişletir; engellenen (ipv4_src, ipv4_dst,
ip_proto) üçlüleri `blocked_sources` kümesine eklenince onlar için yeni
yönlendirme kuralı yazılmaz. Aynı kaynağın başka protokoldeki ya da başka hedefe
giden trafiği etkilenmez.
"""

import time

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.lib.packet import ether_types, ethernet, in_proto, ipv4, packet, tcp, udp
from ryu.ofproto import ofproto_v1_3

IDLE_TIMEOUT = 10
HARD_TIMEOUT = 0
PRIORITY_TABLE_MISS = 0
PRIORITY_L2 = 1
PRIORITY_IP = 10
PRIORITY_DROP = 100


def _block_match(parser, src, dst, proto):
    return parser.OFPMatch(eth_type=ether_types.ETH_TYPE_IP, ipv4_src=src, ipv4_dst=dst,
                           ip_proto=proto)


def delete_source_mod(dp, src, dst, proto):
    """Kaynağın bu hedefe bu protokoldeki tüm kurallarını (her öncelik, her
    tablo) siler."""
    ofp, parser = dp.ofproto, dp.ofproto_parser
    return parser.OFPFlowMod(datapath=dp, command=ofp.OFPFC_DELETE,
                             table_id=ofp.OFPTT_ALL, out_port=ofp.OFPP_ANY,
                             out_group=ofp.OFPG_ANY,
                             match=_block_match(parser, src, dst, proto))


def drop_mod(dp, src, dst, proto, hard_timeout):
    """Akış bazlı DROP: boş instructions, priority 100, hard_timeout."""
    ofp, parser = dp.ofproto, dp.ofproto_parser
    return parser.OFPFlowMod(datapath=dp, priority=PRIORITY_DROP,
                             match=_block_match(parser, src, dst, proto), instructions=[],
                             idle_timeout=0, hard_timeout=hard_timeout,
                             flags=ofp.OFPFF_SEND_FLOW_REM)


def delete_host_mod(dp, src):
    """Kaynağın bütün IPv4 kurallarını siler (yalnızca port modu karşılaştırması)."""
    ofp, parser = dp.ofproto, dp.ofproto_parser
    return parser.OFPFlowMod(datapath=dp, command=ofp.OFPFC_DELETE,
                             table_id=ofp.OFPTT_ALL, out_port=ofp.OFPP_ANY,
                             out_group=ofp.OFPG_ANY,
                             match=parser.OFPMatch(eth_type=ether_types.ETH_TYPE_IP,
                                                   ipv4_src=src))


def drop_port_mod(dp, in_port, hard_timeout):
    """Port kapatma karşılaştırması: porttan giren her şeyi (ARP dahil) düşürür.
    OFPPortMod yerine süreli kural: iki modun engel süresi ve yenilemesi aynı kalır."""
    ofp, parser = dp.ofproto, dp.ofproto_parser
    return parser.OFPFlowMod(datapath=dp, priority=PRIORITY_DROP,
                             match=parser.OFPMatch(in_port=in_port), instructions=[],
                             idle_timeout=0, hard_timeout=hard_timeout,
                             flags=ofp.OFPFF_SEND_FLOW_REM)


class BaseSwitch(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(BaseSwitch, self).__init__(*args, **kwargs)
        self.datapaths = {}            # dpid -> datapath
        self.mac_to_port = {}          # dpid -> {mac: port}
        # ipv4 -> (dpid, port): hostun bağlı olduğu kenar anahtarlayıcı ve port.
        # Bir hostun paketi önce kendi kenar anahtarlayıcısına ulaşır ve
        # PacketIn orada önce üretilir; bu yüzden ilk görülen konum saklanır,
        # sonraki anahtarlayıcılardaki görülmeler üzerine yazılmaz.
        self.ip_to_location = {}
        self.packet_in_count = {}      # dpid -> toplam PacketIn (telemetri okur)
        self.table_full_errors = {}    # dpid -> OFPFMFC_TABLE_FULL sayısı
        self.blocked_sources = set()   # engellenen (ipv4_src, ipv4_dst, ip_proto)

    # ------------------------------------------------------------------ kurulum
    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        dp = ev.msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        self.datapaths[dp.id] = dp
        self.mac_to_port.setdefault(dp.id, {})
        self.packet_in_count.setdefault(dp.id, 0)
        self.table_full_errors.setdefault(dp.id, 0)
        # Önceki koşudan kalan kuralları temizle, table-miss'i yaz.
        dp.send_msg(parser.OFPFlowMod(
            datapath=dp, command=ofp.OFPFC_DELETE, table_id=ofp.OFPTT_ALL,
            out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY, match=parser.OFPMatch()))
        actions = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)]
        self._add_flow(dp, PRIORITY_TABLE_MISS, parser.OFPMatch(), actions,
                       idle_timeout=0, flags=0)
        self.logger.info("anahtarlayıcı bağlandı: dpid=%s", dp.id)

    # ----------------------------------------------------------------- yardımcı
    def _add_flow(self, dp, priority, match, actions, buffer_id=None,
                  idle_timeout=IDLE_TIMEOUT, hard_timeout=HARD_TIMEOUT, flags=None):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        if flags is None:
            flags = ofp.OFPFF_SEND_FLOW_REM
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        kwargs = dict(datapath=dp, priority=priority, match=match, instructions=inst,
                      idle_timeout=idle_timeout, hard_timeout=hard_timeout, flags=flags)
        if buffer_id is not None and buffer_id != ofp.OFP_NO_BUFFER:
            kwargs["buffer_id"] = buffer_id
        dp.send_msg(parser.OFPFlowMod(**kwargs))

    @staticmethod
    def build_ip_match(parser, ip_pkt, l4_pkt):
        """Karar 3'e göre IPv4 eşlemesi. in_port eşlemeye katılmaz."""
        fields = dict(eth_type=ether_types.ETH_TYPE_IP, ipv4_src=ip_pkt.src,
                      ipv4_dst=ip_pkt.dst, ip_proto=ip_pkt.proto)
        if ip_pkt.proto == in_proto.IPPROTO_TCP and l4_pkt is not None:
            fields.update(tcp_src=l4_pkt.src_port, tcp_dst=l4_pkt.dst_port)
        elif ip_pkt.proto == in_proto.IPPROTO_UDP and l4_pkt is not None:
            fields.update(udp_src=l4_pkt.src_port, udp_dst=l4_pkt.dst_port)
        return parser.OFPMatch(**fields)

    # ---------------------------------------------------------------- PacketIn
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        dp = msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        in_port = msg.match["in_port"]
        self.packet_in_count[dp.id] = self.packet_in_count.get(dp.id, 0) + 1

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None or eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        port_table = self.mac_to_port.setdefault(dp.id, {})
        port_table[eth.src] = in_port
        out_port = port_table.get(eth.dst, ofp.OFPP_FLOOD)

        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if ip_pkt is not None:
            self.ip_to_location.setdefault(ip_pkt.src, (dp.id, in_port))
            if (ip_pkt.src, ip_pkt.dst, ip_pkt.proto) in self.blocked_sources:
                return  # engellenen kaynak: kural yazma, paketi iletme

        actions = [parser.OFPActionOutput(out_port)]

        if out_port != ofp.OFPP_FLOOD:
            if ip_pkt is not None:
                l4 = pkt.get_protocol(tcp.tcp) or pkt.get_protocol(udp.udp)
                match = self.build_ip_match(parser, ip_pkt, l4)
                priority = PRIORITY_IP
            else:
                match = parser.OFPMatch(in_port=in_port, eth_src=eth.src,
                                        eth_dst=eth.dst, eth_type=eth.ethertype)
                priority = PRIORITY_L2
            if msg.buffer_id != ofp.OFP_NO_BUFFER:
                self._add_flow(dp, priority, match, actions, buffer_id=msg.buffer_id)
                return
            self._add_flow(dp, priority, match, actions)

        data = msg.data if msg.buffer_id == ofp.OFP_NO_BUFFER else None
        dp.send_msg(parser.OFPPacketOut(datapath=dp, buffer_id=msg.buffer_id,
                                        in_port=in_port, actions=actions, data=data))

    # ------------------------------------------------------------------ hatalar
    @set_ev_cls(ofp_event.EventOFPErrorMsg, MAIN_DISPATCHER)
    def error_msg_handler(self, ev):
        msg = ev.msg
        dp = msg.datapath
        ofp = dp.ofproto
        if (msg.type == ofp.OFPET_FLOW_MOD_FAILED
                and msg.code == ofp.OFPFMFC_TABLE_FULL):
            n = self.table_full_errors.get(dp.id, 0) + 1
            self.table_full_errors[dp.id] = n
            # Tablo şişirmede saniyede çok hata gelir; her 100'de bir logla.
            if n == 1 or n % 100 == 0:
                self.logger.warning("tablo dolu: dpid=%s toplam_ret=%d t=%.3f",
                                    dp.id, n, time.time())
        else:
            self.logger.warning("OFPT_ERROR dpid=%s type=%s code=%s",
                                dp.id, msg.type, msg.code)
