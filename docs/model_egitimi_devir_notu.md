# Model eğitimi testleri için devir notu (14.12.2026)

Bu not, model eğitimi tarafında test yapacak ekip arkadaşı için hazırlandı. Kod `feature/ips` dalında; veri ve model dosyaları Git'e girmediği için ayrı bir arşivle paylaşılıyor.

## 1. Kurulum

```bash
git fetch origin && git checkout feature/ips
# .venv yoksa: docs/ortam_kurulumu.md (Python 3.9, env/requirements.txt)
```

Arşivi (`lowrate_ml_handoff_20261214.tar.gz`) depo kökünde açın:

```bash
tar -xzf lowrate_ml_handoff_20261214.tar.gz -C <depo_kökü>
```

Arşivde olanlar:

| Yol | İçerik |
|---|---|
| `data/processed/dataset.csv.gz` | 44 koşudan birleştirilmiş eğitim verisi (`ml/prepare_all.py` çıktısı) |
| `data/processed/collection_summary.csv` | koşu başına satır/etiket özeti |
| `ml/models/model.joblib` | seçilen model: XGBoost, eşik 0,5, sklearn 1.6.1 |
| `ml/models/candidates/*.joblib` | diğer 6 aday model (rf, dt, lr, knn, gnb, linsvc) |
| `ml/models/thresholds.json` | hacim ve akış eşiği dedektörlerinin eşikleri |
| `data/raw/ips_smoke2/` | düzeltmeler sonrası canlı IPS duman testi (2 koşu, `mitigation_log.csv` dahil) |

Ham veri (`data/raw/`, ~130 MB) arşivde yok. Öznitelikleri yeniden üretmek gerekirse ayrıca isteyin.

## 2. Sık kullanılan komutlar

```bash
.venv/bin/python -m unittest discover -s tests   # birim testleri (216 test)
.venv/bin/python ml/train.py                      # eşikler + 7 model, ~5 dk (Ryu/Mininet kapalıyken)
.venv/bin/python ml/train.py --models xgb,rf      # yalnızca seçili modeller
.venv/bin/python experiments/mitigation_report.py data/raw/ips_smoke2/pilot/pilot_*
```

`train.py` çıktıları: `ml/models/` ve `experiments/results/ml/` (`model_comparison.csv`, `per_type_f1.csv`, `episodes.csv`, `false_blocks.csv`, grafikler). Mevcut sonuçlar depoda izleniyor; yeni eğitim bunların üzerine yazar.

Uyulması gereken kurallar (CLAUDE.md):
- Eğitim, kontrolcüyle aynı `.venv`'de (Python 3.9) yapılmalı; aksi hâlde `joblib` dosyası açılmayabilir.
- Öznitelik mantığı yalnızca `controller/features.py`'de. IP, port ve zaman damgası model girdisi olmaz.
- Ayrım koşu bazlı (`GroupKFold`); rastgele satır bölme yok.
- Model, eşik ve öznitelik sırası tek `joblib` paketinde (`detectors.make_bundle`).

## 3. Son değişiklikler (modeli ilgilendiren kısmı)

- **H8 canlı IPS** (`controller/sdn_ips_controller.py`, `controller/ips_core.py`): model `LOWRATE_DETECTOR=ml` ile kontrolcüde yükleniyor, FlowRemoved satırları 0,5 s'de bir, istatistik satırları her sorguda (3 s) toplu tahmin ediliyor. Kaynak 30 s içinde 2 tespit alınca `(ipv4_src, ipv4_dst, ip_proto)` bazında engelleniyor.
- **`features.py` → `ignore_deleted`**: IPS'in engelleme sırasında sildiği kuralların FlowRemoved'ı (`OFPRR_DELETE`) artık IPS koşularında öznitelik satırı üretmiyor. Toplama koşularında varsayılan `False`, yani **eğitim verisi değişmedi**; yeniden eğitim gerekmiyor. `ml/build_features.py`, koşu dizininde `ips_config.json` varsa bu davranışı otomatik açıyor.

Mevcut çevrimdışı sonuçlar (`experiments/results/ml/model_comparison.csv`, tek test bölmesi):

(29 Aralık 2026'da hedef IP'li anahtarla yeniden değerlendirildi; modeller değişmedi.)

| Dedektör | F1 | Engellenen bölüm | Yanlış engel | Çıkarım (ms) |
|---|---|---|---|---|
| xgb (seçilen) | 0,999 | 45/45 | 0 | 3,1 |
| rf | 0,999 | 45/45 | 0 | 4,3 |
| dt | 0,998 | 45/45 | 24 | 0,5 |
| threshold_flow | 0,688 | 11/45 | 0 | 0,007 |
| threshold_volume | 0,000 | 3/45 | 126 | 0,006 |

Canlı duman testi (ML, 260 s pilot, her senaryo 1 tekrar, `data/raw/ips_smoke2`): `table-flood test` 4,9 s, `slow-udp test-al` 5,1 s'de engellendi; meşru kaynak engellenmedi.

## 4. Test edilmesini istediğimiz konular

1. **Saldırgan hostun meşru trafiği yanlış engelleniyor.** `slow-udp test-al` koşusunda UDP saldırısı engellendikten ~6 s sonra saldırgan hostun (10.0.0.6) h2'ye attığı meşru ping (ICMP) skor **0,565** ile iki kez tespit edildi ve engellendi; ping sürdüğü için engel sürekli yenilendi. Çevrimdışı değerlendirme (`ml/evaluate.py` bölüm değerlendirmesi) saldırgan IP'lerinin saldırı bölümü dışındaki tespitlerini yanlış engel saymadığı için bu ölçülmemişti.
   - Bu ICMP satırlarının hangi özniteliklerle 0,5'in üstüne çıktığını inceleyin (ör. `src_*` pencere öznitelikleri saldırı sırasındaki UDP akışlarından mı etkileniyor?).
   - Bu durum artık ayrı sayılıyor: `evaluate.side_blocks` (`attacker_side_blocks` sütunu) ve canlıda `mitigation_report.py` "yan etki".
2. **Karar eşiği.** Şu an 0,5. `table-flood test` koşusunda meşru kaynak 10.0.0.8 (TCP) bir kez **0,573** skorla tespit aldı (onay kuralı nedeniyle engellenmedi). Eşiği 0,6–0,7'ye çekmenin F1 ve gecikmeye etkisini ölçmek faydalı olur.
3. **Zor (`-al`) koşular.** Saldırganın aynı anda meşru trafik de ürettiği koşulların ayrı metriği `hard_macro_type_f1`; xgb 0,953, rf 0,957. Protokol bazlı F1 (`per_type_f1.csv`) farklarına bakılabilir.
4. **Genel F1'in çok yüksek olması.** 0,999 tek bir test bölmesinden. `GroupKFold` katları arasında sapmayı ve koşu sızıntısı olmadığını kontrol edin.

Sonuç bildirirken ölçülen değeri ve kaç koşu/tekrardan geldiğini yazın. Yeni bir öznitelik gerekirse `controller/features.py`'ye ekleyin; canlı kontrolcü de aynı fonksiyonu kullandığı için ek iş gerekmez, ama veri setini `ml/prepare_all.py` ile ham veriden yeniden üretmek gerekir.
