# Model v3 adaylarının sonuçları (2 Ocak 2027)

[Görev belgesindeki](model_v3_gorev.md) adımlar uygulandı. Aşağıdaki karşılaştırma ve yorum **çevrimdışıdır** (kayıt üzerinde); canlı ölçüm yalnızca son bölümdedir.

**Seçilen aday: B, Random Forest** (`ml/models/v3b`; yeni veri + `--weights behavior`). Önceden sabitlenen kurala göre `episode_f1` en yüksek ve ikinciyle fark 0,01'den büyük.

## Karşılaştırma (60 saldırı bölümü)

| Model | `episode_f1` | `episodes_in_target` | `false_blocks` | En uzun gecikme |
|---|---|---|---|---|
| v2 | 0,837 | 59/60 | 22 | 11,6 s |
| A (xgb) | 0,857 | 60/60 | 20 | 8,6 s |
| **B (rf)** | **0,876** | 60/60 | 17 | 8,6 s |
| C (xgb) | 0,859 | 55/60 | 13 | 14,6 s |

Yanlış engellerin tamamı UDP'dir.

## Yalnızca yeni test koşuları

Yukarıdaki ortalamayı 48 eski saldırı bölümü yükseltir. Yeni 6 koşu (4'ü saldırılı, 12 bölüm) asıl sorunu gösterir:

| Model | 10 s içinde | Yanlış engel (6 koşu) | F1 (6 koşu) | F1 (yalnızca saldırılı 4 koşu) |
|---|---|---|---|---|
| v2 | 11/12 | 18/18 | 0,54 | 0,63 |
| A | 12/12 | 17/18 | 0,59 | 0,69 |
| **B** | 12/12 | 14/18 | 0,63 | 0,75 |
| C | 10/12 | 11/18 | 0,61 | 0,67 |

18, sürekli UDP akışı üreten 3 istemcinin 6 koşudaki toplamıdır. B'nin engelledikleri: yanıtlı kesintisiz ses 6/6, tek yönlü ses 5/6, yanıtlı aralıklı ses 3/6.

## Yorum

- B, v2'den iyidir, ama sorunu çözmez: yeni testteki ses akışlarının 14/18'i hâlâ engellenir.
- Saldırılı koşulardaki 0,75 yalnızca 4 koşudan gelir ve tam sınırdadır; canlı hedefe ulaşıldığını göstermez.
- C yanlış engeli en çok azaltır, bedeli yavaş UDP'de gecikmedir: `t-mimic` 1/3, `test-al` 0/3 bölüm 10 s içinde yakalandı.
- `t-mimic`'in kaçırılması bekleniyordu; B üçünü de 5,9 s içinde yakaladı.

## Koşular

16/16 koşu ilk denemede başarılı, `mismatch` hepsinde `False`; tekrarlanan koşu yok. Kod: `342389a`. Eğitim süresi 8-10 dk, en çok 2,2 GB bellek.

## Canlı ölçüm: H9 sınavının tekrarı

H9 bağımsız sınavının 12 saldırılı koşusu (4 senaryo × 3 tekrar, aynı tohumlar) v2 ve B ile yeniden çalıştırıldı. 24/24 koşu ilk denemede tamamlandı; koşu başına 260 s, T = 3 s, `sdn-vm`.

| Model | Engellenen saldırı | En uzun gecikme | Yanlış engel | Canlı F1 |
|---|---|---|---|---|
| v2 | 12/12 | 7,8 s | 24 | 0,50 |
| **B** | 12/12 | 7,1 s | 15 | **0,62** |

- v2, önceki ölçümle aynı sonucu verdi (0,50; 24 yanlış engel).
- F1 hedefi (0,75) tutmadı. 12 koşuda 0,75 için yanlış engel en çok 8 olabilirdi.
- Kalan 15 yanlış engelin tamamı iki ses benzeri UDP akışıdır: h3 (22 paket/s, 90 bayt) 12/12 koşuda, h8 (11 paket/s, 140 bayt) 3/12 koşuda (tablo şişirme koşularının üçü).
- **Bu sonuç bağımsız sınav değildir:** v3 verisi bu sınavın hataları görüldükten sonra tasarlandı. Sınavın ayarları eğitimde kullanılmadı, sonuca göre de ayar yapılmadı. Yalnızca meşru trafikli 12 koşu çalıştırılmadı.

Tablolar: `experiments/results/h9/exam_v3_{runs,episodes,summary}.csv`.
