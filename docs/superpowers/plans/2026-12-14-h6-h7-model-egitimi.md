# H6–H7 Model Eğitimi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Etiketli veri setinden eşik dedektörlerini ve ML modellerini eğitip aynı test kümesinde karşılaştırmak; seçilen modeli kontrolcünün yükleyeceği tek joblib paketine kaydetmek.

**Architecture:** `ml/preprocess.py` veri setini okur, filtreler, alt örnekler ve ağırlıklandırır. `controller/detectors.py` ortak `predict` arayüzünü (hacim eşiği, akış eşiği, ML) ve kaynak bazlı `ConfirmWindow`'u barındırır; H8 kontrolcüsü de aynı modülü kullanır. `ml/evaluate.py` satır ve bölüm düzeyi metrikleri hesaplar, `ml/train.py` aramayı, karşılaştırmayı, seçimi ve kaydı yürütür.

**Tech Stack:** Python 3.9 (`.venv`), pandas 2.3.3, scikit-learn 1.6.1, xgboost 2.1.4, joblib 1.5.3, matplotlib 3.9.4, seaborn 0.13.2, unittest.

**Spec:** `docs/superpowers/specs/2026-12-14-h6-h7-model-egitimi-design.md`

## Global Constraints

- Kod Python 3.9 uyumlu: `match` yok, `X | Y` tip birleşimi yok.
- Model girdisi yalnızca `features.FEATURE_COLUMNS`; IP, port, ts, run_id asla girdi değil.
- Train/test ayrımı koşu bazlı (`split` sütunu); CV `GroupKFold(5)`, grup `run_id`.
- label=−1 ve attack_side_effect=1 satırları train'den ve ana test metriklerinden çıkarılır.
- Alt örnekleme yalnızca train'de, table_flood ve syn_pulse saldırı satırları, koşu başına %20, seed 0.
- Ağırlık: her saldırı türü eşit toplam ağırlık; saldırı toplamı = meşru toplamı.
- Eşikler meşru train satırlarının p99,9 yüzdeliği.
- ConfirmWindow: 30 s, 2 tespit; tespit = aynı kaynak için pozitif satır içeren farklı ts.
- Seçim: `macro_type_f1 ≥ 0.75` olanlar içinde 1000 satırlık tahmini en hızlı; yoksa en yüksek `macro_type_f1`.
- Paket `ml/models/model.joblib`, eşikler `ml/models/thresholds.json`; Git'e girmez.
- Testler: `.venv/bin/python -m unittest discover -s tests` (tek dosya: `-p test_x.py`); sistem Python'unda pandas yoksa test atlanır.
- Belgeler ve commit mesajları Türkçe, tanımlayıcılar İngilizce.

## Review Focus

- Train'de hiç satırı kalmayan saldırı türü (ör. filtre sonrası boş): ağırlık hesabı sıfıra bölmemeli, o tür atlanmalı.
- Testte bir tür hiç pozitif tahmin almazsa tür F1'i 0 olmalı, uyarı/NaN değil (`zero_division=0`).
- `predict_proba` olmayan modeller (LinearSVC): ROC-AUC `decision_function` ile, MLDetector eşiği 0 ile çalışmalı.
- ConfirmWindow'da aynı ts'li yüzlerce satır tek tespit sayılmalı; pencere dışına düşen eski tespitler unutulmalı.
- Dedektöre sütun sırası farklı DataFrame gelirse `feature_columns` sırasıyla yeniden dizilmeli.

---

### Task 1: Ön işleme

**Files:**
- Create: `ml/preprocess.py`
- Test: `tests/test_preprocess.py`

**Interfaces:**
- Produces:
  - `ATTACK_TYPES = ("syn_pulse", "table_flood", "slow_udp", "low_icmp", "volumetric_udp")`
  - `load_dataset(path) -> DataFrame` — yalnızca `ID_COLUMNS + FEATURE_COLUMNS + ["label","attack_type","attack_side_effect","split","kind","variant"]`; `attack_type` NaN → `""`.
  - `clean(df) -> DataFrame` — label=−1 ve attack_side_effect=1 satırlarını atar.
  - `downsample(df, types=("table_flood","syn_pulse"), frac=0.2, seed=0) -> DataFrame` — yalnızca `label==1` ve `attack_type in types` satırlarını `run_id` başına örnekler; diğerleri olduğu gibi.
  - `sample_weights(df) -> np.ndarray` — Global Constraints'teki kural; train'de bulunmayan tür atlanır.
  - `split_frames(df) -> (train_df, test_df)` — `clean` + train'e `downsample`.
  - `xy(df) -> (X DataFrame[FEATURE_COLUMNS], y ndarray int)`

- [ ] **Step 1: Testleri yaz** — `clean` −1 ve side-effect satırlarını atar; `downsample` 100 table_flood satırlı bir koşudan 20 bırakır, meşru ve slow_udp satırlarına dokunmaz, iki koşuda ayrı ayrı uygular; `sample_weights` sonucu: her saldırı türünün ağırlık toplamı eşit, saldırı toplamı = meşru toplamı (`assertAlmostEqual`), yalnızca bir saldırı türü olan çerçevede hata yok; `xy` sütun sırası `FEATURE_COLUMNS`.
- [ ] **Step 2: Çalıştır, FAIL (modül yok)** — `.venv/bin/python -m unittest discover -s tests -p test_preprocess.py`
- [ ] **Step 3: `ml/preprocess.py`'yi yaz** (sys.path'e `controller` eklenir, `features` import edilir).
- [ ] **Step 4: Çalıştır, PASS**
- [ ] **Step 5: Commit** — `git commit -m "ml: ön işleme (filtre, alt örnekleme, tür ağırlığı)"`

### Task 2: Dedektörler ve ConfirmWindow

**Files:**
- Create: `controller/detectors.py`
- Test: `tests/test_detectors.py`

**Interfaces:**
- Consumes: `features.FEATURE_COLUMNS`
- Produces:
  - `class VolumeThresholdDetector(pps=None, bps=None)`: `fit(X_legit, q=0.999) -> self`, `predict(X) -> ndarray[int]`, `to_dict() -> dict`.
  - `class FlowThresholdDetector(flow_count=None, new_flow_rate=None)`: aynı yöntemler; sütunlar `src_flow_count`, `src_new_flow_rate`.
  - `save_thresholds(path, detectors: dict)` / `load_thresholds(path) -> dict[name -> detector]`; adlar `"threshold_volume"`, `"threshold_flow"`.
  - `class MLDetector(bundle_path=None, bundle=None)`: `predict(X)`, `score(X) -> ndarray[float]`; `bundle["threshold"]` ile karşılaştırır; `predict_proba` yoksa `decision_function`. X `bundle["feature_columns"]` sırasıyla yeniden dizilir.
  - `make_bundle(model, name, threshold, metrics=None) -> dict` — anahtarlar: model, feature_columns, threshold, name, sklearn_version, git_commit, trained_at, metrics.
  - `class ConfirmWindow(window_s=30.0, min_detections=2)`: `observe(src, ts) -> bool` (engelleme kararı anında True, bir kez); `blocked -> set`.

- [ ] **Step 1: Testleri yaz** — eşik `fit` p99,9'u alır, `predict` `>` ile karar verir; JSON gidiş-dönüş aynı kararları verir; MLDetector sahte bir `predict_proba`'lı nesne ve sahte `decision_function`'lı nesneyle (eşik 0) çalışır, ters sıralı sütunlarla aynı sonucu verir; ConfirmWindow: aynı ts'de 100 gözlem → engel yok, 10 s sonra ikinci → True, sonraki gözlemler False; 31 s arayla iki tespit → engel yok; iki kaynak birbirini etkilemez.
- [ ] **Step 2: FAIL** — `-p test_detectors.py`
- [ ] **Step 3: `controller/detectors.py`'yi yaz** (Ryu import etmez; numpy/pandas/joblib).
- [ ] **Step 4: PASS**
- [ ] **Step 5: Commit** — `git commit -m "detectors: eşik ve ML dedektörleri, ConfirmWindow"`

### Task 3: Değerlendirme

**Files:**
- Create: `ml/evaluate.py`
- Test: `tests/test_evaluate.py`

**Interfaces:**
- Consumes: `preprocess.ATTACK_TYPES`, `detectors.ConfirmWindow`
- Produces:
  - `row_metrics(y, pred, score=None) -> dict` — f1, precision, recall, accuracy, roc_auc (score yoksa ya da tek sınıfsa NaN); `zero_division=0`.
  - `per_type_f1(df, pred) -> dict[type -> f1]` + `"macro_type_f1"` — tür t için maske `(label==0) | (attack_type==t)`; testte olmayan tür atlanır.
  - `episode_eval(df, pred, episodes_by_run, attacker_ips, margin=14.0) -> (episodes_df, false_blocks_df)` — koşu başına satırları ts'ye göre sıralar; pozitif satırları kaynak IP ile ConfirmWindow'a besler. Her bölüm için `blocked` (engel ts'si `[start, end+margin]` içinde mi) ve `latency_s = block_ts − start`. `false_blocks_df`: saldırgan olmayan engellenen kaynaklar (run_id, ipv4_src, block_ts).
  - `inference_ms(predict_fn, X, n=1000, repeats=20) -> float` — medyan.

- [ ] **Step 1: Testleri yaz** — bilinen y/pred için f1 değeri; hiç pozitif tahmin yoksa tür F1 = 0; iki türlü çerçevede macro ortalama; episode: saldırgan 5 s ve 8 s'de pozitif → blocked, latency 8 − start; tek pozitif → blocked False, latency NaN; meşru kaynak iki pozitif → false_blocks'ta bir satır; `inference_ms` pozitif bir sayı.
- [ ] **Step 2: FAIL** — `-p test_evaluate.py`
- [ ] **Step 3: `ml/evaluate.py`'yi yaz**
- [ ] **Step 4: PASS**
- [ ] **Step 5: Commit** — `git commit -m "ml: satır ve bölüm düzeyi değerlendirme"`

### Task 4: Eğitim betiği

**Files:**
- Create: `ml/train.py`
- Test: `tests/test_train.py`

**Interfaces:**
- Consumes: Task 1–3'ün tümü.
- Produces:
  - `model_specs(seed=0) -> dict[name -> (estimator, param_distributions, n_iter, max_train_rows)]` — adlar `rf, xgb, dt, lr, knn, gnb, linsvc`; lr/linsvc/knn `StandardScaler` pipeline'ı; knn `max_train_rows=50000`.
  - `search_and_fit(name, spec, train_df, search_rows=200000, seed=0) -> fitted estimator` — koşu-tabakalı alt örnekte `RandomizedSearchCV(cv=GroupKFold(5), scoring="f1")` + `fit_params sample_weight`, sonra tüm train (veya `max_train_rows`) üzerinde yeniden fit.
  - `evaluate_detector(name, predict_fn, score_fn, test_df, episodes_by_run) -> (row dict, per_type dict, episodes_df)`.
  - `select_model(results) -> name` — Global Constraints seçim kuralı.
  - CLI: `ml/train.py [--data data/processed/dataset.csv.gz] [--raw data/raw] [--out ml/models] [--results experiments/results/ml] [--models rf,xgb,...] [--search-rows N]` — `thresholds.json`, `model.joblib`, `model_comparison.csv`, `per_type_f1.csv`, `episodes.csv`, `false_blocks.csv`, seçilen model için confusion matrix ve tüm modeller için ROC PNG.

- [ ] **Step 1: Testleri yaz** — `select_model`: eşiği geçen ikiden hızlı olanı seçer; geçen yoksa en yüksek macro'yu; sentetik küçük veri setiyle (2 train, 1 test koşusu, iki tür) `main([... "--models", "dt,gnb", "--search-rows", "500"])` geçici dizinde çalışır, `model.joblib` `MLDetector` ile yüklenip tahmin yapar, `model_comparison.csv` eşik dedektörleri dahil 4 satır içerir.
- [ ] **Step 2: FAIL** — `-p test_train.py`
- [ ] **Step 3: `ml/train.py`'yi yaz** — episodes `data/raw/<run_id>/attack_log.csv`'den (`attack_log.read_episodes`), saldırgan IP'leri `roles.ATTACKER_IPS`; matplotlib `Agg` backend.
- [ ] **Step 4: PASS + tam test paketi**
- [ ] **Step 5: Commit** — `git commit -m "ml: eğitim, karşılaştırma ve model seçimi"`

### Task 5: Gerçek veriyle eğitim ve EDA

**Files:**
- Create: `ml/notebooks/01_eda.ipynb` (nbformat ile üreten `ml/notebooks/make_eda.py`), `experiments/results/ml/*`
- Modify: `PROJE_PLANI.md` (Adım 6/7 uygulama notu), `CLAUDE.md` (sık kullanılan komutlar)

- [ ] **Step 1:** `/usr/bin/time -v .venv/bin/python ml/train.py` — Mininet/Ryu kapalı. Expected: rc 0, tepe RSS < 2 GB, sonuç dosyaları.
- [ ] **Step 2:** EDA notebook'unu üret ve `jupyter nbconvert --execute --to notebook --inplace` ile çalıştır. Expected: hatasız.
- [ ] **Step 3:** Sonuçları oku; seçilen modelin `macro_type_f1` ve tür F1'lerini, bölüm tespit oranlarını kaydet.
- [ ] **Step 4:** Belgeleri güncelle, commit — `git commit -m "H6-H7: eğitim sonuçları, EDA, belgeler"`
