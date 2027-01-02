# Son sınav: model v3b + UDP yanıt kontrolü

## Plan (2 Ocak 2027, sonuç görülmeden sabitlendi)

**Soru:** v3b, UDP yanıt kontrolüyle birlikte canlı F1 ≥ 0,75 hedefine ulaşır mı? v3b'nin katkısı, kontrolün katkısından ayrılabilir mi?

**Senaryolar:** `experiments/final_plan.py` (SHA-256 `fbd1c59a4489d81d319b2d7681c58333f0280005af3dfecbd2797620cbd15b1f`). Zor sınavın saldırılı 7 senaryosuyla aynı yapı, hepsi yeni değerler. 7 senaryo × 3 tekrar × 3 sistem = 63 koşu; aynı tohumlar, 260 s, T = 3 s, `sdn-vm`. Yalnızca meşru trafikli senaryolar yoktur: F1 zaten yalnızca saldırılı koşulardan hesaplanır.

**Sistemler:** `ml-v2`, `ml-v2+gate`, `ml-v3b+gate`.

**Ana ölçüt:** 21 koşunun (kaynak, hedef, protokol) üçlüleri üzerinden canlı F1; zor sınavla aynı tanım. Alarm engel sayılmaz. **Yan ölçütler:** 10 s içinde engellenen saldırı, yanlış engel sayısı, engellendi / yalnızca alarm / kaçtı dağılımı.

**Önceden yazılan beklenti:** Kontrol, yanıt alan 6 saldırıyı engellemez; en çok 15/21. Bu durumda F1 = 30 / (36 + yanlış engel): hiç yanlış engel yoksa 0,83, en çok 4 yanlış engelde ≥ 0,75, tek yönlü 12 ses akışının hepsi engellenirse 0,63. v3b çevrimdışı testte tek yönlü akışların 5/6'sını engelledi, bu yüzden 0,75'e ulaşması beklenmiyor.

**Kurallar:** Koşular başladıktan sonra senaryo, ölçüt, model ve kural değişmez. Teknik nedenle başarısız koşu aynı tohumla tekrarlanır ve yazılır. Sonuç ne olursa olsun 63 koşu da raporlanır.
