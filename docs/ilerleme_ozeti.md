# İlk sunumdan bu yana yapılanlar: ilerleme özeti

**Proje:** SDN'de OpenFlow akış istatistikleri ve makine öğrenmesi ile düşük oranlı DDoS tespiti ve önlenmesi
**Ekip:** Baran Kurtuluş · Umut Ramazan · Ahmet Eren Üçüncü
**Tarih:** 15 Aralık 2026

İlk sunumda konuyu ve ana problemi anlatmıştık: düşük oranlı saldırılar hacim eşiğinin altında kalır, protokol durumunu ve anahtarlayıcının akış tablosunu tüketir. O sunumda ölçülmüş bir sonuç yoktu. Bu metin, o noktadan sonra ne yaptığımızı, hangi kararları neden aldığımızı ve şu an elimizde hangi ölçümlerin olduğunu anlatır.

---

## 1. Bir dakikalık özet

- Sistem uçtan uca çalışıyor: Mininet ağı → saldırı ve meşru trafik → Ryu kontrolcüsünde 3 saniyelik istatistik toplama → öznitelik çıkarımı → XGBoost modeli → yalnızca saldırgan akışa DROP kuralı.
- 10 haftalık plandaki 2.–8. haftaların işleri bitti. Kalanlar: tekrarlı uçtan uca deneyler ve grafikler (9. hafta), rapor ve final sunumu (10. hafta), literatür notları.
- 44 koşudan (her biri 12 dakika, toplam ~9 saat) yaklaşık 2,8 milyon satırlık kendi veri setimizi topladık.
- Ayrılmış 16 test koşusunda (45 saldırı bölümü) seçilen model (XGBoost) 45 saldırının 45'ini engelledi; en uzun gecikme 8,4 s, hiç meşru kaynak engellenmedi. Aynı testte hacim eşiği 45 saldırıdan yalnızca 3'ünü (hepsi volumetrik) yakaladı. Bu, ilk sunumdaki "eşik susar" iddiasının ölçülmüş karşılığı.
- Canlı kontrolcüde dört düşük oranlı saldırının her biri 4,9–5,6 s içinde engellendi (her senaryo 1 tekrar; tekrarlı ölçüm 9. haftada yapılacak).

---

## 2. Planın neresindeyiz

| Hafta | İş | Durum |
|---|---|---|
| H1 | Literatür notları, mimari diyagram | Kısmen: diyagram ve notlar rapora kaldı |
| H2 | Ubuntu sanal makinesi, Mininet, OVS, Ryu, kurulum betiği | Bitti |
| H3 | Topoloji, TCAM sınırı, 5'li eşlemeyle anahtarlama | Bitti |
| H4 | Meşru trafik, 4 düşük oranlı saldırı + volumetrik kontrol saldırısı, savunmasız etki ölçümü | Bitti |
| H5 | İstatistik toplayıcı, öznitelikler, etiketleme, veri toplama | Bitti |
| H6–H7 | Ön işleme, eşik dedektörleri, 7 model, karşılaştırma | Bitti (InSDN deneyi dahil: `docs/insdn_deneyi.md`) |
| H8 | Canlı tespit ve otomatik engelleme yapan kontrolcü | Bitti, duman testleri yapıldı |
| H9 | Tüm senaryo × dedektör kombinasyonları 5'er tekrar, grafikler | Sırada |
| H10 | IEEE raporu, final sunumu, demo videosu | Sırada |

Kod GitHub'da; her modül ayrı dalda geliştirilip Pull Request ile `main`'e birleştirildi. 254 birim testi var ve geçiyor.

---

## 3. Ortam ve araç kararları

**Kontrolcü: Ryu 4.34, Python 3.9.** İlk tercihimiz os-ken'di (Ryu'nun OpenStack çatalı). Güncel sürümünde `osken-manager` komutu kaldırılmış ve örnek uygulamalar yok. Ryu artık güncellenmiyor ama tam ve kararlı, bu yüzden Ryu'ya döndük. Ryu yeni Python sürümleriyle çalışmadığı için ayrı bir Python 3.9 sanal ortamı kurduk; `eventlet` sürümünü 0.30.2'ye sabitledik. Model eğitimi de aynı ortamda yapılıyor; böylece kaydedilen model kontrolcüde sürüm uyumsuzluğu olmadan açılıyor.

**Ortak çalışma ortamı.** Mininet yalnızca Linux'ta çalıştığı için ekip ortak bir Ubuntu 26.04 sanal makinesi kullanıyor; Mac ve Windows'tan Tailscale ve SSH ile bağlanıyoruz. Kurulum tek betikle (`env/setup.sh`) yapılıyor, Python paketlerinin sürümleri sabit.

---

## 4. Topoloji ve iki emülasyon kararı

**Topoloji.** Ağaç topoloji: 1 çekirdek (s1), 3 kenar anahtarlayıcı (s2, s3, s4), 9 host. Tüm bağlantılar 10 Mbit/s ve 5 ms gecikmeli.

- s2: h1 kurban sunucu (HTTP, iperf3, UDP/53), h2 ikinci sunucu, h3 meşru istemci
- s3: h4, h5 meşru, h6 saldırgan
- s4: h7, h8 meşru, h9 saldırgan

Saldırganları kurbandan farklı anahtarlayıcılara ve meşru istemcilerle aynı anahtarlayıcıya koyduk. Böylece her saldırı aynı yolu izliyor (kenar → çekirdek → kurban) ve DROP kuralının aynı anahtarlayıcıdaki meşru kullanıcıyı kesmediği doğrudan görülebiliyor.

**Akış kuralları.** Ryu'nun örnek anahtarlayıcısı MAC adresine göre kural yazıyor; bu durumda IP ve protokol düzeyinde istatistik çıkmıyor. Biz TCP ve UDP için 5'li eşleme (kaynak IP, hedef IP, protokol, kaynak ve hedef port), ICMP için 3'lü eşleme kullanıyoruz. Port eşlemeye girmeseydi tablo şişirme saldırısı yeni kural üretemezdi.

**Karar: TCAM emülasyonu.** OVS yazılımsal bir anahtarlayıcı; tablosu yüz binlerce kural alır. Gerçek donanımdaki küçük TCAM'i taklit etmek için her anahtarlayıcının tablosunu 1000 kuralla sınırladık; tablo dolunca yeni kural reddediliyor.

**Karar: kontrol kanalı darboğazı.** Bu, deneyde ortaya çıkan ve ilk planda olmayan bir bulgu. Yalnızca tablo sınırıyla tablo şişirme saldırısı etkisiz kaldı: tablo yaklaşık 5 saniyede 1000/1000'e doluyordu, ama kuralı yazılamayan meşru paketleri kontrolcü kendisi iletiyordu ve meşru kullanıcı hiçbir şey hissetmiyordu (yeni TCP bağlantısı saldırı altında da ~45 ms). Gerçek bir anahtarlayıcıda kontrolcüye giden yol anahtarlayıcının işlemcisiyle sınırlıdır. Bunu taklit etmek için anahtarlayıcı başına kontrolcüye giden paket hızını 100 paket/s ile sınırladık (OVS'nin izin verdiği en düşük değer). Bu sınırla aynı saldırıda yeni bağlantı kurma süresi 0,15–1,1 saniyeye çıktı, saldırı bitince 45 ms'ye döndü (tek koşu).

---

## 5. Trafik ve saldırılar

**Meşru trafik.** Beş meşru istemci rastgele aralıklarla HTTP istekleri, değişken süre ve hızlarda iperf3 oturumları, sürekli ping ve DNS benzeri kısa UDP istekleri üretiyor. Trafiğin çeşitli olması önemli; aksi hâlde model yalnızca "trafik var mı" sorusunu öğrenir.

**Saldırılar.** Saldırganlar kendi gerçek IP'lerini kullanıyor. Her saldırının başlangıç ve bitiş zamanı Unix zaman damgasıyla `attack_log.csv` dosyasına yazılıyor; etiketleme ve gecikme ölçümü bu dosyaya dayanıyor.

| Saldırı | Parametreler (eğitim / test) | Araç |
|---|---|---|
| TCP SYN darbesi | 0,3–0,5 s süren 400–1200 paket/s darbe, ardından 5–10 s sessizlik | hping3 |
| Tablo şişirme | Sabit kaynak IP, her pakette farklı hedef port, saniyede 100–300 yeni akış | Scapy |
| Yavaş UDP | Tek akış, 10–20 paket/s | hping3 |
| Düşük oranlı ICMP | 5–10 paket/s | hping3 |
| Volumetrik UDP (kontrol) | Yüksek hızlı UDP taşkını; eşiğin de yakalaması beklenir | hping3 |

İlk sunumda üç saldırı biçimi anlatmıştık. Düşük oranlı ICMP proje öneri formunda vardı; onu da ekledik. Volumetrik saldırı karşılaştırma için var: bu saldırıda eşik de ML de başarılı olmalı, düşük oranlılarda ise eşik susmalı.

**Savunmasız etki ölçümü ve iki karar.** Her saldırıyı savunma kapalıyken çalıştırıp meşru istemcinin ping süresini ve yeni bağlantı kurma süresini ölçtük (her biri tek koşu):

- **SYN darbesi ve tablo şişirme**, kurulu bağlantıların bant genişliğini veya ping süresini değil, yeni bağlantıların kurulmasını etkiliyor. SYN darbesinde 16 darbenin her biri bir yeni bağlantıyı 238–690 ms'ye yavaşlattı (normalde 45 ms); ping değişmedi. Bu yüzden üçüncü başarı ölçütüne ("meşru trafik normale döner") bu iki saldırı için **yeni TCP bağlantı kurma süresini** ekledik.
- **Yavaş UDP ve düşük oranlı ICMP** ağ metriklerini hiç etkilemedi (ping 40,3 → 40,2 ms; bağlantı 45,3 → 45,7 ms; kayıp yok). Hızlarını artırırsak artık "düşük oranlı" olmazlar ve projenin iddiasıyla çelişirler. Bunları **gizli saldırı** olarak tanımladık: tespit edilmeleri gerekir (F1 ve gecikme ölçütleri geçerli), ama "normale dönme" ölçütü onlara uygulanmaz.

---

## 6. Telemetri ve öznitelikler

**Toplama.** Kontrolcü her 3 saniyede bir tüm anahtarlayıcılardan akış istatistiklerini istiyor. SYN darbesi ve tablo şişirme akışları iki sorgu arasında zaman aşımıyla silinebildiği için silinen her akışın son sayaçları (`FlowRemoved` mesajı) sorgu beklenmeden anında işleniyor. Ayrıca anahtarlayıcı başına kontrolcüye gelen paket sayısı ve tablo doluluğu tutuluyor.

**Öznitelikler (18 adet, hepsi OpenFlow mesajlarından).**

- Akış düzeyi: süre, paket/s, bayt/s, paket başına ortalama bayt, toplam paket ve bayt, protokol, akış silindi mi
- Kaynak düzeyi: kaynağın açık akış sayısı, farklı hedef port sayısı, yeni akış hızı, tek paketli akış oranı, çift yönlü akış oranı
- Anahtarlayıcı düzeyi: kontrolcüye gelen paket hızı, tablo doluluğu, eşleşmeyen paket hızı

İlk sunumda yalnızca akış sayaçlarından söz etmiştik. Kaynak ve anahtarlayıcı düzeyindeki öznitelikleri ekledik, çünkü SYN darbesi ve tablo şişirme tek bir akışa bakınca neredeyse görünmez; bunlar "kısa sürede çok sayıda tek paketli akış" örüntüsüyle ortaya çıkar. IP adresi, port ve zaman damgası model girdisi değil; yalnızca etiketleme için kullanılıyor. Aksi hâlde model saldırganın IP'sini ezberler.

**Kararlar.**

- Hız hesabı: yeni akışta ilk okumada `sayaç / süre`, sonrakilerde `Δsayaç / 3 s`. İkinci okumayı beklemek tespiti bir periyot geciktirirdi.
- Bir akış, yolundaki her anahtarlayıcıda ayrı kural olarak görünüyor. Model yalnızca kaynağın bağlı olduğu kenar anahtarlayıcıdaki kaydı görüyor. Aksi hâlde veri setinde neredeyse aynı satırlar çoğalır ve bir saldırgan tek okumada birden fazla tespit alırdı.
- Öznitelik hesabı tek bir dosyada (`controller/features.py`). Eğitim kodu da canlı kontrolcü de aynı fonksiyonları çağırıyor. Toplayıcı ham sayaçları da kaydediyor; öznitelikleri ham kayıttan çevrimdışı yeniden üretip canlı hesapla birebir aynı çıktığını her koşuda kontrol ediyoruz (44 koşunun hepsinde eşit).

---

## 7. Veri toplama

**Koşu düzeni.** Her koşu 12 dakika: 60 s ısınma, ardından 120 saniyelik 3 saldırı penceresi, aralarında 90'ar saniye yalnızca meşru trafik. Koşular gözetimsiz bir sürücüyle art arda çalışıyor; yarıda kalan koşu atlanıp sonra tamamlanabiliyor.

**Eğitim/test ayrımı.** Rastgele satır bölme yapmadık: aynı akışın ardışık okumaları birbirine çok benzer ve rastgele bölme test sonucunu şişirir. Ayrım koşu bazlı. Her saldırı için iki parametre seti eğitimde, bunların arasındaki üçüncü set yalnızca testte. Model test saldırısının parametrelerini hiç görmüyor. Hiperparametre aramasında da koşuya göre gruplanan çapraz doğrulama (`GroupKFold`) kullandık.

**Etiketleme.** Satır, kaynağı saldırgan, hedefi kurban ve zamanı saldırı penceresi içindeyse saldırı olarak etiketleniyor. Kurbanın saldırgana verdiği yanıtlar (ör. ICMP "port erişilemez") saldırının yan ürünü olarak ayrı işaretlenip değerlendirmeden çıkarılıyor.

**Sonuç.** 44 koşu: 28 eğitim, 16 test. Yaklaşık 2,84 milyon satır (1,76 milyonu eğitimde). Toplama sırasında kontrolcünün işlemci kullanımı ortalama %3,4, en yüksek %22,4 oldu.

---

## 8. Model eğitimi

**Eşik dedektörleri (karşılaştırma için).** İki eşik dedektörü yazdık; eşikleri meşru eğitim trafiğinin %99,9'luk yüzdeliğinden aldık:

- Hacim eşiği: tek bir akışın hızı (334 paket/s veya 654.480 bayt/s, yaklaşık 5,2 Mbit/s)
- Akış eşiği: kaynağın akış sayısı (482) veya yeni akış hızı (~50/s)

**Modeller.** Random Forest ve XGBoost ana adaylar; Decision Tree, Logistic Regression, KNN, Gaussian Naive Bayes ve doğrusal SVM karşılaştırma için. LSTM'yi bilerek almadık: kontrolcü her 3 saniyede yüzlerce akışı milisaniyeler içinde sınıflandırmalı.

**Engelleme onayı.** Model bir kez "saldırı" dediğinde hemen engellemiyoruz. Aynı (kaynak, hedef, protokol) son 30 saniyede en az 2 tespit alınca engelleniyor. "Art arda iki pencere" kuralı arası 5–10 s sessiz geçen SYN darbelerini kaçırırdı; zaman pencereli kural kaçırmıyor. Gecikme bütçesi: sorgu ≤ 3 s + ikinci tespit 3 s + işlem < 1 s ≈ 7 s < 10 s.

**Yolda karşılaştığımız sorun: emülasyon izi.** İlk eğitilen modeller kağıt üzerinde çok iyiydi, ama karar ağacının kararlarının %94'ü iki özniteliğe dayanıyordu. İncelediğimizde iki yapay iz bulduk:

1. Saldırgan hostlar yalnızca saldırı trafiği üretiyordu (kaynak başına 1–2 akış; meşru hostlarda 15–18). Model "az akışı olan kaynak saldırgandır" kuralını öğrenmişti.
2. hping3'ün ICMP paketi 42 bayttı, meşru ping 98 bayt. Model paket boyuna bakıyordu.

Bu izler test koşularında da olduğu için test sonucu onları yakalayamıyordu. Düzeltme: saldırgan hostlar saldırı sırasında ikinci sunucuya meşru trafik de üretiyor ve ICMP saldırısı ping ile aynı boyutta. Bu "zor" koşullarla (`-al` koşuları) 13 ek koşu topladık. İlk modeller bu koşullarda yavaş UDP ve ICMP'yi hiç yakalayamadı. Tüm veriyle yeniden eğitince zor koşullardaki ICMP F1'i 0,17'den 0,91'e çıktı.

**Model seçim kuralı.** F1'i yalnızca satır düzeyinde ölçmek yanıltıcı oldu: karar ağacı F1 ölçütünü geçti ama testte 24 meşru (kaynak, hedef, protokol) akışını engelledi. Projenin iddiası "yalnızca zararlı akış engellenir" olduğu için seçim kuralını şöyle koyduk: saldırı türü bazında F1 ortalaması hem tüm testte hem zor koşularda ≥ 0,75 olan **ve testte hiç meşru kaynak engellemeyen** modellerin en hızlısı.

**Sonuçlar (16 test koşusu, 45 saldırı bölümü, tek bölme).**

| Dedektör | Satır F1 | Tür bazlı F1 ort. | Zor koşularda | Engellenen saldırı | En uzun gecikme | Yanlış engel | 1000 satır tahmin |
|---|---|---|---|---|---|---|---|
| **XGBoost (seçilen)** | 0,999 | 0,947 | 0,953 | 45/45 | 8,4 s | 0 | 3,1 ms |
| Random Forest | 0,999 | 0,958 | 0,957 | 45/45 | 8,4 s | 0 | 4,3 ms |
| Decision Tree | 0,998 | 0,809 | 0,855 | 45/45 | 10,5 s | 24 | 0,5 ms |
| KNN | 0,999 | 0,759 | 0,749 | 45/45 | 6,0 s | 0 | 42,0 ms |
| Logistic Regression | 0,961 | 0,383 | 0,462 | 45/45 | 20,6 s | 454 | 0,9 ms |
| Akış eşiği | 0,688 | 0,159 | 0,189 | 11/45 | 19,7 s | 0 | < 0,01 ms |
| Hacim eşiği | 0,000 | 0,030 | 0,000 | 3/45 | 5,5 s | 126 | < 0,01 ms |

Yanlış engel sayısı canlı sistemle aynı birimdedir: meşru bir hosttan çıkan (kaynak, hedef, protokol) üçlüsü. Saldırgan hostun kendi meşru akışlarına konan engeller buna girmez; XGBoost'ta bu yan etki 1'dir (`table-flood test-al`: h9'un h2'ye TCP akışı). İlk değerlendirme hedef IP'ye bakmıyordu; bu yüzden hacim eşiği 5/45 görünüyordu, ek iki "engel" saldırganın h2'ye meşru trafiğinden geliyordu.

Saldırı türüne göre bakınca eşiklerin davranışı beklediğimiz gibi:

- Hacim eşiği volumetrik saldırıların 3'ünü de yakaladı; düşük oranlı saldırıların hiçbirini yakalamadı.
- Akış eşiği yalnızca tablo şişirmeyi yakaladı (11/11), çünkü o saldırı çok akış açıyor. Diğerlerinde sustu.
- XGBoost dört düşük oranlı türün hepsinde 0,96 ve üzeri F1 aldı (SYN darbesi 0,997, tablo şişirme 1,000, yavaş UDP 0,963, ICMP 0,960).

XGBoost'u Random Forest'a tercih ettik: F1'leri çok yakın, XGBoost daha hızlı ve model dosyası 6 kat küçük (295 KB, RF 1,7 MB).

Not: satır F1'inin 0,999 çıkması tek bir test bölmesinden geliyor ve tablo şişirme satırları test kümesinde baskın. Bu yüzden asıl baktığımız metrik, her saldırı türüne eşit ağırlık veren tür bazlı F1 ortalaması.

---

## 9. Canlı tespit ve otomatik engelleme

**Akış.** Kontrolcü her istatistik yanıtında tüm akışların özniteliklerini çıkarıp modeli tek bir toplu çağrıyla çalıştırıyor; silinen akışları 0,5 s'de bir topluca değerlendiriyor. Dedektör başlatırken seçiliyor (`ml`, `threshold_volume`, `threshold_flow`, `none`); karşılaştırma deneyleri aynı kontrolcüyle yapılacak.

**Engelleme kuralı.** Onay gelince kontrolcü saldırganın kenar anahtarlayıcısına `(kaynak IP, hedef IP, protokol)` eşlemeli, boş eylem listeli (DROP), öncelik 100 ve 60 s `hard_timeout`'lu bir kural yazıyor. Port kapatmıyoruz. Normal kuralların önceliği 1–10.

**Kararlar ve gerekçeleri.**

- **Önce sil, sonra yaz.** Tablo şişirmede tablo zaten doludur ve DROP kuralı da reddedilir. Bu yüzden önce saldırganın o hedefe giden mevcut kuralları silinip sonra DROP kuralı yazılıyor. Engellenen kaynak için yeni yönlendirme kuralı yazılmıyor.
- **Hedef IP eşlemede.** İlk sürümde DROP kuralı yalnızca `(kaynak IP, protokol)` ile eşleşiyordu. Duman testinde bunun bir sorununu gördük: yavaş UDP saldırısı engellendikten 6 s sonra saldırganın ICMP trafiği de engellendi. Bu ICMP trafiği iki şeyin karışımıydı: kurbanın DNS yanıtlarına saldırganın çekirdeğinin döndürdüğü "port erişilemez" mesajları (saldırının yan ürünü) ve saldırganın ikinci sunucuya attığı meşru ping. Kural meşru ping'i de kesiyordu; meşru trafik DROP sayacını artırdığı için engel saldırı bittikten sonra da yenilenip kalkmıyordu. Hedef IP'yi eşlemeye ekleyince yalnızca saldırgan → kurban trafiği kesiliyor, saldırganın diğer hostlarla trafiği sürüyor.
- **Engel ne zaman kalkar.** 60 saniye dolarken DROP kuralının sayacı son 10 saniyede arttıysa saldırı sürüyor demektir ve kural yenileniyor; artmadıysa engel kalkıyor.
- Kurban sunucu beyaz listede. Engellenen kuralların silinme mesajları öznitelik verisine katılmıyor.

**Duman testleri (ML dedektörü, 260 saniyelik kısa koşular, her senaryo 1 tekrar).**

| Senaryo | Saldırı başı → DROP | Yanlış engel | Not |
|---|---|---|---|
| Tablo şişirme | 5,3 s | 0 | Engel 2 kez yenilendi, saldırı bitince kalktı |
| Yavaş UDP (zor koşul) | 5,1 s | 0 | Aynı |
| Düşük oranlı ICMP | 5,6 s | 0 | Skor 0,998 |
| SYN darbesi | İlk darbeden 4,9 s sonra | 0 | 17 darbe |
| SYN darbesi (zor koşul) | İlk darbeden 4,9 s sonra | 0 | Saldırganın kurbana TCP'si kesildi; ikinci sunucuya TCP, UDP ve ICMP trafiği sürdü |

Her koşuda canlı hesaplanan öznitelikler çevrimdışı yeniden üretimle birebir aynı çıktı.

---

## 10. Başarı ölçütleri: şu anki durum

| Ölçüt | Hedef | Şu an | Kaynak |
|---|---|---|---|
| 1. Düşük oranlı saldırıda F1 | ≥ %75 | Tür bazlı ortalama 0,947, zor koşularda 0,953; dört düşük oranlı türün her biri ≥ 0,96 | Çevrimdışı, 16 test koşusu, tek bölme |
| 2. Saldırı başı → DROP | < 10 s | Çevrimdışı en uzun 8,4 s (45/45); canlıda 4,9–5,6 s | Canlı: her senaryo 1 tekrar |
| 3. Meşru trafiğin normale dönmesi | Grafikle | Savunmasız etki ölçüldü; savunma açıkken toparlanma henüz ölçülmedi | 9. hafta |

---

## 11. Kalan işler

1. **Tekrarlı uçtan uca deneyler (9. hafta).** Her senaryo × dedektör (savunmasız, hacim eşiği, akış eşiği, ML) en az 5 tekrar; ortalama ve standart sapma. Eşik dedektörleri ve volumetrik saldırı henüz canlı kontrolcüde denenmedi.
2. **Toparlanma grafikleri.** Saldırı başlangıcı ve engelleme anı işaretli bağlantı kurma süresi, ping ve bant genişliği zaman serileri.
3. **Ek karşılaştırmalar.** Sorgu periyodu T = 1, 3, 5 s (gecikme ve işlemci dengesi); akış bazlı engelleme ile port kapatmanın meşru kullanıcıya etkisi.
4. **InSDN: literatür satırı.** Deney ve denetimleri bitti (`docs/insdn_deneyi.md`); InSDN makalesinde bildirilen skorlar ve bölme yöntemi okunup tabloya eklenecek.
5. **Açık sorular.** Karar eşiği şu an 0,5; 0,6–0,7'nin yanlış pozitif ve gecikmeye etkisini ölçeceğiz. Satır F1'inin çapraz doğrulama katları arasındaki sapmasını raporlayacağız.
6. **Rapor ve sunum.** IEEE formatında rapor, mimari diyagram, final sunumu ve yedek demo videosu.

---

## 12. Hocanın sorabileceği sorular ve kısa yanıtlar

**F1 0,999 çok yüksek değil mi, sızıntı olabilir mi?**
Rastgele satır bölmedik; ayrım koşu bazlı ve düşük oranlı saldırıların test parametreleri eğitimde yok (istisna: karışık ve volumetrik test koşuları, 45 bölümün 9'u, eğitim parametrelerini kullanır). Model test sonucuna bakılarak seçildiği için çevrimdışı skor biraz iyimser olabilir; yeni tohumlu 9. hafta koşuları daha bağımsız kanıt olacak. Yine de satır F1'i tablo şişirme satırlarının baskınlığıyla şişiyor. Bu yüzden her türe eşit ağırlık veren tür bazlı F1'e (0,947) bakıyoruz. Ayrıca bulduğumuz emülasyon izlerini (az akışlı saldırgan, farklı ICMP boyu) ek koşularla kırdık ve modeli ayrıca bu zor koşullarda ölçtük.

**Tablo dolunca neden kontrol kanalını da sınırladınız?**
Sınır olmadan kuralı yazılamayan meşru paketleri kontrolcü kendisi iletiyordu ve saldırı etkisiz görünüyordu. Gerçek anahtarlayıcıda kontrolcüye giden yol anahtarlayıcı işlemcisiyle sınırlı; bunu 100 paket/s sınırıyla emüle ettik ve raporda böyle belirteceğiz.

**Yavaş UDP ve ICMP ağa zarar vermiyorsa neden tespit ediyorsunuz?**
Amaçları hacim eşiğinin altında kalarak hizmeti yavaşça meşgul etmek veya keşif yapmak. Ölçtüğümüzde ağ metrikleri değişmedi; hızlarını artırsak düşük oranlı olmaktan çıkarlardı. Bu yüzden onları gizli saldırı olarak tanımladık: tespit ve gecikme ölçütleri geçerli, "normale dönme" ölçütü değil.

**Saldırgan sahte IP kullanırsa?**
Ana kapsamda saldırganlar gerçek IP kullanıyor. IP tabanlı engel sahte IP'de işe yaramaz; bunu raporda sınır olarak yazacağız. Zaman kalırsa port–IP eşleşmesine dayanan bir kaynak IP denetimi (source guard) ekleyebiliriz.

**Neden derin öğrenme değil?**
Kontrolcü her 3 saniyede yüzlerce akışı sınıflandırıyor ve Ryu tek iş parçacıklı bir olay döngüsüyle çalışıyor; tahmin uzun sürerse tüm OpenFlow mesajları bekler. XGBoost 1000 satırı 3,1 ms'de sınıflandırıyor ve hedef F1'i fazlasıyla geçiyor.

**Neden InSDN ile eğitmediniz?**
InSDN, CICFlowMeter ile paket yakalamadan çıkarılmış ~80 öznitelik içeriyor; bunlar OpenFlow sayaçlarıyla birebir eşleşmiyor ve veri setinde düşük oranlı saldırı sınıfı yok. Kontrolcüdeki modeli kendi verimizle eğittik; InSDN'i 9 ortak öznitelikle karşılaştırma için kullandık: InSDN ile eğitilen model bizim saldırılarımızı neredeyse hiç yakalayamadı (F1 ≈ 0). Bunun bir kısmı ölçüm farkından, bir kısmı InSDN'de tablo şişirme ve düşük oranlı ICMP gibi türlerin olmamasından gelebilir; ikisini kesin ayıramıyoruz.
