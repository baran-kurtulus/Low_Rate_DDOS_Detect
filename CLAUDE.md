# CLAUDE.md

Bu dosya, bu depoda çalışan Claude Code oturumları için proje bağlamını ve kurallarını içerir.

## Proje

SDN'de OpenFlow akış istatistikleri ve hafif makine öğrenmesi ile düşük oranlı DDoS (TCP SYN/ACK darbesi, yavaş UDP, düşük oranlı ICMP, akış tablosu şişirme) saldırılarının gerçek zamanlı tespiti ve yalnızca saldırgan akışın engellenmesi.

- Ders: Bilgisayar Ağları dönem projesi, 3 kişilik ekip
- Ayrıntılı yol haritası: [PROJE_PLANI.md](PROJE_PLANI.md). Hangi haftada ne yapılacağını oradan kontrol et.
- Öneri formu: `502631003_502631010_502631022.docx`. İlk sunum: `ilk_sunum_sdn_lowrate_ddos.pdf`

Başarı ölçütleri: düşük oranlı saldırıda F1 ≥ %75, mitigation latency (saldırı başlangıcı → DROP kuralı) < 10 s, engelleme sonrası meşru trafiğin bant genişliği ve RTT'sinin normale dönmesi.

Kapsam dışı: derin paket incelemesi (DPI), çoklu kontrolcü, fiziksel anahtarlayıcı.

## Ortam

- Çalışma ortamı **Ubuntu 22.04 sanal makinesi** (`sdn-vm`). Mac ve Windows'tan Tailscale + SSH (VS Code Remote-SSH) ile bağlanılıyor. Kurulum adımları: [docs/ortam_kurulumu.md](docs/ortam_kurulumu.md). Mininet ve OVS yalnızca bu sanal makinede çalışır; Windows veya macOS'ta Mininet komutu çalıştırmaya çalışma.
- Kontrolcü: **KARAR VERİLMEDİ: Ryu (Python 3.8 + `eventlet==0.30.2`) veya os-ken (Python 3.10+)**. Karar verilince burayı güncelle. Kod tabanı yalnızca birini hedefler; ikisini karıştırma.
- OpenFlow sürümü 1.3. Anahtarlayıcılar `--switch ovsk,protocols=OpenFlow13 --controller=remote,ip=127.0.0.1,port=6653` ile başlatılır.
- Python bağımlılıkları `env/requirements.txt` içinde; yeni paket eklersen oraya da yaz.

### Root yetkisi

`mn`, `ovs-vsctl`, `ovs-ofctl` ve `hping3` root ister. Bunlar için `/etc/sudoers.d/mininet` altında şifresiz sudo tanımlı (tanımlı değilse komutu kullanıcıya bırak). Hiçbir zaman şifre girmeye veya sudoers'ı genişletmeye çalışma.

### Sık kullanılan komutlar

```bash
sudo mn -c                                   # çöken Mininet oturumundan sonra temizlik (her deneyden önce de çalıştır)
sudo mn --test pingall --switch ovsk,protocols=OpenFlow13
sudo ovs-ofctl -O OpenFlow13 dump-flows s1   # anahtarlayıcı kurallarını görme
ryu-manager controller/sdn_ips_controller.py # (os-ken seçilirse: osken-manager)
```

## Depo yapısı

```
env/         kurulum betikleri, Dockerfile, requirements.txt
topology/    Mininet topolojisi
traffic/     meşru trafik ve saldırı üreticileri, senaryolar
controller/  Ryu uygulamaları (anahtarlama, istatistik, öznitelik, IPS)
ml/          ön işleme, eğitim, notebook'lar, modeller
data/        raw/ ve processed/ (Git'e girmez)
experiments/ deney koşucusu ve sonuçlar
docs/        rapor, sunum, diyagramlar
```

## Kurallar

### Telemetri ve öznitelikler
- Öznitelik hesabının tek kaynağı `controller/features.py`. Eğitim kodu ve canlı kontrolcü aynı fonksiyonları çağırır; öznitelik mantığını başka bir yerde yeniden yazma.
- Kurallar IPv4 için `ipv4_src, ipv4_dst, ip_proto` (+ L4 portları) ile yazılır; MAC bazlı L2 kuralı akış istatistiği için yetersizdir.
- Normal kurallara `OFPFF_SEND_FLOW_REM` bayrağı konur ve `EventOFPFlowRemoved` işlenir; kısa ömürlü saldırı akışları aksi hâlde istatistiğe hiç girmez.
- Hızlar iki okuma arasındaki farktan hesaplanır (Δpaket / ΔT). İlk okuma ve `packet_count = 0` durumunda sıfıra bölme olmamalı.

### Makine öğrenmesi
- IP adresi, port ve zaman damgası model girdisi olmaz; yalnızca etiketleme ve analizde kullanılır.
- Train/test ayrımı koşu (run) veya zaman bazlıdır, rastgele satır bölme yapılmaz. Çapraz doğrulamada `GroupKFold` kullanılır.
- Ana metrik F1. Her model için çıkarım süresi de raporlanır.
- Model, ölçekleyici ve öznitelik sırası tek bir `joblib` dosyasında birlikte kaydedilir.

### Önleme
- DROP kuralı akış bazlıdır: `OFPMatch(eth_type=0x0800, ipv4_src=..., ip_proto=...)`, boş eylem listesi, `priority=100`, `hard_timeout` ile. Port kapatma yapılmaz.
- Normal kuralların önceliği 1–10 aralığında kalır.
- Kurban sunucu beyaz listededir; aynı kural için tekrar FlowMod gönderilmez.

### Deneyler
- Saldırı betikleri başlangıç ve bitiş zamanını `attack_log.csv`'ye Unix zaman damgasıyla yazar; kontrolcü tespit ve kural yazma zamanlarını loglar. Etiketleme ve latency ölçümü bu iki loga dayanır, bu formatları değiştirirken iki tarafı da güncelle.
- Host rolleri (kurban, meşru istemciler, saldırganlar) `topology.py` içinde sabittir; değiştirirsen etiketleme betiğini de güncelle.
- Sonuç bildirirken ölçülen değeri ve kaç tekrardan geldiğini yaz; ölçülmemiş sonucu ölçülmüş gibi sunma.

### Git
- `main` her zaman çalışır durumda kalır. Geliştirme `feature/topology`, `feature/telemetry`, `feature/ml` gibi dallarda yapılır ve PR ile birleştirilir.
- `data/raw/`, `data/processed/`, büyük model dosyaları, `.pcap` dosyaları ve sanal ortamlar commit edilmez.
- Commit mesajları kısa ve Türkçe olabilir; ne değiştiğini söylemeli.

### Dil
- Belgeler, rapor ve commit mesajları Türkçe. Kod tanımlayıcıları (değişken, fonksiyon, dosya adları) İngilizce.
