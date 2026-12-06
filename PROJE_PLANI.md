# Proje Uygulama Planı

**SDN'de OpenFlow Akış İstatistikleri ve Makine Öğrenmesi ile Düşük Oranlı DDoS Tespiti ve Önlenmesi**

Ekip: Baran Kurtuluş · Umut Ramazan · Ahmet Eren Üçüncü

Kaynak: `502631003_502631010_502631022.docx` (proje öneri formu) ve `ilk_sunum_sdn_lowrate_ddos.pdf` (ilk sunum).

---

## 0. Bitmiş proje neye benzeyecek

Mininet'te Open vSwitch anahtarlayıcılarından oluşan bir ağaç topolojisi çalışır. Meşru istemciler iperf3, HTTP ve ping trafiği üretir. Saldırgan hostlar düşük oranlı TCP SYN/ACK darbeleri, yavaş UDP ve akış tablosu şişirme saldırıları yapar. Ryu (veya os-ken) kontrolcüsü 3 saniyede bir `OFPFlowStatsRequest` gönderir, yanıtlardan öznitelik çıkarır ve hafif bir modele (Random Forest veya XGBoost) verir. Model bir akışı saldırı sayarsa kontrolcü `OFPMatch(ipv4_src=saldırgan, ip_proto=proto)` eşlemesiyle, yüksek öncelikli ve `hard_timeout`'lu bir DROP kuralı yazar. Meşru trafik aynı anahtarlayıcıda kesilmeden sürer.

Başarı ölçütleri (öneri formunda yazan hedefler):

| # | Ölçüt | Hedef |
|---|---|---|
| 1 | Düşük oranlı saldırıda F1-skoru | ≥ %75 (doğruluk da raporlanır) |
| 2 | Mitigation latency: saldırı başlangıcından DROP kuralının yazılmasına kadar | < 10 saniye |
| 3 | Engelleme sonrası meşru istemcinin bant genişliği ve ping süresi | Normale döner, grafikle kanıtlanır |

---

## 1. Belgelerden çıkan ve önceden karar verilmesi gereken noktalar

Planı uygulamadan önce bunları netleştirin. Çoğu, belgelerde açık kalmış ya da birbiriyle çelişebilecek konular.

1. **Sorgu periyodu T değeri Word'de kaybolmuş.** Öneri formunun 3.3 bölümünde "her saniyede bir (ör. )" yazıyor: denklem nesnesi metne geçmemiş. Sunum ve risk bölümü 3 saniye diyor. Varsayılan T = 3 s alın; deneyde 1, 3 ve 5 saniyeyi karşılaştırın (bkz. Adım 9).
2. **L2 learning switch kuralları akış istatistiği için yetersiz.** Ryu'nun örnek `simple_switch_13` uygulaması kuralları `in_port + eth_dst` ile yazar; bu durumda sayaçlar MAC çifti düzeyinde birikir, IP/protokol düzeyinde ayrım yapılamaz. Kontrolcü, IPv4 paketleri için `ipv4_src, ipv4_dst, ip_proto` (ve TCP/UDP için portlar) eşlemeli, `idle_timeout`'lu kurallar yazmalıdır. Aksi hâlde hem öznitelikler anlamsız olur hem de akış bazlı engelleme yapılamaz.
3. **Kısa ömürlü akışlar iki sorgu arasında kaybolur.** SYN darbesi ve tablo şişirme akışları birkaç saniyede `idle_timeout` ile silinir ve 3 saniyelik sorguya hiç yakalanmayabilir. Kurallara `OFPFF_SEND_FLOW_REM` bayrağı koyun ve `EventOFPFlowRemoved` mesajlarını da işleyin. Bu mesaj, silinen akışın son sayaçlarını ve süresini getirir.
4. **Tablo şişirme saldırısında IP sahteciliği (spoofing).** Saldırgan kaynak IP'sini rastgele seçerse `ipv4_src` ile engelleme işe yaramaz. İki seçenek var: (a) projede sahtecilik yapılmadığını kapsam kısıtı olarak yazmak, (b) bu saldırı için engellemeyi `in_port` + `eth_src` ile yazmak. (a) daha basit; raporda açıkça belirtin.
5. **InSDN öznitelikleri OpenFlow sayaçlarıyla birebir aynı değil.** InSDN, CICFlowMeter ile çıkarılmış yaklaşık 80 öznitelik içerir ve özel olarak "düşük oranlı" etiketli bir sınıfı yoktur. Bu yüzden InSDN'i yalnızca ortak özniteliklerle (Flow Duration, Tot Fwd/Bwd Pkts, TotLen, Flow Pkts/s, Flow Byts/s, Pkt Len Mean) ön eğitim ve karşılaştırma için kullanın. Kontrolcüye girecek asıl modeli kendi topladığınız veriyle eğitin.
6. **"Eşik neden susar" iddiasını ölçün.** Sunumun ana tezi sabit eşiğin bu saldırıları kaçırdığı. Basit bir eşik tabanlı dedektörü baseline olarak uygulayıp ML modeliyle aynı veride karşılaştırırsanız raporun en güçlü grafiği bu olur.
7. **Sunum, "model ailesi ve eğitim bu sunumun dışındadır" diyor.** Ara ve final sunumda bu bölüm beklenecek; Adım 7'nin çıktıları buraya gider.

---

## 2. Görev dağılımı (önerilen)

Öneri formu üç modül tanımlıyor; her modüle bir sahip, diğer ikisine destek rolü verin.

| Modül | Sahip (öneri) | İçerik |
|---|---|---|
| 1. Topoloji ve trafik üretimi | Kişi A | `topology.py`, `traffic_generator.py`, `attack_simulator.py`, senaryo betikleri |
| 2. Telemetri ve öznitelik çıkarımı | Kişi B | Ryu uygulaması, `stats_collector.py`, öznitelik hesabı, CSV kayıt, etiketleme |
| 3. Sınıflandırma ve önleme | Kişi C | Ön işleme, model eğitimi, model entegrasyonu, DROP mekanizması, değerlendirme |

Rapor ve sunum ortak yazılır; her kişi kendi modülünün bölümünü yazar.

---

## 3. Depo yapısı (hedef)

```
Low_Rate_DDOS_Detect/
├── README.md
├── docs/                    # öneri formu, sunumlar, mimari diyagram, rapor
├── env/
│   ├── Dockerfile           # Python 3.8 + Ryu (veya os-ken) + ML kütüphaneleri
│   ├── requirements.txt
│   └── setup.sh             # Mininet/OVS/hping3/iperf3 kurulumu
├── topology/
│   └── topology.py
├── traffic/
│   ├── traffic_generator.py # meşru trafik
│   ├── attack_simulator.py  # düşük oranlı saldırılar (Scapy + hping3)
│   └── scenarios/           # senaryo tanımları (YAML/JSON)
├── controller/
│   ├── base_switch.py       # IP/protokol bazlı kural yazan anahtarlama
│   ├── stats_collector.py   # periyodik istatistik + CSV kayıt
│   ├── features.py          # öznitelik hesabı (eğitim ve canlı ortak kullanır)
│   └── sdn_ips_controller.py# model + otomatik engelleme
├── ml/
│   ├── notebooks/           # EDA, ön işleme, model karşılaştırma
│   ├── preprocess.py
│   ├── train.py
│   └── models/              # .pkl / .pt (büyükse Git LFS veya .gitignore)
├── data/
│   ├── raw/                 # ham CSV logları (gitignore, örnek bir parça hariç)
│   └── processed/
├── experiments/
│   ├── run_experiment.sh    # uçtan uca senaryo koşucusu
│   └── results/             # grafikler, metrik tabloları
└── tests/
```

Kural: `features.py` hem eğitimde hem canlı kontrolcüde kullanılan tek kaynak olmalı. Öznitelikler iki yerde ayrı ayrı yazılırsa eğitim ile canlı tahmin birbirinden sapar.

Dal yapısı: `main` her zaman çalışır; her modül için `feature/topology`, `feature/telemetry`, `feature/ml` dalları açılır ve Pull Request ile birleştirilir.

---

## 4. Adım adım plan

Hafta numaraları öneri formundaki 10 haftalık takvimle eşleşir.

### Adım 1 — Literatür ve mimari (1. hafta)

1. Kaynakçadaki beş makaleyi okuyun ve her biri için yarım sayfalık not çıkarın: hangi öznitelikleri kullanmışlar, hangi modeli, hangi sorgu periyodunu, hangi sonucu almışlar. Özellikle Braga ve diğerleri (2010) altı öznitelikli SOM yaklaşımını ve InSDN makalesinin öznitelik listesini inceleyin.
2. Düşük oranlı saldırı literatürüne en az bir kaynak ekleyin (örnek: Kuzmanovic ve Knightly, 2003, "Low-rate TCP-targeted DoS attacks", yani Shrew saldırısı). Mevcut kaynakçada düşük oranlı saldırıyı doğrudan anlatan bir makale yok.
3. OpenFlow 1.3 spesifikasyonunda şu mesajları inceleyin: `OFPFlowStatsRequest/Reply`, `OFPFlowMod`, `OFPFlowRemoved`, `OFPPacketIn`, `OFPTableStatsRequest`, `OFPMatch` alanları.
4. Mimari diyagramı çizin: Mininet (hostlar, OVS) → OpenFlow kanalı → Ryu [anahtarlama, istatistik toplayıcı, öznitelik çıkarıcı, model, engelleyici] → CSV/log.
5. Öznitelik listesini kesinleştirin (Adım 5'teki tablo) ve Bölüm 1'deki kararları verin.

**Çıktı:** `docs/mimari.png`, `docs/oznitelik_listesi.md`, literatür notları.

### Adım 2 — Geliştirme ortamı (2. hafta)

Mininet ve OVS, Linux çekirdeği gerektirir; Windows'ta doğrudan çalışmaz.

1. Her ekip üyesi aynı ortamı kursun. Önerilen: VirtualBox veya VMware üzerinde **Ubuntu 22.04 LTS** sanal makinesi (en az 4 GB RAM, 2 çekirdek). WSL2 de denenebilir ama OVS çekirdek modülü sorun çıkarabilir; ekipte tek ortamda anlaşın.
2. Sanal makinede kurun:
   ```bash
   sudo apt update
   sudo apt install -y mininet openvswitch-switch hping3 iperf3 tshark wireshark git python3-pip python3-venv
   ```
3. Kontrolcü için iki yoldan birini seçin:
   - **Ryu:** Python 3.8 sanal ortamında `pip install ryu eventlet==0.30.2` (yeni eventlet sürümleri Ryu'yu bozar).
   - **os-ken:** `pip install os-ken` (Python 3.10+ ile çalışır, API Ryu ile neredeyse aynı; import'lar `os_ken.` ile başlar).
   İkisi arasında baştan karar verin; kod tabanı tek birini hedeflemeli.
4. ML ortamını kurun: `scikit-learn, xgboost, pandas, numpy, matplotlib, seaborn, joblib, psutil, scapy`. PyTorch yalnızca derin model karşılaştırması yapılacaksa gerekli.
5. Ortamı doğrulayın: `sudo mn --test pingall` ve `ryu-manager ryu.app.simple_switch_13` ile `sudo mn --controller=remote --switch ovsk,protocols=OpenFlow13` → `pingall` %0 kayıp.
6. `env/requirements.txt`, `env/setup.sh` ve (isteğe bağlı) `env/Dockerfile` yazın. Not: Mininet'i Docker içinde çalıştırmak `--privileged` ve host ağı gerektirir; Docker'ı daha çok kontrolcü ve ML ortamını sabitlemek için kullanın.
7. GitHub deposunu oluşturun, yukarıdaki klasör iskeletini, `.gitignore`'u (veri, model, `__pycache__`, sanal ortam) ve README taslağını gönderin.

**Çıktı:** Çalışan test ortamı, kurulum betikleri, GitHub deposu.

### Adım 3 — Topoloji ve temel anahtarlama (3. hafta)

1. `topology.py`: Mininet Python API ile ağaç topolojisi. Öneri: derinlik 2, dallanma 3 → 1 çekirdek + 3 kenar anahtarlayıcı, 9 host. Bağlantılarda `TCLink` ile bant genişliği ve gecikme verin (ör. 10 Mbit/s, 5 ms) ki saldırının etkisi ölçülebilsin.
2. Host rollerini sabitleyin ve belgeleyin (etiketleme buna dayanacak):
   - Kurban sunucu: HTTP sunucu (`python3 -m http.server 80`) ve `iperf3 -s`
   - Meşru istemciler: 4–5 host
   - Saldırganlar: 2–3 host, farklı kenar anahtarlayıcılarda ve en az biri meşru bir istemciyle aynı anahtarlayıcıda (Başarı ölçütü 3'ü göstermek için gerekli)
3. Anahtarlayıcıları `protocols=OpenFlow13` ile ve uzak kontrolcüye bağlayın.
4. `base_switch.py`: L2 learning mantığını koruyun, ama IPv4 paketleri için kuralı `eth_type=0x0800, ipv4_src, ipv4_dst, ip_proto` (+ `tcp_src/dst` veya `udp_src/dst`) eşlemesiyle yazın. `idle_timeout` (ör. 10 s), `hard_timeout` (ör. 60 s) ve `OFPFF_SEND_FLOW_REM` bayrağı ekleyin. Hangi granülaritenin seçileceği (5'li ya da 3'lü) Adım 1'deki karara göre olsun.
5. Doğrulama: `pingall`, `ovs-ofctl -O OpenFlow13 dump-flows s1` ile kuralların IP bazlı yazıldığını görün.

**Çıktı:** `topology.py`, `base_switch.py`, doğrulanmış OpenFlow bağlantısı.

### Adım 4 — Trafik ve saldırı üretimi (4. hafta)

1. `traffic_generator.py` (meşru trafik). Gerçekçi ve çeşitli olmalı, yoksa model yalnızca "trafik var mı" sorusunu öğrenir:
   - HTTP: istemciler rastgele aralıklarla (`random.expovariate`) `curl`/`wget` isteği atar
   - iperf3: TCP ve düşük hızlı UDP oturumları, değişken süre ve bant genişliğiyle
   - ping: sürekli düşük hızlı ICMP (RTT ölçümü için de kullanılır)
   - İsteğe bağlı: kısa DNS benzeri UDP istekleri
2. `attack_simulator.py` (düşük oranlı saldırılar). Her saldırı parametrik olsun (hız, darbe süresi, darbe aralığı, süre):
   - **TCP SYN/ACK darbesi:** Örnek: 0,5–1 s yüksek hızlı SYN patlaması, ardından 5–10 s sessizlik. `hping3 -S -p 80 --faster` komutunu `timeout` ile döngü içinde çalıştırın ya da Scapy ile darbe zamanlamasını doğrudan yazın. Ortalama hız meşru trafikten yüksek olmamalı.
   - **Yavaş UDP:** `hping3 --udp -p 53 -i u50000` (saniyede yaklaşık 20 paket) gibi, hacim eşiğinin hemen altında sürekli gönderim.
   - **Düşük oranlı ICMP:** Öneri formundaki kapsamda geçtiği için düşük hızlı ICMP akışı ekleyin.
   - **OpenFlow tablo şişirme:** Scapy ile her pakette farklı hedef portu (veya hedef IP) kullanarak saniyede az paketle çok sayıda yeni akış açın. Her paket yeni bir kural ve `PacketIn` üretir.
3. Her saldırı başlangıç ve bitiş zamanını Unix zaman damgasıyla bir log dosyasına yazsın (`attack_log.csv`: zaman, saldırgan IP, tür, parametreler). Bu dosya hem etiketleme hem mitigation latency ölçümü için temel veri.
4. Senaryo dosyaları: "yalnızca meşru", "meşru + SYN darbesi", "meşru + yavaş UDP", "meşru + tablo şişirme", "meşru + karışık saldırı". Her senaryo farklı parametre setleriyle tekrar koşulabilsin.
5. Saldırıların gerçekten etki yarattığını Wireshark/tshark ve `ovs-ofctl dump-flows` sayısıyla doğrulayın. Etkisi görülmeyen bir saldırının tespiti anlamsız olur.

**Çıktı:** `traffic_generator.py`, `attack_simulator.py`, senaryo dosyaları.

### Adım 5 — İstatistik toplama ve öznitelik çıkarımı (5. hafta)

1. `stats_collector.py`: `EventOFPStateChange` ile bağlanan datapath'leri izleyin, `hub.spawn` ile her T saniyede bir tüm anahtarlayıcılara `OFPFlowStatsRequest` gönderin, `EventOFPFlowStatsReply` ve `EventOFPFlowRemoved` olaylarını işleyin.
2. Her akışı anahtarlayıcı kimliği ve eşleme alanlarıyla tanımlayın ve bir önceki okumayı bellekte tutun. Fark üzerinden hız hesaplayın:

| Öznitelik | Hesap | Düzey |
|---|---|---|
| Akış süresi | `duration_sec + duration_nsec·1e-9` | akış |
| PPS | Δpacket_count / ΔT | akış |
| BPS | Δbyte_count / ΔT | akış |
| Paket başına ortalama bayt | byte_count / packet_count | akış |
| Toplam paket, toplam bayt | sayaç değeri | akış |
| Protokol | ip_proto (one-hot) | akış |
| Kaynak IP'nin açık akış sayısı | aynı ipv4_src'li akış sayısı | pencere |
| Yeni akış hızı | pencere içindeki yeni akış sayısı / T | pencere / anahtarlayıcı |
| Tek paketli akış oranı | packet_count ≤ 2 olan akışların oranı | pencere |
| Çift yönlülük oranı | karşı yönde akışı olan akışların oranı | pencere |
| PacketIn hızı | kontrolcüye gelen PacketIn / T | anahtarlayıcı |
| Tablo doluluğu | aktif kural sayısı | anahtarlayıcı |

   Sondaki pencere ve anahtarlayıcı düzeyindeki öznitelikler öneri formunda yok, ama SYN darbesi ve tablo şişirmeyi akış başına sayaçlarla yakalamak zor; bunlar F1 hedefine ulaşmak için büyük olasılıkla gerekli. Hepsi OpenFlow mesajlarından türetildiği için "yalnızca OpenFlow istatistikleri" ilkesi korunur.
3. Öznitelik kodunu `features.py` içine koyun, toplayıcı yalnızca bu modülü çağırsın.
4. Her satırı CSV'ye yazın: `timestamp, dpid, eşleme alanları, öznitelikler`.
5. **Etiketleme:** Satırı, `attack_log.csv` ile birleştirerek etiketleyin: kaynak IP saldırgan IP'si ve zaman damgası saldırı aralığındaysa `1` ve saldırı türü, aksi hâlde `0`. Etiketlemeyi toplama sırasında değil, sonradan ayrı bir betikle yapın.
6. Her senaryoyu en az 3–5 kez, farklı parametrelerle ve 10–15 dakika koşturarak veri toplayın. Sınıf dengesine bakın.
7. Kontrolcü yükünü kaydedin: her sorgu döngüsünün süresi ve CPU kullanımı (`psutil`).

**Çıktı:** `stats_collector.py`, `features.py`, ham CSV logları, etiketleme betiği.

### Adım 6 — Ön işleme ve öznitelik mühendisliği (6. hafta)

1. **Kendi verisi:** Eksik ve sonsuz değerleri temizleyin (ilk okumada Δ yoktur, packet_count=0 ise bölme hatası çıkar). Kategorik alanları kodlayın. IP ve port gibi tanımlayıcıları model girdisinden çıkarın, yoksa model saldırgan IP'sini ezberler.
2. **Train/test ayrımı:** Rastgele satır bölmeyin. Aynı akışın ardışık okumaları neredeyse aynıdır ve rastgele bölme sızıntıya (leakage) yol açar. Koşu (run) veya zaman bazlı ayırın: örneğin koşuların %70'i eğitim, %30'u test. Ayrıca en az bir saldırı parametre setini yalnızca teste koyun.
3. **InSDN:** Veri setini indirin, OpenFlow sayaçlarıyla eşleşebilen öznitelikleri seçin, DoS/DDoS sınıflarını alın. Ayrı bir notebook'ta inceleyin.
4. EDA: Saldırı ve meşru dağılımlarını karşılaştırın (kutu grafiği, korelasyon matrisi, öznitelik önemi). Bu grafikler raporda "eşik neden susar" kısmını destekler.
5. Ölçekleme gerektiren modeller (LR, SVM, KNN, MLP) için `StandardScaler`'ı yalnızca eğitim verisine uydurun ve kaydedin.

**Çıktı:** `data/processed/*.csv`, `ml/notebooks/01_eda.ipynb`, `ml/preprocess.py`.

### Adım 7 — Model eğitimi ve karşılaştırma (7. hafta)

1. **Baseline:** Sabit eşikli dedektör (ör. PPS > X veya BPS > Y ise saldırı). Eşiği meşru trafiğin 95. yüzdeliğine koyun.
2. **Modeller:** Decision Tree, Random Forest, XGBoost, Logistic Regression, KNN, Linear SVM, Gaussian NB. İsteğe bağlı: PyTorch ile küçük bir MLP (öneri formunda PyTorch geçiyor; LSTM sınırı aşar).
3. Her model için `GridSearchCV` veya `RandomizedSearchCV` ile hiperparametre araması yapın. Çapraz doğrulamada `GroupKFold` kullanın (grup = koşu kimliği).
4. **Metrikler:** F1 (ana metrik), doğruluk, kesinlik, duyarlılık, ROC-AUC, saldırı türüne göre F1, örnek başına çıkarım süresi (ms) ve model dosya boyutu.
5. Deneyler:
   - Kendi verisi → kendi verisi (asıl sonuç)
   - InSDN → InSDN (literatürle karşılaştırma)
   - InSDN ile eğit, kendi verisinde test et (genelleme; düşük çıkması beklenir, raporda tartışılır)
6. Kontrolcüye girecek modeli seçin: F1 ≥ %75 olan en hızlı model. Büyük olasılıkla RF veya XGBoost.
7. `joblib.dump` ile modeli, ölçekleyiciyi ve öznitelik sırasını tek bir dosyaya kaydedin.

**Çıktı:** `ml/train.py`, `ml/models/model.pkl`, karşılaştırma tablosu, confusion matrix ve ROC grafikleri.

### Adım 8 — Kontrolcü entegrasyonu ve otomatik engelleme (8. hafta)

1. `sdn_ips_controller.py`: `base_switch` ve `stats_collector`'ı birleştiren tek bir Ryu uygulaması yazın. Model başlangıçta bir kez yüklensin.
2. Her istatistik yanıtında: öznitelik çıkar (`features.py`) → toplu tahmin (`model.predict` ile tüm akışlar tek çağrıda) → karar.
3. **Yanlış pozitif kontrolü:** Bir kaynağı tek tahminle değil, ardışık k pencerenin n'inde saldırı denirse engelleyin (ör. 2/3). Bu, gecikmeye en fazla bir periyot ekler; 10 saniye hedefini hesaplayarak k değerini seçin.
4. **Engelleme kuralı:**
   ```python
   match = parser.OFPMatch(eth_type=0x0800, ipv4_src=attacker_ip, ip_proto=proto)
   mod = parser.OFPFlowMod(datapath=dp, priority=100, match=match,
                           instructions=[],      # boş eylem = DROP
                           hard_timeout=60, flags=ofp.OFPFF_SEND_FLOW_REM)
   ```
   Kuralı saldırganın bağlı olduğu kenar anahtarlayıcıya yazın; tüm anahtarlayıcılara yazmak isteğe bağlı. Normal kuralların önceliği daha düşük kalsın (ör. 1–10).
5. Aynı kural için tekrar FlowMod göndermemek üzere engellenenler listesi tutun. Kurban sunucu ve kontrolcü için beyaz liste ekleyin. `hard_timeout` dolunca saldırı sürüyorsa kural yeniden yazılır.
6. Tablo şişirme için ek önlem: engelleme sonrası o kaynağın mevcut kurallarını `OFPFC_DELETE` ile silin ki tablo boşalsın.
7. Her olayı zaman damgasıyla loglayın: tespit zamanı, kural yazılma zamanı, kaynak IP, protokol, model güven skoru.
8. Model kullanmadan eşik tabanlı çalışan bir mod da ekleyin (`--mode threshold`); Adım 9'da karşılaştırma için gerekli.

**Çıktı:** Gerçek zamanlı çalışan `sdn_ips_controller.py`.

### Adım 9 — Uçtan uca testler ve ölçümler (9. hafta)

1. `run_experiment.sh`: topolojiyi kur → kontrolcüyü başlat → meşru trafiği başlat → 60 s bekle → saldırıyı başlat → 120 s sürdür → durdur → logları topla. Her senaryoyu en az 5 kez koşturun ve ortalama ile standart sapmayı raporlayın.
2. **Ölçümler:**
   - **Mitigation latency:** `kural_yazılma_zamanı − attack_log'daki başlangıç zamanı`. Her şey aynı makinede çalıştığı için saatler senkron.
   - **Canlı tespit F1:** Engellenen ve engellenmeyen kaynaklar, saldırgan ve meşru listeleriyle karşılaştırılarak hesaplanır.
   - **Meşru trafik kurtarma:** Saldırganla aynı anahtarlayıcıdaki istemcide `iperf3 -i 1` bant genişliği ve `ping` RTT zaman serisi, saldırı öncesi, sırası ve sonrası için.
   - **Kontrolcü yükü:** CPU ve bellek kullanımı, sorgu döngüsü süresi, model çıkarım süresi.
   - **Akış tablosu doluluğu:** Zaman içindeki kural sayısı (özellikle tablo şişirme senaryosunda).
3. **Karşılaştırmalar:**
   - Savunmasız / eşik tabanlı / ML tabanlı
   - Sorgu periyodu: T = 1, 3, 5 s (gecikme ve CPU dengesi)
   - Akış bazlı engelleme / port kapatma (meşru kullanıcıya etkisi: over-blocking riskinin kanıtı)
4. **Grafikler:** confusion matrix, ROC eğrileri, model karşılaştırma bar grafiği, mitigation latency kutu grafiği, bant genişliği ve RTT zaman serisi (saldırı başlangıcı ve engelleme anı dikey çizgilerle), CPU zaman serisi, tablo doluluğu grafiği.

**Çıktı:** `experiments/results/` altında grafikler ve metrik tabloları.

### Adım 10 — Rapor, dokümantasyon ve sunum (10. hafta)

1. **IEEE formatında final raporu** (IEEE conference LaTeX şablonu veya Overleaf). Bölümler: Özet, Giriş, İlgili Çalışmalar, Arka Plan (SDN, OpenFlow, düşük oranlı DDoS), Sistem Mimarisi, Yöntem (topoloji, trafik, öznitelikler, modeller, önleme), Deney Kurulumu, Sonuçlar, Tartışma (sınırlar: spoofing, tek kontrolcü, emülasyon, InSDN uyumsuzluğu), Sonuç ve Gelecek Çalışma, Kaynakça.
2. **README.md:** amaç, mimari diyagram, kurulum (adım adım), tek komutla demo, depo yapısı, sonuç özeti, ekip.
3. **Final sunumu:** İlk sunumun yapısını koruyun ve şunları ekleyin: mimari, öznitelikler, model karşılaştırması, canlı demo veya kayıt (saldırı → tespit → DROP → bant genişliğinin geri gelmesi), başarı ölçütleri tablosu (hedef ve ölçülen değer).
4. Yedek olarak demo videosu kaydedin; canlı demo Mininet'te aksayabilir.
5. Veri setinin küçük bir örneğini ve eğitilmiş modeli depoya ekleyin (öneri formunda teslim edilecek çıktılar arasında).

**Çıktı:** Final raporu (PDF), eksiksiz GitHub deposu, sunum dosyası, demo videosu.

---

## 5. Riskler ve önlemler (öneri formundakilere ek olarak)

| Risk | Belirti | Önlem |
|---|---|---|
| Ryu ve eventlet uyumsuzluğu | `ryu-manager` açılırken import hatası | Python 3.8 + `eventlet==0.30.2` veya os-ken (2. haftada karar) |
| Kısa akışlar sorguda görünmüyor | SYN darbesi verisi neredeyse boş | `OFPFF_SEND_FLOW_REM` + `EventOFPFlowRemoved` işleme |
| Veri sızıntısı nedeniyle şişkin F1 | Offline F1 %99, canlı test çok kötü | Koşu bazlı bölme, IP ve port özniteliklerini çıkarma |
| Saldırı etkisiz kalıyor | Meşru bant genişliği düşmüyor | Bağlantı kapasitesini `TCLink` ile sınırlama, saldırı parametrelerini ayarlama, etkiyi önce ölçme |
| Spoofing ile IP bazlı engel boşa çıkıyor | Engel sonrası saldırı sürüyor | Kapsamda spoofing'i dışlama veya `in_port`/`eth_src` ile engelleme |
| Ekip ortamları farklı | "Bende çalışıyor" sorunu | Ortak VM imajı veya Docker, sabit `requirements.txt` |
| Takvim kayması | 8. haftada entegrasyon yetişmiyor | 5. haftadan itibaren basit bir eşik dedektörüyle uçtan uca iskeleti çalışır tutma; model sonradan değiştirilir |

---

## 6. Haftalık kontrol listesi

- [ ] **H1** Literatür notları, mimari diyagram, öznitelik listesi, Bölüm 1 kararları
- [ ] **H2** Ubuntu VM, Mininet, OVS, Ryu/os-ken çalışıyor; GitHub deposu ve iskelet hazır
- [ ] **H3** `topology.py` ve IP bazlı kural yazan `base_switch.py`; `pingall` başarılı
- [ ] **H4** Meşru trafik ve dört saldırı türü; `attack_log.csv` yazılıyor; etki doğrulandı
- [ ] **H5** `stats_collector.py` ve `features.py`; ham CSV toplandı ve etiketlendi
- [ ] **H6** Temiz veri setleri, EDA notebook'u, InSDN ortak öznitelik eşlemesi
- [ ] **H7** Baseline ve en az 5 model karşılaştırıldı; seçilen model kaydedildi (F1 ≥ %75)
- [ ] **H8** `sdn_ips_controller.py` canlı tespit yapıyor ve DROP kuralı yazıyor
- [ ] **H9** Tüm senaryolar 5'er kez koşturuldu; grafikler üretildi; latency < 10 s doğrulandı
- [ ] **H10** IEEE raporu, README, final sunumu, demo videosu
