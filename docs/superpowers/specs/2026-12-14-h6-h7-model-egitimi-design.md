# H6–H7: Ön işleme, eşik dedektörleri ve model eğitimi — tasarım

Durum: kullanıcı onayladı (2026-12-14). Dal: `feature/ml`.

## Amaç

H5'te toplanan 31 koşuluk veri setinden (`data/processed/dataset.csv.gz`,
2.089.902 satır) kontrolcüye girecek hafif bir sınıflandırıcı üretmek ve onu
aynı test verisinde iki eşik dedektörüyle karşılaştırmak. Başarı ölçütü:
düşük oranlı saldırılarda F1 ≥ %75 (CLAUDE.md), seçim kuralı "F1 ≥ %75 olan en
hızlı model" (PROJE_PLANI Adım 7.6).

Kapsam dışı (sonraki adımlar): InSDN deneyi (veri indirme gerekiyor; ayrı adım),
kontrolcü entegrasyonu (H8), canlı deneyler (H9).

## Bilinen veri durumu

- Satır = akış kaydı (her 3 s'lik sorgu + FlowRemoved). Satır sayısını akış
  sayısı belirler: table_flood/syn_pulse paket başına yeni akış açar (koşu
  başına 12–75 bin saldırı satırı), slow_udp/low_icmp/volumetric_udp pencere
  başına tek akıştır (koşu başına 72–132 satır). Dengesizlik yapısaldır.
- label=−1 (898 satır): saldırganın kurbana ICMP "port unreachable"
  yanıtları. attack_side_effect=1: kurbanın saldırgana yanıtları (label 0).
- Split `collect_plan.py`'den gelir: 20 train, 11 test koşusu; test
  varyantları yalnızca testte.

## Kararlar

1. **Ön işleme (`ml/preprocess.py`).** Model girdisi yalnızca
   `features.FEATURE_COLUMNS` (18 sütun). label=−1 satırları ve
   attack_side_effect=1 satırları hem train'den hem ana test metriklerinden
   çıkarılır (kurban beyaz listede; bu satırlar engellemeye yol açmaz, "meşru"
   olarak kalırsa tablo-dolu bağlamını meşru diye öğretebilir).
2. **Alt örnekleme.** Yalnızca train'de, table_flood ve syn_pulse saldırı
   satırları koşu başına %20'ye indirilir (seed 0). Test'e dokunulmaz.
3. **Örnek ağırlığı.** Beş saldırı türünün her biri eşit toplam ağırlık alır;
   saldırı ağırlıkları toplamı = meşru ağırlıkları toplamı. Hem `fit` hem
   CV skoru bu ağırlıkla.
4. **Ölçekleme.** LR, Linear SVM, KNN için `StandardScaler` pipeline içinde,
   yalnızca train'e uydurulur; ağaç modelleri ölçeklenmez.
5. **Dedektörler (`controller/detectors.py`).** Ortak arayüz
   `predict(X: DataFrame[FEATURE_COLUMNS]) -> np.ndarray[int 0/1]`.
   - `VolumeThresholdDetector`: `pps > q` veya `bps > q`.
   - `FlowThresholdDetector`: `src_flow_count > q` veya `src_new_flow_rate > q`.
   - Eşikler meşru train satırlarının p99,9 yüzdeliği (`fit(X_legit)`),
     JSON'a yazılabilir/okunabilir.
   - `MLDetector(bundle_path)`: joblib paketini bir kez yükler, `predict_proba
     >= threshold` (varsayılan 0,5).
   - `ConfirmWindow(window_s=30, min_detections=2)`: kaynak bazlı onay. Bir
     "tespit" = o kaynak için en az bir pozitif satır içeren **olay**
     (aynı ts'li satırlar tek olay: bir poll ya da bir FlowRemoved). Aynı
     kaynaktan farklı ts'li 2 tespit 30 s içinde → engelle. Satır sayısı
     değil olay sayısı, çünkü tablo şişirmede tek poll yüzlerce pozitif satır
     üretir ve kural anlamsızlaşır. Çevrimdışı değerlendirme ve H8 kontrolcüsü
     aynı sınıfı kullanır.
6. **Modeller (`ml/train.py`).** Ana adaylar RF, XGBoost; karşılaştırma DT,
   LR, KNN, GaussianNB, LinearSVC. `RandomizedSearchCV` + `GroupKFold(5)`
   (grup `run_id`), skor ağırlıklı F1. Arama train'in koşu-tabakalı bir alt
   örneğinde (≤ 200 bin satır) yapılır, en iyi ayar tüm train'e yeniden
   uydurulur; KNN train'i 50 bin satırla sınırlıdır (tahmin süresi).
7. **Metrikler (test).** Satır düzeyi: F1, kesinlik, duyarlılık, doğruluk,
   ROC-AUC (skor varsa); saldırı türüne göre F1 (o türün satırları + tüm meşru
   satırlar üzerinde ikili F1) ve bunların ortalaması `macro_type_f1`;
   1000 satırlık toplu `predict` süresi (ms, 20 tekrarın medyanı); model
   dosyası boyutu. Bölüm düzeyi: her test saldırı bölümü için `ConfirmWindow`
   saldırganı `[start, end + 14 s]` içinde engelledi mi ve `block_ts − start`
   (çevrimdışı gecikme göstergesi); meşru kaynaklar için yanlış engelleme
   sayısı.
8. **Model seçimi.** `macro_type_f1 ≥ 0,75` olan modeller arasında 1000
   satırlık tahmini en hızlı olan. Hiçbiri sağlamazsa en yüksek
   `macro_type_f1` seçilir ve bu durum raporlanır. Gerekçe: ikili F1'i
   table_flood domine eder; tür bazlı ortalama düşük oranlı türleri de
   zorlar. *Güncelleme (ikinci ek toplama, aşağıda):* eşik hem tüm testte hem
   zor koşularda (`-al` test koşuları, `hard_macro_type_f1`) sağlanmalı ve
   test kümesinde hiç yanlış engelleme olmamalı; hiçbiri sağlamazsa aşağıdaki
   sıra uygulanır.
9. **Paket.** `ml/models/model.joblib`: `{model, feature_columns, threshold,
   name, sklearn_version, git_commit, trained_at, metrics}` (ölçekleyici
   pipeline'ın içinde). Eşikler `ml/models/thresholds.json`. Model dosyaları
   Git'e girmez (`.gitignore`).
10. **Çıktılar.** `experiments/results/ml/`: `model_comparison.csv`,
    `per_type_f1.csv`, `episodes.csv`, confusion matrix ve ROC grafikleri.
11. **EDA.** `ml/notebooks/01_eda.ipynb`: tür bazlı dağılımlar (kutu
    grafiği, log ölçek), korelasyon matrisi, RF öznitelik önemi, düşük oranlı
    türlerin pps/bps'inin meşru trafikle örtüşmesi.

## Yaklaşımlar

- **Seçilen:** tür bazlı ağırlık + yoğun türlerde alt örnekleme. Ucuz,
  test dağılımını bozmaz, bellek baskısını azaltır.
- Yalnızca `class_weight="balanced"`: 0/1 dengeler ama türler arası
  dengesizlik kalır; reddedildi.
- SMOTE / kopyalayarak çoğaltma: satırlar aynı akışın ardışık okumaları,
  yeni bilgi getirmez; reddedildi.
- Ek veri toplama: ancak düşük oranlı türlerde F1 < %75 kalırsa, yeni
  bölümlerle.

## Ek toplama: emülasyon izlerinin kırılması (2026-12-14, kullanıcı onayladı)

İlk eğitimde karar ağacının kararlarının %94'ü iki kaynak bağlam özniteliğinden
geldi. İki emülasyon izi saptandı: (1) saldırgan hostlar yalnızca saldırı
trafiği üretiyordu (kaynak başına 1–2 akış; meşru hostlarda 15–18), (2) hping3
ICMP'si 42 bayttı, meşru ping 98 bayt. Ayrılmış test varyantları bunu
yakalayamaz, çünkü izler testte de vardır.

- `attack_simulator.py low-icmp` artık `-d 56` gönderir (meşru ping'le aynı
  98 baytlık çerçeve); `--data` ile değiştirilebilir ve attack_log'a yazılır.
  Bu varsayılan sonraki tüm koşular (H9 dahil) için geçerlidir.
- Senaryoya `legit.attacker_clients` / `legit.attacker_targets` (varsayılan
  h2) eklendi: saldırgan hostlar saldırı süresince meşru istemci de çalıştırır.
  Hedefler kurbanı içeremez.
- Etiketleme: saldırı satırı için `ipv4_dst == target_ip` da gerekir; −1
  yalnızca saldırgandan kurbana giden beklenmeyen satırlardır; saldırganın
  başka hostlara trafiği 0'dır; side-effect yalnızca kurbandan saldırgana
  giden satırlardır. İlk 31 koşuda saldırganlar yalnızca kurbanla konuştuğu
  için etiketler değişmez (prepare_all ile doğrulanır).
- 9 koşu (`-al` sonekli varyantlar): dört düşük oranlı tür için birer `v1-al`
  (train) ve `test-al` (test), bir `legit_only v1-al` (test). İlk 31 koşunun
  seed_base'i değişmez.
- Değerlendirme: önce mevcut model yeni test koşularında ölçülür (izlere
  bağımlılık), sonra tüm veriyle yeniden eğitilir.

## İkinci ek toplama ve seçim kuralı (2026-12-14, kullanıcı onayladı)

40 koşuyla yeniden eğitimde `-al` test koşularında düşük oranlı ICMP satır F1'i
en fazla 0,18 kaldı (en uzun gecikme 116 s); eğitimde bu koşul için tek ICMP
koşusu vardı. Karar ağacı tüm testte 0,864 ile seçildi, ama zor koşularda
RF/XGB belirgin biçimde daha sağlamdı.

- 4 eğitim koşusu daha (`AL_EXTRA_TRAIN`): yavaş UDP ve düşük oranlı ICMP için
  `v1-al` ikinci tekrar ve `v2-al`. Test kümesi değişmez (16 koşu); toplam 44.
  Önceki 40 koşunun seed_base'i değişmez.
- Seçim (karar 8 güncellemesi): `macro_type_f1 ≥ 0,75` ve
  `hard_macro_type_f1 ≥ 0,75` olan modellerin en hızlısı. Zor koşular run_id'si
  `-al_r` içeren test koşularıdır. Bir değer NaN ise (ör. zor koşu yoksa) yok
  sayılır.
- Yanlış engelleme şartı (kullanıcı onayladı): 44 koşuyla eğitimde karar ağacı
  iki F1 eşiğini de geçip seçildi ama 15 meşru kaynağı (çoğu ping) engelledi.
  Projenin amacı yalnızca saldırgan akışı engellemek olduğu için seçilecek
  model test kümesinde `false_blocks == 0` sağlamalı. F1'i geçenlerin hepsi
  yanlış engelliyorsa en az yanlış engelleyen (eşitlikte en hızlı), F1'i geçen
  yoksa en kötü durumu en iyi olan seçilir ve uyarı basılır.
- Sonuç (16 test koşusu, 45 saldırı): XGBoost seçildi; macro_type_f1 0,947,
  zor koşularda 0,953, 45/45 engelleme, en uzun gecikme 8,4 s, yanlış engelleme
  0, 1000 satır 3,6 ms. Zor koşularda ICMP F1'i 0,17'den 0,91'e çıktı.
