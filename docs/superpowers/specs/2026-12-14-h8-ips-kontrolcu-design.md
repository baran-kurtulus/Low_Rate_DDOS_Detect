# H8: Canlı tespit ve otomatik engelleme (sdn_ips_controller) — tasarım

Tarih: 2026-12-14. Durum: kullanıcı onayladı (DROP yenileme: sayaç yöntemi, B).
Dayanak: `PROJE_PLANI.md` Adım 8, karar 8 ve 14; CLAUDE.md "Önleme" kuralları.

## Amaç

Ryu kontrolcüsü H7'de seçilen modelle (ya da bir eşik dedektörüyle) akışları
canlı sınıflandırır, onay penceresinden geçen saldırgan akışı yalnızca o kaynak
ve protokol için engeller. Başarı ölçütleri: mitigation latency (saldırı
başlangıcı → DROP kuralı) < 10 s, meşru trafik engellenmez. H9 deneyleri bu
kontrolcüyle koşar; bu yüzden ham telemetri kaydı da sürer ve her karar
zaman damgasıyla loglanır.

Hedef dışı: IP source guard (karar 9, isteğe bağlı; sonraya), H9 deney
koşucusu ve grafikler, InSDN.
Başarısızlık sayılır: olay işleyicisinde uzun bloklama (tüm OpenFlow
mesajları bekler), meşru kaynağın ya da kurbanın engellenmesi, çevrimdışı
değerlendirmeden farklı öznitelik veya onay mantığı.

## Yaklaşımlar

- **DROP süresi dolunca (seçilen: B, sayaç).** DROP kuralı (priority 100)
  sorgularda zaten görünür. Son `RENEW_WINDOW_S = 10` s içinde sayacı arttıysa
  ya da FlowRemoved'daki son sayaç son görülen değerden büyükse kural hemen
  yeniden yazılır; aksi hâlde kaynak serbest bırakılır. Süren saldırıya boşluk
  kalmaz; bedeli, yanlış engellenen ve göndermeye devam eden kaynağın engelli
  kalmasıdır (test kümesinde yanlış engelleme 0).
  Elenen A: kuralı kaldırıp yeniden tespit beklemek, her 60 s'de ~5-6 s sızıntı.
- **FlowRemoved satırlarının tahmini.** Tek tek tahmin tablo şişirmede
  saniyede yüzlerce çağrı demek; bir sonraki sorguyu beklemek gecikmeye 3 s
  ekler. Seçilen: 0,5 s'lik mikro toplu tahmin (`hub` döngüsü).
- **Kural silme kapsamı.** Kaynağın kuralları tüm anahtarlayıcılarda silinir
  (şişen s1/s2 tabloları da hemen boşalır); DROP yalnızca kaynağın kenar
  anahtarlayıcısına yazılır (plan Adım 8.4).

## Tasarım

### Bileşenler

- `controller/ips_core.py` (yeni, Ryu'suz, birim testli): karar çekirdeği.
  - `IPSCore(detector, whitelist, window_s=30, min_detections=2,
    renew_window_s=10, drop_timeout=60)`.
  - `on_rows(rows) -> [Block]`: satırlar (features.py canlı satırları,
    `FEATURE_COLUMNS` + kimlik alanları) tek `predict` çağrısında
    sınıflandırılır; `score` varsa alınır. Pozitif satırlar
    `ConfirmWindow.observe((ipv4_src, ip_proto), ts)` ile beslenir (çevrimdışı
    `evaluate.episode_eval` ile aynı anahtar ve satır ts'i). Beyaz listedeki
    kaynaklar onaya girmez. Dönüş: o çağrıda engellenecek
    `(src, proto, ts, score)` listesi.
  - `on_drop_stats(ts, src, proto, packet_count)`: sorguda görülen DROP
    sayacını izler; artışta `last_drop_ts` güncellenir.
  - `on_drop_removed(ts, src, proto, packet_count) -> "renew" | "unblock"`:
    son sayaç son görülenden büyükse ya da `ts - last_drop_ts <= renew_window_s`
    ise `renew`; aksi hâlde `unblock` (ConfirmWindow.unblock çağrılır).
  - `is_blocked(src, proto)`.
  - Olay günlüğü tamponu; `flush(path)` diske yazar (işleyicide disk G/Ç'si yok).
- `controller/stats_collector.py`: davranış değişmez; iki kanca eklenir:
  `_on_poll_rows(dpid, flows, rows)` ve `_on_removed_row(row, flow, reason)`,
  temel sınıfta boş. `flows` ham akış kayıtlarıdır (DROP sayacı buradan okunur).
- `controller/base_switch.py`: `blocked_sources` IP yerine `(ipv4_src, ip_proto)`
  kümesi; PacketIn yalnızca engellenen protokol için kural yazmaz/iletmez.
  Engellenen saldırganın diğer protokollerdeki meşru trafiği sürer.
- `controller/sdn_ips_controller.py` (yeni): `StatsCollector`'ı genişletir.
  - Seçim ortam değişkenleriyle (ryu-manager argüman almaz; `LOWRATE_RUN_ID`
    ile aynı yol): `LOWRATE_DETECTOR=ml|threshold_volume|threshold_flow|none`
    (varsayılan `ml`), `LOWRATE_MODEL` (varsayılan `ml/models/model.joblib`),
    `LOWRATE_THRESHOLDS` (varsayılan `ml/models/thresholds.json`),
    `LOWRATE_CONFIRM_WINDOW` (30), `LOWRATE_CONFIRM_MIN` (2),
    `LOWRATE_DROP_TIMEOUT` (60), `LOWRATE_RENEW_WINDOW` (10).
    `none`: yalnızca telemetri (stats_collector ile aynı).
  - Model başlangıçta bir kez yüklenir (`MLDetector`, tek iş parçacığı).
  - Poll satırları geldiği anda toplu tahmin; FlowRemoved satırları tamponlanır
    ve 0,5 s'de bir toplu tahmin edilir.
  - Engelleme (tek işleyici içinde, arada başka mesaj girmez):
    1. tüm anahtarlayıcılarda `OFPFC_DELETE`, eşleme
       `eth_type=0x0800, ipv4_src=src, ip_proto=proto`, `table_id=OFPTT_ALL`;
    2. kenar anahtarlayıcıya (`ip_to_location[src]`) DROP:
       `OFPMatch(eth_type=0x0800, ipv4_src, ip_proto)`, boş instructions,
       `priority=100`, `hard_timeout=60`, `OFPFF_SEND_FLOW_REM`;
    3. `blocked_sources`'a eklenir. Konum bilinmiyorsa (görülmemiş kaynak)
       DROP tüm anahtarlayıcılara yazılır ve loglanır.
  - DROP'un FlowRemoved'ı (priority 100) telemetriye girmez (features.py zaten
    atlar); `on_drop_removed` kararına göre 1-2 yeniden yapılır ya da kaynak
    `blocked_sources`'tan çıkarılır.
  - `OFPT_ERROR` tablo dolu: mevcut sayım sürer, ayrıca olay günlüğüne yazılır
    (ilk ve her 100'üncü).
- `experiments/collect.py`: `--detector NAME` seçeneği. Verilirse Ryu
  uygulaması `sdn_ips_controller.py` olur ve `LOWRATE_DETECTOR` geçirilir;
  verilmezse davranış değişmez. Canlı doğrulama ve H9 bunu kullanır.
- `experiments/mitigation_report.py` (yeni, .venv): bir koşu dizini için
  attack_log + mitigation_log → saldırı başına engellendi mi, gecikme
  (`block_ts − start`, SYN darbeleri `evaluate.merge_episodes` ile birleşik),
  yanlış engellemeler. Çevrimdışı değerlendirmeyle aynı tanımlar.

### Değişiklik: hedef IP anahtarda (duman testi 2 sonrası)

Yukarıdaki `(ipv4_src, ip_proto)` anahtarı ve eşlemeleri
`(ipv4_src, ipv4_dst, ip_proto)` ile değiştirildi: `ConfirmWindow` anahtarı,
`Block(src, dst, proto, ts, score)`, `is_blocked/on_drop_stats/on_drop_removed`
imzaları, `blocked_sources`, DELETE ve DROP eşlemesi
`OFPMatch(eth_type=0x0800, ipv4_src, ipv4_dst, ip_proto)`. Günlüğe `ipv4_dst`
sütunu eklendi. Gerekçe: saldırının yan ürünü olan h6 → h1 ICMP
port-unreachable tespit edilince kaynak-protokol DROP'u h6'nın h2'ye meşru
ping'ini de kesiyordu ve meşru trafik DROP sayacını büyüttüğü için sayaç
yöntemi engeli saldırıdan sonra da yeniliyordu. Ayrıntı: `PROJE_PLANI.md` H8
uygulama notu.

### Günlük: `<out_dir>/mitigation_log.csv`

Sütunlar: `ts, event, ipv4_src, ipv4_dst, ip_proto, dpid, detector, score, detail`.
Olaylar: `detect` (pozitif satır; kaynak-protokol başına toplu çağrı başına bir
satır, en yüksek skor), `block`, `renew`, `unblock`, `table_full`,
`drop_rejected`. Zaman damgası Unix saniyesi (attack_log ile aynı saat).

### Doğrulama

- Birim testleri: `ips_core` (onay, beyaz liste, toplu tahmin tek çağrı,
  yenileme/serbest bırakma, sayaç artışı), base_switch protokol bazlı engel
  (Ryu'suz yardımcı fonksiyon), collect `--detector` komutu,
  mitigation_report.
- Eventlet altında `MLDetector` ile 1000 satır tahmin < 50 ms.
- Canlı duman testi (pilot süresi, 200 s): `slow-udp test-al` ve
  `table-flood test` senaryoları `--detector ml` ile. Beklenen: her saldırı
  penceresinde `block`, gecikme < 10 s, meşru kaynak için `block` yok, ryu.log'da
  istisna yok. Ölçülen değer ve tekrar sayısı raporlanır.

## Builder'a bırakılanlar

Dosya içi düzen, günlük tamponunun boşaltma sıklığı (sorgu döngüsüyle birlikte),
hata mesajı metinleri.
