#!/usr/bin/env python3
"""Meşru trafik üreticisi ve kurban/sunucu hizmetleri.

Tek bir Mininet host'unun namespace'inde çalışır; deney koşucusu her host için
ayrı başlatır. Sistem Python'u (3.14) ile koşar, Scapy/Ryu import etmez;
curl, iperf3 ve ping'i alt süreç olarak çağırır.

İki kip:

  server  Kurban (h1) ve ikinci sunucu (h2) üzerinde çalışır. HTTP, iperf3 ve
          UDP hizmetlerini açar ve istek bekler:
              python3 traffic/traffic_generator.py server
          (Arka planda bırakmak için host.cmd'de '&' ile başlatın.)

  client  Meşru istemciler (h3,h4,h5,h7,h8) üzerinde çalışır. Rastgele
          aralıklarla hedeflere HTTP, iperf3, ping ve DNS benzeri UDP/53
          trafiği üretir:
              python3 traffic/traffic_generator.py client \\
                  --targets 10.0.0.1,10.0.0.2 --duration 120

Trafik çeşitli ve rastgele olmalı (PROJE_PLANI.md Adım 4): aksi hâlde model
yalnızca "kurbana trafik var mı" sorusunu öğrenir. Bu yüzden istek araları
üstel dağılımdan (random.expovariate) çekilir, iperf3 süresi ve bant genişliği
değişkendir, istemci hedefini her turda rastgele seçer.
"""

import argparse
import os
import random
import signal
import socket
import threading
import subprocess
import sys
import time

HTTP_PORT = 80
IPERF_PORT = 5201
UDP_PORT = 53  # DNS benzeri kısa UDP istekleri için
VOICE_PORT = 16384  # ses/RTP yankısı: aynı boyutta yanıt (iki yönlü görüşme)
SINK_PORT = 5004  # dinler ama yanıt vermez (tek yönlü ses/yayın alıcısı gibi)
WWW_DIR = "/tmp/lowrate_www"

# İstemci davranışı için varsayılan parametreler (saniye, Mbit/s).
DEFAULTS = dict(
    http_mean_gap=4.0,       # HTTP istekleri arası ortalama süre
    iperf_mean_gap=20.0,     # iperf3 oturumları arası ortalama süre
    iperf_min_dur=3.0,
    iperf_max_dur=8.0,
    iperf_min_bw=1.0,        # düşük hızlı meşru UDP de olsun diye küçük
    iperf_max_bw=6.0,        # bağlantı 10 Mbit/s; tek akış onu doldurmasın
    ping_interval=1.0,       # sürekli düşük hızlı ICMP (RTT ölçümü de buradan)
    dns_mean_gap=5.0,        # DNS benzeri UDP/53 sorguları arası ortalama süre
    http_parallel=1,         # her HTTP turunda aynı anda açılan bağlantı (tarayıcı gibi)
    stream_pps=0,            # > 0: sürekli, iki yönlü düşük hızlı UDP akışı (ses gibi)
    stream_len=160,          # akış paketinin veri baytı (20 ms'lik G.711 ses paketi)
    stream_port=UDP_PORT,    # SINK_PORT: akış yanıtsız kalır (tek yönlü)
    stream_on=0,             # > 0: konuşma ve sessizlik dilimlerinin ortalama
    stream_off=0,            #      süreleri (s); sessizlikte paket gönderilmez
)
DNS_QUERY_LEN = (30, 60)     # bayt; gerçek DNS sorgularına yakın
DNS_REPLY_EXTRA = (40, 200)  # yanıt sorgudan bu kadar büyük (DNS yanıtı gibi)


# --------------------------------------------------------------------- sunucu
def _make_index():
    os.makedirs(WWW_DIR, exist_ok=True)
    # İstemcilerin çekmesi için birkaç farklı boyutta dosya.
    with open(os.path.join(WWW_DIR, "index.html"), "w") as fh:
        fh.write("<html><body>low-rate ddos testbed</body></html>\n")
    with open(os.path.join(WWW_DIR, "data.bin"), "wb") as fh:
        fh.write(os.urandom(256 * 1024))


def udp_echo_serve(sock, stop, reply_extra=DNS_REPLY_EXTRA):
    """DNS benzeri yanıt: gelen her sorguya sorgudan büyük bir yanıt döner.
    reply_extra=(0, 0) ise yanıt aynı boyuttadır (ses yankısı).

    Meşru düşük hızlı UDP trafiği (karar 16 bağlamı): bu olmadan meşru UDP
    yalnızca iperf3'ten ibaret kalır ve model düşük hızlı her UDP akışını
    saldırı sayar.
    """
    sock.settimeout(0.5)
    while not stop.is_set():
        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            continue
        except OSError:
            break
        extra = os.urandom(random.randint(*reply_extra))
        try:
            sock.sendto(data + extra, addr)
        except OSError:
            pass


def dns_query(target, port=None, timeout=1.0, return_sport=False):
    """Tek bir DNS benzeri sorgu. Her çağrı yeni soket = yeni kaynak port.

    (gönderilen bayt, alınan bayt[, kaynak port]) döndürür; yanıt yoksa 0.
    """
    port = UDP_PORT if port is None else port
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(timeout)
        s.connect((target, port))
        sport = s.getsockname()[1]
        query = os.urandom(random.randint(*DNS_QUERY_LEN))
        sent = s.send(query)
        try:
            got = len(s.recv(2048))
        except (socket.timeout, ConnectionRefusedError):
            got = 0
    finally:
        s.close()
    return (sent, got, sport) if return_sport else (sent, got)


def run_server():
    """HTTP, iperf3 ve DNS benzeri UDP hizmetlerini açar; sinyal gelene dek bekler."""
    _make_index()
    procs = []
    procs.append(subprocess.Popen(
        [sys.executable, "-m", "http.server", str(HTTP_PORT)],
        cwd=WWW_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    procs.append(subprocess.Popen(
        ["iperf3", "-s", "-p", str(IPERF_PORT)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    # UDP/53: DNS benzeri sorgulara yanıt veren yankı (önceki socat -u yalnızca
    # dinliyordu, yanıt dönmüyordu).
    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_sock.bind(("0.0.0.0", UDP_PORT))
    voice_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    voice_sock.bind(("0.0.0.0", VOICE_PORT))
    sink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sink.bind(("0.0.0.0", SINK_PORT))   # okunmaz; port açık olduğu için ICMP hatası dönmez
    udp_stop = threading.Event()
    udp_thread = threading.Thread(target=udp_echo_serve, args=(udp_sock, udp_stop),
                                  daemon=True)
    udp_thread.start()
    voice_thread = threading.Thread(target=udp_echo_serve, args=(voice_sock, udp_stop, (0, 0)),
                                    daemon=True)
    voice_thread.start()

    print("server: HTTP:%d iperf3:%d UDP:%d açık" % (HTTP_PORT, IPERF_PORT, UDP_PORT),
          flush=True)
    stop = {"flag": False}

    def _handle(_sig, _frame):
        stop["flag"] = True
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    try:
        while not stop["flag"]:
            time.sleep(0.5)
    finally:
        udp_stop.set()
        udp_thread.join(2)
        voice_thread.join(2)
        udp_sock.close()
        voice_sock.close()
        sink.close()
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()


# -------------------------------------------------------------------- istemci
def _have(binary):
    return subprocess.run(["which", binary], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def _http_request(target):
    url = random.choice(["/", "/index.html", "/data.bin"])
    subprocess.run(
        ["curl", "-s", "-o", os.devnull, "--max-time", "10",
         "http://%s:%d%s" % (target, HTTP_PORT, url)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _http_burst(target, n):
    """n paralel istek: gerçek tarayıcı gibi aynı anda çok sayıda kısa bağlantı."""
    threads = [threading.Thread(target=_http_request, args=(target,)) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def udp_stream(target, pps, deadline, size=160, port=None, clock=time.time, sleep=time.sleep,
               on_s=0, off_s=0):
    """Sabit kaynak portlu, sürekli UDP akışı; yankı sunucusu her pakete yanıt döner.
    on_s ve off_s > 0 ise üstel dağılımlı konuşma ve sessizlik dilimleri."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setblocking(False)
    s.connect((target, UDP_PORT if port is None else port))
    start, sent, total = clock(), 0, 0
    talk = on_s > 0 and off_s > 0
    talk_end = start + random.expovariate(1.0 / on_s) if talk else float("inf")
    try:
        while clock() < deadline:
            try:
                s.send(bytes(int(size)))
                while True:
                    s.recv(2048)      # yanıtları boşalt
            except OSError:
                pass
            sent += 1
            total += 1
            sleep(max(0.0, start + sent / float(pps) - clock()))
            if clock() >= talk_end:
                sleep(min(random.expovariate(1.0 / off_s), max(0.0, deadline - clock())))
                start, sent = clock(), 0
                talk_end = start + random.expovariate(1.0 / on_s)
    finally:
        s.close()
    return total


def _iperf_session(target, cfg):
    dur = random.uniform(cfg["iperf_min_dur"], cfg["iperf_max_dur"])
    bw = random.uniform(cfg["iperf_min_bw"], cfg["iperf_max_bw"])
    use_udp = random.random() < 0.4  # bazen düşük hızlı UDP oturumu
    cmd = ["iperf3", "-c", target, "-p", str(IPERF_PORT),
           "-t", "%.1f" % dur]
    if use_udp:
        cmd += ["-u", "-b", "%.1fM" % bw]
    else:
        cmd += ["-b", "%.1fM" % bw]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _ping_loop(targets, interval, deadline):
    """Her hedefe sürekli, düşük hızlı ping. Ayrı süreçler olarak çalışır."""
    procs = []
    remaining = max(1, int(deadline - time.time()))
    for t in targets:
        procs.append(subprocess.Popen(
            ["ping", "-i", str(interval), "-w", str(remaining), t],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    return procs


def run_client(targets, duration, cfg, seed=None):
    if seed is not None:
        random.seed(seed)
    if not _have("iperf3"):
        print("uyarı: iperf3 bulunamadı, iperf trafiği atlanacak", flush=True)
    deadline = time.time() + duration
    pings = _ping_loop(targets, cfg["ping_interval"], deadline)
    if cfg.get("stream_pps", 0) > 0:
        threading.Thread(target=udp_stream, daemon=True,
                         args=(targets[0], cfg["stream_pps"], deadline,
                               cfg.get("stream_len", 160),
                               int(cfg.get("stream_port", UDP_PORT))),
                         kwargs={"on_s": cfg.get("stream_on", 0),
                                 "off_s": cfg.get("stream_off", 0)}).start()
    next_http = time.time() + random.expovariate(1.0 / cfg["http_mean_gap"])
    next_iperf = time.time() + random.expovariate(1.0 / cfg["iperf_mean_gap"])
    next_dns = time.time() + random.expovariate(1.0 / cfg["dns_mean_gap"])
    try:
        while time.time() < deadline:
            now = time.time()
            if now >= next_http:
                if cfg.get("http_parallel", 1) > 1:
                    _http_burst(random.choice(targets), int(cfg["http_parallel"]))
                else:
                    _http_request(random.choice(targets))
                next_http = now + random.expovariate(1.0 / cfg["http_mean_gap"])
            if now >= next_iperf and _have("iperf3"):
                _iperf_session(random.choice(targets), cfg)
                next_iperf = time.time() + random.expovariate(1.0 / cfg["iperf_mean_gap"])
            if time.time() >= next_dns:
                dns_query(random.choice(targets))
                next_dns = time.time() + random.expovariate(1.0 / cfg["dns_mean_gap"])
            time.sleep(0.1)
    finally:
        for p in pings:
            p.terminate()
    print("client: %gs trafik üretildi, hedefler=%s" % (duration, ",".join(targets)),
          flush=True)


# ------------------------------------------------------------------------ CLI
def _add_cfg_args(parser):
    for key, val in DEFAULTS.items():
        parser.add_argument("--" + key.replace("_", "-"), type=float, default=val)


def _cfg_from_args(args):
    return {key: getattr(args, key) for key in DEFAULTS}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="mode", required=True)

    sub.add_parser("server", help="kurban/sunucu hizmetlerini aç")

    c = sub.add_parser("client", help="meşru istemci trafiği üret")
    c.add_argument("--targets", required=True,
                   help="virgülle ayrılmış hedef IP listesi")
    c.add_argument("--duration", type=float, default=120.0)
    c.add_argument("--seed", type=int, default=None,
                   help="tekrarlanabilirlik için rastgele tohum")
    _add_cfg_args(c)

    args = parser.parse_args(argv)
    if args.mode == "server":
        run_server()
    else:
        targets = [t.strip() for t in args.targets.split(",") if t.strip()]
        if not targets:
            parser.error("--targets boş olamaz")
        run_client(targets, args.duration, _cfg_from_args(args), seed=args.seed)


if __name__ == "__main__":
    main()
