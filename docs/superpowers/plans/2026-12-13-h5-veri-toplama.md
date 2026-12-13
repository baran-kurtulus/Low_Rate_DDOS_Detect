# H5 Veri Toplama Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Amaç:** Ryu kontrolcüsünün OpenFlow sayaçlarından ham kayıt ve canlı öznitelik yazması. Ardından bu kayıtların çevrimdışı yeniden üretilip etiketlenmesi ve 31 koşuluk toplamanın gözetimsiz işletilmesi.

**Mimari:** Ryu'ya bağımlı olmayan saf bir çekirdek (`collector_core.py`) ham olayları diske yazar ve `features.FeatureExtractor`'ı besler. Ryu uygulaması (`stats_collector.py`) yalnızca ince bir bağdaştırıcıdır. Çevrimdışı yeniden oynatma (`ml/build_features.py`) ham dosyaları aynı sırayla aynı sınıfa verir; canlı ve çevrimdışı satırların eşitliği testle güvenceye alınır. Sürücü (`experiments/collect.py`) koşu listesini `experiments/collect_plan.py`'den alır. Her koşu için Ryu ile `run_scenario.py`'yi başlatır.

**Teknoloji:**
- Ryu 4.34 (`.venv`, Python 3.9)
- Mininet ve sistem Python'u 3.14
- `csv` + `gzip` (standart kütüphane)
- pandas (yalnızca `ml/`)
- psutil (zaten `env/requirements.txt` içinde)

**Spec:** [docs/superpowers/specs/2026-12-13-h5-veri-toplama-design.md](../specs/2026-12-13-h5-veri-toplama-design.md)

## Genel kısıtlar

- `.venv` kodu Python 3.9 uyumlu: `match` ifadesi ve `X | Y` tip birleşimi yok. `controller/` ve `ml/` bu ortamda çalışır.
- `experiments/collect.py` ve `experiments/collect_plan.py` sistem Python'unda (3.14) çalışır, Ryu import etmez.
- Sorgu periyodu T = 3 s. `idle_timeout=10`. Normal IP kuralları priority 10, table-miss priority 0, DROP priority 100.
- Model satırı yalnızca kaynağın kenar anahtarlayıcısından üretilir (karar 14). Priority 100 kuralları satır üretmez.
- IP, port, `ts`, `run_id` öznitelik değildir; satırda tanımlayıcı olarak kalır.
- Etiket penceresi `[start_ts, end_ts + 14]` saniye.
- Toplamada engelleme yok: `blocked_sources` boş kalır, DROP yazılmaz.
- `data/raw/` ve `data/processed/` commit edilmez.
- Mininet hostları PID ad alanını paylaşır: hiçbir `pkill -f` deseni `collect.py`'nin kendi komut satırıyla eşleşmemeli. Ryu durdurulurken PID ile sinyal gönderilir.
- Root komutları yalnızca şu biçimde çalıştırılır:
  - `sudo -n /usr/bin/mn -c`
  - `sudo -n /usr/bin/python3 /home/baran/Low_Rate_DDOS_Detect/experiments/run_scenario.py ...` (sudoers mutlak yol ister)
- Testler `unittest` ile yazılır ve iki ortamda da geçmelidir:
  - `.venv/bin/python -m unittest discover -s tests -t .`
  - `python3 -m unittest discover -s tests -t .`
  - Yalnızca `.venv`'de anlamlı olan testler (pandas, Ryu) diğer ortamda `skipUnless` ile atlanır.
- Commit mesajları Türkçe, sonunda `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Spec'ten ayrılan kararlarım (uygulayıcı bunları izler)

- **Olay sırası:** Ham dosyalara bir `seq` sütunu eklenir. Yeniden oynatma `ts` yerine `seq` sırasını izler; böylece aynı `ts`'li olaylarda sıra belirsizliği olmaz.
- **`runs.csv`:** Bu dosyayı `run_scenario.py` (root) değil `collect.py` (kullanıcı) yazar. Root'a ait dosya olmaz, ayrıca koşu durumunu (`status`) ve `split` sütununu ancak sürücü bilir. `run_scenario.py` yalnızca `--run-id` ve `--seed-base` alır.
- **Senaryo dosyaları:** `traffic/scenarios/collect/` altında elle yazılmış YAML'lar yerine `collect_plan.py` senaryo sözlüklerini üretir. `collect.py` her koşunun YAML'ını `data/raw/<run_id>/scenario.yaml` olarak yazar. Böylece 15 dosyada yazım hatası riski olmaz ve koşunun kullandığı senaryo verinin yanında kalır.
- **Karışık senaryo:** Test varyantının parametreleri eğitime sızmasın diye karışık koşu yalnızca eğitim varyantlarını kullanır: SYN darbesi v1, tablo şişirme v2, yavaş UDP v1.
- **Koşu sırası:** Sabit tohumla (0) karıştırılır. Böylece zamanla oluşan bir kayma (ör. VM ısınması) bir sınıfla ilişkilenmez.

## İnceleme odağı

1. **Ryu öldürüldüğünde son gzip parçası yarım kalır.** Okuyucu yarım kalan son parçayı atıp kalan satırları okumalı; çökmemeli (Görev 2 testi).
2. **Bir akış `idle_timeout` ile silinip aynı 5'li ile yeniden kurulur.** Süre küçülür; bu durumda hız negatif çıkmamalı, ilk okuma kuralı uygulanmalı (Görev 1 testi).
3. **Konumu henüz bilinmeyen bir IP'nin akışı gelir.** Satır üretilmez ve sayaç artar. Sonraki sorguda konum bilinirse o akış için "yeni akış" ilk okuması yapılır, sahte bir Δ üretilmez (Görev 1 testi).
4. **Bir koşu hata verir ya da zaman aşımına uğrar** (Mininet takılır). Sürücü Ryu'yu ve ağı temizleyip bir sonraki koşuya geçmeli. `--resume` başarılı koşuları atlamalı (Görev 7 testi).
5. **Gerçek bir koşuda canlı ve çevrimdışı satırlar ayrışır.** `build_features.py --check` farkı satır ve sütun düzeyinde bildirip sıfırdan farklı kodla çıkmalı (Görev 3 testi).

---

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `controller/features.py` (yeni) | `FeatureExtractor`, öznitelik sütun adları. Saf Python. |
| `controller/raw_schema.py` (yeni) | Ham dosya alan listeleri, satırı kayda çeviren ayrıştırıcılar, gzip'li CSV yazıcı ve okuyucu |
| `controller/collector_core.py` (yeni) | Ryu'suz toplayıcı çekirdeği: `seq` üretir, ham satırları ve canlı öznitelikleri tamponlayıp döngü başına diske yazar |
| `controller/stats_collector.py` (yeni) | Ryu uygulaması, `BaseSwitch`'i genişletir. Sorgu döngüsü, yanıt birleştirme ve olayları çekirdeğe iletme. |
| `ml/build_features.py` (yeni) | Ham dosyalardan yeniden oynatma, `--check` ile canlıyla karşılaştırma |
| `ml/label.py` (yeni) | Öznitelik satırlarını `attack_log.csv` ile etiketleme |
| `ml/prepare_all.py` (yeni) | Tüm başarılı koşular için oynatma, kontrol, etiketleme, birleştirme ve özet |
| `experiments/collect_plan.py` (yeni) | Varyant tablosu, senaryo sözlüğü üretimi, 31 koşuluk liste |
| `experiments/collect.py` (yeni) | Gözetimsiz sürücü |
| `experiments/run_scenario.py` (değişir) | `--run-id`, `--seed-base` |
| `experiments/scenario.py` (değişir) | `client_cmd` değişmez; tohum çağırandan gelir |

---

### Task 1 (Görev 1): `controller/features.py` — öznitelik çıkarıcı

**Dosyalar:**
- Oluştur: `controller/features.py`
- Test: `tests/test_features.py`

**Arayüzler:**
- Kullanır: yok
- Üretir:
  - **Akış kaydı** (dict), anahtarlar:
    - `priority`, `eth_type`, `ipv4_src`, `ipv4_dst`, `ip_proto`, `l4_src`, `l4_dst`, `duration_sec`, `duration_nsec`, `packet_count`, `byte_count`.
    - Eksik eşleme alanları `None`, sayaçlar `int`. Görev 2 ve 4 bu biçimi üretir.
  - **Anahtarlayıcı kaydı** (dict): `packet_in_total`, `table_full_errors_total`, `flow_count`, `reply_latency_ms`.
  - `ID_COLUMNS = ["ts", "run_id", "dpid", "source", "ipv4_src", "ipv4_dst", "ip_proto", "l4_src", "l4_dst"]`
  - `FEATURE_COLUMNS = ["duration_s", "pps", "bps", "bytes_per_pkt", "packet_count", "byte_count", "proto_tcp", "proto_udp", "proto_icmp", "is_removed", "src_flow_count", "src_distinct_dports", "src_new_flow_rate", "src_single_pkt_ratio", "src_bidir_ratio", "sw_packet_in_rate", "sw_table_occupancy", "sw_table_miss_rate"]`
  - `class FeatureExtractor(flow_limit: int, poll_period: float, run_id: str = "")`. Yöntemler:
    - `on_location(ts: float, ip: str, dpid: int, port: int) -> None`
    - `on_poll(ts: float, dpid: int, flows: list, switch: dict) -> list`, dönüş: satır dict'leri
    - `on_flow_removed(ts: float, dpid: int, flow: dict) -> dict | None`. 3.9 için tip ipucu yazma ya da `Optional` kullan.
    - Üç yöntemin de döndürdüğü satır, `ID_COLUMNS + FEATURE_COLUMNS` anahtarlarını taşır.
  - `skipped_unknown_location: int` sayacı.

**Hesap kuralları** (spec Bölüm 3; burada sabitlenenler):
- Satır yalnızca `eth_type == 0x0800`, `priority == 10` ve `location[ipv4_src].dpid == dpid` olan akışlar için üretilir.
  - Priority 0 kaydı yalnızca table-miss hızında kullanılır.
  - Priority 100 kaydı ve L2 kayıtları atlanır.
  - Konumu bilinmeyen kaynakta satır üretilmez, `skipped_unknown_location` artar ve önceki okuma belleğe yazılmaz.
- **Akış anahtarı:** `(dpid, ipv4_src, ipv4_dst, ip_proto, l4_src, l4_dst)`.
- `duration_s = duration_sec + duration_nsec * 1e-9`.
- **İlk okuma:** Anahtar bellekte yoksa ya da `duration_s` öncekinden küçükse ilk okumadır. Hız = `sayaç / duration_s`; `duration_s < 1e-6` ise 0.
- **Sonraki okumalar:** Hız = `(sayaç - önceki) / (ts - önceki_ts)`; payda `<= 0` ise 0.
- `bytes_per_pkt = byte_count / packet_count`; `packet_count == 0` ise 0.
- `proto_*` one-hot: TCP 6, UDP 17, ICMP 1.
- `is_removed`: `on_flow_removed` satırında 1, poll satırında 0. `source` sütunu `"stats"` ya da `"removed"`.
- **Pencere öznitelikleri:** Aynı poll'da aynı dpid'deki, aynı `ipv4_src`'li priority 10 IPv4 akışları üzerinden hesaplanır.
  - `src_flow_count`
  - `src_distinct_dports`: `None` olmayan `l4_dst` değerleri.
  - `src_single_pkt_ratio`: `packet_count <= 2` olanların oranı.
  - `src_bidir_ratio`: ters anahtarı `(dpid, dst, src, proto, l4_dst, l4_src)` aynı poll'da bulunanların oranı.
  - `src_new_flow_rate = (bu poll'daki ilk okumalar + önceki poll'dan beri FlowRemoved'u gelen ama hiç okunmamış anahtarlar) / ΔT`. `ΔT = ts - aynı dpid'nin önceki poll ts`'i; ilk poll'da `poll_period`.
- **Anahtarlayıcı öznitelikleri:**
  - `sw_packet_in_rate = Δpacket_in_total / ΔT`; ilk poll'da 0.
  - `sw_table_occupancy = len(flows) / flow_limit`; `flow_limit <= 0` ise 0.
  - `sw_table_miss_rate`: priority 0 kaydının hızı, akış hızı kuralıyla.
- **FlowRemoved satırı:**
  - Hız, son okumaya göre Δ ile hesaplanır; okuma yoksa ilk okuma kuralı geçerli.
  - Pencere ve anahtarlayıcı öznitelikleri, o `(dpid, ipv4_src)` için son poll'un anlık görüntüsünden alınır; görüntü yoksa 0.
  - Anahtar bellekten silinir.
- **Bellek temizliği:** Bir poll'da bulunmayan anahtarlar o dpid'nin belleğinden atılır.

- [ ] **Adım 1: Başarısız testleri yaz** (`tests/test_features.py`, `controller/` yolunu `sys.path`'e ekle)

Yardımcılar:
- `flow(src, dst, proto, sp, dp, dur, pkts, byts, prio=10)`: akış kaydı kurar.
- `sw(pin=0)`: anahtarlayıcı kaydı kurar.
- Her test `fx = FeatureExtractor(flow_limit=1000, poll_period=3.0)` ile başlar. Ardından `fx.on_location(0, "10.0.0.6", 3, 3)` ve `fx.on_location(0, "10.0.0.1", 2, 1)` çağrılır.

```python
def test_first_reading_rate_is_count_over_duration(self):
    rows = fx.on_poll(3.0, 3, [flow("10.0.0.6","10.0.0.1",6,1234,80, dur=2.0, pkts=10, byts=600)], sw())
    self.assertEqual(len(rows), 1)
    self.assertAlmostEqual(rows[0]["pps"], 5.0); self.assertAlmostEqual(rows[0]["bps"], 300.0)
    self.assertEqual(rows[0]["is_removed"], 0); self.assertEqual(rows[0]["source"], "stats")

def test_second_reading_uses_delta(self):
    fx.on_poll(3.0, 3, [flow(..., dur=2.0, pkts=10, byts=600)], sw())
    rows = fx.on_poll(6.0, 3, [flow(..., dur=5.0, pkts=40, byts=2400)], sw())
    self.assertAlmostEqual(rows[0]["pps"], 10.0)   # (40-10)/3

def test_zero_duration_and_zero_packets_no_division(self):
    rows = fx.on_poll(3.0, 3, [flow(..., dur=0.0, pkts=0, byts=0)], sw())
    self.assertEqual(rows[0]["pps"], 0); self.assertEqual(rows[0]["bytes_per_pkt"], 0)

def test_reinstalled_rule_shorter_duration_is_first_reading(self):
    fx.on_poll(3.0, 3, [flow(..., dur=8.0, pkts=100, byts=6000)], sw())
    rows = fx.on_poll(6.0, 3, [flow(..., dur=1.0, pkts=4, byts=240)], sw())
    self.assertAlmostEqual(rows[0]["pps"], 4.0)    # 4/1, negatif değil

def test_only_edge_switch_produces_rows(self):
    self.assertEqual(fx.on_poll(3.0, 1, [flow("10.0.0.6", ...)], sw()), [])   # çekirdek s1

def test_unknown_location_skipped_then_first_reading(self):
    fx2 = FeatureExtractor(1000, 3.0)
    self.assertEqual(fx2.on_poll(3.0, 3, [flow("10.0.0.6", ..., dur=2.0, pkts=10, byts=600)], sw()), [])
    self.assertEqual(fx2.skipped_unknown_location, 1)
    fx2.on_location(4.0, "10.0.0.6", 3, 3)
    rows = fx2.on_poll(6.0, 3, [flow("10.0.0.6", ..., dur=5.0, pkts=40, byts=2400)], sw())
    self.assertAlmostEqual(rows[0]["pps"], 8.0)    # 40/5, ilk okuma

def test_priority_0_and_100_and_l2_produce_no_rows(self): ...

def test_window_features(self):
    # aynı kaynak: 3 akış (dport 80, 81, 81), biri 1 paket; biri için ters yön (10.0.0.1 -> 10.0.0.6) var
    # beklenen: src_flow_count 3, src_distinct_dports 2, src_single_pkt_ratio 1/3, src_bidir_ratio 1/3

def test_new_flow_rate_counts_first_readings_and_unseen_removed(self):
    # poll@3: 1 akış; arada FlowRemoved görülmemiş bir anahtar; poll@6: önceki + 2 yeni
    # beklenen src_new_flow_rate @6 = (2 + 1) / 3.0

def test_switch_features(self):
    # poll@3 pin=100, table-miss kaydı (prio 0) pkts=30 dur=3.0; poll@6 pin=400, table-miss pkts=330
    # beklenen @6: sw_packet_in_rate 100.0, sw_table_miss_rate 100.0, sw_table_occupancy = len(flows)/1000

def test_flow_removed_row_uses_delta_and_last_snapshot(self):
    fx.on_poll(3.0, 3, [f], sw())                  # pkts=10
    row = fx.on_flow_removed(4.5, 3, dict(f, packet_count=25, duration_sec=4))
    self.assertEqual(row["is_removed"], 1); self.assertEqual(row["source"], "removed")
    self.assertAlmostEqual(row["pps"], 10.0)       # 15 / 1.5
    self.assertEqual(row["src_flow_count"], 1)     # son poll görüntüsü

def test_flow_removed_priority_100_returns_none(self): ...

def test_row_has_all_columns(self):
    self.assertEqual(set(rows[0]), set(ID_COLUMNS + FEATURE_COLUMNS))
```

- [ ] **Adım 2: Testleri çalıştır, başarısız olduklarını gör**

Çalıştır: `.venv/bin/python -m unittest tests.test_features -v`
Beklenen: `ModuleNotFoundError: No module named 'features'`

- [ ] **Adım 3: Yukarıdaki kurallarla `FeatureExtractor`'ı `controller/features.py` içine yaz.** Modül docstring'i hesap kurallarını özetler ve "öznitelik mantığının tek kaynağı" olduğunu söyler.

- [ ] **Adım 4: Testleri iki ortamda çalıştır**

Çalıştır: `.venv/bin/python -m unittest tests.test_features -v && python3 -m unittest tests.test_features`
Beklenen: tümü OK

- [ ] **Adım 5: Commit**

```bash
git add controller/features.py tests/test_features.py
git commit -m "Öznitelik çıkarıcı (features.py) eklendi"
```

---

### Task 2 (Görev 2): Ham şema ve toplayıcı çekirdeği

**Dosyalar:**
- Oluştur: `controller/raw_schema.py`, `controller/collector_core.py`
- Test: `tests/test_collector_core.py`

**Arayüzler:**
- Kullanır: Görev 1'deki `FeatureExtractor`, akış ve anahtarlayıcı kaydı biçimleri, `ID_COLUMNS`, `FEATURE_COLUMNS`.
- Üretir (`raw_schema.py`):
  - `FLOW_FIELDS = ["seq", "ts", "poll_id", "dpid", "source", "removed_reason", "priority", "eth_type", "ipv4_src", "ipv4_dst", "ip_proto", "l4_src", "l4_dst", "duration_sec", "duration_nsec", "packet_count", "byte_count"]`
  - `SWITCH_FIELDS = ["seq", "ts", "poll_id", "dpid", "packet_in_total", "table_full_errors_total", "flow_count", "reply_latency_ms"]`
  - `LOCATION_FIELDS = ["seq", "ts", "ipv4", "dpid", "port"]`
  - `LOAD_FIELDS = ["ts", "poll_id", "cycle_ms", "n_flows", "cpu_percent", "rss_mb"]`
  - Dosya adları:
    - `RAW_FLOWS = "raw_flows.csv.gz"`
    - `RAW_SWITCH = "raw_switch.csv.gz"`
    - `RAW_LOCATIONS = "raw_locations.csv"`
    - `CONTROLLER_LOAD = "controller_load.csv"`
    - `FEATURES_LIVE = "features_live.csv.gz"`
  - `append_rows(path: str, fields: list, rows: list) -> None`:
    - `.gz` uzantılı dosyalar `gzip.open(path, "at")` ile açılır. Her çağrıda yeni bir gzip parçası eklenir, sonra dosya kapatılır.
    - Başlık satırı yalnızca dosya yoksa ya da boşsa yazılır.
    - `None` değeri boş hücre olarak yazılır.
  - `read_rows(path: str) -> list`, dönüş: dict listesi (str değerler).
    - Yarım kalmış son gzip parçasını (`EOFError`, `zlib.error`) yutar; o ana kadar okunan satırları döndürür.
  - Ayrıştırıcılar:
    - `parse_flow_row(row) -> (seq, ts, poll_id, dpid, source, removed_reason, record)`. `record`, Görev 1'deki akış kaydıdır.
    - `parse_switch_row(row) -> (seq, ts, poll_id, dpid, record)`
    - `parse_location_row(row) -> (seq, ts, ip, dpid, port)`
    - Boş hücre `None` olur; tamsayı alanlar `int`, `ts` ve `reply_latency_ms` `float` olur.
- Üretir (`collector_core.py`): `class CollectorCore(out_dir: str, run_id: str, flow_limit: int, poll_period: float)`.
  - `location(ts, ip, dpid, port) -> None`
  - `poll_complete(ts, dpid, poll_id, flows: list, switch: dict) -> list`, dönüş: canlı öznitelik satırları.
  - `flow_removed(ts, dpid, flow: dict, reason: int) -> dict | None`
  - `flush(load_row: dict | None = None) -> None`: tamponları dosyalara ekler.
  - Her olaya sırayla artan bir `seq` verilir; bir poll'un akış satırları ile anahtarlayıcı satırı aynı `seq`'i taşır.
  - Çekirdek, `ts`'i `round(ts, 6)` ile yuvarlayıp hem dosyaya yazar hem de extractor'a o değeri verir. Böylece yeniden oynatma bit düzeyinde aynı girdiyi görür.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_append_rows_multi_member_gzip_roundtrip(self):
    append_rows(p, ["a","b"], [{"a":1,"b":None}]); append_rows(p, ["a","b"], [{"a":2,"b":"x"}])
    self.assertEqual(read_rows(p), [{"a":"1","b":""}, {"a":"2","b":"x"}])

def test_read_rows_tolerates_truncated_last_member(self):
    append_rows(p, F, rows1); append_rows(p, F, rows2)
    data = open(p,"rb").read(); open(p,"wb").write(data[:-7])  # son parçanın sonunu kes
    self.assertEqual(read_rows(p)[:len(rows1)], expected_rows1)  # çökmez

def test_core_writes_raw_and_live_and_same_seq_for_poll(self):
    core = CollectorCore(tmp, "r1", 1000, 3.0)
    core.location(1.0, "10.0.0.6", 3, 3)
    core.poll_complete(3.0, 3, 1, [flow(...), table_miss(...)], sw(pin=5))
    core.flush({"ts":3.0,"poll_id":1,"cycle_ms":2.0,"n_flows":2,"cpu_percent":1.0,"rss_mb":50.0})
    flows = read_rows(join(tmp, RAW_FLOWS)); swr = read_rows(join(tmp, RAW_SWITCH))
    self.assertEqual({r["seq"] for r in flows}, {swr[0]["seq"]})
    self.assertEqual(len(read_rows(join(tmp, FEATURES_LIVE))), 1)
    self.assertEqual(read_rows(join(tmp, RAW_LOCATIONS))[0]["ipv4"], "10.0.0.6")

def test_nothing_written_before_flush(self): ...

def test_parse_flow_row_restores_types_and_none(self):
    # boş l4_src -> None, packet_count -> int, ts -> float
```

- [ ] **Adım 2: Çalıştır, başarısız olduğunu gör.** Komut: `.venv/bin/python -m unittest tests.test_collector_core -v`. Beklenen: `ModuleNotFoundError`.

- [ ] **Adım 3: `raw_schema.py` ve `collector_core.py`'yi yaz.** CSV için `csv.DictWriter` kullan. `float`'ı `repr` ile yaz; Python 3 `csv`'si bunu varsayılan olarak yapar, değer tam geri okunur.

- [ ] **Adım 4: İki ortamda testleri çalıştır.** Beklenen: OK.

- [ ] **Adım 5: Commit.** Mesaj: `Ham kayıt şeması ve toplayıcı çekirdeği eklendi`.

---

### Task 3 (Görev 3): Yeniden oynatma ve eşitlik testi

**Dosyalar:**
- Oluştur: `ml/build_features.py`
- Test: `tests/test_build_features.py`

**Arayüzler:**
- Kullanır: `raw_schema` okuyucu ve ayrıştırıcıları, `FeatureExtractor`, `ID_COLUMNS`, `FEATURE_COLUMNS`.
- Üretir:
  - `replay(run_dir: str, run_id: str, flow_limit: int, poll_period: float = 3.0) -> list`. Dönüş: canlı yolla aynı sırada satır dict'leri.
    - Üç ham dosyadaki olaylar `seq`'e göre birleştirilir.
    - Aynı `seq` ve aynı `poll_id`'li akış satırları ile anahtarlayıcı satırından tek bir `on_poll` çağrısı yapılır.
    - `source == "removed"` satırı `on_flow_removed` çağrısına dönüşür.
  - `compare(live: list, replayed: list, tol: float = 1e-9) -> list`. Dönüş: fark açıklaması dizgileri; boşsa eşit demektir.
    - Satır sayısı farklıysa bunu da bildirir.
    - Aksi hâlde ilk 20 hücre farkını `"satır i sütun c: canlı=x oynatma=y"` biçiminde döndürür.
    - Sayısal sütunlar `tol` ile, diğerleri dizgi olarak karşılaştırılır.
  - CLI: `python ml/build_features.py <run_dir> [--out PATH] [--check] [--flow-limit N]`.
    - `run_id` dizin adından alınır.
    - Varsayılan çıktı yolu `data/processed/<run_id>_features.csv.gz`.
    - `--check`: `features_live.csv.gz` ile karşılaştırır, farkları yazar, fark varsa çıkış kodu 1 olur.
    - `flow_limit` verilmezse `<run_dir>/scenario.yaml` içinden okunur; dosya yoksa 1000 kullanılır.
- `ml/` → `controller/` importu için `sys.path`'e depo kökündeki `controller` eklenir.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_replay_equals_live_on_synthetic_run(self):
    core = CollectorCore(tmp, "r1", 1000, 3.0)
    # betik: 2 konum, 4 poll (s3 ve s1), arada 2 FlowRemoved (biri hiç okunmamış),
    # bir akışın yeniden kurulumu (süre küçülür), bir priority 0 ve bir L2 kaydı
    live = drive(core)            # poll_complete/flow_removed dönüşlerini toplar
    core.flush(None)
    replayed = replay(tmp, "r1", 1000)
    self.assertEqual(compare(read_live(tmp), replayed), [])
    self.assertEqual(len(replayed), len(live))

def test_compare_reports_cell_difference(self):
    a = [{"pps": 1.0, "ts": 3.0}]; b = [{"pps": 1.5, "ts": 3.0}]
    self.assertIn("pps", compare(a, b)[0])

def test_check_cli_exit_code_on_mismatch(self):
    # features_live.csv.gz'deki bir hücreyi bozup main([tmp, "--check", "--out", o]) -> 1
```

- [ ] **Adım 2: Çalıştır, başarısız olduğunu gör.** Beklenen: `ModuleNotFoundError: build_features`.
- [ ] **Adım 3: `ml/build_features.py`'yi yaz.** Çıktıyı `raw_schema.append_rows` ile yaz. Sütun sırası `ID_COLUMNS + FEATURE_COLUMNS`; önce varsa eski dosyayı sil.
- [ ] **Adım 4: İki ortamda testleri çalıştır.** Beklenen: OK.
- [ ] **Adım 5: Commit.** Mesaj: `Çevrimdışı öznitelik üretimi ve canlı eşitlik kontrolü eklendi`.

---

### Task 4 (Görev 4): `controller/stats_collector.py` — Ryu bağdaştırıcısı

**Dosyalar:**
- Oluştur: `controller/stats_collector.py`
- Test: `tests/test_stats_collector.py`, yalnızca `.venv`'de (`skipUnless(ryu importable)`)

**Arayüzler:**
- Kullanır:
  - `base_switch.BaseSwitch`: `datapaths`, `ip_to_location`, `packet_in_count`, `table_full_errors`.
  - `CollectorCore`.
- Üretir:
  - `class StatsCollector(BaseSwitch)`.
  - Modül düzeyinde saf fonksiyon `flow_record(match_get, stat) -> dict`. `match_get` alan adı alıp değeri ya da `None` döndürür; `stat` bir istatistik nesnesidir (Ryu `OFPFlowStats` ya da `OFPFlowRemoved`). Eşleme kuralları:
    - `tcp_src`/`udp_src` → `l4_src`
    - `tcp_dst`/`udp_dst` → `l4_dst`
    - `eth_type` yoksa `None`
  - Ortam değişkenleri:
    - `LOWRATE_RUN_ID` (varsayılan `"manual"`)
    - `LOWRATE_OUT_DIR` (varsayılan `data/raw/<run_id>`)
    - `LOWRATE_FLOW_LIMIT` (varsayılan 1000)
  - Sabit `POLL_PERIOD = 3.0`.

**Davranış:**
- `__init__`: çekirdeği kurar, `hub.spawn(self._monitor)` başlatır, `psutil.Process()` alır.
- **`_monitor` döngüsü**, her T saniyede:
  - `ip_to_location`'da yeni görülen IP'leri `core.location` ile bildirir (`_sync_locations`).
  - Önceki döngünün yük satırını oluşturur ve `core.flush(load_row)` çağırır:
    - `cycle_ms`: istek gönderimi ile son yanıtın işlenmesi arası.
    - `n_flows`: döngüdeki toplam akış kaydı.
    - `cpu_percent`: `proc.cpu_percent(None)`.
    - `rss_mb`.
  - `poll_id`'yi artırır ve her datapath'e `OFPFlowStatsRequest` gönderir. Gönderim zamanını dpid başına saklar.
- **`EventOFPFlowStatsReply`:**
  - Gövde, dpid başına tampona eklenir.
  - `msg.flags & ofp.OFPMPF_REPLY_MORE` ise beklenir.
  - Son parçada:
    - `_sync_locations` çağrılır.
    - Kayıtlar `flow_record` ile kurulur.
    - Anahtarlayıcı kaydı kurulur: `packet_in_total`, `table_full_errors_total`, `flow_count=len(kayıtlar)`, `reply_latency_ms`.
    - `core.poll_complete(time.time(), dpid, poll_id, ...)` çağrılır.
- **`EventOFPFlowRemoved`:** `_sync_locations` ardından `core.flow_removed(time.time(), dpid, flow_record(msg.match.get, msg), msg.reason)`.
- **Hata yönetimi:** İşleyicilerde istisna yakalanıp loglanır; işleyici asla dışarı istisna fırlatmaz.
- **Kapanış:** Kancaya güvenilmez (spec). `close()` içinde yalnızca son bir `flush` denenir.

- [ ] **Adım 1: Başarısız testi yaz**

```python
@unittest.skipUnless(HAVE_RYU, "Ryu yok (sistem Python'u)")
class FlowRecordTest(unittest.TestCase):
    def test_tcp_match_maps_l4(self):
        m = parser.OFPMatch(eth_type=0x0800, ipv4_src="10.0.0.6", ipv4_dst="10.0.0.1",
                            ip_proto=6, tcp_src=1234, tcp_dst=80)
        st = SimpleNamespace(priority=10, duration_sec=2, duration_nsec=5, packet_count=3, byte_count=180)
        r = flow_record(m.get, st)
        self.assertEqual((r["l4_src"], r["l4_dst"], r["ip_proto"]), (1234, 80, 6))
    def test_empty_match_table_miss(self):
        r = flow_record(parser.OFPMatch().get, SimpleNamespace(priority=0, ...))
        self.assertIsNone(r["ipv4_src"]); self.assertIsNone(r["eth_type"])
```

`parser = ryu.ofproto.ofproto_v1_3_parser`.

- [ ] **Adım 2: Çalıştır, başarısız olduğunu gör.** Komut: `.venv/bin/python -m unittest tests.test_stats_collector -v`.
- [ ] **Adım 3: `stats_collector.py`'yi yaz.**
- [ ] **Adım 4: Testleri çalıştır.** Beklenen: `.venv`'de OK, sistem Python'unda `skipped`.
- [ ] **Adım 5: Duman testi.** Terminal sırası:
  1. `sudo -n /usr/bin/mn -c`.
  2. `LOWRATE_RUN_ID=smoke LOWRATE_OUT_DIR=/tmp/claude-1000/s/127140483476/scratchpad/smoke .venv/bin/ryu-manager controller/stats_collector.py`, arka planda.
  3. `sudo -n /usr/bin/python3 /home/baran/Low_Rate_DDOS_Detect/experiments/run_scenario.py --scenario traffic/scenarios/02_syn_pulse.yaml --duration 90 --attack-log <smoke>/attack_log.csv --results-dir <smoke>`.
  4. Ryu'yu PID ile durdur.

  Beklenen:
  - Dört dosya da dolu.
  - `controller_load.csv`'de `cycle_ms` < 3000.
  - `python ml/build_features.py <smoke> --check` çıkış kodu 0 verir.
  - `features_live`'da `ipv4_src=10.0.0.6` satırları yalnızca `dpid=3`'te.
- [ ] **Adım 6: Commit.** Mesaj: `stats_collector Ryu uygulaması eklendi`.

---

### Task 5 (Görev 5): `ml/label.py` — etiketleme

**Dosyalar:**
- Oluştur: `ml/label.py`
- Test: `tests/test_label.py`, yalnızca pandas varsa

**Arayüzler:**
- Kullanır:
  - `traffic/attack_log.read_episodes(path)`: dict listesi; `start_ts` ve `end_ts` float, `attacker_ip`, `attack_type`.
  - `topology/roles.ATTACKER_IPS`.
- Üretir:
  - `ATTACK_PROTO = {"syn_pulse": 6, "table_flood": 6, "slow_udp": 17, "volumetric_udp": 17, "low_icmp": 1}`
  - `LABEL_MARGIN_S = 14.0`
  - `label_frame(df: pandas.DataFrame, episodes: list, attacker_ips) -> pandas.DataFrame`.
    - `label`, `attack_type`, `attack_side_effect` sütunlarını ekler.
    - Kurallar:
      - Saldırı satırı: `label=1` ve `attack_type`.
      - Normal satır: `label=0`, `attack_type=""`.
      - Saldırgan IP'sinden gelip hiçbir pencereye düşmeyen satır: `label=-1`. Protokol uyuşmazlığı da bu gruba girer.
      - Kurbanın saldırgana yanıtları: `ipv4_dst` saldırgan ve `ts` o saldırganın penceresinde ise `attack_side_effect=1`, `label` 0 kalır.
    - `end_ts` boşsa (yarıda kesilmiş dilim) pencere sonu olarak çerçevedeki son `ts` kullanılır.
  - CLI: `python ml/label.py <features.csv.gz> <attack_log.csv> -o <out.csv.gz>`. Çıktı olarak sayıları yazar: label başına satır, `attack_type` başına satır, `label=-1` sayısı.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_row_inside_window_with_matching_proto_is_attack(self):   # ts=start+1, src=10.0.0.6, proto 6 -> label 1, syn_pulse
def test_margin_includes_end_plus_14(self):                       # ts=end+13.9 -> 1; ts=end+14.1 -> -1
def test_attacker_wrong_proto_is_minus_one(self):                  # syn_pulse penceresinde UDP -> -1
def test_legit_row_is_zero(self):                                  # src=10.0.0.4 -> 0
def test_victim_reply_side_effect(self):                           # src=10.0.0.1 dst=10.0.0.6 pencerede -> label 0, side_effect 1
def test_two_attackers_overlap_mixed(self):                        # h6 syn + h9 table_flood aynı anda; her biri kendi türünü alır
```

- [ ] **Adım 2: Çalıştır, başarısız olduğunu gör.**
- [ ] **Adım 3: `ml/label.py`'yi yaz.** Yöntem: her dilim için pencere içindeki satırlara vektörel maske uygula.
- [ ] **Adım 4: Testleri çalıştır.** Beklenen: `.venv`'de OK.
- [ ] **Adım 5: Commit.** Mesaj: `Etiketleme betiği eklendi`.

---

### Task 6 (Görev 6): Koşu planı ve `run_scenario` parametreleri

**Dosyalar:**
- Oluştur: `experiments/collect_plan.py`
- Değiştir: `experiments/run_scenario.py`. Değişen yerler:
  - `main` argümanları
  - `run()` imzası
  - İstemci tohumu satırı (`seed=i + 1`)
- Test: `tests/test_collect_plan.py`, `tests/test_scenario.py`

**Arayüzler:**
- Kullanır: `scenario.validate_scenario`, `roles`.
- Üretir:
  - `RUN_DURATION = 720`
  - `WINDOW_STARTS = (60, 270, 480)`
  - `WINDOW_LEN = 120`
  - `VARIANTS`: saldırı türü → `{"v1": params, "v2": params, "test": params}`. Değerler spec Bölüm 6'dan:
    - `syn-pulse`:
      - v1 `{rate: 400, pulse: 0.5, gap: 5, dport: 80}`
      - v2 `{rate: 1200, pulse: 0.3, gap: 10, dport: 80}`
      - test `{rate: 800, pulse: 0.5, gap: 7, dport: 80}`
    - `table-flood`: v1 `{rate: 100, ports: 65000}`, v2 `{rate: 300, ports: 65000}`, test `{rate: 200, ports: 65000}`
    - `slow-udp`: v1 `{dport: 53, interval_us: 50000}`, v2 `{..., interval_us: 100000}`, test `{..., interval_us: 70000}`
    - `low-icmp`: v1 `{interval_us: 100000}`, v2 `{interval_us: 200000}`, test `{interval_us: 150000}`
  - Saldırgan ve probe eşlemesi `ATTACK_HOST`:
    - syn-pulse, slow-udp, low-icmp → saldırgan h6, probe h4.
    - table-flood, volumetric-udp → saldırgan h9, probe h7.
    - Probe hedefi her zaman h1.
  - `scenario_dict(kind: str, variant: str) -> dict`. `kind` değerleri: 4 saldırı türü, `"volumetric-udp"`, `"mixed"`, `"legit_only"`.
    - Ortak alanlar: `name = "<kind>_<variant>"`, `duration=720`, `flow_limit=1000`, `controller_rate_limit=100`, `warmup=60`.
    - Meşru trafik: `legit = {clients: [h3, h4, h5, h7, h8], targets: [h1, h2]}`.
    - Probe: saldırgana göre seçilir; `legit_only` için `{client: h4, target: h1}`.
    - `volumetric-udp`: `params {dport: 53}`, pencereler `WINDOW_STARTS`, her biri 60 s.
    - `mixed`: iki blok, başlangıçları 60 ve 390. Her blokta:
      - h6 syn-pulse v1, `+0`, 120 s
      - h9 table-flood v2, `+60`, 100 s
      - h6 slow-udp v1, `+130`, 40 s
    - Diğer saldırılar: `WINDOW_STARTS` × 120 s.
  - `RunSpec` (namedtuple): `kind, variant, repeat, split, seed_base`.
  - `build_runs(shuffle_seed: int = 0) -> list`, 31 koşu döndürür:
    - 4 saldırı × (v1, v2, test) × r1..r2. `split` değeri: test varyantı için `"test"`, diğerleri için `"train"`.
    - `legit_only` × r1..r3, r3 test.
    - `volumetric-udp` × r1..r2, r2 test.
    - `mixed` × r1..r2, r2 test.
    - Tohum: karıştırmadan önce sıra numarası k'ye göre `seed_base = 1000 + 10*k`. Ardından liste `random.Random(shuffle_seed).shuffle` ile karıştırılır.
- `run_scenario.py` değişiklikleri:
  - `--run-id` (varsayılan `""`; başlangıç log satırına yazılır).
  - `--seed-base` (int, varsayılan 0).
  - İstemci tohumu `seed=args.seed_base + i + 1`. Varsayılanla bugünkü davranış (`i + 1`) korunur.
  - `run(..., seed_base=0)` parametresi eklenir.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_all_scenarios_validate(self):
    for kind in KINDS: for v in variants_of(kind): validate_scenario(scenario_dict(kind, v))
def test_windows_and_duration(self):
    sc = scenario_dict("slow-udp", "v1")
    self.assertEqual([(a["start"], a["duration"]) for a in sc["attacks"]], [(60,120),(270,120),(480,120)])
    self.assertEqual(sc["duration"], 720)
def test_build_runs_counts_and_splits(self):
    runs = build_runs()
    self.assertEqual(len(runs), 31)
    self.assertEqual(sum(r.split == "test" for r in runs), 8 + 1 + 1 + 1)
    self.assertEqual(len({r.seed_base for r in runs}), 31)
def test_mixed_uses_no_test_params(self):
    for a in scenario_dict("mixed", "v1")["attacks"]:
        self.assertNotEqual(a["params"], VARIANTS[a["type"]]["test"])
def test_build_runs_deterministic(self): self.assertEqual(build_runs(0), build_runs(0))
```

`tests/test_scenario.py` içine, `run_scenario`'yu import etmeden yalnızca argüman ayrıştırmayı sınayan bir test ekle. Bunun için `run_scenario.py`'de argparse kurulumunu `build_arg_parser()` fonksiyonuna çıkar.

```python
def test_run_scenario_seed_base_and_run_id_args(self):
    a = run_scenario.build_arg_parser().parse_args(["--scenario","x","--seed-base","1010","--run-id","r"])
    self.assertEqual((a.seed_base, a.run_id), (1010, "r"))
```

- [ ] **Adım 2: Çalıştır, başarısız olduğunu gör.**
- [ ] **Adım 3: `collect_plan.py`'yi yaz ve `run_scenario.py`'yi değiştir.**
- [ ] **Adım 4: İki ortamda tüm testleri çalıştır.** Beklenen: OK.
- [ ] **Adım 5: Commit.** Mesaj: `Toplama koşu planı ve run_scenario --run-id/--seed-base eklendi`.

---

### Task 7 (Görev 7): `experiments/collect.py` — gözetimsiz sürücü

**Dosyalar:**
- Oluştur: `experiments/collect.py`
- Test: `tests/test_collect.py`

**Arayüzler:**
- Kullanır: `collect_plan.build_runs`, `collect_plan.scenario_dict`, `RunSpec`.
- Üretir:
  - `make_run_id(spec, ts: int) -> str`: `"<kind>_<variant>_r<repeat>_<ts>"`. `kind` içindeki `-` karakteri `_` olur.
  - `RUNS_FIELDS = ["run_id", "kind", "variant", "repeat", "split", "seed_base", "start_ts", "end_ts", "status", "flow_limit", "controller_rate_limit", "git_commit"]`
  - `done_keys(runs_csv: str) -> set`: `status == "ok"` olan `(kind, variant, repeat)` üçlüleri.
  - `run_one(spec, out_root, runner=subprocess) -> dict`: `runs.csv` satırını döndürür. Adımlar:
    1. `sudo -n /usr/bin/mn -c` çalıştırılır.
    2. `out_dir` oluşturulur, `scenario.yaml` yazılır.
    3. Ryu başlatılır: `Popen([REPO/.venv/bin/ryu-manager, REPO/controller/stats_collector.py], env=...)`. Ortamda `LOWRATE_RUN_ID`, `LOWRATE_OUT_DIR`, `LOWRATE_FLOW_LIMIT` bulunur; stdout `out_dir/ryu.log`'a gider.
    4. 5 s beklenir.
    5. Koşucu çalıştırılır: `sudo -n /usr/bin/python3 REPO/experiments/run_scenario.py --scenario <yaml> --run-id <id> --seed-base <n> --attack-log out_dir/attack_log.csv --results-dir out_dir`. stdout `out_dir/run.log`'a gider; zaman aşımı `duration + 180` s.
    6. Ryu'ya önce `SIGINT` gönderilir, 10 s içinde kapanmazsa `SIGKILL`.
    7. Durum belirlenir:
       - `ok`: çıkış kodu 0, `raw_flows.csv.gz` var ve boş değil.
       - `failed`: diğer durumlar.
       - `timeout`: koşucu süreyi aştı. Bu durumda süreç öldürülür ve ek olarak `mn -c` çalıştırılır.
  - CLI: `python3 experiments/collect.py [--out data/raw] [--resume] [--only REGEX] [--dry-run] [--pilot]`.
    - `--dry-run`: planı ve tahmini süreyi yazar.
    - `--pilot`: tek bir `mixed_v1` koşusu yapar; koşucuya `--duration 260` verilir, `run_id` öneki `pilot_` olur.
    - Her koşudan sonra `data/raw/runs.csv`'ye satır eklenir. Hatalı koşu loglanır ve sürücü devam eder.
- Hiçbir yerde `pkill -f` kullanılmaz.

- [ ] **Adım 1: Başarısız testleri yaz.** `runner` olarak sahte bir nesne ver; nesne `Popen` ve `run` sağlar, çağrıları kaydeder, istenen çıkış kodunu döndürür.

```python
def test_make_run_id(self): self.assertEqual(make_run_id(RunSpec("syn-pulse","v1",1,"train",1000), 1700000000), "syn_pulse_v1_r1_1700000000")
def test_done_keys_only_ok(self): # ok ve failed satırları -> yalnızca ok üçlüsü
def test_run_one_command_order_and_sudo_paths(self):
    # çağrı sırası: mn -c, ryu Popen, run_scenario (sudo -n /usr/bin/python3 /mutlak/yol), ryu send_signal(SIGINT)
def test_run_one_marks_failed_when_runner_nonzero(self): ...
def test_run_one_timeout_kills_and_cleans(self):  # sahte run TimeoutExpired fırlatır -> status timeout, ek mn -c
def test_resume_skips_done(self):  # main(["--resume", "--dry-run"]) çıktısında ok koşu yok
```

- [ ] **Adım 2: Çalıştır, başarısız olduğunu gör.**
- [ ] **Adım 3: `collect.py`'yi yaz.** `git_commit` değeri `git rev-parse --short HEAD` ile alınır.
- [ ] **Adım 4: İki ortamda testleri çalıştır.** Beklenen: OK.
- [ ] **Adım 5: Commit.** Mesaj: `Gözetimsiz veri toplama sürücüsü eklendi`.

---

### Task 8 (Görev 8): `ml/prepare_all.py` — veri setini birleştirme ve özet

**Dosyalar:**
- Oluştur: `ml/prepare_all.py`
- Test: `tests/test_prepare_all.py` (pandas)

**Arayüzler:**
- Kullanır:
  - `build_features.replay`, `build_features.compare`
  - `label.label_frame`
  - `raw_schema`
  - `data/raw/runs.csv` (`RUNS_FIELDS`)
- Üretir: `prepare(raw_root: str, out_dir: str) -> pandas.DataFrame`, özet tablosu.
  - Her `status == "ok"` koşu için:
    - Oynatma yapılır ve canlıyla karşılaştırılır. Fark varsa koşu `mismatch` olarak işaretlenip birleştirmeye alınmaz.
    - Satırlar etiketlenir.
    - `run_id`, `split`, `kind`, `variant` sütunları eklenir.
  - Tüm koşular `out_dir/dataset.csv.gz` olarak birleştirilir.
  - Özet `out_dir/collection_summary.csv` dosyasına yazılır. Sütunlar:
    - `run_id, split, n_rows, n_attack, n_legit, n_minus1, n_side_effect, skipped_unknown_location`
    - `cpu_mean, cpu_max, cycle_ms_p95`, `controller_load.csv`'den.
    - `mismatch`.
  - CLI: `python ml/prepare_all.py [--raw data/raw] [--out data/processed]`. Özeti ekrana da yazar.

- [ ] **Adım 1: Başarısız test yaz.** Görev 3'teki sentetik koşu yapılır, `runs.csv`'ye `ok` satırı eklenir ve bir `attack_log.csv` yazılır. Ardından `prepare()` çağrılır.
  - `dataset.csv.gz` içinde `label` ve `split` sütunları olmalı.
  - Özette satır sayıları beklenen değerle eşleşmeli.
  - `features_live` bozulunca `mismatch=True` olmalı ve koşu birleştirmeye girmemeli.
- [ ] **Adım 2: Çalıştır, başarısız olduğunu gör.**
- [ ] **Adım 3: `prepare_all.py`'yi yaz.**
- [ ] **Adım 4: `.venv`'de testleri çalıştır.** Beklenen: OK.
- [ ] **Adım 5: Commit.** Mesaj: `Veri seti birleştirme ve toplama özeti eklendi`.

---

### Task 9 (Görev 9): Deneme koşusu ve belgeler

**Dosyalar:**
- Değiştir: `CLAUDE.md` ("Sık kullanılan komutlar" bölümüne toplama ve hazırlama komutları), `PROJE_PLANI.md` (Adım 5'e uygulama notu)

- [ ] **Adım 1: Tam test paketini iki ortamda çalıştır.** Beklenen: tümü OK; sistem Python'unda pandas ve Ryu testleri `skipped`.
- [ ] **Adım 2: Deneme koşusu.** Komut: `python3 experiments/collect.py --pilot`. Beklenen: `runs.csv`'de `pilot_mixed_v1_r1_*` satırı ve `status=ok`.
- [ ] **Adım 3: Deneme koşusunu doğrula.** `.venv/bin/python ml/build_features.py data/raw/pilot_* --check` çıkış kodu 0 vermeli. Sonra `.venv/bin/python ml/prepare_all.py` çalıştırılır; geçme koşulları:
  - Pilot satırında `syn_pulse`, `table_flood` ve `slow_udp` etiketlerinin her biri > 0.
  - `n_minus1` toplam saldırgan satırlarının %5'inden az.
  - `cycle_ms_p95` < 3000.
  - `attack_log.csv`'de `sent` alanı olan dilimlerde (SYN darbesi, tablo şişirme) gönderilen paket sayısı hedef hızla tutarlı: `sent / (end - start)`, `rate`'in ±%10'u içinde.
- [ ] **Adım 4: Pilot verisini toplama verisinden ayır.** Pilot dizinini `data/raw/pilot/` altına taşı ve `runs.csv`'den pilot satırını çıkar. Böylece `prepare_all` tam veri setine pilotu katmaz.
- [ ] **Adım 5: Belgeleri güncelle ve commit et.** Mesaj: `H5 toplama komutları belgelendi`.
- [ ] **Adım 6: Kullanıcıya dön.** Pilot özetini (ölçülen değerler, tek koşu) bildir. Tam toplamayı (`python3 experiments/collect.py`, ~6,5 saat) başlatmak için onay iste. Bu planın kapsamı burada biter; tam toplama kullanıcı onayıyla ayrı bir adım olarak yapılır.
