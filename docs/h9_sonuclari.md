# H9: canlı deney sonuçları

**Koşular:** 29–30 Aralık 2026, 241 ana koşu ve 48 bağımsız sınav koşusu, her biri 260 s; hepsi tamamlandı.
**Model:** v2 (Random Forest, `ml/models/v2/model.joblib`), 30 Aralık 2026'da donduruldu. v1 (XGBoost) karşılaştırma için verilir.
**Veri ve grafikler:** `experiments/results/h9/`

## Özet

| Başarı ölçütü | Hedef | Ana matris | Bağımsız sınav |
|---|---|---|---|
| Canlı F1 | ≥ 0,75 | **1,00** (52/52 saldırı, yanlış engel 0) | **0,50** (12/12 saldırı, 24 yanlış engel): hedefin altında |
| Saldırı başı → DROP | < 10 s | ort. 4,2 s, en uzun 7,3 s | en uzun 7,1 s |
| Meşru trafiğin normale dönmesi | Grafikle | Sağlandı (aşağıda) | Değerlendirilmedi |

Ana matristeki meşru trafik eğitimdekiyle aynı türdendir. Sınavda modelin eğitimde görmediği ayarlar vardır ve sürekli meşru UDP akışları (ses görüşmesine benzer) yanlış engellenir. **İki sonuç birlikte verilmelidir.**

Canlı F1'in birimi koşudaki (kaynak, hedef, protokol) üçlüsüdür. Meşru üçlülerin doğru geçirilmesi F1'e girmez.

## 1. Dedektör karşılaştırması

T = 3 s, akış bazlı engel, 7 senaryo × 5 tekrar. Hücreler: engellenen / toplam saldırı.

| Dedektör | SYN darbesi | Tablo şişirme | Yavaş UDP | Düşük ICMP | Volumetrik UDP | Yanlış engel (35 koşu) |
|---|---|---|---|---|---|---|
| Savunmasız | 0/10 | 0/10 | 0/10 | 0/5 | 0/5 | - |
| Hacim eşiği | 0/10 | 0/10 | 0/10 | 0/5 | 5/5 | 109 |
| Akış eşiği | 0/10 | 10/10 (6'sı < 10 s) | 0/10 | 0/5 | 0/5 | 0 |
| ML v1 | 10/10 | 10/10 | 10/10 | 5/5 | 5/5 | 0 |
| **ML v2** | 10/10 | 10/10 | 10/10 | 5/5 | 5/5 | 0 |

Saldırganın meşru trafik de ürettiği 12 ek koşuda v2 12/12 saldırıyı engelledi; saldırganın kurban dışındaki meşru akışlarına engel konmadı.

![Tespit tablosu](../experiments/results/h9/fig_detection.png)
![Gecikme](../experiments/results/h9/fig_latency.png)

## 2. Meşru trafiğin toparlanması

Saldırganla aynı anahtarlayıcıdaki istemcinin ölçümleri; koşu medyanlarının 5 tekrar ortalaması.

| Saldırı | Ölçüm | Önce | Savunmasız, saldırı sürerken | v2, engelden önce | v2, engelden sonra |
|---|---|---|---|---|---|
| Tablo şişirme | yeni TCP bağlantısı | 45 ms | 1076 ms | 407 ms | 45 ms |
| SYN darbesi | saldırı süresince 100 ms'yi aşan bağlantı | - | 18,4 / 102,8 | 1,4 / 3,0 | 2,6 / 105,2 |
| Volumetrik UDP | bant genişliği (1000 kbit/s akış) | 999 | 29 kbit/s | 103 kbit/s | 1067 kbit/s |

- SYN darbesinde bağlantı medyanı değişmez (45 ms), çünkü darbeler kısadır; etki yavaşlayan bağlantı sayısında görünür.
- Tablo şişirme ve SYN darbesinde ping RTT ve bant genişliği etkilenmedi (karar 15). Yavaş UDP ve düşük oranlı ICMP'de hiçbir ağ ölçümü belirgin değişmedi (karar 16).
- Volumetrikte engelden sonraki 1067 kbit/s, biriken verinin gönderilmesindendir.

![Tablo şişirme](../experiments/results/h9/fig_recovery_table_flood.png)
![SYN darbesi](../experiments/results/h9/fig_recovery_syn_pulse.png)
![Volumetrik UDP](../experiments/results/h9/fig_recovery_volumetric.png)

## 3. Sorgu periyodu ve kontrolcü yükü

Model v2, aynı 7 senaryo. T = 3 s'de 5, T = 1 ve 5 s'de 3 tekrar.

| T | Engellenen | Gecikme (ort. ± std) | En uzun | Ortalama CPU |
|---|---|---|---|---|
| 1 s | 24/24 | 1,9 ± 0,4 s | 3,2 s | %8,4 |
| 3 s | 40/40 | 4,2 ± 0,8 s | 7,3 s | ~%5 |
| 5 s | 24/24 | 6,2 ± 0,2 s | 6,7 s | %4,8 |

Model T = 3 s verisiyle eğitildi; diğer periyotlarda öznitelik dağılımı da değişir. Tekrar sayıları eşit değildir.

T = 3 s'de tahminler sorgu döngüsü başına ortalama 98 ms sürdü (v1: 41 ms), kontrolcü en çok 189 MB bellek kullandı. Tablo şişirmede savunmasız koşuda tablo 1000/1000'e doldu; v2'de tepe değer ortalama 491 kuraldı.

![Tablo doluluğu ve CPU](../experiments/results/h9/fig_table_cpu.png)

## 4. Akış bazlı engel ve port kapatma

Saldırgan hostun kurban dışına açtığı meşru akış sayısı (dakikada), mod başına 4 senaryo × 3 tekrar:

| Mod | Saldırı öncesi | Engel sürerken | Saldırı sonrası |
|---|---|---|---|
| Akış bazlı | 24 | 31 | 32 |
| Port kapatma | 24 | 2 | 1 |

Her portta tek host olduğundan ölçülen, saldırgan hostun kendi meşru trafiğinin kesilmesidir.

![Over-blocking](../experiments/results/h9/fig_overblocking.png)

## 5. Bağımsız sınav

Senaryolar `experiments/diverse_plan.py` içinde v2 eğitilmeden önce sabitlendi: 8 senaryo × 3 tekrar, model başına 24 koşu. Bunların 12'sinde saldırı vardır.

| Model | Engellenen saldırı | Yanlış engel (saldırılı 12 koşu) | F1 (saldırılı 12 koşu) | Yanlış engel (24 koşu) |
|---|---|---|---|---|
| v1 | 12/12 | 69 | 0,26 | 120 |
| v2 | 12/12 | 24 | 0,50 | 39 |

Sayılar farklı (kaynak, hedef, protokol) üçlüleridir. v2, sık ping ve sessiz istemci hatalarını giderdi (6 koşuda 0 yanlış engel). Kalan 39 yanlış engelin tamamı UDP'dir.

![Sınavda yanlış engeller](../experiments/results/h9/fig_exam_false_blocks.png)

Bu sınavın sonucu artık görüldü. İleride yapılacak bir düzeltme yeni bir bağımsız sınavla ölçülmelidir.

**Güncelleme (1 Ocak 2027):** UDP yanıt kontrolü eklenmiş v2, yeni ve daha zor bir sınavla ölçüldü. Canlı F1 v2'de 0,42, kontrolle 0,65 (hedefin altında); engellenen meşru üçlü 85/810'dan 16/810'a indi. Bedeli: yanıt alan yavaş UDP saldırısı yalnızca alarm üretir, ana matris F1'i 1,00'dan 0,86'ya düşer. Ayrıntı: [udp_yanit_kontrolu.md](udp_yanit_kontrolu.md). Bu sayfadaki diğer sayılar kontrolsüz v2'ye aittir.

## 6. Raporda belirtilecek sınırlar

- Sürekli, düşük hızlı meşru UDP ile yavaş UDP saldırısı eldeki özniteliklerle güvenilir ayrılmıyor. "Yanıt geliyor mu" öznitelikleri çevrimdışı denendi, sonucu değiştirmedi (`experiments/results/ml/reply_experiment.csv`).
- Eğitimde olmayan saldırı türü garanti edilmez: v1 ile yapılan denemede tablo şişirme veya düşük ICMP eğitimden çıkarılınca o tür hiç yakalanmadı (`loto.csv`; v2 ile tekrarlanmadı).
- Zorlama senaryoları (`stress_plan.py`) yalnızca v1 ile, 1'er tekrar denendi; sonuç olarak sunulmamalı.
- Ağ Mininet'te emüle edildi; TCAM `flow_limit`, kontrol kanalı `controller_rate_limit` ile taklit edildi. Saldırganlar gerçek IP kullandı.
- `runs.csv` içindeki `git_commit` alanı c177495'tir; v2 koşuları o sırada henüz commit edilmemiş değişikliklerle yapıldı. Kod daha sonra 57286bd olarak kaydedildi.

## Yeniden üretme

```bash
.venv/bin/python experiments/mitigation_report.py data/raw/h9/h9_* --csv experiments/results/h9/h9
.venv/bin/python experiments/plots.py
```
