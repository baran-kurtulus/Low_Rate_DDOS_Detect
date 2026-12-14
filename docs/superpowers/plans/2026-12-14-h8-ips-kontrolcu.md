# H8 Canlı Tespit ve Otomatik Engelleme Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ryu kontrolcüsü seçilen dedektörle akışları canlı sınıflandırsın, onaylanan saldırgan (kaynak, protokol) için önce kurallarını silip DROP yazsın, DROP'u sayaca göre yenilesin ve her kararı loglasın.

**Architecture:** Karar mantığı Ryu'suz `controller/ips_core.py`'de (birim testli). `sdn_ips_controller.py`, `StatsCollector`'ı iki kanca üzerinden genişletir; telemetri ve öznitelikler değişmez. FlowMod üreticileri saf fonksiyonlar olarak `base_switch.py`'de. `collect.py --detector` canlı koşu, `mitigation_report.py` koşu sonrası özet verir.

**Tech Stack:** Python 3.9 (.venv), Ryu 4.34 + eventlet 0.30.2, pandas, joblib/XGBoost; sistem Python'u yalnızca collect.py.

**Spec:** `docs/superpowers/specs/2026-12-14-h8-ips-kontrolcu-design.md`

## Global Constraints

- DROP: `OFPMatch(eth_type=0x0800, ipv4_src=..., ip_proto=...)`, boş instructions, `priority=100`, `hard_timeout=60`, `OFPFF_SEND_FLOW_REM`. Port kapatma yok.
- Sıra: önce kaynağın kuralları `OFPFC_DELETE` (eşleme `eth_type, ipv4_src, ip_proto`, tüm anahtarlayıcılar), sonra DROP (kenar anahtarlayıcı). Normal kurallar priority 1–10.
- Onay: anahtar `(ipv4_src, ip_proto)`, 30 s içinde 2 farklı ts'li tespit; parametre.
- Kurban ve sunucular (`roles.WHITELIST_IPS`) asla engellenmez; aynı kural için ikinci FlowMod yok.
- Yenileme: `RENEW_WINDOW_S = 10`; DROP FlowRemoved'da son sayaç > son görülen ya da son 10 s'de sayaç arttıysa yenile, değilse serbest bırak.
- FlowRemoved satırları 0,5 s'lik mikro toplu tahmin; poll satırları geldiği anda tek `predict` çağrısı.
- Olay işleyicisinde disk G/Ç'si yok; günlük sorgu döngüsünde boşaltılır. `.venv` kodu Python 3.9 uyumlu (`match`, `X | Y` yok).
- Öznitelik mantığı yalnız `controller/features.py`; DROP (priority 100) FlowRemoved telemetriye girmez.
- `pkill -f` kullanma; `sudo mn -c` Ryu'dan önce.

## Review Focus

1. Konumu bilinmeyen kaynak (`ip_to_location`'da yok) engellenince: DROP tüm anahtarlayıcılara yazılır, istisna yok.
2. Engellenen saldırganın başka protokoldeki meşru trafiği (`-al` koşuları): PacketIn'de kural yazılmaya devam eder.
3. DROP FlowRemoved'u iki kez gelirse ya da bilinmeyen bir DROP için gelirse: çökme yok, ikinci yenileme yok.
4. `none` dedektörü: stats_collector ile aynı çıktı, mitigation_log yok ya da boş.
5. Dedektör tahmini istisna atarsa (ör. bozuk satır): işleyici ölmez, loglanır, telemetri sürer.

---

### Task 1: Karar çekirdeği `ips_core`

**Files:**
- Create: `controller/ips_core.py`
- Test: `tests/test_ips_core.py`

**Interfaces:**
- Consumes: `detectors.ConfirmWindow(window_s, min_detections)` (`observe(key, ts)`, `unblock(key)`), dedektörlerin `predict(X)` ve isteğe bağlı `score(X)`; `features.FEATURE_COLUMNS`.
- Produces:
  - `MITIGATION_LOG = "mitigation_log.csv"`, `LOG_FIELDS = ["ts","event","ipv4_src","ip_proto","dpid","detector","score","detail"]`
  - `Block = namedtuple("Block", "src proto ts score")`
  - `class IPSCore(detector, detector_name, whitelist=(), window_s=30.0, min_detections=2, renew_window_s=10.0)`
    - `on_rows(rows: list[dict]) -> list[Block]`
    - `on_drop_stats(ts, src, proto, packet_count) -> None`
    - `on_drop_removed(ts, src, proto, packet_count) -> str` (`"renew"`, `"unblock"`, `"unknown"`)
    - `mark_blocked(block, dpid, renew=False)`, `log(ts, event, src=None, proto=None, dpid=None, score=None, detail=None)`
    - `is_blocked(src, proto) -> bool`, `blocked -> set` of `(src, proto)`
    - `flush(out_dir) -> None` (raw_schema.append_rows ile ekler)

- [ ] **Step 1: Failing testler** (`tests/test_ips_core.py`; sahte dedektör: `predict` satırda `pps > 100` ise 1, çağrı sayısını sayar; `score` = pps/1000)
  - `test_single_predict_call_per_batch`: 5 satırlık `on_rows` → dedektör tam 1 kez çağrılır.
  - `test_blocks_after_two_detections_distinct_ts`: aynı (src 10.0.0.6, proto 17) pozitif satır ts=100 → `[]`; ts=103 → `[Block("10.0.0.6",17,103,…)]`; ts=104 → `[]` (zaten engelli).
  - `test_same_ts_counts_once`: aynı ts'li iki pozitif satır → engel yok.
  - `test_whitelist_never_blocked`: src 10.0.0.1 pozitif, ts 100/103/106 → `[]`.
  - `test_key_is_src_and_proto`: 10.0.0.6/17 ve 10.0.0.6/6 birer tespit → engel yok.
  - `test_detect_logged_once_per_key_per_batch`: aynı anahtarda 3 pozitif satır, tek batch → flush sonrası `mitigation_log.csv`'de 1 `detect` satırı, `score` en yüksek değer.
  - `test_renew_when_counter_grew_recently`: `mark_blocked`, `on_drop_stats(110, src, 17, 5)`, `on_drop_stats(113, …, 9)`, `on_drop_removed(163, …, 9)` → `"unblock"` (son artış 113, 163−113 > 10); aynı kurulumla `on_drop_removed(120, …, 9)` → `"renew"`.
  - `test_renew_when_final_count_exceeds_last_seen`: son görülen 9, `on_drop_removed(170, …, 12)` → `"renew"`.
  - `test_unblock_allows_reblock`: `"unblock"` sonrası `is_blocked` False ve iki yeni tespitle yeniden `Block`.
  - `test_unknown_drop_removed`: hiç engellenmemiş anahtar → `"unknown"`, istisna yok.
  - `test_detector_exception_is_logged`: `predict` istisna atar → `on_rows` `[]` döner, günlükte `event="error"`.
  - `test_empty_rows`: `on_rows([])` dedektörü çağırmaz.

- [ ] **Step 2: Çalıştır, kırmızı olduğunu gör**
  Run: `.venv/bin/python -m unittest discover -s tests -p "test_ips_core.py"`
  Expected: `ModuleNotFoundError: No module named 'ips_core'`

- [ ] **Step 3: `controller/ips_core.py`'yi yaz.** Satırları `pandas.DataFrame(rows)[FEATURE_COLUMNS]` ile tek çağrıda tahmin et; `score` yoksa None. Pozitifleri `(ts, src, proto)` sırasıyla `ConfirmWindow.observe((src, proto), ts)`'a ver (whitelist hariç). DROP izleme: anahtar → `{"last_count", "last_grow_ts"}`; `mark_blocked` kaydı açar (`last_grow_ts = ts`). Günlük tamponu `self._log` (list of dict).

- [ ] **Step 4: Yeşil**
  Run: aynı komut. Expected: `OK`

- [ ] **Step 5: Commit**
  `git add controller/ips_core.py tests/test_ips_core.py && git commit -m "ips_core: toplu tahmin, onay, DROP yenileme kararı"`

### Task 2: FlowMod üreticileri, protokol bazlı engel, StatsCollector kancaları

**Files:**
- Modify: `controller/base_switch.py`, `controller/stats_collector.py`
- Test: `tests/test_ips_controller.py` (Ryu yoksa skip)

**Interfaces:**
- Produces (base_switch, modül düzeyi):
  - `PRIORITY_DROP = 100`
  - `delete_source_mod(dp, src, proto) -> OFPFlowMod` (`OFPFC_DELETE`, `table_id=OFPTT_ALL`, `out_port=OFPP_ANY`, `out_group=OFPG_ANY`, eşleme `eth_type=0x0800, ipv4_src, ip_proto`)
  - `drop_mod(dp, src, proto, hard_timeout) -> OFPFlowMod`
  - `BaseSwitch.blocked_sources`: `(ipv4_src, ip_proto)` kümesi; PacketIn yalnızca `(ip.src, ip.proto)` engelliyse döner.
- Produces (stats_collector): `StatsCollector._on_poll_rows(self, dpid, flows, rows)`, `_on_removed_row(self, row, flow, reason)` ve `_on_flow_removed_raw(self, dpid, flow, msg)` (her FlowRemoved için, DROP dahil); üçü de boş. `CollectorCore.poll_complete` / `flow_removed` dönüşleri bunlara verilir.

- [ ] **Step 1: Failing testler** (`ofproto_v1_3`, `ofproto_v1_3_parser`, `SimpleNamespace(ofproto=..., ofproto_parser=...)` sahte datapath)
  - `test_drop_mod_fields`: priority 100, `instructions == []`, `hard_timeout == 60`, `idle_timeout == 0`, flags `OFPFF_SEND_FLOW_REM`, eşleme `{"eth_type":2048,"ipv4_src":"10.0.0.6","ip_proto":17}`.
  - `test_delete_source_mod_fields`: `command == OFPFC_DELETE`, `table_id == OFPTT_ALL`, aynı eşleme.
  - `test_hooks_receive_rows`: `StatsCollector.__new__` ile kurucusuz nesne, `core` yerine `poll_complete` → `["r"]` döndüren sahte; `flow_stats_reply_handler`'a `SimpleNamespace` ev (body boş, flags 0) → `_on_poll_rows` `(dpid, [], ["r"])` ile çağrılır. Gereken öznitelikler testte ayarlanır (`_parts`, `_sent_at`, `_cycle=None`, `packet_in_count`, `table_full_errors`, `ip_to_location`, `_known_ips`).

- [ ] **Step 2: Kırmızı**
  Run: `.venv/bin/python -m unittest discover -s tests -p "test_ips_controller.py"`
  Expected: `ImportError: cannot import name 'drop_mod'`

- [ ] **Step 3: Uygula.** base_switch: iki fonksiyon, `PRIORITY_DROP`, PacketIn'de `(ip_pkt.src, ip_pkt.proto) in self.blocked_sources`. Docstring'deki `blocked_sources` açıklamasını güncelle. stats_collector: `rows = self.core.poll_complete(...)` → `self._on_poll_rows(dp.id, flows, rows)`; `row = self.core.flow_removed(...)` → `if row is not None: self._on_removed_row(row, flow, msg.reason)` ve DROP için de çağrılabilmesi adına ayrıca `self._on_flow_removed_raw(dp_id, flow, msg)` kancası (boş).

- [ ] **Step 4: Yeşil + tüm suite**
  Run: `.venv/bin/python -m unittest discover -s tests` Expected: `OK`

- [ ] **Step 5: Commit** `"base_switch: DROP/silme FlowMod'ları, protokol bazlı engel; stats_collector kancaları"`

### Task 3: `sdn_ips_controller.py`

**Files:**
- Create: `controller/sdn_ips_controller.py`
- Test: `tests/test_ips_controller.py` (genişlet)

**Interfaces:**
- Consumes: Task 1 `IPSCore`, `Block`; Task 2 `drop_mod`, `delete_source_mod`, kancalar; `detectors.MLDetector`, `VolumeThresholdDetector`, `FlowThresholdDetector`, `load_thresholds`; `roles.WHITELIST_IPS` (topology/ yola eklenir).
- Produces:
  - `load_config(environ) -> dict` anahtarlar: `detector` (`ml`), `model`, `thresholds`, `window_s` (30.0), `min_detections` (2), `drop_timeout` (60), `renew_window_s` (10.0); bilinmeyen dedektör `ValueError`.
  - `make_detector(cfg) -> detector or None` (`none` → None).
  - `class SDNIPSController(StatsCollector)`.

- [ ] **Step 1: Failing testler**
  - `test_load_config_defaults` ve `test_load_config_env_overrides` (`LOWRATE_CONFIRM_MIN="3"` → 3).
  - `test_unknown_detector_rejected`.
  - `test_make_detector_none_and_thresholds`: geçici thresholds.json (`save_thresholds`) ile `threshold_flow` → `FlowThresholdDetector`.
  - `test_block_sends_delete_on_all_then_drop_on_edge`: kurucusuz `SDNIPSController`, iki sahte datapath (`send_msg` listeye ekler), `ip_to_location={"10.0.0.6": (3, 3)}`; `_apply_block(Block("10.0.0.6",17,100.0,0.9))` → dpid 1 ve 3'e birer DELETE, yalnız dpid 3'e DROP, DELETE'ler DROP'tan önce; `("10.0.0.6",17) in blocked_sources`.
  - `test_block_unknown_location_drops_everywhere`.
  - `test_drop_removed_renew_and_unblock`: priority 100 FlowRemoved kancası; core `"renew"` → yeniden DELETE+DROP; `"unblock"` → `blocked_sources`'tan çıkar.
  - `test_ml_predict_under_eventlet`: ayrı süreçte (`subprocess` + `.venv` python) `eventlet.monkey_patch()` sonrası `ml/models/model.joblib` varsa 1000 satır tahmin < 50 ms; model yoksa skip.

- [ ] **Step 2: Kırmızı** — Run: `.venv/bin/python -m unittest discover -s tests -p "test_ips_controller.py"`; Expected: `No module named 'sdn_ips_controller'`

- [ ] **Step 3: Uygula.**
  - `__init__`: config, dedektör (bir kez), `IPSCore`, `_removed_buf`, `hub.spawn(self._removed_loop)` (0,5 s; tampon doluysa `on_rows` ve engeller). Başlangıçta dedektör adı ve model adı loglanır.
  - `_on_poll_rows`: `flows` içinde priority 100 kayıtlar → `core.on_drop_stats`; `rows` → `core.on_rows` → her `Block` için `_apply_block`.
  - `_on_removed_row`: tampona ekle. `_on_flow_removed_raw`: priority 100 ise `core.on_drop_removed` → `renew` ise `_apply_block(..., renew=True)`, `unblock` ise küme ve günlük.
  - `_apply_block`: konum → DELETE tüm dp'lere, DROP kenar (yoksa tüm dp'lere, `detail="location_unknown"`); `core.mark_blocked`.
  - `error_msg_handler`'ı genişlet: tablo dolu → `core.log(..., "table_full")` (ilk ve her 100'üncü).
  - `_tick` sonunda `core.flush(out_dir)` (super `_tick` çağrılır, ardından flush).
  - Her şey try/except ile; işleyici ölmez.

- [ ] **Step 4: Yeşil + tüm suite** — Expected: `OK`
- [ ] **Step 5: Commit** `"sdn_ips_controller: canlı tespit, engelleme, sayaçla yenileme"`

### Task 4: `collect.py --detector` ve `mitigation_report.py`

**Files:**
- Modify: `experiments/collect.py`, `tests/test_collect.py` (FakeRunner `Popen` kw `env`'i de kaydeder)
- Create: `experiments/mitigation_report.py`, `tests/test_mitigation_report.py`

**Interfaces:**
- Produces: `collect.IPS_APP` yolu; `run_one(..., detector=None)`, `run_plan(..., detector=None)`; CLI `--detector {ml,threshold_volume,threshold_flow,none}`.
- Produces: `mitigation_report.summarize(attack_log_path, mitigation_log_path, attacker_ips, whitelist) -> (episodes: list[dict], false_blocks: list[dict])`; episode alanları `attack_type, attacker_ip, start_ts, n_parts, blocked, latency_s`. CLI: `.venv/bin/python experiments/mitigation_report.py data/raw/<run_dir> [...]`, tablo basar.

- [ ] **Step 1: Failing testler**
  - collect: `--detector ml --dry-run` değil, `run_one(spec, tmp, runner=FakeRunner(), sleep=lambda s: None, detector="ml")` → Ryu komutu `sdn_ips_controller.py` ile biter, env'de `LOWRATE_DETECTOR == "ml"`; detector None → `stats_collector.py` ve env'de anahtar yok.
  - report: `test_latency_from_first_block`: attack_log slow_udp 10.0.0.6 start 1000 end 1120; mitigation_log `block` 10.0.0.6/17 ts 1006 → blocked, latency 6.0.
  - `test_wrong_proto_not_counted`: block 10.0.0.6/6 → blocked False.
  - `test_already_blocked_at_start_latency_zero`: block 990 (önceki pencere), unblock yok → latency 0.0.
  - `test_syn_pulses_merged`: üç darbe (start 1000, 1007, 1014; süre 0.5) ve block 1016 → tek episode, n_parts 3, latency 16.0.
  - `test_false_block_listed`: block 10.0.0.4 → false_blocks 1; whitelist ve saldırgan hariç.

- [ ] **Step 2: Kırmızı** — Run: `.venv/bin/python -m unittest discover -s tests -p "test_*report*.py"` ve `python3 -m unittest discover -s tests -p "test_collect.py"`; Expected: import hatası / `unexpected keyword argument 'detector'`.

- [ ] **Step 3: Uygula.** report, `evaluate.merge_episodes` ve `label.ATTACK_PROTO`, `LABEL_MARGIN_S`'i kullanır (ml/ yola). Engel aralıkları: `block`/`renew` açar, `unblock` kapatır; episode için `[start, end + margin]` içindeki ilk `block`, ya da başlangıçta açık aralık → 0.

- [ ] **Step 4: Yeşil + iki ortamda tüm suite** — `.venv/bin/python -m unittest discover -s tests` ve `/usr/bin/python3 -m unittest discover -s tests`; Expected: `OK`.
- [ ] **Step 5: Commit** `"collect --detector, mitigation_report"`

### Task 5: Canlı duman testi ve belgeler

**Files:**
- Modify: `CLAUDE.md` (Sık kullanılan komutlar), `PROJE_PLANI.md` (Adım 8 uygulama notu)

- [ ] **Step 1:** `sudo mn -c` sonra `python3 experiments/collect.py --pilot --detector ml --only "^slow-udp test-al" --out data/raw/ips_smoke` (sistem Python'u). Expected: `bitti: 1/1 ok`.
- [ ] **Step 2:** Aynısı `--only "^table-flood test r1"`. Expected: `1/1 ok`.
- [ ] **Step 3:** `.venv/bin/python experiments/mitigation_report.py data/raw/ips_smoke/pilot/*` Expected: her saldırı penceresi `blocked=True`, latency < 10 s, false_blocks boş; `grep -c Traceback ryu.log` = 0. Sonuç beklenene uymazsa systematic-debugging; ölçülen değerler tekrar sayısıyla (1) not edilir.
- [ ] **Step 4:** Belgeler: CLAUDE.md'ye `ryu-manager` ile `LOWRATE_DETECTOR=ml ...` ve `collect.py --detector ml` ile `mitigation_report.py` satırları; PROJE_PLANI Adım 8 sonuna uygulama notu (dosyalar, ortam değişkenleri, yenileme kuralı, duman testi sonuçları).
- [ ] **Step 5: Commit** `"H8: duman testi sonuçları ve belgeler"`
