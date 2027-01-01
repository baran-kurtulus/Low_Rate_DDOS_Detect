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

## Sonuçlar (1 Ocak 2027)

60 sınav koşusu ve 23 ana test koşusu tamamlandı; hepsi `77bfe18` ile çalıştı, teknik nedenle atılan veya tekrarlanan koşu yok. Plan, ölçüt ve kural koşular başladıktan sonra değişmedi.

**Kısa sonuç:** Kural yanlış engelleri belirgin biçimde azaltır, ama yanıt alan yavaş UDP saldırısını artık engellemez, yalnızca alarm verir. Zor sınavda F1 0,42'den 0,65'e çıktı ve 0,75 hedefinin altında kaldı. Ana testlerde ise F1 1,00'dan 0,86'ya düşer. Sorun çözülmedi; hata, hizmet kesintisinden alarma kaydırıldı.

### Zor sınav (sistem başına 30 koşu, 21'i saldırılı)

| Ölçüt | v2 | v2 + yanıt kontrolü |
|---|---|---|
| **Canlı F1** (saldırılı 21 koşu) | 0,42 | **0,65** |
| TP / FP / FN | 21 / 59 / 0 | 15 / 10 / 6 |
| 10 s içinde engellenen saldırı | 21/21 | 15/21 |
| Yalnızca alarm / tamamen kaçan saldırı | 0 / 0 | 6 / 0 |
| Engellenen meşru üçlü (30 koşu) | 85/810 | 16/810 |
| Engellenen meşru UDP üçlüsü (30 koşu) | 85/249 | 16/249 |
| Yalnızca alarm verilen meşru üçlü | 0 | 69 |
| En uzun gecikme | 7,1 s | 7,1 s |

Tekrar başına F1: v2 0,42 / 0,41 / 0,41; v2 + yanıt kontrolü 0,67 / 0,63 / 0,67. Önceden yazılan beklenti (en çok 15/21, F1 yaklaşık 0,63) tuttu.

| Senaryo (3'er koşu) | v2: engellenen saldırı | v2: yanlış engel | Kontrollü: engellenen saldırı | Kontrollü: yanlış engel |
|---|---|---|---|---|
| legit_only z-talkspurt | – | 9 | – | 0 |
| legit_only z-oneway | – | 8 | – | 6 |
| legit_only z-loss | – | 9 | – | 0 |
| slow-udp z-answered | 3/3 | 9 | 0/3 (3 alarm) | 0 |
| slow-udp z-answered-voice | 3/3 | 8 | 0/3 (3 alarm) | 4 |
| slow-udp z-closed | 3/3 | 9 | 3/3 | 0 |
| slow-udp z-silent-loss | 3/3 | 9 | 3/3 | 6 |
| low-icmp z | 3/3 | 9 | 3/3 | 0 |
| syn-pulse z | 3/3 | 9 | 3/3 | 0 |
| table-flood z | 3/3 | 6 | 3/3 | 0 |

- Yanıt alan ses akışlarının hiçbiri engellenmedi; %10 paket kaybı ve konuşma arası sessizlik bunu bozmadı.
- Kalan 16 yanlış engelin tamamı, karşı tarafı hiç yanıt vermeyen tek yönlü ses akışlarındadır (h4 ve h8). Böyle 18 akışın 16'sı engellendi.

### Ana testler (aynı tohumlarla, v2 ile yan yana)

Kuralın etkileyebileceği senaryolar yeniden koşuldu. v2 sütunu 29–30 Aralık koşularıdır.

| Senaryo | Tekrar | v2: engellenen | v2 + yanıt kontrolü: engellenen | Yalnızca alarm |
|---|---|---|---|---|
| slow-udp test | 5 | 5/5 | 0/5 | 5 |
| slow-udp test-al | 3 | 3/3 | 0/3 | 3 |
| mixed v1 | 5 | 15/15 | 10/15 | 5 |
| volumetric-udp v1 | 5 | 5/5 | 5/5 | 0 |
| legit_only v1 | 5 | – | – | 0 |

İki sistemde de yanlış engel 0'dır: bu testlerde kuralın kazancı yok, yalnızca bedeli var. SYN darbesi, tablo şişirme ve düşük oranlı ICMP yeniden koşulmadı. Bu senaryoların 24 v2 kaydı kural açık ve kapalı oynatıldı; UDP satırlarında iki durumda da engel veya alarm çıkmadı, kural diğer protokollere zaten dokunmaz. Bu 24 saldırı v2'deki gibi engellenmiş sayılırsa toplam 39/52, **F1 0,86** olur. Bu değer kısmen ölçüm (28 saldırı), kısmen kayıt oynatmasıdır (24 saldırı).

Eski v2 koşuları ile yenileri arasında trafik üretecinin kodu değişti. Farkın bundan gelmediğini görmek için 23 yeni kayıt kuralsız v2 ile de oynatıldı: UDP saldırılarının tamamı engellendi. Kaçırmaların nedeni kuraldır.

`slow-udp test` koşularının 5'inde, `mixed` koşularının 3'ünde saldırganın ICMP akışı engellendi. Bu akış saldırı paketlerine dönen yanıtların yan ürünüdür; UDP saldırısını durdurmaz ve engellenmiş saldırı sayılmaz.

## Hatanın kaynağı: ağırlık ve çelişkili örnekler

Eğitim verisinin küçültülmüş bir kopyasıyla, H9 sınavının v2 kayıtları üzerinde çevrimdışı ablasyon yapıldı. Bu modellerin hiçbiri canlı denenmedi ve sisteme alınmadı.

| Eğitim değişikliği | Yanlış engel | F1 |
|---|---|---|
| Değişiklik yok | 25 | 0,49 |
| Yalnızca ağırlık düzeltildi | 13 | 0,61 |
| Yalnızca yanıt öznitelikleri eklendi | 37 | 0,43 |
| Ağırlık + yanıt öznitelikleri | 17 | 0,56 |
| Ağırlık + yanıt + çelişkili örnekler çıkarıldı | 0–5 | 0,81–0,91 |

Son satırın aralığı rastgele tohumdan gelir. O modeller yanıt alan saldırıyı eğitimde görmediği için kazancı da kuralınkiyle aynı bedele dayanır. Sonuçlar görülmüş bir sınav üzerindedir; kanıt değil, hatanın nereden geldiğine dair ipucudur.

## Sınırlar

- Saldırgan, yanıt veren bir hizmete 200 paket/s'nin altında UDP gönderirse engellenmez, yalnızca alarm üretir. Kural bilinirse bu bir kaçış yoludur.
- Yanıt almayan meşru UDP (tek yönlü ses, telemetri) korunmaz.
- Test sunucusu port 53'e gelen anlamsız paketlere de yanıt verir. Gerçek bir hizmet vermeyebilir; bu durumda saldırı yanıtsız kalır ve engellenir. Sonucu iyileştireceği için sunucu davranışı değiştirilmedi.
- Karar artık yalnızca modelin değil, **ML + kural** sisteminindir; raporda böyle adlandırılmalıdır.
- 200 paket/s ve 0,5 sınırları H9 hataları görülerek seçildi; duyarlılık taraması yapılmadı.

Kural varsayılan olarak kapalıdır. Açılması bir tercihtir: yanlış engelin hizmet kesintisi sayıldığı ağda açık, her yavaş UDP saldırısının kesilmesi gereken ağda kapalı olmalıdır.

**Gelecek çalışma:** sunucudan geri bildirim (isteğin geçerli olup olmadığı) ve kurban bazlı toplam görünüm. Eldeki akış sayaçlarında bu iki davranışı ayıran bilgi yoktur.

## Yeniden üretme

```bash
python3 experiments/h9.py --hard --detectors ml-v2,ml-v2+gate --repeats 3 --resume
python3 experiments/h9.py --detectors ml-v2+gate --al --repeats 5 --out data/raw/h9_gate_main --resume \
  --only '^((slow-udp test|mixed v1|volumetric-udp v1|legit_only v1) r[1-5]|slow-udp test-al r[1-3])$'
.venv/bin/python experiments/mitigation_report.py data/raw/h9_hard/h9_* --csv experiments/results/h9/hard
.venv/bin/python experiments/mitigation_report.py data/raw/h9_gate_main/h9_* --csv experiments/results/h9/gate_main
```
