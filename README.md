# SDN'de düşük oranlı DDoS tespiti ve önlenmesi

Ryu kontrolcüsü, OpenFlow akış istatistiklerinden çıkardığı özniteliklerle düşük oranlı DDoS saldırılarını makine öğrenmesiyle tespit eder ve yalnızca saldırgan akışa DROP kuralı yazar. Ağ, Mininet ve Open vSwitch ile emüle edilir.

Bilgisayar Ağları dönem projesi. Ekip: Baran Kurtuluş, Umut Ramazan, Ahmet Eren Üçüncü.

## Sonuçlar

Model v2 (Random Forest), canlı kontrolcüde ölçüldü:

| Ölçüt | Hedef | Ana matris (52 saldırı) | Bağımsız sınav (12 saldırı) |
|---|---|---|---|
| F1 | ≥ 0,75 | 1,00 | 0,50 |
| Saldırı başı → DROP, en uzun | < 10 s | 7,3 s | 7,1 s |
| Engellenen saldırı | - | 52/52 | 12/12 |

Sınavda modelin eğitimde görmediği ayarlar kullanıldı. **Bilinen sınır:** ses görüşmesine benzeyen sürekli meşru UDP akışları da engelleniyor; sınavdaki düşük F1'in nedeni budur.

![Dedektörlere göre engellenen saldırılar](experiments/results/h9/fig_detection.png)

Bütün ölçümler, grafikler ve sınırlar: [docs/h9_sonuclari.md](docs/h9_sonuclari.md). Rapor taslağı: [docs/rapor/rapor.pdf](docs/rapor/rapor.pdf)

## Mimari

```mermaid
flowchart TB
  subgraph net["Mininet: 4 OVS anahtarlayıcı, 9 host"]
    A["Saldırganlar<br/>h6, h9"] --> E["Kenar anahtarlayıcılar<br/>s3, s4"]
    L["Meşru istemciler<br/>h4, h5, h7, h8"] --> E
    E --> C["Çekirdek<br/>s1"] --> S["Sunucu tarafı<br/>s2"]
    S --> V["Kurban h1, sunucu h2,<br/>istemci h3"]
  end
  subgraph ctl["Ryu kontrolcüsü"]
    T["İstatistik toplama<br/>stats_collector.py"] --> F["18 öznitelik<br/>features.py"]
    F --> D["Dedektör: ML veya eşik<br/>detectors.py"]
    D --> O["Onay: 30 s içinde 2 tespit<br/>ips_core.py"]
  end
  E -- "FlowStats (3 s), FlowRemoved, PacketIn" --> T
  O -- "DROP: kaynak, hedef, protokol" --> E
```

- Akış tablosu 1000 kuralla (`flow_limit`), kontrol kanalı saniyede 100 PacketIn ile sınırlıdır. Bu ayarlar donanım anahtarlayıcısının sınırlarını taklit eder.
- DROP kuralı 60 s sürer; saldırı devam ediyorsa yenilenir.
- Saldırılar: TCP SYN darbesi, akış tablosu şişirme, yavaş UDP, düşük oranlı ICMP ve kontrol amaçlı volumetrik UDP.

## Kurulum

Ubuntu 26.04 gerekir; Mininet, Windows veya macOS'ta doğrudan çalışmaz.

```bash
git clone https://github.com/baran-kurtulus/Low_Rate_DDOS_Detect.git
cd Low_Rate_DDOS_Detect
bash env/setup.sh
```

Sanal makine, sudo izni ve sorun giderme: [docs/ortam_kurulumu.md](docs/ortam_kurulumu.md)

## Demo

Tablo şişirme saldırısını başlatır, model v2 ile tespit edip engeller (yaklaşık 5 dakika). Kontrolcüyü ve topolojiyi kendisi açıp kapatır. Başlangıçta `mn -c` çalıştırdığı için açık Mininet ve Ryu oturumlarını sonlandırır.

```bash
python3 experiments/h9.py --detectors ml-v2 --repeats 1 --only '^table-flood test r1$' --out data/raw/demo
.venv/bin/python experiments/mitigation_report.py data/raw/demo/h9_*
```

İkinci komut saldırı başına engellenme durumunu, gecikmeyi ve varsa yanlış engelleri yazar. Diğer senaryolar için `--only` yerine örneğin `'^slow-udp test r1$'` verin; tam liste `--dry-run` ile görülür.

## Testler

```bash
.venv/bin/python -m unittest discover -s tests
```

## Depo yapısı

| Klasör | İçerik |
|---|---|
| `topology/` | Mininet topolojisi, host rolleri, OVS sınırları |
| `traffic/` | Meşru trafik ve saldırı üreticileri |
| `controller/` | Ryu uygulamaları, öznitelikler, dedektörler, engelleme |
| `ml/` | Veri hazırlama, eğitim, InSDN deneyi, model v2 |
| `experiments/` | Deney koşucuları, özetler, grafikler ve sonuçlar |
| `data/sample/` | Veri setinden küçük bir örnek |
| `docs/` | Kurulum, sonuçlar ve deney belgeleri |

Tasarım kararları ve gerekçeleri: [PROJE_PLANI.md](PROJE_PLANI.md)
