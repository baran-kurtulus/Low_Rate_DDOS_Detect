# UDP yanıt kontrolü ve zor sınav

## Sorun

Model v2, H9 bağımsız sınavında 12/12 saldırıyı engelledi ama ses benzeri meşru UDP akışlarını da engelledi (canlı F1 0,50; 39 yanlış engelin tamamı UDP). Nedenleri:

- Eğitimdeki yavaş UDP saldırısı ile bazı meşru ses akışları aynı öznitelik değerlerine sahiptir: 106 bayt çerçeve, 10–20 paket/s, port 53, ikisi de yanıt alır.
- Örnek ağırlıklarında bir yavaş UDP satırı, bir meşru satırdan yaklaşık 165 kat ağırdır (`ml/preprocess.sample_weights`).

Bu özniteliklerle iki akışı ayıracak bilgi yoktur; modeli değiştirmek bunu çözmez.

## Yöntem

Model v2 değişmedi. Modelin saldırı dediği satır şu üç koşulu sağlıyorsa engellemeye sayılmaz, aynı onay kuralıyla (30 s içinde 2 tespit) yalnızca **alarm** üretir:

- UDP,
- 200 paket/s'nin altında,
- yanıt oranı (ters akış / akış paket hızı) en az 0,5.

Kod: `controller/features.py` (`REPLY_COLUMNS`), `controller/ips_core.py` (`ReplyGate`). Açma: `LOWRATE_REPLY_GATE=1`, `h9.py` içinde `ml-v2+gate`. Hız 200 paket/s'yi aşarsa kural devreden çıkar ve normal engelleme uygulanır.

Kural, H9 sınavının hataları görüldükten sonra tasarlandı. Bu yüzden o sınavın kayıtlarında ulaştığı sonuç (yanlış engel 39 → 0) kanıt sayılmaz; aşağıdaki sınav gerekir.

## Zor sınav (sonuç görülmeden sabitlendi)

Senaryolar `experiments/hard_plan.py` içindedir: 10 senaryo × 3 tekrar × 2 sistem (`ml-v2`, `ml-v2+gate`), aynı tohumlarla, 260 s. Kuralın zayıf yanları bilerek eklendi: yanıt alan saldırı, yanıtsız (tek yönlü) meşru ses, paket kaybı, konuşma arası sessizlik.

**Ana ölçüt:** saldırılı 21 koşunun (kaynak, hedef, protokol) üçlüleri üzerinden canlı F1 (H9 sınavındaki 0,50 ile aynı tanım). Alarm engel sayılmaz; yalnızca alarm üreten saldırı F1'de kaçırılmış sayılır. **Yan ölçütler:** 10 s içinde engellenen saldırı, engellenen meşru üçlülerin oranı, saldırıların engellendi / yalnızca alarm / kaçtı dağılımı.

**Önceden yazılan beklenti:** `ml-v2+gate` yanıt alan 6 saldırıyı engellemez (en çok 15/21) ve tek yönlü ses akışlarını korumaz. v2 bu tek yönlü akışların hepsini engellerse F1 yaklaşık 0,63 olur, yani 0,75 hedefinin altında kalır.
