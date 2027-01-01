# CLAUDE.md

Bu dosya, bu depoda çalışan Claude Code oturumları için proje bağlamını ve kurallarını içerir.

## Proje

SDN'de OpenFlow akış istatistikleri ve hafif makine öğrenmesi ile düşük oranlı DDoS (TCP SYN/ACK darbesi, yavaş UDP, düşük oranlı ICMP, akış tablosu şişirme) saldırılarının gerçek zamanlı tespiti ve yalnızca saldırgan akışın engellenmesi.

- Ders: Bilgisayar Ağları dönem projesi, 3 kişilik ekip
- Ayrıntılı yol haritası: [PROJE_PLANI.md](PROJE_PLANI.md). Hangi haftada ne yapılacağını oradan kontrol et.
- Öneri formu: `502631003_502631010_502631022.docx`. İlk sunum: `ilk_sunum_sdn_lowrate_ddos.pdf`

Başarı ölçütleri: düşük oranlı saldırıda F1 ≥ %75, mitigation latency (saldırı başlangıcı → DROP kuralı) < 10 s, engelleme sonrası meşru trafiğin bant genişliği ve RTT'sinin, SYN darbesi ve tablo şişirmede ayrıca yeni TCP bağlantısı kurma süresinin normale dönmesi (bu iki saldırı kurulu akışları değil yeni bağlantıları etkiler; `PROJE_PLANI.md` karar 15). Yavaş UDP ve düşük oranlı ICMP ağ metriklerini etkilemeyen gizli saldırılardır; bu ölçüt onlara uygulanmaz (karar 16).

Kapsam dışı: derin paket incelemesi (DPI), çoklu kontrolcü, fiziksel anahtarlayıcı.

## Ortam

- Çalışma ortamı **Ubuntu 26.04 LTS sanal makinesi** (`sdn-vm`). Mac ve Windows'tan Tailscale + SSH (VS Code Remote-SSH) ile bağlanılıyor. Kurulum adımları: [docs/ortam_kurulumu.md](docs/ortam_kurulumu.md). Mininet ve OVS yalnızca bu sanal makinede çalışır; Windows veya macOS'ta Mininet komutu çalıştırmaya çalışma.
- Kontrolcü: **Ryu 4.34**, `eventlet==0.30.2` ile, çalıştırıcı `ryu-manager`. os-ken kullanma: güncel sürümlerinde `osken-manager` ve örnek uygulamalar yok. Ryu'nun dahili `hub` modülü eventlet tabanlıdır; olay işleyicilerinde uzun süren bloklayıcı iş yapma, aksi hâlde tüm OpenFlow mesajları bekler. Model başlangıçta bir kez yüklenir; tahmin toplu ve kısa sürmeli.
- OpenFlow sürümü 1.3. Anahtarlayıcılar `--switch ovsk,protocols=OpenFlow13 --controller=remote,ip=127.0.0.1,port=6653` ile başlatılır.
- İki Python ortamı var:
  - **Sistem Python'u, 3.14 (`sudo` ile; Mininet 2.3.0, OVS 3.7.1):** Mininet topolojisi ve saldırı betikleri. Scapy apt'tan (`python3-scapy`) gelir. Bu kodda Ryu import etme.
  - **`.venv`, Python 3.9 (depo kökünde):** Ryu kontrolcüsü, ML eğitimi ve notebook'lar. Model eğitimi ve kontrolcü aynı ortamda olmalı; aksi hâlde `joblib` ile kaydedilen model açılmayabilir. Bu ortamda yazılan kod Python 3.9 ile uyumlu olmalı (ör. `match` ifadesi ve `X | Y` tip birleşimi kullanma).
- Python bağımlılıkları `env/requirements.txt` içinde (sabitlenmiş sürümler); yeni paket eklersen oraya da yaz. `eventlet` ve `setuptools` sürümlerini yükseltme.
- Alınan tasarım kararlarının tamamı ve gerekçeleri: `PROJE_PLANI.md` Bölüm 1. Bu kararlarla çelişen bir değişiklik yapmadan önce kullanıcıya sor.

### Root yetkisi

`mn`, `ovs-vsctl`, `ovs-ofctl` ve `hping3` root ister. Bunlar için `/etc/sudoers.d/mininet` altında şifresiz sudo tanımlı (tanımlı değilse komutu kullanıcıya bırak). Hiçbir zaman şifre girmeye veya sudoers'ı genişletmeye çalışma. `sudo python3 ...` (topoloji ve deney betikleri) bu listede olmayabilir; şifre sorarsa komutu kullanıcıya bırak.

### Sık kullanılan komutlar

```bash
sudo mn -c                                   # temizlik; açık ryu-manager'ı da öldürür, bu yüzden Ryu'yu başlatmadan ÖNCE çalıştır
sudo mn --topo tree,depth=2,fanout=3 --controller=remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13
                                             # kontrolcüsüz `mn` kullanma: ovs-testcontroller bilerek kurulu değil (6653 ile çakışır)
sudo ovs-ofctl -O OpenFlow13 dump-flows s1   # anahtarlayıcı kurallarını görme
source .venv/bin/activate && LOWRATE_DETECTOR=ml ryu-manager controller/sdn_ips_controller.py
                                             # dedektör: ml | threshold_volume | threshold_flow | none; günlük <out_dir>/mitigation_log.csv
# H5 veri toplama (sistem Python'u, root'suz; sudo'yu kendisi mutlak yollarla çağırır)
python3 experiments/collect.py --dry-run     # plan ve tahmini süre (52 koşu: 31 + 13 "-al" + 8 çeşitlendirilmiş, ~11 saat)
python3 experiments/collect.py --pilot       # kısa deneme -> data/raw/pilot/
python3 experiments/collect.py --resume      # tam toplama; başarılı koşuları atlar
.venv/bin/python ml/build_features.py data/raw/<run_id> --check   # oynatma = canlı mı
.venv/bin/python ml/prepare_all.py           # data/processed/dataset.csv.gz + collection_summary.csv
.venv/bin/python ml/insdn_experiment.py       # InSDN karşılaştırması (~7 dk; Ryu/Mininet kapalıyken); veri: data/raw/insdn/InSDN_DatasetCSV/*.csv
.venv/bin/python ml/insdn_checks.py           # InSDN sonuçlarının denetimi (~5 dk); yorum ve veri kaynağı: docs/insdn_deneyi.md
.venv/bin/python ml/train.py --evaluate-only  # kayıtlı modelleri eğitmeden yeniden değerlendir
.venv/bin/python ml/train.py                  # eşikler + 7 model, karşılaştırma, ml/models/model.joblib (Ryu/Mininet kapalıyken; ~5 dk)
# H8 canlı engelleme: kısa koşu (260 s) + özet
python3 experiments/collect.py --pilot --detector ml --only "^slow-udp test-al r1$" --out data/raw/ips_smoke
.venv/bin/python experiments/mitigation_report.py data/raw/ips_smoke/pilot/pilot_*
# H9 deney matrisi (sistem Python'u): 7 senaryo × 4 dedektör × 5 tekrar, 260 s koşu, ~12 saat -> data/raw/h9/
python3 experiments/h9.py --dry-run
python3 experiments/h9.py --resume            # yarıda kalırsa aynı komut; --poll-period 1 ile T karşılaştırması
python3 experiments/h9.py --detectors ml --al --only test-al --block-mode port   # port kapatma karşılaştırması (flow ile de çalıştır)
.venv/bin/python experiments/mitigation_report.py data/raw/h9/h9_* --csv experiments/results/h9/h9
python3 experiments/h9.py --hard --detectors ml-v2,ml-v2+gate --repeats 3 --resume   # UDP yanıt kontrolünün zor sınavı (~5 saat) -> data/raw/h9_hard/; sonuç: docs/udp_yanit_kontrolu.md
.venv/bin/python experiments/plots.py         # H9 grafikleri -> experiments/results/h9/fig_*.png; sonuçlar: docs/h9_sonuclari.md
```

## Depo yapısı

```
env/         kurulum betiği (setup.sh), requirements.txt
topology/    Mininet topolojisi
traffic/     meşru trafik ve saldırı üreticileri, senaryolar
controller/  Ryu uygulamaları (anahtarlama, istatistik, öznitelik, dedektörler, IPS)
ml/          ön işleme, eğitim, notebook'lar, modeller
data/        raw/ ve processed/ (Git'e girmez)
experiments/ deney koşucusu ve sonuçlar
docs/        rapor, sunum, diyagramlar
```

## Kurallar

### Telemetri ve öznitelikler
- Öznitelik hesabının tek kaynağı `controller/features.py`. Eğitim kodu ve canlı kontrolcü aynı fonksiyonları çağırır; öznitelik mantığını başka bir yerde yeniden yazma.
- Kural eşlemesi: TCP/UDP için 5'li (`ipv4_src, ipv4_dst, ip_proto`, L4 kaynak ve hedef port), ICMP için `ipv4_src, ipv4_dst, ip_proto`. MAC bazlı L2 kuralı yalnızca ARP ve IPv4 dışı trafik için.
- Normal kurallar: `idle_timeout=10`, `hard_timeout=0`, `priority` 1–10, `OFPFF_SEND_FLOW_REM` bayrağı.
- TCAM emülasyonu: her anahtarlayıcıda OVS `flow_limit=1000`, `overflow_policy=refuse` (`topology.py` ayarlar). Bu sınır olmadan tablo şişirme saldırısı etkisizdir; kaldırma.
- Kontrol kanalı emülasyonu: her köprünün tüm Controller satırlarında `controller_rate_limit=100`, `controller_burst_limit=25` (`topology.py` ve `run_scenario.py` ayarlar; karar 15). Bu olmadan tablo dolsa bile meşru akışlar kontrolcünün `PacketOut`'uyla iletilir ve tablo şişirme etkisiz görünür; kaldırma. Bu yüzden kontrolcünün gördüğü PacketIn hızı anahtarlayıcı başına ~100/s ile sınırlıdır.
- Sorgu periyodu T = 3 s. `EventOFPFlowRemoved` sorgu beklenmeden anında işlenir; kısa ömürlü saldırı akışları aksi hâlde istatistiğe girmez.
- Hız: yeni akışta ilk okumada `sayaç / süre`, sonraki okumalarda Δsayaç / ΔT. `packet_count = 0` ve süre ≈ 0 durumunda sıfıra bölme olmamalı.
- PacketIn sayısı anahtarlayıcı başına sayılır ve öznitelik olarak kullanılır.
- Bir akış yol üzerindeki her anahtarlayıcıda ayrı kural olarak görünür. Model girdisi ve tespit için yalnızca kaynağın bağlı olduğu kenar anahtarlayıcıdaki kayıt kullanılır; diğerleri yalnızca telemetri içindir (`PROJE_PLANI.md` karar 14).

### Makine öğrenmesi
- IP adresi, port ve zaman damgası model girdisi olmaz; yalnızca etiketleme ve analizde kullanılır.
- Train/test ayrımı koşu (run) veya zaman bazlıdır, rastgele satır bölme yapılmaz. Çapraz doğrulamada `GroupKFold` kullanılır.
- Model v2 (Random Forest, `ml/models/v2/`) donduruldu; teslimden önce yeniden eğitme veya değiştirme. `train.py` `ml/models/model.joblib`'in üzerine yazar.
- Ana metrik F1. Her model için çıkarım süresi de raporlanır.
- Model, ölçekleyici ve öznitelik sırası tek bir `joblib` dosyasında birlikte kaydedilir.

### Önleme
- DROP kuralı akış bazlıdır: `OFPMatch(eth_type=0x0800, ipv4_src=..., ipv4_dst=..., ip_proto=...)`, boş eylem listesi, `priority=100`, `hard_timeout` ile. Port kapatma yapılmaz; tek istisna H9 over-blocking karşılaştırmasıdır (`LOWRATE_BLOCK_MODE=port`, varsayılan `flow`). Hedef IP eşlemede: saldırganın başka hostlara meşru trafiği kesilmez ve DROP sayacını büyütüp engeli gereksiz yere yenilemez (`PROJE_PLANI.md` H8 uygulama notu). Onay penceresi ve engel anahtarı da `(ipv4_src, ipv4_dst, ip_proto)`.
- Normal kuralların önceliği 1–10 aralığında kalır.
- Onay kuralı: bir (kaynak, hedef, protokol) son 30 s içinde en az 2 tespit alınca engellenir (art arda pencere kuralı darbeli saldırıyı kaçırır). Değerler parametredir.
- Sıralama: önce saldırganın mevcut kuralları `OFPFC_DELETE` ile silinir, sonra DROP kuralı yazılır. Tablo `flow_limit`'e dayanmışsa (tablo şişirme) DROP kuralı aksi hâlde reddedilir. Engellenen kaynak için yeni yönlendirme kuralı yazılmaz.
- DROP kurallarının (priority 100) `FlowRemoved` olayları öznitelik verisi değildir; telemetriye katılmaz.
- UDP yanıt kontrolü (`ReplyGate`, `LOWRATE_REPLY_GATE=1`, varsayılan kapalı): modelin saldırı dediği, 200 paket/s altındaki ve yanıt alan UDP akışı engellenmez, yalnızca alarm üretir. Alarm engel sayılmaz. Sonuçları kontrolsüz v2 ile birlikte ver ve sistemi "ML + kural" diye adlandır.
- Kurban sunucu beyaz listededir; aynı kural için tekrar FlowMod gönderilmez.
- Dedektörler `controller/detectors.py` içinde ortak `predict` arayüzüyle durur: hacim eşiği, akış eşiği, ML. Karşılaştırma deneyleri bu üçüyle yapılır.
- Saldırganlar gerçek IP'lerini kullanır; IP sahteciliği ana kapsamda yok.

### Deneyler
- Saldırı betikleri başlangıç ve bitiş zamanını `attack_log.csv`'ye Unix zaman damgasıyla yazar; kontrolcü tespit ve kural yazma zamanlarını loglar. Etiketleme ve latency ölçümü bu iki loga dayanır, bu formatları değiştirirken iki tarafı da güncelle.
- Host rolleri (kurban, meşru istemciler, saldırganlar) `topology.py` içinde sabittir; değiştirirsen etiketleme betiğini de güncelle.
- Sonuç bildirirken ölçülen değeri ve kaç tekrardan geldiğini yaz; ölçülmemiş sonucu ölçülmüş gibi sunma.

### Git
- `main` her zaman çalışır durumda kalır. Geliştirme `feature/topology`, `feature/telemetry`, `feature/ml` gibi dallarda yapılır ve PR ile birleştirilir.
- `data/raw/`, `data/processed/`, büyük model dosyaları, `.pcap` dosyaları ve sanal ortamlar commit edilmez.
- Commit mesajları kısa ve Türkçe olabilir; ne değiştiğini söylemeli.

### Dil
- Belgeler, rapor ve commit mesajları Türkçe. Kod tanımlayıcıları (değişken, fonksiyon, dosya adları) İngilizce.
