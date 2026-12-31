# Veri seti örneği

`dataset_sample.csv.gz`: 3.067.787 satırlık veri setinden (52 koşu) seçilmiş 9.103 satır. Her ayrım (train/test) ve saldırı türü için en çok 1.000 satır rastgele alındı (tohum 0), bu yüzden sınıf oranları asıl veri setini yansıtmaz. Biçimi göstermek içindir; model eğitimi veya sonuç üretmek için kullanmayın.

- `label`: 1 saldırı, 0 meşru, -1 belirsiz (eğitim ve değerlendirmede kullanılmaz)
- `attack_type`: saldırı türü; saldırı olmayan satırlarda boş
- `split`: koşunun ayrımı (train veya test)
- IP, port, zaman damgası ve koşu bilgileri model girdisi değildir. Öznitelik tanımları: `controller/features.py`
