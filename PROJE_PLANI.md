# Proje Uygulama Planı

**SDN'de OpenFlow Akış İstatistikleri ve Makine Öğrenmesi ile Düşük Oranlı DDoS Tespiti ve Önlenmesi**

Ekip: Baran Kurtuluş · Umut Ramazan · Ahmet Eren Üçüncü

Kaynak: `502631003_502631010_502631022.docx` (proje öneri formu) ve `ilk_sunum_sdn_lowrate_ddos.pdf` (ilk sunum).

---

## 0. Bitmiş proje neye benzeyecek

Mininet'te Open vSwitch anahtarlayıcılarından oluşan bir ağaç topolojisi çalışır. Anahtarlayıcıların akış tablosu kapasitesi, donanımdaki küçük TCAM'i taklit edecek şekilde sınırlandırılmıştır. Meşru istemciler iperf3, HTTP ve ping trafiği üretir. Saldırgan hostlar düşük oranlı TCP SYN/ACK darbeleri, yavaş UDP, düşük oranlı ICMP ve akış tablosu şişirme saldırıları yapar. Ryu kontrolcüsü 3 saniyede bir `OFPFlowStatsRequest` gönderir, silinen akışları `OFPFlowRemoved` ile anında yakalar, öznitelik çıkarır ve hafif bir modele (Random Forest veya XGBoost) verir. Model bir kaynağı saldırgan sayarsa kontrolcü `OFPMatch(ipv4_src=saldırgan, ipv4_dst=hedef, ip_proto=proto)` eşlemesiyle, yüksek öncelikli ve `hard_timeout`'lu bir DROP kuralı yazar. Meşru trafik aynı anahtarlayıcıda kesilmeden sürer.

Başarı ölçütleri (öneri formunda yazan hedefler):

| # | Ölçüt | Hedef |
|---|---|---|
| 1 | Düşük oranlı saldırıda F1-skoru | ≥ %75 (doğruluk da raporlanır) |
| 2 | Mitigation latency: saldırı başlangıcından DROP kuralının yazılmasına kadar | < 10 saniye |
| 3 | Engelleme sonrası meşru istemcinin bant genişliği ve ping süresi; SYN darbesi ve tablo şişirmede ayrıca yeni TCP bağlantısı kurma süresi | Normale döner, grafikle kanıtlanır. SYN darbesi ve tablo şişirme kurulu akışları (bant genişliği, RTT) değil, kontrol kanalını doldurarak yeni bağlantıların kurulmasını geciktirir (karar 15); bu ikisinde etki ve toparlanma bağlantı kurma süresiyle gösterilir. Yavaş UDP ve düşük oranlı ICMP ağa görünür zarar vermediği için bu ölçüt onlara uygulanmaz (karar 16). Öneri formundaki hedefin genişletilmesidir |

---

## 1. Alınan kararlar

Belgelerde açık kalan veya uygulamada sorun çıkaracak noktalar için verilen kararlar. Plandaki adımlar bunlara göre yazılmıştır.

| # | Konu | Karar | Gerekçe |
|---|---|---|---|
| 1 | Kontrolcü | **Ryu 4.34**, ayrı bir **Python 3.9** sanal ortamında (`.venv`), `eventlet==0.30.2` ile. ML eğitimi de aynı ortamda yapılır | os-ken ilk tercihti, ama güncel sürümünden (4.0.0, Kasım 2025 ve sonrası) `osken-manager` komutu kaldırılmış ve hiçbir sürümünde `simple_switch_13` gibi örnek uygulamalar yok; os-ken artık yalnızca OpenStack içine gömülü kullanım için geliştiriliyor. Ryu güncellenmiyor ama tam ve kararlı; öğreticiler ve örnekler birebir çalışır. Ryu yeni Python sürümleriyle sorun çıkardığı için 3.9 kullanılır. Kontrolcü ile model aynı ortamda eğitildiği için `joblib` sürüm uyumsuzluğu olmaz; scikit-learn, XGBoost ve pandas Python 3.9'u destekleyen sürümlerle kurulur. |
| 2 | Sorgu periyodu | **T = 3 s**; deneyde 1, 3, 5 s karşılaştırılır | Öneri formunda T değeri metne geçmemiş ("her saniyede bir (ör. )"); sunum ve risk bölümü 3 s diyor. |
| 3 | Kural granülaritesi | TCP/UDP: **5'li** (`ipv4_src, ipv4_dst, ip_proto, L4 kaynak/hedef port`). ICMP: `ipv4_src, ipv4_dst, ip_proto` | Ryu'nun örnek `simple_switch_13` uygulaması MAC bazlı kural yazar; IP/protokol düzeyinde istatistik çıkmaz. Portlar eşlemeye katılmazsa tablo şişirme saldırısı (hedef port değiştirerek) yeni kural üretmez ve deneyde etkisiz kalır. |
| 4 | TCAM emülasyonu | Her anahtarlayıcıda `flow_limit = 1000`, `overflow_policy = refuse` | OVS yazılımsal anahtarlayıcıdır, tablosu yüz binlerce kural alır. Sınır konmazsa tablo şişirme saldırısı tabloyu dolduramaz ve "TCAM dolar" etkisi görünmez. Raporda "TCAM kapasitesi `flow_limit` ile emüle edildi" diye belirtilir. |
| 5 | Zaman aşımları | Normal kurallar: `idle_timeout = 10 s`, `hard_timeout = 0`, `OFPFF_SEND_FLOW_REM`. DROP kuralları: `hard_timeout = 60 s` | Normal akışlarda `hard_timeout` sayaçları periyodik sıfırlar ve gereksiz PacketIn üretir. |
| 6 | Kısa ömürlü akışlar | `EventOFPFlowRemoved` sorgu beklenmeden işlenir; anahtarlayıcı düzeyinde **PacketIn hızı** öznitelik olarak eklenir | SYN darbesi ve tablo şişirme akışları iki sorgu arasında silinebilir. PacketIn artışı tablo şişirmenin en net işaretidir. |
| 7 | Hız hesabı | Yeni akışta ilk okumada `packet_count / duration`, sonraki okumalarda Δ / ΔT | İkinci okumayı beklemek tespiti bir periyot geciktirir. |
| 8 | Engelleme onayı | Bir kaynak, **son 30 s içinde en az 2 tespit** alınca engellenir | "Art arda k pencere" kuralı, arası 5–10 s sessiz geçen SYN darbelerini kaçırır. Bütçe: sorgu ≤ 3 s + ikinci tespit 3 s + işlem < 1 s ≈ 7 s < 10 s. |
| 9 | IP sahteciliği | Ana kapsamda **yok**: saldırganlar gerçek IP'lerini kullanır, tablo şişirmede kaynak IP sabit, hedef port değişir. İsteğe bağlı ek: IP source guard | `ipv4_src` ile engelleme sahte IP'de işe yaramaz. Source guard: kontrolcünün öğrendiği IP–port eşleşmesine uymayan paketler `in_port + eth_src` ile engellenir. Raporda sınır veya ek katkı olarak yazılır. |
| 10 | InSDN | Kontrolcüdeki model **kendi verimizle** eğitilir. InSDN, ortak özniteliklerle InSDN → InSDN deneyinde (zorunlu) ve InSDN → kendi verimiz genelleme deneyinde (zaman kalırsa) kullanılır | InSDN CICFlowMeter öznitelikleri içerir (~80), OpenFlow sayaçlarıyla birebir eşleşmez ve "düşük oranlı" sınıfı yoktur. Genelleme sonucunun düşük çıkması, ortama özgü veri toplamanın gerekçesi olarak tartışılır. |
| 11 | Baseline | İki eşik dedektörü: **hacim eşiği** (akışın PPS'i veya bayt/s'i) ve **akış eşiği** (kaynağın akış sayısı veya yeni akış hızı); eşikler meşru eğitim satırlarının 99,9. yüzdeliği. (İlk tasarım anahtarlayıcı toplamı ve 99. yüzdelikti; uygulanan tanım budur, `controller/detectors.py`.) Ek kontrol senaryosu: **yüksek hızlı UDP saldırısı** | Volumetrik saldırıda eşik de ML de başarılı olmalı; düşük oranlı senaryolarda eşiğin sustuğu, ML'in yakaladığı gösterilir. Sunumdaki "eşik neden susar" iddiasının kanıtı budur. |
| 12 | Modeller | Ana adaylar **Random Forest, XGBoost**. Karşılaştırma: Decision Tree, Logistic Regression, KNN, Gaussian NB, Linear SVM. İsteğe bağlı: PyTorch MLP. LSTM yok | Kontrolcüde her 3 s'de yüzlerce akış milisaniyeler içinde sınıflandırılmalı. LSTM 10 haftaya sığmaz ve kısa zaman serileri için fazla. Sonraki sunumdaki model bölümü bu gerekçeyle hazırlanır. |
| 13 | Topoloji ve host rolleri | Ağaç, derinlik 2, dallanma 3 (s1 çekirdek; s2, s3, s4 kenar), tüm bağlantılar 10 Mbit/s, 5 ms. **s2 (sunucu tarafı):** h1 kurban (HTTP, iperf3, UDP/53), h2 ikinci sunucu, h3 meşru istemci; s2'de saldırgan yok. **s3:** h4, h5 meşru, h6 saldırgan. **s4:** h7, h8 meşru, h9 saldırgan. Toplam 2 saldırgan, 5 meşru istemci, 2 sunucu | Saldırgan kurbanla aynı anahtarlayıcıda olursa trafiği çekirdeğe uğramaz; saldırganların yolu, tablo şişirmenin etkilediği tablolar ve tespit süreleri birbirinden farklılaşır, sonuçlar karşılaştırılamaz. Bu yerleşimde her saldırı kenar → s1 → s2 yolunu izler. Her saldırgan meşru istemcilerle aynı uplink'i paylaştığı için kenarda yazılan DROP kuralının meşru trafiği kurtardığı (başarı ölçütü 3) doğrudan görülür. İkinci sunucu, meşru trafiğin tek hedefe gitmesinden doğacak yapay örüntüyü azaltır. Topoloji, 2 vCPU'luk sanal makinede kontrolcü CPU ölçümlerini bozmamak için büyütülmez. |
| 14 | Çoklu anahtarlayıcı kaydı | Kurallar yol üzerindeki her anahtarlayıcıya yazıldığından bir akış istatistikte 2–3 kez görünür. **Model girdisi ve tespit için yalnızca kaynağın bağlı olduğu kenar anahtarlayıcıdaki kayıt** kullanılır; diğer anahtarlayıcıların kayıtları telemetri (tablo doluluğu, PacketIn) için tutulur | Aksi hâlde veri setinde neredeyse aynı satırlar çoğalır ve bir saldırgan tek periyotta birden çok tespit alarak "30 s içinde 2 tespit" onay kuralını tek okumayla geçer. |
| 15 | Kontrol kanalı darboğazı | Her anahtarlayıcının Controller satırlarında `controller_rate_limit = 100` PacketIn/s, `controller_burst_limit = 25` (OVS'nin izin verdiği en düşük değerler). `topology.py` ve `run_scenario.py` `flow_limit` ile birlikte uygular | Tek başına `flow_limit` tablo şişirmeyi etkisiz bırakıyordu (H4 ölçümü, Aralık 2026): tablo ~5 s'de 1000/1000'e doluyor ve kural reddediliyordu, ama kontrolcü her PacketIn'e `PacketOut` gönderdiği için kuralı yazılamayan meşru akışlar kontrolcü üzerinden kayıpsız iletildi (h7 → h1 yeni TCP bağlantısı saldırı altında da ~45 ms). Gerçek anahtarlayıcıda kontrolcüye giden yol anahtarlayıcı CPU'su ile sınırlıdır; bu ayar o darboğazı emüle eder. Sınırla aynı saldırıda bağlantı süresi 0,15–1,1 s'ye çıktı ve saldırı bitince 45 ms'ye döndü (tek koşu). SYN darbesi aynı mekanizmayla etkili oldu: 16 darbenin her biri bir yeni bağlantıyı 238–690 ms'ye yavaşlattı (ısınma medyanı 45 ms), ping RTT'si değişmedi (tek koşu). Yan etki: kontrolcüde sayılan PacketIn hızı anahtarlayıcı başına ~100/s ile sınırlıdır; PacketIn özniteliği bu tavanla yorumlanır. Raporda "kontrol kanalı kapasitesi `controller_rate_limit` ile emüle edildi" diye belirtilir. |
| 16 | Gizli saldırılar | **Yavaş UDP** (~20 paket/s, tek akış) ve **düşük oranlı ICMP** (~10 paket/s) ağ metriklerini etkilemez; amaçları ağı çökertmek değil, hacim eşiğinin altında kalarak hizmeti yavaşça meşgul etmek veya keşif yapmaktır. Bu ikisi için başarı ölçütü 1 (F1) ve 2 (latency) geçerlidir, ölçüt 3 ("normale dönme") uygulanmaz | H4 koşuları (Aralık 2026, her biri tek koşu): saldırı sırasında ping RTT ve yeni bağlantı süresi değişmedi (yavaş UDP: 40,3 → 40,2 ms ve 45,3 → 45,7 ms; düşük ICMP: 40,4 → 40,2 ms ve 44,9 → 44,9 ms), kayıp yok. Hızları artırılırsa "düşük oranlı" olmaktan çıkar ve hacim eşiğine yaklaşırlar; projenin iddiasıyla çelişir. Raporda tespit edilmesi gereken ama ağa görünür zarar vermeyen saldırılar olarak sunulur |

---

## 2. Görev dağılımı (önerilen)

Öneri formu üç modül tanımlıyor; her modüle bir sahip, diğer ikisine destek rolü verin.

| Modül | Sahip (öneri) | İçerik |
|---|---|---|
| 1. Topoloji ve trafik üretimi | Kişi A | `topology.py`, TCAM sınırı, `traffic_generator.py`, `attack_simulator.py`, senaryo betikleri |
| 2. Telemetri ve öznitelik çıkarımı | Kişi B | Ryu uygulaması, `stats_collector.py`, öznitelik hesabı, CSV kayıt, etiketleme |
| 3. Sınıflandırma ve önleme | Kişi C | Eşik dedektörleri, ön işleme, model eğitimi, model entegrasyonu, DROP mekanizması, değerlendirme |

Rapor ve sunum ortak yazılır; her kişi kendi modülünün bölümünü yazar.

---

## 3. Depo yapısı (hedef)

```
Low_Rate_DDOS_Detect/
├── README.md
├── docs/                    # öneri formu, sunumlar, mimari diyagram, rapor, ortam kurulumu
├── env/
│   ├── requirements.txt     # Ryu + ML kütüphaneleri (Python 3.9, pip freeze çıktısı)
│   └── setup.sh             # apt paketleri + sanal ortam kurulumu
├── topology/
│   └── topology.py
├── traffic/
│   ├── traffic_generator.py # meşru trafik
│   ├── attack_simulator.py  # düşük oranlı ve kontrol amaçlı volumetrik saldırılar (Scapy + hping3)
│   └── scenarios/           # senaryo tanımları (YAML/JSON)
├── controller/
│   ├── base_switch.py       # IP/protokol bazlı kural yazan anahtarlama
│   ├── stats_collector.py   # periyodik istatistik + FlowRemoved + CSV kayıt
│   ├── features.py          # öznitelik hesabı (eğitim ve canlı ortak kullanır)
│   ├── detectors.py         # eşik dedektörleri ve ML dedektörü (ortak arayüz)
│   └── sdn_ips_controller.py# karar + otomatik engelleme
├── ml/
│   ├── notebooks/           # EDA, ön işleme, model karşılaştırma
│   ├── preprocess.py
│   ├── train.py
│   └── models/              # .pkl / .pt (büyükse Git LFS veya .gitignore)
├── data/
│   ├── raw/                 # ham CSV logları (gitignore, örnek bir parça hariç)
│   └── processed/
├── experiments/
│   ├── h9.py                # senaryo × dedektör × tekrar koşucusu
│   └── results/             # grafikler, metrik tabloları
└── tests/
```

Kural: `features.py` hem eğitimde hem canlı kontrolcüde kullanılan tek kaynak olmalı. Öznitelikler iki yerde ayrı ayrı yazılırsa eğitim ile canlı tahmin birbirinden sapar.

Python ortamları: Mininet topolojisi ve saldırı betikleri `sudo` ile sistem Python'unda çalışır (Scapy için `python3-scapy` apt paketi). Bu sistem Python'u Ubuntu 26.04'ün kendi Python 3.14'üdür. Ryu kontrolcüsü ve ML kodu ise `~/Low_Rate_DDOS_Detect/.venv` içindeki Python 3.9 sanal ortamında çalışır. İki ortam birbirinden bağımsızdır; kontrolcü ile Mininet arasındaki iletişim yalnızca OpenFlow (TCP 6653) üzerindendir.

Dal yapısı: `main` her zaman çalışır; her modül için `feature/topology`, `feature/telemetry`, `feature/ml` dalları açılır ve Pull Request ile birleştirilir.

---

## 4. Adım adım plan

Hafta numaraları öneri formundaki 10 haftalık takvimle eşleşir.

### Adım 1 — Literatür ve mimari (1. hafta)

1. Kaynakçadaki beş makaleyi okuyun ve her biri için yarım sayfalık not çıkarın: hangi öznitelikleri kullanmışlar, hangi modeli, hangi sorgu periyodunu, hangi sonucu almışlar. Özellikle Braga ve diğerleri (2010) altı öznitelikli SOM yaklaşımını ve InSDN makalesinin öznitelik listesini inceleyin.
2. Düşük oranlı saldırı literatürüne en az bir kaynak ekleyin (örnek: Kuzmanovic ve Knightly, 2003, "Low-rate TCP-targeted DoS attacks", yani Shrew saldırısı). Mevcut kaynakçada düşük oranlı saldırıyı doğrudan anlatan bir makale yok.
3. OpenFlow 1.3 spesifikasyonunda şu mesajları inceleyin: `OFPFlowStatsRequest/Reply`, `OFPFlowMod`, `OFPFlowRemoved`, `OFPPacketIn`, `OFPTableStatsRequest`, `OFPMatch` alanları.
4. Mimari diyagramı çizin: Mininet (hostlar, TCAM sınırlı OVS) → OpenFlow kanalı → Ryu [anahtarlama, istatistik toplayıcı, öznitelik çıkarıcı, dedektör (eşik / ML), engelleyici] → CSV/log.
5. Öznitelik listesini kesinleştirin (Adım 5'teki tablo).

**Çıktı:** `docs/mimari.png`, `docs/oznitelik_listesi.md`, literatür notları.

### Adım 2 — Geliştirme ortamı (2. hafta)

Ayrıntılı kurulum: [docs/ortam_kurulumu.md](docs/ortam_kurulumu.md).

1. Her ekip üyesi Ubuntu 26.04 LTS sanal makinesini kurar (Windows'ta Hyper-V, Mac'te Multipass) ve ona VS Code Remote-SSH ile bağlanır.
2. Sistem paketleri:
   ```bash
   sudo apt update
   sudo apt install -y mininet openvswitch-switch hping3 iperf3 tshark git python3-pip python3-venv python3-scapy curl
   ```
3. Kontrolcü ve ML için Python 3.9 sanal ortamı (depo klasöründe; ayrıntılar ve yedek yol kurulum rehberinde):
   ```bash
   sudo add-apt-repository -y ppa:deadsnakes/ppa
   sudo apt install -y python3.9 python3.9-venv python3.9-dev
   python3.9 -m venv .venv
   source .venv/bin/activate
   pip install --upgrade pip wheel pbr "setuptools==67.6.1"
   pip install --no-build-isolation ryu==4.34 eventlet==0.30.2
   pip install scikit-learn xgboost pandas numpy matplotlib seaborn joblib psutil jupyter
   pip freeze > env/requirements.txt
   ```
   Eski setuptools ve `--no-build-isolation`, Ryu'nun yeni setuptools sürümleriyle kurulamaması sorununu önler. `eventlet==0.30.2` sabittir; yeni eventlet sürümleri Ryu'yu bozar. ML kütüphanelerinde pip, Python 3.9'u destekleyen en yeni sürümleri kendisi seçer. Çalışan sürüm seti `pip freeze` ile kaydedilir ve ekip bunu kullanır. PyTorch yalnızca MLP karşılaştırması yapılacaksa eklenir.
4. Ortamı doğrulayın. Bir terminalde `ryu-manager ryu.app.simple_switch_13`, diğerinde `sudo mn --topo tree,depth=2,fanout=3 --controller=remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13` → `pingall` %0 kayıp.
5. `env/setup.sh` yazın: apt paketleri, deadsnakes'ten Python 3.9, `.venv` oluşturma, `pbr` ve `setuptools==67.6.1` kurulumu, ardından `pip install --no-build-isolation -r env/requirements.txt`. Herkes ortamı bu betikle kurar; sürümler sabit kalır.
6. Depoya klasör iskeletini, `.gitignore`'u (veri, model, `__pycache__`, `.venv`) ve satır sonlarını sabitleyen `.gitattributes`'u (`* text=auto eol=lf`) ekleyin.

**Çıktı:** Çalışan test ortamı, kurulum betikleri, depo iskeleti.

### Adım 3 — Topoloji ve temel anahtarlama (3. hafta)

1. `topology.py`: Mininet Python API ile ağaç topolojisi: derinlik 2, dallanma 3 → 1 çekirdek + 3 kenar anahtarlayıcı, 9 host (karar 13). Bağlantılarda `TCLink` ile bant genişliği ve gecikme verin (10 Mbit/s, 5 ms) ki saldırının etkisi ölçülebilsin.
2. **TCAM emülasyonu:** Ağ başladıktan sonra her anahtarlayıcı için akış tablosu kapasitesini sınırlayın:
   ```bash
   sudo ovs-vsctl -- --id=@ft create Flow_Table flow_limit=1000 overflow_policy=refuse -- set Bridge s1 flow_tables=0=@ft
   ```
   `topology.py` bunu tüm anahtarlayıcılar için çalıştırsın; `flow_limit` parametre olarak verilebilsin. Tablo dolduğunda yeni kuralın reddedildiğini (`ovs-ofctl dump-flows` sayısı 1000'de sabitlenir, kontrolcüye `OFPT_ERROR` gelir) test edin.
   **Kontrol kanalı sınırı (karar 15):** `flow_limit` tek başına yetmez; kuralı reddedilen akışlar kontrolcünün `PacketOut`'uyla iletilmeye devam eder. Her köprünün tüm Controller satırlarına `controller_rate_limit=100`, `controller_burst_limit=25` uygulanır (ağ başladıktan sonra; Mininet köprü başına uzak kontrolcü + ptcp dinleyici olmak üzere iki satır açar).
3. Host rollerini sabitleyin ve belgeleyin (etiketleme buna dayanacak; yerleşim ve gerekçesi Bölüm 1, karar 13):
   - Kurban sunucu h1 (s2): HTTP sunucu (`python3 -m http.server 80`), `iperf3 -s` ve UDP/53 hizmeti
   - İkinci sunucu h2 (s2): meşru trafiğin ikinci hedefi
   - Meşru istemciler: h3 (s2), h4, h5 (s3), h7, h8 (s4)
   - Saldırganlar: h6 (s3), h9 (s4); her biri meşru istemcilerle aynı kenar anahtarlayıcıda (başarı ölçütü 3'ü göstermek için gerekli)
4. Anahtarlayıcıları `protocols=OpenFlow13` ile uzak kontrolcüye (`127.0.0.1:6653`) bağlayın.
5. `base_switch.py`: L2 learning mantığını (ARP ve IPv4 olmayan trafik için) koruyun. IPv4 paketleri için kuralı Bölüm 1, karar 3'teki eşlemeyle; `idle_timeout=10`, `hard_timeout=0`, `priority` 1–10 ve `OFPFF_SEND_FLOW_REM` bayrağıyla yazın. Öğrenilen IP → (dpid, port) eşleşmesini de tutun (engelleme ve isteğe bağlı source guard için).
6. Doğrulama: `pingall`, `sudo ovs-ofctl -O OpenFlow13 dump-flows s1` ile kuralların 5'li eşlemeyle yazıldığını görün.

**Çıktı:** `topology.py`, `base_switch.py`, doğrulanmış OpenFlow bağlantısı ve TCAM sınırı.

### Adım 4 — Trafik ve saldırı üretimi (4. hafta)

1. `traffic_generator.py` (meşru trafik). Gerçekçi ve çeşitli olmalı, yoksa model yalnızca "trafik var mı" sorusunu öğrenir:
   - HTTP: istemciler rastgele aralıklarla (`random.expovariate`) `curl`/`wget` isteği atar
   - iperf3: TCP ve düşük hızlı UDP oturumları, değişken süre ve bant genişliğiyle
   - ping: sürekli düşük hızlı ICMP (RTT ölçümü için de kullanılır)
   - İsteğe bağlı: kısa DNS benzeri UDP istekleri
2. `attack_simulator.py`. Her saldırı parametrik olsun (hız, darbe süresi, darbe aralığı, süre). Saldırganlar **kendi gerçek IP'lerini** kullanır (karar 9).
   - **TCP SYN/ACK darbesi:** Örnek: 0,5–1 s yüksek hızlı SYN patlaması, ardından 5–10 s sessizlik. `hping3 -S -p 80 --faster` komutunu `timeout` ile döngü içinde çalıştırın ya da Scapy ile darbe zamanlamasını doğrudan yazın. Ortalama hız meşru trafikten yüksek olmamalı.
   - **Yavaş UDP:** `hping3 --udp -p 53 -i u50000` (saniyede yaklaşık 20 paket) gibi, hacim eşiğinin hemen altında sürekli gönderim.
   - **Düşük oranlı ICMP:** Öneri formundaki kapsamda geçtiği için düşük hızlı ICMP akışı.
   - **OpenFlow tablo şişirme:** Scapy ile sabit kaynak IP'den, her pakette farklı hedef port kullanarak saniyede az paketle çok sayıda yeni akış açın. Her paket yeni bir kural ve `PacketIn` üretir; 1000 kurallık tablo dolunca meşru yeni akışlar kurulamaz.
   - **Kontrol senaryosu, yüksek hızlı UDP (volumetrik):** Eşik dedektörünün de yakalaması beklenen klasik saldırı (karar 11).
3. Her saldırı başlangıç ve bitiş zamanını Unix zaman damgasıyla bir log dosyasına yazsın (`attack_log.csv`: zaman, saldırgan IP, tür, parametreler). Bu dosya hem etiketleme hem mitigation latency ölçümü için temel veri.
4. Senaryo dosyaları: "yalnızca meşru", "meşru + SYN darbesi", "meşru + yavaş UDP", "meşru + düşük oranlı ICMP", "meşru + tablo şişirme", "meşru + karışık düşük oranlı", "meşru + volumetrik UDP". Her senaryo farklı parametre setleriyle tekrar koşulabilsin.
5. Saldırıların gerçekten etki yarattığını savunma kapalıyken ölçün: meşru istemcinin bant genişliği / RTT'si, yeni HTTP bağlantısı kurma süresi, tablo şişirmede `dump-flows` kural sayısı. Etkisi görülmeyen bir saldırının tespiti anlamsız olur. İstisna: yavaş UDP ve düşük oranlı ICMP tasarım gereği ağ metriklerini etkilemez (karar 16); bunlarda saldırı trafiğinin kurbana ulaştığını doğrulamak yeterlidir.

**Çıktı:** `traffic_generator.py`, `attack_simulator.py`, senaryo dosyaları, savunmasız durumdaki etki ölçümleri.

### Adım 5 — İstatistik toplama, öznitelik çıkarımı ve uçtan uca iskelet (5. hafta)

1. `stats_collector.py`: `EventOFPStateChange` ile bağlanan datapath'leri izleyin, `ryu.lib.hub.spawn` ile her T = 3 s'de bir tüm anahtarlayıcılara `OFPFlowStatsRequest` gönderin, `EventOFPFlowStatsReply` olayını işleyin.
2. `EventOFPFlowRemoved` olayını **ayrıca ve anında** işleyin: silinen akışın son sayaçlarından bir satır üretip karar fonksiyonuna verin (karar 6).
3. PacketIn sayısını anahtarlayıcı başına sayın; her periyotta hız olarak öznitelik setine ekleyin.
4. Her akışı anahtarlayıcı kimliği ve eşleme alanlarıyla tanımlayın, bir önceki okumayı bellekte tutun. Model girdisi ve tespit için yalnızca kaynağın bağlı olduğu kenar anahtarlayıcıdaki kaydı kullanın (karar 14). Öznitelikler:

| Öznitelik | Hesap | Düzey |
|---|---|---|
| Akış süresi | `duration_sec + duration_nsec·1e-9` | akış |
| PPS | ilk okuma: packet_count / süre; sonra Δpacket_count / ΔT | akış |
| BPS | ilk okuma: byte_count / süre; sonra Δbyte_count / ΔT | akış |
| Paket başına ortalama bayt | byte_count / packet_count | akış |
| Toplam paket, toplam bayt | sayaç değeri | akış |
| Protokol | ip_proto (one-hot) | akış |
| Akış bitti mi | FlowRemoved'dan mı geldi (0/1) | akış |
| Kaynak IP'nin açık akış sayısı | aynı ipv4_src'li akış sayısı | pencere |
| Kaynak IP'nin farklı hedef port sayısı | aynı ipv4_src'nin kullandığı farklı hedef port sayısı | pencere |
| Yeni akış hızı | pencere içindeki yeni akış sayısı / T | pencere / anahtarlayıcı |
| Tek paketli akış oranı | packet_count ≤ 2 olan akışların oranı | pencere |
| Çift yönlülük oranı | karşı yönde akışı olan akışların oranı | pencere |
| PacketIn hızı | kontrolcüye gelen PacketIn / T | anahtarlayıcı |
| Tablo doluluğu | aktif kural sayısı / flow_limit | anahtarlayıcı |

   Pencere ve anahtarlayıcı düzeyindeki öznitelikler öneri formunda yok, ama SYN darbesi ve tablo şişirmeyi akış başına sayaçlarla yakalamak zor; bunlar F1 hedefine ulaşmak için büyük olasılıkla gerekli. Hepsi OpenFlow mesajlarından türetildiği için "yalnızca OpenFlow istatistikleri" ilkesi korunur. `packet_count = 0` ve süre ≈ 0 durumlarında sıfıra bölme olmamalı.
5. Öznitelik kodunu `features.py` içine koyun, toplayıcı yalnızca bu modülü çağırsın.
6. Her satırı CSV'ye yazın: `timestamp, run_id, dpid, eşleme alanları, öznitelikler`.
7. **Etiketleme:** Satırı `attack_log.csv` ile birleştirerek etiketleyin: kaynak IP saldırgan IP'si ve zaman damgası saldırı aralığındaysa `1` ve saldırı türü, aksi hâlde `0`. Etiketlemeyi toplama sırasında değil, sonradan ayrı bir betikle yapın.
8. Her senaryoyu en az 3–5 kez, farklı parametrelerle ve 10–15 dakika koşturarak veri toplayın. Sınıf dengesine bakın.
9. Kontrolcü yükünü kaydedin: her sorgu döngüsünün süresi ve CPU kullanımı (`psutil`).
10. **Uçtan uca iskelet (Kişi C):** `detectors.py` içinde iki eşik dedektörünü (karar 11) ortak bir arayüzle (`predict(features) -> 0/1`) yazın ve basit bir DROP mekanizmasıyla bağlayın. Böylece model hazır olmadan tespit → engelleme zinciri 5. haftadan itibaren çalışır; 8. haftada yalnızca dedektör değişir.

**Çıktı:** `stats_collector.py`, `features.py`, `detectors.py` (eşik), ham CSV logları, etiketleme betiği, çalışan iskelet.

**Uygulama notu (H5):** Tasarım `docs/superpowers/specs/2026-12-13-h5-veri-toplama-design.md`, plan `docs/superpowers/plans/2026-12-13-h5-veri-toplama.md`. Toplayıcı ham sayaçları (`data/raw/<run_id>/raw_*.csv.gz`) ve canlı öznitelikleri (`features_live.csv.gz`) birlikte yazar; `ml/build_features.py` ham kayıttan öznitelikleri yeniden üretir ve canlıyla eşitliğini denetler, böylece öznitelik tanımı değişse de toplama tekrarlanmaz. Etiketleme `ml/label.py` (pencere `[start, end + 14 s]`), birleştirme `ml/prepare_all.py`. Koşu planı `experiments/collect_plan.py` (31 koşu × 720 s; saldırı başına 2 eğitim + 1 test varyantı), sürücü `experiments/collect.py`. Eşik dedektörleri (`detectors.py`, madde 10) toplanan meşru verinin yüzdeliklerinden sonra yazılacak.

### Adım 6 — Ön işleme ve öznitelik mühendisliği (6. hafta)

1. **Kendi verisi:** Eksik ve sonsuz değerleri temizleyin. Kategorik alanları kodlayın. IP, port, zaman damgası ve `run_id` gibi tanımlayıcıları model girdisinden çıkarın, yoksa model saldırgan IP'sini ezberler.
2. **Train/test ayrımı:** Rastgele satır bölmeyin. Aynı akışın ardışık okumaları neredeyse aynıdır ve rastgele bölme sızıntıya (leakage) yol açar. Koşu bazlı ayırın: örneğin koşuların %70'i eğitim, %30'u test. Ayrıca en az bir saldırı parametre setini yalnızca teste koyun.
3. **InSDN:** Veri setini indirin, OpenFlow sayaçlarıyla eşleşebilen öznitelikleri seçin (Flow Duration, Tot Fwd/Bwd Pkts, TotLen, Flow Pkts/s, Flow Byts/s, Pkt Len Mean), DoS/DDoS ve normal sınıflarını alın. Ayrı bir notebook'ta inceleyin.
4. EDA: Saldırı ve meşru dağılımlarını karşılaştırın (kutu grafiği, korelasyon matrisi, öznitelik önemi). Düşük oranlı saldırıların PPS/BPS dağılımının meşru trafikle örtüştüğünü gösteren grafik, raporda "eşik neden susar" kısmını destekler.
5. Ölçekleme gerektiren modeller (LR, SVM, KNN, MLP) için `StandardScaler`'ı yalnızca eğitim verisine uydurun ve kaydedin.

**Çıktı:** `data/processed/*.csv`, `ml/notebooks/01_eda.ipynb`, `ml/preprocess.py`.

### Adım 7 — Model eğitimi ve karşılaştırma (7. hafta)

1. **Baseline:** İki eşik dedektörü (karar 11), aynı test verisinde değerlendirilir.
2. **Modeller:** Random Forest, XGBoost (ana adaylar); Decision Tree, Logistic Regression, KNN, Gaussian NB, Linear SVM (karşılaştırma). İsteğe bağlı: PyTorch ile küçük bir MLP.
3. Her model için `GridSearchCV` veya `RandomizedSearchCV` ile hiperparametre araması yapın. Çapraz doğrulamada `GroupKFold` kullanın (grup = `run_id`).
4. **Metrikler:** F1 (ana metrik), doğruluk, kesinlik, duyarlılık, ROC-AUC, saldırı türüne göre F1, 1000 akışlık toplu tahminin süresi (ms) ve model dosya boyutu.
5. Deneyler:
   - Kendi verisi → kendi verisi (asıl sonuç)
   - InSDN → InSDN, ortak özniteliklerle (literatürle karşılaştırma; zorunlu)
   - InSDN ile eğit, kendi verisinde test et (genelleme; zaman kalırsa)
6. Kontrolcüye girecek modeli seçin: F1 ≥ %75 olan en hızlı model.
7. `joblib.dump` ile modeli, ölçekleyiciyi ve öznitelik sırasını tek bir dosyaya kaydedin. Eğitim, kontrolcüyle aynı `.venv` ortamında yapılır (karar 1).

**Çıktı:** `ml/train.py`, `ml/models/model.joblib`, karşılaştırma tablosu, confusion matrix ve ROC grafikleri.

**Uygulama notu (H6–H7):** Tasarım `docs/superpowers/specs/2026-12-14-h6-h7-model-egitimi-design.md`, plan `docs/superpowers/plans/2026-12-14-h6-h7-model-egitimi.md`. Ön işleme `ml/preprocess.py` (label=−1 ve attack_side_effect satırları atılır; train'de table_flood/syn_pulse koşu başına %20'ye indirilir; her saldırı türü eşit toplam ağırlık alır), dedektörler ve kaynak bazlı onay penceresi `controller/detectors.py` (eşikler meşru train satırlarının p99,9'u), değerlendirme `ml/evaluate.py` (satır, saldırı türü ve bölüm düzeyi), eğitim `ml/train.py`, EDA `ml/notebooks/01_eda.ipynb` (`make_eda.py` üretir). Seçim ölçütü tür bazlı F1 ortalaması (`macro_type_f1`) hem tüm testte hem zor (`-al`) test koşularında ≥ %75 olan ve test kümesinde hiç meşru kaynak engellemeyen en hızlı model. Sonuçlar `experiments/results/ml/`. InSDN deneyi yapıldı (`ml/insdn_experiment.py`, denetimler `ml/insdn_checks.py`); sonuçlar ve sınırlar `docs/insdn_deneyi.md`. Adım 6.3'teki inceleme notebook yerine bu belgede ve denetim betiğindedir. Ek toplama (9 `-al` koşusu): saldırgan hostlar saldırırken h2'ye meşru trafik de üretir, ICMP saldırısı ping boyutundadır (98 bayt); etiketleme saldırı satırı için hedefin kurban olmasını da ister. İlk modeller bu koşularda yavaş UDP ve ICMP'yi hiç yakalayamadı (emülasyon izine bağımlılık); tüm 40 koşuyla yeniden eğitildi. İkinci ek toplama: yavaş UDP ve ICMP için 4 `-al` eğitim koşusu daha (toplam 44). Seçilen model XGBoost: 45/45 saldırı engellendi, en uzun gecikme 8,4 s, yanlış engelleme 0. Değerlendirme 29 Aralık 2026'da hedef IP'li anahtara geçirildi (canlı IPS ile aynı); XGBoost sonucu değişmedi, hacim eşiği 5/45 yerine 3/45 oldu.

**Model v2 (30 Aralık 2026, dondurulan sürüm):** v1 (yukarıdaki XGBoost) sürekli UDP, sık ping ve sessiz istemci gibi meşru davranışları saldırı saydığı için 8 çeşitlendirilmiş koşu eklendi (`experiments/diverse_plan.py`; toplam 52 koşu: 34 eğitim, 18 test). Seçim kuralına önce 10 s içinde engellenen saldırı sayısı eklendi. Random Forest seçildi: 48/48 saldırı 10 s içinde (XGBoost 45/48), tür bazlı F1 0,877 (zor koşularda 0,952), çevrimdışı testte 4 yanlış engel.

### Adım 8 — Kontrolcü entegrasyonu ve otomatik engelleme (8. hafta)

1. `sdn_ips_controller.py`: `base_switch`, `stats_collector` ve `detectors`'ı birleştiren tek bir Ryu uygulaması yazın. Dedektör komut satırından seçilsin (`ml`, `threshold_volume`, `threshold_flow`, `none`). Model başlangıçta bir kez yüklensin.
2. Her istatistik yanıtında ve her FlowRemoved olayında: öznitelik çıkar (`features.py`) → toplu tahmin (tüm akışlar tek `predict` çağrısında) → karar.
3. **Engelleme onayı:** Bir kaynak, son 30 s içinde en az 2 saldırı tespiti alınca engellenir (karar 8). Bu değerler parametre olsun; Adım 9'da latency ve yanlış pozitif dengesine göre ayarlanır.
4. **Engelleme kuralı:**
   ```python
   match = parser.OFPMatch(eth_type=0x0800, ipv4_src=attacker_ip, ipv4_dst=target_ip,
                           ip_proto=proto)
   mod = parser.OFPFlowMod(datapath=dp, priority=100, match=match,
                           instructions=[],      # boş eylem = DROP
                           hard_timeout=60, flags=ofp.OFPFF_SEND_FLOW_REM)
   ```
   Kuralı saldırganın bağlı olduğu kenar anahtarlayıcıya (öğrenilen IP → dpid eşleşmesinden) yazın; tüm anahtarlayıcılara yazmak isteğe bağlı. Normal kuralların önceliği 1–10 aralığında kalır.
5. Aynı kural için tekrar FlowMod göndermemek üzere engellenenler listesi tutun. Kurban sunucu ve kontrolcü için beyaz liste ekleyin. `hard_timeout` dolunca saldırı sürüyorsa kural yeniden yazılır.
6. **Sıralama: önce sil, sonra DROP yaz.** Tablo şişirme saldırısında tablo `flow_limit`'e dayanmış olur ve `overflow_policy=refuse` nedeniyle DROP kuralı da reddedilir. Bu yüzden aynı işleyici içinde önce o kaynağın mevcut kurallarını `OFPFC_DELETE` (eşleme: DROP ile aynı, `ipv4_src, ipv4_dst, ip_proto`) ile silin, ardından DROP kuralını yazın. OVS aynı bağlantıdaki mesajları sırayla işler; Ryu da işleyiciyi bölmeden çalıştırdığı için arada başka kural girmez. Engellenen bir kaynak için PacketIn geldiğinde yeni yönlendirme kuralı yazmayın. Kontrolcüye `OFPT_ERROR` (tablo dolu) gelirse loglayın; bu, saldırının etkisini gösteren bir ölçümdür.
7. Her olayı zaman damgasıyla loglayın: ilk tespit zamanı, kural yazılma zamanı, kaynak IP, protokol, dedektör, model güven skoru.
8. **İsteğe bağlı, IP source guard:** Kaynak IP'si o portta öğrenilen IP'yle uyuşmayan paketleri `in_port + eth_src` ile engelleyin (karar 9).

**Çıktı:** Gerçek zamanlı çalışan `sdn_ips_controller.py`.

**Uygulama notu (H8):** Tasarım `docs/superpowers/specs/2026-12-14-h8-ips-kontrolcu-design.md`, plan `docs/superpowers/plans/2026-12-14-h8-ips-kontrolcu.md`. Karar mantığı Ryu'suz `controller/ips_core.py`'de (toplu tahmin, `(ipv4_src, ipv4_dst, ip_proto)` anahtarlı onay penceresi, beyaz liste, DROP yenileme). `sdn_ips_controller.py` `StatsCollector`'ı genişletir; dedektör `LOWRATE_DETECTOR` ile seçilir. Engelleme: kaynaktan o hedefe o protokoldeki kurallar tüm anahtarlayıcılarda silinir, DROP kenar anahtarlayıcıya yazılır (konum bilinmiyorsa hepsine). Engel (kaynak, hedef, protokol) bazlıdır; saldırganın diğer protokollerdeki ve diğer hostlara giden trafiği PacketIn'de yönlendirilmeye devam eder. DROP yenileme sayaç yöntemiyle: kural süresi (60 s) dolarken sayaç son 10 s içinde arttıysa ya da son sayaç son görülenden büyükse kural yeniden yazılır, değilse engel kalkar. FlowRemoved satırları 0,5 s'de bir toplu tahmin edilir. Kararlar `mitigation_log.csv`'ye yazılır; `experiments/mitigation_report.py` saldırı başına engel ve gecikmeyi, `collect.py --detector` canlı koşuyu verir. Duman testi 1 (ML, 260 s pilot, her senaryo 1 tekrar; DROP eşlemesi o sırada `ipv4_src, ip_proto`): `table-flood test` 5,3 s, `slow-udp test-al` 5,1 s'de engellendi; meşru kaynak engellenmedi. `-al` koşusunda UDP engelinden 6 s sonra saldırgan h6'nın ICMP'si de engellendi (skor 0,57) ve yenilendi. Duman testi 2 (IPS koşularında silme nedenli FlowRemoved'lar öznitelikten çıkarıldıktan sonra): 4,9 s ve 5,1 s, yanlış engel yok, canlı = oynatma; ICMP engeli sürdü, UDP ve ICMP engelleri 260 s boyunca hiç kalkmadı. Neden: engellenen ICMP h6 → h1 akışıydı (~280 baytlık paketler); h1'in DNS yanıtlarına h6'nın çekirdeğinin döndürdüğü ICMP port-unreachable, yani saldırının yan ürünü. `(ipv4_src, ip_proto)` DROP'u bu yan ürünle birlikte h6'nın h2'ye meşru ping'ini de kesiyordu; h6'nın h2'ye meşru ping ve DNS trafiği DROP sayaçlarını büyüttüğü için iki engel de saldırı bittikten sonra yenilendi. Çözüm: eşleme ve engel anahtarına `ipv4_dst` eklendi; yalnızca saldırgan → hedef trafiği kesilir ve sayaç yalnızca onu sayar. Çevrimdışı değerlendirme (`ml/evaluate.py`) `(ipv4_src, ip_proto)` anahtarını korur; saldırganların tek hedefi olduğu bu senaryolarda iki anahtar saldırı bölümleri için aynı sonucu verir. Duman testi 3 (hedef IP eşlemede, ML, 260 s, her senaryo 1 tekrar): `table-flood test` 5,3 s, `slow-udp test-al` 5,1 s'de engellendi; yanlış engel yok, ICMP tespiti ve engeli yok, canlı = oynatma (11001 ve 11112 satır). Her iki engel saldırı bitimine (+120 s) kadar iki kez yenilendi ve +186 s'de sayaç durduğu için kalktı. `low-icmp test r2` (aynı koşullar, 1 tekrar): 5,6 s'de engellendi (skor 0,998), yanlış engel yok, +186 s'de kalktı, canlı = oynatma (9569 satır). Bu senaryoda saldırganın başka hosta ICMP trafiği olmadığından hedef bazlı engelin meşru ping'i koruduğu burada sınanmadı; bunu `-al` koşuları gösterir. `syn-pulse test r1` ve `syn-pulse test-al r1` (aynı koşullar, 17 darbe, 1'er tekrar): ikisi de ilk darbeden 4,9 s sonra engellendi, yanlış engel yok, engel +185 s'de kalktı, canlı = oynatma (10070 ve 11127 satır). `-al` koşusunda saldırganın h1'e TCP akışı engelden sonra görülmedi; h2'ye TCP, UDP ve ICMP trafiği engel boyunca sürdü (engel sonrası 275, 174 ve 65 satır). Aynı koşuda h6 → h2 UDP (meşru DNS) bir kez tespit edildi (skor 0,57); ikinci tespit gelmediği için engellenmedi.

### Adım 9 — Uçtan uca testler ve ölçümler (9. hafta)

1. `experiments/h9.py` (her koşuda): `sudo mn -c` → kontrolcüyü seçilen dedektörle başlat → topolojiyi kur → meşru trafiği başlat → 60 s bekle → saldırıyı başlat → 120 s sürdür → durdur → logları topla. Sıra önemli: `sudo mn -c` açık `ryu-manager`'ı da öldürür, bu yüzden kontrolcüden önce çalışmalı; kontrolcü de topolojiden önce açık olmalı ki anahtarlayıcılar bağlanınca ilk kuralları alabilsin. Her senaryo × dedektör kombinasyonunu en az 5 kez koşturun ve ortalama ile standart sapmayı raporlayın.
2. **Ölçümler:**
   - **Mitigation latency:** `kural_yazılma_zamanı − attack_log'daki başlangıç zamanı`. Her şey aynı makinede çalıştığı için saatler senkron.
   - **Canlı tespit F1:** Engellenen ve engellenmeyen kaynaklar, saldırgan ve meşru listeleriyle karşılaştırılarak hesaplanır.
   - **Meşru trafik kurtarma:** Saldırganla aynı anahtarlayıcıdaki istemcide `iperf3 -i 1` bant genişliği ve `ping` RTT zaman serisi, saldırı öncesi, sırası ve sonrası için. SYN darbesi ve tablo şişirmede ayrıca probe'un saniyede bir ölçtüğü yeni TCP bağlantısı kurma süresi (`<senaryo>_connect.txt`); bu saldırılarda etki asıl burada görünür (başarı ölçütü 3). Ölçüm iperf3'ü bağlantıyı doyuracak hızda çalıştırmamalı; aksi hâlde RTT'yi saldırı değil iperf3 kuyruğu şişirir.
   - **Kontrolcü yükü:** CPU ve bellek kullanımı, sorgu döngüsü süresi, model çıkarım süresi.
   - **Akış tablosu doluluğu:** Zaman içindeki kural sayısı / flow_limit (özellikle tablo şişirme senaryosunda).
3. **Karşılaştırmalar:**
   - Savunmasız / hacim eşiği / akış eşiği / ML: her saldırı türü için. Beklenen tablo: volumetrik saldırıda hepsi yakalar, düşük oranlı saldırılarda eşikler kaçırır.
   - Sorgu periyodu: T = 1, 3, 5 s (gecikme ve CPU dengesi)
   - Akış bazlı engelleme / port kapatma (meşru kullanıcıya etkisi: over-blocking riskinin kanıtı). `h9.py --block-mode port`, `-al` senaryolarıyla: kenar anahtarlayıcıda `in_port` eşlemeli süreli DROP. Her portta tek host olduğundan ölçülen, saldırgan hostun kendi meşru trafiğinin kesilmesidir
   - İsteğe bağlı: `flow_limit` = 500 / 1000 / 2000
4. **Grafikler:** confusion matrix, ROC eğrileri, model karşılaştırma bar grafiği, dedektör × saldırı türü tespit tablosu, mitigation latency kutu grafiği, bant genişliği, RTT ve bağlantı kurma süresi zaman serisi (saldırı başlangıcı ve engelleme anı dikey çizgilerle), CPU zaman serisi, tablo doluluğu grafiği.

**Çıktı:** `experiments/results/` altında grafikler ve metrik tabloları.

**Hazırlık notu (H9, 29 Aralık 2026):** Bağımsız inceleme sonrası koşucu `experiments/h9.py`, probe okuma `experiments/probe_metrics.py`, özet `experiments/mitigation_report.py --csv`. Bant genişliği, probe istemcisinden kurbana 1 Mbit/s sabit TCP akışıyla sunucuda ölçülür (port 5202). Reddedilen DROP her sorgu döngüsünde yeniden denenir. Canlı F1'in birimi koşudaki (kaynak, hedef, protokol) üçlüsüdür. Pilotlar (her biri **1 tekrar**, 260 s; istatistik değil, çalışırlık denemesi):

| Dedektör | Senaryo | Engel gecikmesi | Not |
|---|---|---|---|
| none | table-flood test | engel yok | tablo 1000/1000; saldırı boyunca bağlantı medyanı 1060 ms (öncesi 45 ms) |
| threshold_flow | table-flood test | 10,4 s | tablo doluyken (1000/1000) DROP ilk denemede kabul edildi; 10 s ölçütü aşıldı |
| threshold_volume | volumetric-udp v1 | 4,1 s | 4 meşru (kaynak, hedef, protokol) üçlüsü yanlış engellendi |
| ml | table-flood test-al | 6,9 s | bağlantı medyanı engelden önce 351 ms, sonra 44 ms; yanlış engel ve yan etki 0 |
| ml | mixed v1 | 3,9 / 3,9 / 3,3 s | üç saldırı da engellendi; h6'nın kurbana ICMP'si de engellendi (yavaş UDP yanıtlarına dönen paketler) |
| ml | legit_only v1 | - | yanlış engel 0 |
| ml, port modu | table-flood test-al | 3,9 s | saldırganın h2'ye meşru akışı dakikada 26'dan 3'e indi, saldırı bitince de kesik kaldı (akış modunda 26 → 33) |

T = 1 ve 5 s karşılaştırmasında model T = 3 s ile eğitildiği için öznitelik kayması da sonuca girer. Grafikleri `experiments/plots.py` çizer.

**Sonuç notu (H9, 30–31 Aralık 2026):** 241 ana koşu ve 48 bağımsız sınav koşusu tamamlandı; sayılar, grafikler ve sınırlar `docs/h9_sonuclari.md`. Model v2 (Random Forest) ana matriste (T = 3 s) 52/52 saldırıyı en uzun 7,3 s'de, yanlış engel olmadan engelledi. Bağımsız sınavda 12/12 saldırıyı engelledi, ama sürekli meşru UDP akışlarını da engellediği için canlı F1 0,50'de kaldı. Bu, bilinen sınır olarak kabul edildi; model teslimden önce değiştirilmez.

### Adım 10 — Rapor, dokümantasyon ve sunum (10. hafta)

1. **IEEE formatında final raporu** (IEEE conference LaTeX şablonu veya Overleaf). Bölümler: Özet, Giriş, İlgili Çalışmalar, Arka Plan (SDN, OpenFlow, düşük oranlı DDoS), Sistem Mimarisi, Yöntem (topoloji, TCAM emülasyonu, trafik, öznitelikler, modeller, önleme), Deney Kurulumu, Sonuçlar, Tartışma (sınırlar: sahte IP, tek kontrolcü, emülasyon, InSDN uyumsuzluğu), Sonuç ve Gelecek Çalışma, Kaynakça.
2. **README.md:** amaç, mimari diyagram, kurulum (bkz. `docs/ortam_kurulumu.md`), tek komutla demo, depo yapısı, sonuç özeti, ekip.
3. **Final sunumu:** İlk sunumun yapısını koruyun ve şunları ekleyin: mimari, öznitelikler, model karşılaştırması, eşik ve ML karşılaştırması, canlı demo veya kayıt (saldırı → tespit → DROP → bant genişliğinin geri gelmesi), başarı ölçütleri tablosu (hedef ve ölçülen değer).
4. Yedek olarak demo videosu kaydedin; canlı demo Mininet'te aksayabilir.
5. Veri setinin küçük bir örneğini ve eğitilmiş modeli depoya ekleyin (öneri formunda teslim edilecek çıktılar arasında).

**Çıktı:** Final raporu (PDF), eksiksiz GitHub deposu, sunum dosyası, demo videosu.

---

## 5. Riskler ve önlemler (öneri formundakilere ek olarak)

| Risk | Belirti | Önlem |
|---|---|---|
| Ryu kurulumu veya açılışı başarısız | `pip install ryu` derleme hatası, `ryu-manager` açılırken import hatası | Eski setuptools + `--no-build-isolation`, `eventlet==0.30.2`; çalışan sürüm setini `requirements.txt`'ye sabitleme ve ekipte yalnızca onu kullanma |
| Python 3.9 bulunamıyor | deadsnakes PPA'da paket yok | `uv` ile Python 3.9 kurulumu (kurulum rehberindeki yedek yol) |
| Model kontrolcüde açılmıyor | `joblib.load` sürüm uyarısı veya hatası | Eğitim ve kontrolcü aynı `.venv`'de; `requirements.txt` sabit |
| Tablo şişirme etkisiz | Kural sayısı artıyor ama meşru trafik etkilenmiyor | `flow_limit` ve `controller_rate_limit` ayarlarını kontrol etme (karar 15: yalnızca `flow_limit` varken meşru akışlar kontrolcü üzerinden iletilir ve etki görünmez); 5'li eşlemenin aktif olduğunu `dump-flows` ile doğrulama |
| Kısa akışlar sorguda görünmüyor | SYN darbesi verisi neredeyse boş | `OFPFF_SEND_FLOW_REM` + `EventOFPFlowRemoved` anında işleme |
| Darbeli saldırı onay kuralını geçemiyor | SYN darbesi tespit ediliyor ama engellenmiyor | Zaman pencereli onay (son 30 s'de 2 tespit), pencere süresini ayarlama |
| Veri sızıntısı nedeniyle şişkin F1 | Offline F1 %99, canlı test çok kötü | Koşu bazlı bölme, IP ve port özniteliklerini çıkarma |
| Saldırı etkisiz kalıyor | Meşru bant genişliği düşmüyor | Bağlantı kapasitesini `TCLink` ile sınırlama, saldırı parametrelerini ayarlama, etkiyi önce ölçme |
| Ekip ortamları farklı | "Bende çalışıyor" sorunu | Herkes `docs/ortam_kurulumu.md` ve `env/setup.sh` ile kurar |
| Takvim kayması | 8. haftada entegrasyon yetişmiyor | 5. haftadan itibaren eşik dedektörlü iskelet çalışır; model sonradan takılır |

---

## 6. Haftalık kontrol listesi

- [ ] **H1** Literatür notları, mimari diyagram, öznitelik listesi
- [x] **H2** Ubuntu VM, Mininet, OVS, Ryu (Python 3.9) çalışıyor; `setup.sh`, `requirements.txt`, depo iskeleti hazır
- [x] **H3** `topology.py` (TCAM sınırı dahil) ve 5'li eşlemeyle kural yazan `base_switch.py`; `pingall` başarılı
- [x] **H4** Meşru trafik, dört düşük oranlı saldırı ve volumetrik kontrol saldırısı; `attack_log.csv` yazılıyor; savunmasız etki ölçüldü
- [x] **H5** `stats_collector.py` (FlowRemoved dahil) ve `features.py`; ham CSV toplandı ve etiketlendi; eşik dedektörlü uçtan uca iskelet çalışıyor
- [x] **H6** Temiz veri setleri, EDA notebook'u, InSDN ortak öznitelik eşlemesi
- [x] **H7** Eşik baseline'ları ve en az 5 model karşılaştırıldı; seçilen model kaydedildi (F1 ≥ %75)
- [x] **H8** `sdn_ips_controller.py` ML ile canlı tespit yapıyor, DROP kuralı yazıyor ve tabloyu boşaltıyor
- [x] **H9** Tüm senaryo × dedektör kombinasyonları 5'er kez koşturuldu; grafikler üretildi; latency < 10 s doğrulandı
- [ ] **H10** IEEE raporu, README, final sunumu, demo videosu
