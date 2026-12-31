# InSDN karşılaştırması: sonuçlar ve sınırlar

InSDN, SDN ortamında toplanmış hazır bir saldırı veri setidir. Bu deney iki soruya bakar: ortak özniteliklerle InSDN üzerinde ne elde ediliyor (planın zorunlu deneyi) ve bir veri setinde eğitilen model diğerinde çalışıyor mu?

**Sonuç:** Model veri setleri arasında taşınmıyor. InSDN'in kendi içindeki yüksek skorlar da büyük ölçüde veri setindeki tekrarlardan geliyor. Bu deney, kendi modelimizin düşük oranlı saldırıları yakaladığının **bağımsız kanıtı değildir**: InSDN'de düşük oranlı olarak etiketlenmiş bir sınıf yoktur.

## Nasıl çalıştırılır

1. `InSDN_DatasetCSV.zip` dosyasını <https://aseados.ucd-cs.ie/datasets/SDN/> adresinden indirip `data/raw/insdn/` altına açın (Git'e girmez).
2. `.venv/bin/python ml/insdn_experiment.py`: ana deney, `insdn_results.csv`
3. `.venv/bin/python ml/insdn_checks.py`: denetimler, `insdn_checks.csv` ve grafik

Çıktılar `experiments/results/insdn/` altındadır. Ana deney 29 Aralık 2026'da projenin Python 3.9 ortamında yeniden çalıştırıldı; F1 değerleri ilk koşuyla 0,0005'ten az farkla aynı çıktı.

## Kurulum

- **Ortak öznitelikler (9):** süre, paket, bayt, paket hızı, bit hızı, paket başına bayt ve üç protokol göstergesi. Dönüşüm `ml/insdn_common.py` içindedir.
- **InSDN sınıfları:** Normal, DoS, DDoS. 243.982 akış, 308.231 tek yönlü kayda dönüşür.
- **Modeller:** Random Forest (RF) ve XGBoost, H7'deki hiperparametrelerle. InSDN üzerinde ayar yapılmadı.
- **Tekrar:** C ve D üç tohumla (tabloda ortalama), A ve B birer kez.
- **Tür ortalaması:** Her saldırı türünün normal trafiğe karşı F1'i, sonra ortalaması. Genel F1 kalabalık sınıfların etkisinde kaldığı için asıl bu değere bakılmalı.

## Sonuçlar

| Deney | Genel F1 (RF / XGB) | Her kayda "saldırı" demenin F1'i | Tür ortalaması (RF / XGB) | Yanlış alarm (RF / XGB) |
|---|---|---|---|---|
| A. Bizim → bizim, 18 öznitelik | 0,999 / 0,999 | 0,612 | 0,958 / 0,947 | %0,01 / %0,01 |
| A. Bizim → bizim, 9 ortak | 0,998 / 0,998 | 0,612 | 0,559 / 0,559 | %0,3 / %0,3 |
| B. InSDN, rastgele bölme | 0,995 / 0,989 | 0,726 | 0,991 / 0,979 | %0,4 / %1,2 |
| B. InSDN, zaman bazlı | 0,923 / 0,948 | 0,726 | 0,850 / 0,905 | %0,5 / %1,2 |
| B. InSDN, zaman bazlı, planın CICFlowMeter öznitelikleri | 0,820 / 0,813 | 0,837 | 0,548 / 0,513 | %1,1 / %0,8 |
| C. Bizim → InSDN | 0,762 / 0,773 | 0,726 | 0,465 / 0,502 | %17 / %17 |
| D. InSDN → bizim | 0,001 / 0,002 | 0,612 | 0,001 / 0,003 | %9 / %10 |

![Tür ortalaması F1, XGBoost](../experiments/results/insdn/insdn_summary.png)

## Nasıl yorumlanmalı

### B: yüksek skorların çoğu tekrarlardan geliyor

| Sınıf | Satır | Farklı öznitelik vektörü |
|---|---|---|
| Normal | 132.673 | 36.531 |
| DDoS | 121.942 | 484 |
| DoS | 53.616 | 7.114 |

- DDoS satırlarının %99,6'sında protokol alanı 0'dır. "Protokol yoksa saldırı" kuralı, eğitim olmadan genel F1 = 0,816 verir ama DoS'u hiç yakalamaz.
- Yalnızca eğitimde aynısı bulunmayan test satırları puanlanınca skorlar düşer:

| Bölme | Tür ortalaması, tüm satırlar (RF / XGB) | Tür ortalaması, görülmemiş satırlar (RF / XGB) |
|---|---|---|
| Rastgele | 0,991 / 0,979 | 0,830 / 0,608 |
| Zaman bazlı | 0,850 / 0,905 | 0,195 / 0,349 |

- Taşma saldırısı doğası gereği tekrar eder; bu yüzden "görülmemiş" skoru gerçek başarı değil, modelin yeni örneğe ne kadar genellediğinin ölçüsüdür. Görülmemiş DDoS satırı da azdır (yaklaşık 480).
- Zaman bazlı bölmede DDoS dosya başına yalnızca 2–3 adet 10 dakikalık bloktadır ve bir katta sadece DDoS vardır. Bu bölme bağımsız koşu ayrımının yerini tutmaz.

### C: model yalnızca DDoS'u yakalıyor

- DDoS'un %99,6'sı, DoS'un yalnızca %1'i (RF) ya da %7'si (XGB) yakalanır; normal kayıtların %17'si yanlış alarmdır.
- XGBoost'u kendi verimizin yalnızca tamamlanmış akışlarıyla eğitince DDoS da kaçar (F1 0,036). RF'de sonuç değişmez (0,767). Yani 0,77 değeri kararlı bir genelleme göstergesi değildir.

### D: çöküşün tek bir nedeni yok

İlk açıklama, bizde ilk paketin sayaca girmemesi ve tablo şişirme akışlarının bu yüzden 0 paketli görünmesiydi. Denetim bunu tek başına neden olarak desteklemiyor:

| Koşul | Genel F1 (RF / XGB) | Tablo şişirme yakalama | SYN darbesi yakalama (RF / XGB) |
|---|---|---|---|
| Asıl deney | 0,001 / 0,002 | %0 | %0 / %0 |
| Yalnızca tamamlanmış akışlar | 0,000 / 0,000 | %0 | %0 / %0 |
| Bayt öznitelikleri çıkarılmış | 0,074 / 0,074 | %0 | %24 / %23 |
| Bayt çıkarılmış ve ilk paket iki tarafta da sayılmış | 0,074 / 0,084 | %0 | %24 / %27 |

- İlk paketi geri eklemek, baytsız kontrol koşuluna göre neredeyse hiçbir şey değiştirmez.
- Bayt öznitelikleri taşınmayı zorlaştırıyor, ama çıkarılınca yanlış alarm yaklaşık %20'ye çıkıyor.
- Tablo şişirme hiçbir koşulda yakalanmıyor. InSDN DoS satırlarının %90'ı 80 numaralı porta giden taşmalardır; tablo şişirme ve düşük oranlı ICMP'nin karşılığı yoktur. Saldırı türü farkı ile ölçüm farkının paylarını bu deney ayıramaz.

### A: SDN bağlam öznitelikleri neden gerekli

9 ortak öznitelikle de saldırıların neredeyse tamamı yakalanır, ama yanlış alarm %0,01'den %0,3'e çıkar. Seyrek türlerde bu, kesinliği düşürür ve tür ortalamasını 0,95 civarından 0,56'ya indirir. Çıkarılanlar akış başına anlık hız, kaynağın akış sayısı ve anahtarlayıcı doluluğu gibi InSDN'de karşılığı olmayan bilgilerdir.

## Raporda ne söylenebilir

- **Söylenebilir:** Hazır veri setiyle eğitilen model bizim ortamımızda çalışmadı; kendi verimizi toplamak gerekliydi. SDN'e özgü öznitelikler yanlış alarmı belirgin azalttı.
- **Söylenemez:** "Modelimiz InSDN'de %77 başarılı", "InSDN'de %99 F1 elde ettik" (tekrarlar belirtilmeden) ya da "InSDN modelimizi doğruladı".

## Eksik kalanlar

- InSDN makalesinde bildirilen skorlar ve bölme yöntemi okunup buraya eklenmedi (makaleye otomatik erişilemedi). Eklenmeden "literatürle karşılaştırma" tamamlanmış sayılmaz. Kaynak: Elsayed, Le-Khac, Jurcut, IEEE Access 2020, DOI 10.1109/ACCESS.2020.3022633.
- Dönüşüm yaklaşıktır: InSDN çift yönlü akış ve yük baytı, biz tek yönlü akış ve çerçeve baytı ölçüyoruz.
