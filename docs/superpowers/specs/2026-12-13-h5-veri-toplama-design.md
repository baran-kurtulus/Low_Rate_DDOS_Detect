# H5 tasarımı: telemetri, öznitelikler, etiketleme ve veri toplama

Tarih: 2026-12-13. İlgili plan: `PROJE_PLANI.md` Adım 5, kararlar 2, 5, 6, 7, 14, 15, 16.

## Amaç ve gerekçe

H6–H7'de model eğitilecek. Bunun için kontrolcünün OpenFlow sayaçlarından ürettiği, saldırı loguyla etiketlenmiş, koşu bazlı ayrılabilir bir veri seti gerekiyor. Veri toplama yaklaşık 6–7 saat makine süresi tutuyor; bu yüzden toplama bir kez yapılmalı ve öznitelik tanımları sonradan değişse bile tekrarlanmamalı.

## Hedefler

- `controller/features.py`: öznitelik hesabının tek kaynağı (CLAUDE.md). Hem canlı kontrolcü hem çevrimdışı yeniden oynatma bunu çağırır.
- `controller/stats_collector.py`: `BaseSwitch`'i genişleten Ryu uygulaması. Ham olayları ve canlı öznitelikleri diske yazar, kontrolcü yükünü kaydeder.
- `ml/build_features.py`: ham kayıttan öznitelikleri yeniden üretir.
- `ml/label.py`: öznitelik satırlarını `attack_log.csv` ile etiketler.
- Senaryo varyantları ve gözetimsiz veri toplama sürücüsü.

## Hedef dışı

- Model eğitimi, ön işleme, EDA (H6–H7).
- Eşik dedektörleri ve DROP zinciri (`detectors.py`). Eşikler meşru verinin 99. yüzdeliği olduğu için toplanan veriden sonra yazılır.
- Toplama sırasında engelleme. Toplayıcı yalnızca kaydeder; engelleme olsaydı saldırgan erken susturulur ve veride saldırı satırı azalırdı.

## Anti-hedefler (teknik olarak çalışsa da başarısızlık sayılır)

- Canlı ve çevrimdışı özniteliklerin sessizce ayrışması.
- Modelin protokol, port veya sabit tohum gibi ezberlenebilir bir ipucuyla saldırıyı ayırt etmesi (örneğin meşru düşük hızlı UDP olmaması; bu `fix/attack-rate-dns` dalında giderildi).
- Kontrolcünün olay işleyicisinde uzun süren iş yapıp OpenFlow mesajlarını bekletmesi (CLAUDE.md, Ryu hub).

## Kısıtlar

- Ryu 4.34, `.venv` Python 3.9: `match` ifadesi ve `X | Y` tip birleşimi yok.
- T = 3 s; FlowRemoved anında işlenir (karar 6).
- Model satırı yalnızca kaynağın kenar anahtarlayıcısından (karar 14). Diğer anahtarlayıcılar yalnızca telemetri.
- IP, port, zaman damgası ve `run_id` model girdisi değildir; satırda analiz ve etiketleme için tutulur.
- Kontrolcünün gördüğü PacketIn hızı anahtarlayıcı başına ~100/s ile sınırlı (karar 15).
- Mininet hostları PID ad alanını paylaşır: `pkill -f` desenleri sürücünün kendi komut satırıyla eşleşmemeli.
- Uygulama `fix/attack-rate-dns` dalındaki düzeltmelere dayanır (sabit hızlı Scapy gönderimi, meşru DNS benzeri UDP). `feature/telemetry` bu dalın üstünden açılır; toplama ancak bu dal `main`'e girdikten sonra yapılır.

## Yaklaşımlar

| Yaklaşım | Artı | Eksi |
|---|---|---|
| 1. Yalnızca canlı öznitelik yazmak | en az kod | öznitelik değişince 6–7 saatlik toplama yeniden |
| 2. Yalnızca ham sayaç yazmak | esnek | canlı (H8) ve çevrimdışı hesap ayrışabilir |
| **3. İkisi birden (seçilen)** | toplama tekrarlanmaz; eşitlik testle güvenceye alınır | biraz daha kod, koşu başına onlarca MB (gzip) |

Kullanıcı 3'ü seçti. Gerekçe: en pahalı adım veri toplama; ham kayıt onu tekrarlamaktan korur.

Veride çeşitlilik için kullanıcı **seçenek A**'yı seçti: saldırı başına 3 parametre seti, ~12 dakikalık koşular, içinde birden çok saldırı penceresi; bir set yalnızca teste ayrılır.

## Tasarım

### 1. Koşu kimliği ve sürücü

- `experiments/collect.py` (yeni, sistem Python'u, root'suz): bir koşu listesini sırayla işletir. Her koşu için: `sudo mn -c` → `run_id` üret (`<senaryo>_<varyant>_r<tekrar>_<unix_ts>`) → `ryu-manager controller/stats_collector.py`'yi ortam değişkenleriyle başlat (`LOWRATE_RUN_ID`, `LOWRATE_OUT_DIR=data/raw/<run_id>`) → `sudo -n /usr/bin/python3 <mutlak yol>/experiments/run_scenario.py --scenario ... --run-id <run_id> --seed-base <n>` → Ryu'yu durdur → bir sonraki koşu. Hata veren koşu loglanır, sürücü devam eder.
- `run_scenario.py`'ye `--run-id` ve `--seed-base` eklenir. İstemci tohumu `seed_base + i` olur (bugün her koşuda `i + 1`, yani tekrarlar aynı meşru örüntüyü üretiyor). Koşu sonunda `data/raw/runs.csv`'ye bir satır yazar: `run_id, scenario, variant, repeat, seed_base, start_ts, end_ts, flow_limit, controller_rate_limit, git_commit`.

### 2. Ham kayıt (`data/raw/<run_id>/`)

Toplayıcı her sorgu döngüsünde ve her olayda yazar; işleyici içinde yalnızca satır biriktirilir, diske yazma ve `flush` her döngü sonunda toplu yapılır. Böylece Ryu durdurulduğunda en fazla bir döngülük (3 s) veri kaybolur; kapanış kancasına güvenilmez. `flow_limit` değeri `LOWRATE_FLOW_LIMIT` ortam değişkeninden okunur (varsayılan 1000).

- `raw_flows.csv.gz`: `ts, poll_id, dpid, source (stats|removed), removed_reason, priority, eth_type, ipv4_src, ipv4_dst, ip_proto, l4_src, l4_dst, duration_sec, duration_nsec, packet_count, byte_count`. Tüm anahtarlayıcılar, öncelik 0 (table-miss) satırı dahil.
- `raw_switch.csv.gz`: sorgu başına anahtarlayıcı satırı: `ts, poll_id, dpid, packet_in_total, table_full_errors_total, flow_count, reply_latency_ms`.
- `raw_locations.csv`: IP ilk görüldüğünde `ts, ipv4, dpid, port` (kenar anahtarlayıcı bilgisi; yeniden oynatma bunu kullanır).
- `controller_load.csv`: sorgu döngüsü başına `ts, poll_id, cycle_ms, n_flows, cpu_percent, rss_mb` (`psutil`, plan Adım 5.9).
- Çok parçalı istatistik yanıtları (`OFPMPF_REPLY_MORE`) bir sorgu tamamlanana dek birleştirilir.

### 3. Öznitelikler (`controller/features.py`)

Saf, durumlu bir sınıf: `FeatureExtractor(flow_limit, poll_period)`.

- `on_location(ts, ip, dpid, port)`
- `on_poll(ts, dpid, flow_records, switch_record) -> [satır]`: o anahtarlayıcının, kaynağı bu anahtarlayıcıya bağlı IPv4 akışları için satır üretir.
- `on_flow_removed(ts, dpid, record) -> satır veya None`
- Canlı toplayıcı ve `ml/build_features.py` aynı çağrı sırasıyla bu sınıfı besler.

Plandaki 14 öznitelik, ek olarak:

- **Table-miss hızı:** öncelik 0 kuralının Δpacket_count / ΔT'si. Kontrol kanalı sınırının düşürdüğü paketleri de sayar: 944 paketlik tablo şişirmede yalnızca 298 kural yazılabildi, ama sayaç 1452 arttı (tek ölçüm).

Hesap kuralları:

- **Akış kimliği:** `(dpid, eşleme alanları)`. Süre bir önceki okumadan küçükse aynı eşlemeli yeni bir kural sayılır ve ilk okuma kuralı uygulanır.
- **Hız:** ilk okumada sayaç / süre; sonra Δsayaç / ΔT. Süre ≈ 0 ise 0.
- **Paket başına bayt:** `packet_count = 0` ise 0.
- **Pencere öznitelikleri:** aynı kenar anahtarlayıcıda aynı `ipv4_src`'ye ait o anki açık akışlar: akış sayısı, farklı hedef port sayısı, yeni akış hızı, tek paketli akış oranı (`packet_count ≤ 2`), çift yönlülük oranı.
- **Anahtarlayıcı öznitelikleri:** PacketIn hızı, tablo doluluğu (`flow_count / flow_limit`), table-miss hızı.
- **FlowRemoved satırı:** son okumadan bu yana Δ; pencere öznitelikleri en son sorgunun anlık görüntüsünden.
- Öncelik 100 (DROP) kurallarının FlowRemoved olayları satır üretmez (CLAUDE.md). Toplamada DROP yazılmadığı için şimdilik etkisiz, ama kural kodda olur.

Çıktı satırı: `ts, run_id, dpid, source, ipv4_src, ipv4_dst, ip_proto, l4_src, l4_dst` (tanımlayıcılar, model girdisi değil) + öznitelikler. Canlı satırlar `features_live.csv.gz` dosyasına yazılır.

### 4. Yeniden oynatma ve eşitlik testi

- `ml/build_features.py <run_dir>`: ham dosyaları zaman sırasıyla okuyup `FeatureExtractor`'ı besler ve `data/processed/<run_id>_features.csv.gz` yazar.
- Test: küçük, elle kurulmuş bir ham olay dizisi hem canlı yoldan hem oynatma yolundan geçirilir; satırlar birebir eşit olmalı. Gerçek bir koşuda da `features_live` ile oynatma sonucu karşılaştırılır.

### 5. Etiketleme (`ml/label.py`)

- Saldırı türü → protokol: SYN darbesi ve tablo şişirme TCP, yavaş ve volumetrik UDP UDP, düşük ICMP ICMP.
- Satır `label=1, attack_type=<tür>`: `ipv4_src` o dilimin saldırgan IP'si, protokol eşleşiyor ve `ts ∈ [start, end + idle_timeout + T + 1]` (= +14 s). Pay gerekli, çünkü darbe dilimleri ~0,5 s ama akış kaydı sonraki sorguda (≤ 3 s) veya FlowRemoved ile (~10 s sonra) geliyor. Saldırgan hostlar meşru trafik üretmediği için pay güvenli.
- Ek sütun `attack_side_effect=1`: `ipv4_dst` saldırgan ve `ts` aynı pencerede, yani kurbanın saldırgana yanıtları (RST, SYN-ACK). Bu satırlar `label=0` kalır; eğitimde ne yapılacağına H6'da karar verilir.
- Saldırgan IP'den gelip hiçbir pencereye düşmeyen satırlar sayılıp raporlanır ve `label=-1` alır (beklenmeyen durum).

### 6. Senaryo varyantları (`traffic/scenarios/collect/`)

Her koşu 720 s: 60 s ısınma, 3 saldırı penceresi × 120 s, aralarında 90 s yalnızca meşru trafik, sonda meşru kuyruk. Bir koşudaki tüm pencereler aynı varyantı kullanır.

| Saldırı | Eğitim varyantı 1 | Eğitim varyantı 2 | Yalnızca test |
|---|---|---|---|
| SYN darbesi (paket/s, darbe s, ara s) | 400, 0,5, 5 | 1200, 0,3, 10 | 800, 0,5, 7 |
| Tablo şişirme (akış/s) | 100 | 300 | 200 |
| Yavaş UDP (paket arası µs) | 50000 (20/s) | 100000 (10/s) | 70000 (~14/s) |
| Düşük ICMP (paket arası µs) | 100000 (10/s) | 200000 (5/s) | 150000 (~7/s) |
| Volumetrik UDP | tek varyant | | |
| Karışık | tek varyant (mevcut 06'nın 720 s'ye uzatılmışı) | | |
| Yalnızca meşru | tek varyant | | |

Tablo şişirmede üç hız da kontrol kanalı sınırının (100 PacketIn/s) üstünde ya da sınırda; yeniden koşuda 300 akış/s ile bağlantı kurma medyanı 1027 ms, önceki ~100 akış/s koşusunda 1023 ms çıktı (tek koşu). Ağa etkileri benzer olacak, ama table-miss hızı ve yeni akış hızı öznitelikleri farkı görür.

Varyantı olmayan koşularda test ayrımı: yalnızca meşru 3. tekrar, volumetrik ve karışık 2. tekrar teste ayrılır (benim kararım).

Test varyantı aralığın ortasında: model görmediği ama eğitim aralığında kalan parametrelere genelliyor mu, onu ölçer (dışa değerleme değil).

Koşu sayısı: 4 saldırı × 3 varyant × 2 tekrar = 24; yalnızca meşru × 3; volumetrik × 2; karışık × 2. Toplam 31 koşu × ~12,5 dk ≈ 6,5 saat.

### 7. Doğrulama

- Birim testleri: öznitelik hesapları (ilk okuma, Δ, sıfıra bölme, kural yeniden kurulumu, kenar filtresi), etiket pencereleri, eşitlik testi, senaryo dosyaları.
- Tam toplamadan önce bir **deneme koşusu**: kısa bir karışık senaryo. Sonra kontroller: ham ve canlı dosyalar dolu, oynatma = canlı, etiketli satırlarda her saldırı türü var, sorgu döngüsü süresi T'nin altında.
- Toplama sonrası: koşu başına satır sayısı, sınıf dengesi ve CPU özeti tablosu.

## Kullanıcının verdiği kararlar

- Hepsi bu depoda yapılacak; ekipte başka sahip yok.
- Önce veri toplama; model eğitimi sonra.
- Ham + canlı kayıt (yaklaşım 3).
- Parametre varyantları + uzun koşular (seçenek A).
- Toplamadan önce sistemin denetlenmesi. Bulunan iki sorun düzeltildi: saldırı hızları ve meşru DNS benzeri UDP.

## Benim kararlarım (düzeltilebilir)

- Varyant değerleri ve koşu yapısı (Bölüm 6).
- Etiket payı +14 s ve `attack_side_effect` sütunu.
- Table-miss hızı özniteliği.
- Tohumun koşu başına değişmesi (`seed_base`).
- Varyantı olmayan koşuların test ayrımı (Bölüm 6).
- Dosya biçimi CSV.gz (pandas ile doğrudan okunur, ek bağımlılık yok).
- Döngü başına `flush`; `flow_limit` ortam değişkeninden.

## Uygulayıcıya bırakılanlar

- Sınıf ve fonksiyon iç yapısı, dosya yazma tamponunun ayrıntısı.
- `collect.py`'nin koşu listesini nasıl tanımladığı (YAML ya da Python listesi).
