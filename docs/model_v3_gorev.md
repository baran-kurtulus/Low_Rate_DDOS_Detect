# Görev: model v3 için veri toplama ve eğitim

Bu belge, v3 modelini hazırlayacak ekip arkadaşı içindir. Yapılacak iş: 16 yeni koşu toplamak (yaklaşık 3,4 saat, başında beklemek gerekmez), üç model adayı eğitmek ve sonucu GitHub'a göndermek. Kod hazır; adımları sırayla çalıştırmak yeterli.

## Neden gerekli?

Model v2 saldırıların hepsini yakalıyor, ama ses görüşmesine benzeyen meşru UDP akışlarını da engelliyor. Bağımsız sınavda canlı F1 bu yüzden 0,50'de kaldı (hedef 0,75). Bilinen nedenler:

- Eğitimdeki bütün ses akışları yanıt alan ve kesintisiz akışlardı. Tek yönlü veya araya sessizlik giren ses örneği yoktu.
- Yavaş UDP saldırılarının bir bölümü ses akışıyla aynı paket boyutunda, aynı hızdaydı ve aynı porta gidiyordu.
- Eğitimde bir yavaş UDP satırı, bir meşru satırdan yaklaşık 165 kat ağırdı.

Yeni koşular ilk iki eksiği, yeni ağırlık seçeneği üçüncüsünü hedefliyor. v3'ün daha iyi çıkacağı kesin değil. Kötü çıkarsa da sonuç raporda kullanılır, bu yüzden olduğu gibi bildirin.

Aynı anda ana makinede sisteme yeni karar kuralları ekleniyor. Çakışma olmaması için **`controller/` klasörüne dokunmayın**.

## 1. Hazırlık

Çalışan bir sanal makine gerekir: [ortam_kurulumu.md](ortam_kurulumu.md). Eğitim için en az 4 GB RAM ve 5 GB boş disk önerilir.

```bash
cd ~/Low_Rate_DDOS_Detect
git status --short          # boş olmalı; doluysa önce kendi değişikliklerinizi commit edin
git fetch origin
git switch feature/model-v3
git pull
```

**Eski veri.** v3, eski ve yeni veriyle birlikte eğitilir. Eski veri Git'te yok; `lowrate_v3_devir_20270101.tar.gz` (46 MB) size ayrıca gönderilecek. Veri toplama bu dosyayı beklemez, yalnızca eğitim için gerekir. Gelince depo kökünde açın. Kendi makinenizde `data/processed/dataset.csv.gz` varsa üzerine yazılır; saklamak istiyorsanız önce adını değiştirin.

```bash
sha256sum lowrate_v3_devir_20270101.tar.gz
# beklenen: 3bb00bcb28383a3581f196738712ddd138943a2050e214a9aef05c24655f19b1
tar -xzf lowrate_v3_devir_20270101.tar.gz -C ~/Low_Rate_DDOS_Detect
```

**Sudo izni.** Toplama saatlerce kendi başına çalışır ve şifre soramaz. Şu komut bir şifre istemeden yardım metni yazmalı:

```bash
sudo -n /usr/bin/python3 ~/Low_Rate_DDOS_Detect/experiments/run_scenario.py --help
```

"a password is required" derse `sudo visudo -f /etc/sudoers.d/mininet` ile şu satırı ekleyin. `KULLANICI` yerine kendi kullanıcı adınızı yazın:

```
KULLANICI ALL=(root) NOPASSWD: /usr/bin/python3 /home/KULLANICI/Low_Rate_DDOS_Detect/experiments/run_scenario.py *
```

Bu izin, o betiği değiştirebilen herkese root yetkisi verir. Yalnızca bu proje için kullanılan sanal makinede ekleyin.

## 2. Kısa deneme (yaklaşık 5 dakika)

```bash
python3 experiments/collect.py --plan v3 --dry-run      # 16 koşu, yaklaşık 3,4 saat yazmalı
python3 experiments/collect.py --plan v3 --pilot --only '^slow-udp a-sink r1$' --out data/raw/v3_deneme
```

Son satır `bitti: 1/1 ok` olmalı. Olmazsa devam etmeyin; `data/raw/v3_deneme/pilot/` altındaki koşu dizininde `ryu.log` ve `run.log` dosyalarına bakın.

## 3. Veri toplama (yaklaşık 3,4 saat)

Koşular sırasında makinede başka Mininet, Ryu veya ağır iş çalıştırmayın; bilgisayar uykuya geçmesin.

```bash
mkdir -p data/raw/v3
nohup python3 experiments/collect.py --plan v3 --resume > data/raw/v3/collect.log 2>&1 &
tail -f data/raw/v3/collect.log      # izlemeyi Ctrl+C ile bırakın; toplama sürer
```

Yarıda kesilirse aynı `nohup` komutunu tekrar çalıştırın; tamamlanan koşular atlanır. Bitince log `bitti: 16/16 ok` demeli. Başarısız koşu varsa yine aynı komut yalnızca onları tekrarlar.

Ne toplanıyor ([v3_plan.py](../experiments/v3_plan.py)):

| Grup | Koşu | Kullanım | İçerik |
|---|---|---|---|
| `l1`–`l3` | 3 | eğitim | Yalnızca meşru trafik: yanıtlı, tek yönlü ve aralıklı ses |
| `a-*` | 7 | eğitim | 5 yavaş UDP (yanıt alan ve almayan), 1 ICMP, 1 SYN darbesi |
| `t-*` | 6 | test | 2 meşru, 3 yavaş UDP, 1 tablo şişirme |

`t-mimic`, ses akışını birebir taklit eden bir saldırıdır ve bilerek yalnızca testte bulunur. Modelin onu kaçırması beklenir.

## 4. Veriyi işleme

```bash
.venv/bin/python ml/prepare_all.py --raw data/raw/v3 --out data/processed/v3
```

Çıktıdaki tabloda 16 satır olmalı ve `mismatch` sütunu hepsinde `False` olmalı. `UYUŞMAZLIK` yazan koşu veri setine girmez; o koşuyu bildirin.

## 5. Üç adayı eğitme

Ryu ve Mininet kapalıyken çalıştırın. 2 çekirdekli, 3,4 GB RAM'li makinede bir eğitim 4 dk 43 s sürdü ve en çok 1,8 GB bellek kullandı; yeni verinin tamamıyla biraz artar.

```bash
ORTAK="--data data/processed/dataset.csv.gz data/processed/v3/dataset.csv.gz \
  --raw data/raw data/raw/v3 --models rf,xgb --baseline ml/models/v2/model.joblib"

# A: yeni veri, eski ağırlık
.venv/bin/python ml/train.py $ORTAK \
  --out ml/models/v3a --results experiments/results/ml/v3a

# B: yeni veri, dengelenmiş ağırlık
.venv/bin/python ml/train.py $ORTAK --weights behavior \
  --out ml/models/v3b --results experiments/results/ml/v3b

# C: B ile aynı; sesle çakışan eski yavaş UDP koşuları eğitimden çıkarılır
.venv/bin/python ml/train.py $ORTAK --weights behavior --drop-train '^slow_udp_v[12]' \
  --out ml/models/v3c --results experiments/results/ml/v3c
```

`--out` ve `--results` seçeneklerini atlamayın; atlanırsa eski model ve sonuçların üzerine yazılır. `Killed` görürseniz bellek yetmemiştir: sanal makinenin belleğini artırıp yeniden deneyin.

## 6. Adayı seçme

Her `experiments/results/ml/v3?/model_comparison.csv` dosyasında `selected` sütunu `True` olan satır o adayın sonucudur. `baseline` satırı aynı testte v2'dir.

Seçim kuralı sonuçlardan önce sabitlendi, değiştirmeyin:

1. `episode_f1` değeri en yüksek aday seçilir.
2. Fark 0,01'den küçükse `false_blocks` değeri daha az olan seçilir.
3. Hâlâ eşitse A, sonra B, sonra C tercih edilir.

`episode_f1`, hem kaçan saldırıyı hem yanlış engeli sayar; saldırının başından itibaren 10 saniye içinde yakalanmayan saldırı kaçmış sayılır. `episodes_blocked` ise geç tespitleri de içerir, bu yüzden tek başına yanıltıcıdır. Satır bazındaki `f1` çok yüksek çıkar ve bu sorunu göstermez; karar için kullanmayın.

`episodes.csv` dosyasında, seçilen modelin `slow_udp_t-*` koşularındaki `blocked` ve `latency_s` sütunlarını da kontrol edin (gecikme 10 saniyenin altında olmalı). Yanlış engeli yavaş UDP'yi kaçırarak azaltan bir aday olabilir; seçimi değiştirmez, ama sonuç notunda yazılmalı.

## 7. Sonucu gönderme

Model dosyaları `.gitignore` kapsamındadır, bu yüzden `-f` gerekir. Ham ve işlenmiş veriyi Git'e eklemeyin.

```bash
git add -f ml/models/v3a/model.joblib ml/models/v3b/model.joblib ml/models/v3c/model.joblib
git add experiments/results/ml/v3a experiments/results/ml/v3b experiments/results/ml/v3c
git commit -m "Model v3 adayları ve sonuçları"
git push origin feature/model-v3

# ham koşular ayrıca gönderilir (Git dışı, yaklaşık 25 MB)
tar -czf v3_ham_kosular.tar.gz data/raw/v3
```

Push yetkiniz yoksa aynı dosyaları arşivleyip gönderin. Sonuçla birlikte şunları yazın:

- Seçilen aday (A, B veya C) ve türü (rf veya xgb)
- Üç adayın ve v2'nin `episode_f1`, `episodes_in_target` ve `false_blocks` değerleri
- Kaçan veya geç yakalanan yavaş UDP koşuları
- Başarısız veya tekrarlanan koşular, karşılaşılan hatalar

## Kurallar

- **Sınav verisini kullanmayın.** `h9_exam` ve `h9_hard` koşuları eğitime veya ayara girmez. Model bunlara göre ayarlanırsa son ölçüm geçersiz olur.
- **v2'yi değiştirmeyin.** `ml/models/v2/` karşılaştırma için aynen kalır.
- Senaryoları, test bölmesini ve seçim kuralını sonuçları gördükten sonra değiştirmeyin.
- Eğitimi deponun `.venv` ortamında (Python 3.9) yapın; aksi hâlde kontrolcü modeli açamayabilir.
- Son karar bu testle verilmez. Seçilen v3, ana makinede yeni ve görülmemiş bir canlı sınavda v2 ile karşılaştırılacak.
