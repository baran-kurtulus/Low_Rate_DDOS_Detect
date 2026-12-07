# Geliştirme Ortamı Kurulumu

Mininet ve Open vSwitch Linux çekirdeği gerektirir; Windows'ta da macOS'ta da doğrudan çalışmaz. Bu yüzden projede herkes **Ubuntu 26.04 LTS sanal makinesi** kullanır ve ona kendi bilgisayarından SSH ile bağlanır.

Bu rehber, sanal makinenin her zaman açık duran bir **Windows masaüstünde** (Hyper-V ile) çalıştığı ve hem o masaüstünden hem de başka bir bilgisayardan (ör. Mac dizüstü) bağlanıldığı kurulumu anlatır. Ana bilgisayarı Mac olanlar için bkz. [Ek: Ana makine Mac ise](#ek-ana-makine-mac-ise).

```
Dizüstü (Mac/Win) ─┐
                   ├── Tailscale (özel ağ) ──► Windows masaüstü ─► Hyper-V ─► Ubuntu 26.04 (sdn-vm)
Masaüstü (Win) ────┘                                                         Mininet, OVS, Ryu, Claude Code, proje deposu
```

Aşağıda `kullanici` yazan her yere Ubuntu'da oluşturduğunuz kullanıcı adını yazın.

**Genel akış:** Sanal makineyi kurun (Adım 1–4) → Windows masaüstünden yerel ağ üzerinden ilk SSH bağlantısını yapın (Adım 5) → paketleri ve Tailscale'i bu bağlantı üzerinden kurun (Adım 6–7) → anahtar ve VS Code ayarlarını yapın (Adım 8–9) → depoyu ve Python ortamını hazırlayın (Adım 10–11) → test edin (Adım 13).

## Komutlar nerede çalıştırılır

Her komut bloğunun üstünde **Nerede:** satırı var. Kullanılan ortamlar ve nasıl tanınacakları:

| Etiket | Nasıl açılır | Satır başında ne görünür |
|---|---|---|
| **Windows PowerShell (yönetici)** | Başlat → "PowerShell" yazın → sağ tık → **Yönetici olarak çalıştır** | `PS C:\WINDOWS\system32>` |
| **Windows PowerShell (normal)** | Başlat → "PowerShell" yazın → normal açın | `PS C:\Users\...>` |
| **Mac Terminal** | Spotlight (Cmd+Boşluk) → "Terminal" | `...@MacBook ~ %` |
| **Sanal makine penceresi** | Hyper-V'nin `sdn-vm` ekranı (`vmconnect`); yalnızca Adım 4–5'te | `kullanici@sdn-vm:~$` (kopyala-yapıştır çalışmaz) |
| **Sanal makine (SSH)** | Windows PowerShell veya Mac Terminal'de `ssh sdn` (Adım 8'den önce `ssh kullanici@...`) ya da VS Code'da Remote-SSH ile açılan terminal | `kullanici@sdn-vm:~$` |
| **Mininet istemi** | Sanal makinede `sudo mn ...` çalıştırınca açılır | `mininet>` |

Bir komutu yanlış yerde çalıştırırsanız genellikle "command not found" / "is not recognized" hatası alırsınız; satır başına bakıp doğru ortamda olduğunuzu kontrol edin.

---

## Adım 1 — Hyper-V'yi açın

Hyper-V, Windows 10/11 **Pro, Enterprise veya Education** sürümlerinde vardır. Home sürümünde yoktur; o durumda VirtualBox kullanın.

**Nerede:** Windows PowerShell (yönetici)
```powershell
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All
```

Bilgisayarı yeniden başlatın. Hata alırsanız BIOS'ta sanallaştırmanın (Intel VT-x / AMD-V, AMD kartlarda "SVM") açık olduğunu kontrol edin.

## Adım 2 — Ubuntu Server ISO dosyasını indirin

**Nerede:** Windows'ta tarayıcı

ubuntu.com/download/server adresinden **Ubuntu Server 26.04 LTS** sürümünü indirin (dosya adı `ubuntu-26.04.x-live-server-amd64.iso` biçimindedir). Masaüstü sürümü değil, Server sürümü olmalı. Projedeki komutlar 26.04 üzerinde denendi (Mininet 2.3.0, Open vSwitch 3.7.1, sistem Python'u 3.14); ekipteki herkes aynı sürümü kurmalı ki ortamlar aynı olsun.

## Adım 3 — Sanal makineyi oluşturun

`$iso` satırını kendi dosya adınıza göre düzeltin.

**Nerede:** Windows PowerShell (yönetici)
```powershell
$iso = "$env:USERPROFILE\Downloads\ubuntu-26.04.1-live-server-amd64.iso"
New-Item -ItemType Directory -Force C:\HyperV | Out-Null
New-VM -Name sdn-vm -Generation 2 -MemoryStartupBytes 4GB -NewVHDPath C:\HyperV\sdn-vm.vhdx -NewVHDSizeBytes 40GB -SwitchName "Default Switch"
Set-VMProcessor sdn-vm -Count 2
Set-VMMemory sdn-vm -DynamicMemoryEnabled $false
Set-VMFirmware sdn-vm -SecureBootTemplate MicrosoftUEFICertificateAuthority
Add-VMDvdDrive sdn-vm -Path $iso
Set-VMFirmware sdn-vm -FirstBootDevice (Get-VMDvdDrive sdn-vm)
Set-VM sdn-vm -AutomaticStartAction Start -AutomaticStopAction ShutDown
Start-VM sdn-vm
vmconnect localhost sdn-vm
```

Bu komutlar ne yapıyor:
- 2 çekirdek, 4 GB RAM ve 40 GB disk ayırır. RAM bolsa 6–8 GB verin.
- Sanal makineyi Hyper-V'nin hazır "Default Switch" ağına bağlar; sanal makine bu ağ üzerinden internete çıkar ve Windows masaüstü ona doğrudan ulaşabilir.
- Secure Boot ayarını Ubuntu'nun açılabileceği şablona çevirir.
- Windows açıldığında sanal makineyi otomatik başlatır.
- Son satır, sanal makinenin ekranını gösteren pencereyi açar (Türkçe Windows'ta başlığı **"Sanal Makine Bağlantısı"**). Bu rehberde "sanal makine penceresi" bu penceredir. Kapatırsanız aynı komutla ya da **Hyper-V Yöneticisi** → `sdn-vm` → sağ tık → **Bağlan** ile tekrar açabilirsiniz.

## Adım 4 — Ubuntu'yu kurun

**Nerede:** Sanal makine penceresi (kurulum ekranları)

Çoğu ekranda varsayılan yeterli; şunlara dikkat edin:
- **Dil:** English (hata mesajlarını aramak kolaylaşır). Klavye düzeni Turkish olabilir.
- **Kurulum türü:** Ubuntu Server (minimized değil).
- **Depolama (Storage configuration):** Varsayılan "Use an entire disk" + LVM kalabilir, ama Ubuntu bu ekranda diskin yalnızca yarısını kök bölüme ayırır. Özet ekranında `ubuntu-lv` satırını seçip **Edit** ile boyutu en büyük değere çıkarın. Atlarsanız Adım 6'daki komutla sonradan da düzeltilebilir.
- **Profil:** Kullanıcı adı ve şifre belirleyin. **Sunucu adı (server's name): `sdn-vm`**
- **SSH Setup:** **"Install OpenSSH server" kutusunu mutlaka işaretleyin.** "Import SSH identity" seçeneğini boş bırakın.
- **Featured server snaps:** Hiçbirini seçmeyin.

Kurulum bitince "Reboot Now" deyin. "Please remove the installation medium" mesajı çıkarsa Enter'a basın.

Ubuntu açıldıktan sonra ISO'nun çıkarıldığından emin olun ve sanal makinenin bundan sonra doğrudan diskten açılmasını sağlayın. Önce durumu görün:

**Nerede:** Windows PowerShell (yönetici)
```powershell
Get-VMDvdDrive sdn-vm
```

`Path` sütunu boşsa ISO zaten çıkarılmış demektir (kurulum yeniden başlatırken çoğu zaman kendisi çıkarır). Doluysa çıkarın:

**Nerede:** Windows PowerShell (yönetici)
```powershell
Set-VMDvdDrive -VMName sdn-vm -Path $null
```

Son olarak ilk açılış aygıtını sabit diske çevirin:

**Nerede:** Windows PowerShell (yönetici)
```powershell
Set-VMFirmware sdn-vm -FirstBootDevice (Get-VMHardDiskDrive sdn-vm)
```

Not: `Remove-VMDvdDrive` ile sürücünün kendisini kaldırmaya çalışmayın; ISO çıkarılmışsa ve sanal makine açıksa "aygıtı bulunamadığından kaldırılamıyor" hatası verir. Boş bir DVD sürücüsünün durması zararsızdır.

## Adım 5 — İlk SSH bağlantısı (Windows masaüstünden)

Sanal makine penceresinde kopyala-yapıştır çalışmaz; uzun komutları ve bağlantıları elle yazmak zorunda kalırsınız. Bu yüzden ilk iş, Windows masaüstünden sanal makineye yerel ağ üzerinden SSH ile bağlanmaktır.

1. Sanal makine penceresinde `sdn-vm login:` satırına kullanıcı adınızı, ardından şifrenizi yazın (şifre yazılırken ekranda görünmez, bu normal). Sonra IP adresini öğrenin:

   **Nerede:** Sanal makine penceresi
   ```bash
   ip -4 addr show eth0
   ```
   `inet 172.x.x.x/20` biçimindeki adresi not edin.
2. Bağlanın (adresi kendi gördüğünüzle değiştirin):

   **Nerede:** Windows PowerShell (normal)
   ```powershell
   ssh kullanici@172.x.x.x
   ```
   İlk bağlantıda "Are you sure you want to continue connecting" sorusuna `yes` yazın, ardından Ubuntu şifrenizi girin. Satır başı `kullanici@sdn-vm:~$` olduysa artık sanal makinedesiniz.

Bu adres yalnızca Windows masaüstünden çalışır ve sanal makine yeniden başlayınca değişebilir; sadece kurulum için kullanılır. Kalıcı bağlantıyı Adım 7'de Tailscale sağlar. Sanal makine penceresini kapatabilirsiniz; Adım 6 ve 7'yi bu SSH oturumunda yapın.

## Adım 6 — Sanal makineyi hazırlayın

**Nerede:** Sanal makine (SSH)
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y mininet openvswitch-switch hping3 iperf3 tshark git python3-pip python3-venv python3-scapy curl
```

Kurulum sırasında çıkabilecek ekranlar:
- `apt upgrade` sırasında mor bir "Which services should be restarted?" ekranı çıkabilir; Enter ile varsayılanı onaylayın.
- "Start Iperf3 as a daemon automatically?" sorusuna **No** deyin. iperf3 sunucusu deneylerde Mininet'teki kurban hostta elle başlatılacak; sanal makinede sürekli çalışan bir iperf3 servisine gerek yok.
- "Should non-superusers be able to capture packets?" sorusuna **Yes** deyin.

`tshark`'ı `sudo` olmadan kullanabilmek için kullanıcınızı `wireshark` grubuna ekleyin:

**Nerede:** Sanal makine (SSH)
```bash
sudo usermod -aG wireshark $USER
exit
```

Grup değişikliği yeni oturumda geçerli olur; `exit` sizi Windows PowerShell'e döndürür. Adım 5'teki `ssh kullanici@172.x.x.x` komutuyla tekrar bağlanın.

**`openvswitch-testcontroller` paketini kurmayın.** Bu paket arka planda 6653 numaralı portu tutan bir kontrolcü servisi başlatır ve Ryu ile çakışır. Bir şekilde kurulduysa:

**Nerede:** Sanal makine (SSH)
```bash
sudo systemctl disable --now openvswitch-testcontroller
```

Adım 4'te disk boyutunu büyütmediyseniz şimdi büyütün ve kontrol edin (`/` satırında yaklaşık 38 GB görünmeli):

**Nerede:** Sanal makine (SSH)
```bash
sudo lvextend -r -l +100%FREE /dev/ubuntu-vg/ubuntu-lv
df -h /
```

## Adım 7 — Tailscale ile özel ağ

Tailscale, yalnızca kendi hesabınıza giriş yapmış cihazlardan oluşan özel bir ağ kurar. Evde de dışarıda da aynı adla bağlanırsınız; modem ayarı gerekmez. Ağa başkası giremez.

1. **Nerede:** Windows'ta tarayıcı. tailscale.com üzerinden ücretsiz hesap açın (GitHub veya Google hesabıyla girilebilir).
2. Sanal makineye Tailscale'i kurun. Bu adım şart: Windows'a kurulan Tailscale uygulaması sanal makinedekinin yerini tutmaz.

   **Nerede:** Sanal makine (SSH)
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   ```
   Ekranda çıkan bağlantıyı kopyalayıp Windows'taki tarayıcıda açın ve onaylayın.
3. **Nerede:** Windows masaüstü ve Mac. Bağlanacağınız her bilgisayara Tailscale uygulamasını kurun ve **aynı hesapla** giriş yapın. İsterseniz bu iki bilgisayarda uygulamanın **Preferences** menüsünden **Allow incoming connections** işaretini kaldırın; onlara bağlanılmasına gerek yok. Bu ayarı sanal makinede kapatmayın.
4. **Nerede:** Tarayıcıda Tailscale yönetim paneli (login.tailscale.com/admin/machines):
   - Sanal makinenin adının `sdn-vm` olduğunu kontrol edin. Ad başka çıktıysa (ör. `sdn-vm-1`) aşağıdaki komutlarda o adı kullanın.
   - **DNS** sekmesinde **MagicDNS**'in açık olduğunu kontrol edin. `sdn-vm` adıyla bağlanmayı bu sağlar.
   - `sdn-vm` satırındaki **⋯** menüsünden **Disable key expiry** seçin. Seçmezseniz cihaz anahtarı birkaç ay sonra sona erer ve sanal makineye uzaktan bağlantı kesilir.
5. Önce `exit` ile Adım 5'teki SSH oturumundan çıkın, sonra Tailscale üzerinden test edin:

   **Nerede:** Windows PowerShell (normal) ve Mac Terminal (ikisinde de ayrı ayrı)
   ```bash
   ssh kullanici@sdn-vm
   ```
   Her bilgisayarda ilk bağlantıda `yes` yazmanız gerekir. Bu aşamada şifre sorması normal. Test edince `exit` ile çıkın.

## Adım 8 — Şifresiz SSH girişi

Bağlanacağınız her bilgisayarda bir kez yapılır.

### Windows'ta

Anahtar oluşturun. Sorulara Enter ile geçebilirsiniz. "already exists. Overwrite?" diye sorarsa **n** (No) deyin ve mevcut anahtarı kullanın; üzerine yazmak, o anahtarı kullanan başka yerleri (ör. GitHub) bozar.

**Nerede:** Windows PowerShell (normal)
```powershell
ssh-keygen -t ed25519
```

Anahtarı sanal makineye kopyalayın. Son kez Ubuntu şifrenizi sorar; komut işini yapıp bağlantıyı kendiliğinden kapatır, bu normal:

**Nerede:** Windows PowerShell (normal)
```powershell
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh kullanici@sdn-vm "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

SSH ayar dosyasını oluşturun (dosya zaten varsa bir şey yapmaz) ve Not Defteri'nde açın:

**Nerede:** Windows PowerShell (normal)
```powershell
if (-not (Test-Path $env:USERPROFILE\.ssh\config)) { New-Item -ItemType File $env:USERPROFILE\.ssh\config }
```

**Nerede:** Windows PowerShell (normal)
```powershell
notepad $env:USERPROFILE\.ssh\config
```

### Mac'te

"Overwrite?" sorusuna yine **n** deyin.

**Nerede:** Mac Terminal
```bash
ssh-keygen -t ed25519
ssh-copy-id kullanici@sdn-vm
touch ~/.ssh/config && open -e ~/.ssh/config
```

### Her iki bilgisayarda

**Nerede:** Açılan `config` dosyası (Windows'ta Not Defteri, Mac'te TextEdit)

Şu bloğu ekleyip kaydedin. Dosyada başka satırlar varsa silmeyin, bloğu en alta ekleyin:

```
Host sdn
    HostName sdn-vm
    User kullanici
```

Test edin. Şifre sormadan `kullanici@sdn-vm:~$` satırını görmelisiniz; `exit` ile çıkın:

**Nerede:** Windows PowerShell (normal) ve Mac Terminal
```bash
ssh sdn
```

Ayrıca anahtarınızın bir parolası (passphrase) varsa `Enter passphrase for key` diye sorar; bu Ubuntu şifresi değil, anahtarı oluştururken belirlenen paroladır.

## Adım 9 — VS Code Remote-SSH

**Nerede:** Windows'ta ve Mac'te VS Code

1. VS Code'a **Remote - SSH** eklentisini (Microsoft) kurun.
2. `Ctrl+Shift+P` (Mac'te `Cmd+Shift+P`) → **Remote-SSH: Connect to Host** → `sdn`.
3. Uzak makinenin işletim sistemi sorulursa **Linux** seçin. İlk bağlantıda VS Code kendi sunucu parçasını sanal makineye kurar; bir dakika sürebilir.
4. Sol alt köşede **SSH: sdn** yazısı görünüyorsa bağlısınız. Bu penceredeki terminal (**Terminal → New Terminal**) ve dosyalar sanal makinededir. Bu rehberde "Sanal makine (SSH)" etiketli komutları bu terminalde de çalıştırabilirsiniz.

Python eklentisini bu uzak pencerede kurun; uzak pencerede kurulan eklentiler sanal makinede çalışır.

## Adım 10 — GitHub ve depo

Sanal makinede Git'i ayarlayın ve GitHub için bir SSH anahtarı oluşturun. "Overwrite?" diye sorarsa **n** deyin ve mevcut anahtarı kullanın.

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
git config --global user.name "GITHUB_KULLANICI_ADINIZ"
git config --global user.email "GITHUB_EPOSTANIZ"
git config --global core.autocrlf input
ssh-keygen -t ed25519 -C "sdn-vm"
cat ~/.ssh/id_ed25519.pub
```

**Nerede:** Tarayıcıda GitHub. Çıkan satırı GitHub → Settings → SSH and GPG keys → **New SSH key** sayfasına ekleyin.

Bağlantıyı test edin (ilk seferde `yes` yazın; "Hi kullanıcı-adınız!" mesajı görünmeli):

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
ssh -T git@github.com
```

Depoyu klonlayın:

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
git clone git@github.com:baran-kurtulus/Low_Rate_DDOS_Detect.git ~/Low_Rate_DDOS_Detect
```

Ekip arkadaşlarının depoya push edebilmesi için depo sahibinin onları GitHub'da depo ayarları → **Collaborators** bölümünden eklemesi gerekir.

**Nerede:** VS Code (Remote-SSH penceresi). **File → Open Folder** ile `~/Low_Rate_DDOS_Detect` klasörünü açın. Geliştirmeyi yalnızca bu kopyada yapın; ana bilgisayarda ayrı bir kopyada çalışmak iki kopyanın birbirinden ayrılmasına yol açar.

## Adım 11 — Python 3.9 sanal ortamı (Ryu ve ML)

Kontrolcü (Ryu) ve makine öğrenmesi kodu depo kökündeki `.venv` ortamında, **Python 3.9** ile çalışır. Ryu artık güncellenmiyor ve yeni Python sürümleriyle sorun çıkarabiliyor; bu yüzden Ryu ile en çok denenmiş sürümlerden biri olan Python 3.9 ayrıca kurulur. Mininet topolojisi ve saldırı betikleri ise `sudo` ile sistemin kendi Python'unda çalışır; onlar için Adım 6'daki apt paketleri yeterli.

Bu adımdaki tüm komutlar sanal makinede çalışır.

**1. Python 3.9'u kurun** (deadsnakes PPA'sından):

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
sudo add-apt-repository -y ppa:deadsnakes/ppa
sudo apt install -y python3.9 python3.9-venv python3.9-dev
python3.9 --version
```

`python3.9` paketi bulunamazsa yedek yol olarak `uv` ile kurun ve 2. adımda `python3.9 -m venv .venv` yerine `uv venv --python 3.9 --seed .venv` kullanın:

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc
uv python install 3.9
```

**2. Sanal ortamı oluşturun:**

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
cd ~/Low_Rate_DDOS_Detect
python3.9 -m venv .venv
source .venv/bin/activate
python --version
```

Son komut `Python 3.9.x` göstermeli. Sanal ortam etkinken satır başında `(.venv)` görünür.

**3. Paketleri kurun.** `env/requirements.txt` depoda varsa (2. haftadan sonra) yalnızca şunu çalıştırın:

**Nerede:** Sanal makine, `.venv` etkin (satır başında `(.venv)`)
```bash
pip install --upgrade pip wheel pbr "setuptools==67.6.1"
pip install --no-build-isolation -r env/requirements.txt
```

Henüz yoksa (ilk kurulum) paketleri tek tek kurun:

**Nerede:** Sanal makine, `.venv` etkin (satır başında `(.venv)`)
```bash
pip install --upgrade pip wheel pbr "setuptools==67.6.1"
pip install --no-build-isolation ryu==4.34 eventlet==0.30.2
pip install scikit-learn xgboost pandas numpy matplotlib seaborn joblib psutil jupyter
```

Kurulumu doğrulayın; `ryu-manager 4.34` görmelisiniz:

**Nerede:** Sanal makine, `.venv` etkin (satır başında `(.venv)`)
```bash
ryu-manager --version
```

Neden bu sürümler:
- Yeni `setuptools` sürümleri Ryu'nun kurulum betiğini bozar. `--no-build-isolation`, pip'in kurulum sırasında yine de en yeni setuptools'u indirmesini engeller.
- `--no-build-isolation` kullanınca pip, Ryu'nun kurulum sırasında ihtiyaç duyduğu `pbr` paketini de kendisi indirmez; bu yüzden `pbr` önceden kurulur. Kurulmazsa Ryu ve eventlet sessizce kurulmadan kalır ve `ryu-manager: command not found` hatası alınır.
- Yeni `eventlet` sürümleri Ryu'yu çalışma anında bozar; `0.30.2` sabit kalmalı.
- ML kütüphanelerinde pip, Python 3.9'u destekleyen en yeni sürümleri kendisi seçer.

İlk kurulumu yapan kişi, Adım 13'teki test başarılı olduktan sonra çalışan sürüm setini kaydedip depoya eklemeli; ekipteki herkes bu dosyayla kurar:

**Nerede:** Sanal makine, `.venv` etkin, depo klasöründe
```bash
mkdir -p env
pip freeze > env/requirements.txt
head -20 env/requirements.txt
git add env/requirements.txt
git commit -m "Çalışan Ryu ve ML sürüm seti eklendi"
git push
```

`head` çıktısında `ryu==4.34` ve `eventlet==0.30.2` satırlarını görmelisiniz.

**Nerede:** VS Code (Remote-SSH penceresi). `Ctrl+Shift+P` → **Python: Select Interpreter** → `.venv` seçin ki editör ve terminal bu ortamı kullansın. `source .venv/bin/activate` her yeni terminalde gereklidir; VS Code yorumlayıcıyı seçtiyseniz bunu kendisi yapar.

## Adım 12 — Sudo izni, Claude Code ve güç ayarı

### Sudo izni

Mininet ve OVS komutları root ister. Sık kullanılanlar için şifre sorulmasın. Önce komutların yerini görün, sonra izin dosyasını açın:

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
which mn ovs-vsctl ovs-ofctl hping3
sudo visudo -f /etc/sudoers.d/mininet
```

**Nerede:** Sanal makinede açılan düzenleyici (nano). Şu satırı yazın; yollar `which` çıktısından farklıysa düzeltin. Kaydetmek için Ctrl+O, Enter; çıkmak için Ctrl+X:

```
kullanici ALL=(root) NOPASSWD: /usr/bin/mn, /usr/bin/ovs-vsctl, /usr/bin/ovs-ofctl, /usr/sbin/hping3
```

Not: Projede yazılacak `topology.py` ve deney betikleri `sudo python3 ...` ile çalışacak. Bu liste onları kapsamaz; o komutlar şifre sorar. `python3`'ü listeye eklemek pratikte şifresiz tam root yetkisi vermek demektir. Sanal makine yalnızca bu proje için kullanıldığından bu kabul edilebilir bir tercih, ama bilerek yapın.

### Claude Code (isteğe bağlı)

Claude Code sanal makineye kurulur, Windows'a değil. Windows PowerShell'de `claude` yazarsanız "is not recognized" hatası alırsınız.

**Nerede:** Sanal makine (SSH veya VS Code uzak terminali)
```bash
curl -fsSL https://claude.ai/install.sh | bash
source ~/.bashrc
cd ~/Low_Rate_DDOS_Detect && claude
```

İlk açılışta bir giriş bağlantısı verir; onu tarayıcınızda açıp onaylayın. `claude` hâlâ "command not found" derse `exit` ile çıkıp tekrar bağlanın. Claude, depodaki `CLAUDE.md` dosyasını otomatik okur.

### Windows masaüstünün uyumaması

**Nerede:** Windows PowerShell (yönetici)
```powershell
powercfg /change standby-timeout-ac 0
```

**Nerede:** Windows PowerShell (yönetici)
```powershell
powercfg /change hibernate-timeout-ac 0
```

Ekranın kapanması sorun değil; bilgisayar uykuya geçmemeli. Windows'ta oturum açılmasa da sanal makine çalışır. Windows güncelleme sonrası yeniden başlarsa sanal makine kendiliğinden açılır; yalnızca elektrik kesintisinden sonra masaüstünü elle açmak gerekir.

## Adım 13 — Son kontrol

VS Code'da (Remote-SSH penceresi) iki terminal açın: **Terminal → New Terminal** iki kez.

**Sıra önemli:** `sudo mn -c` yalnızca Mininet'i temizlemez, açık olan `ryu-manager` sürecini de kapatır ("Terminated"). Bu yüzden temizliği her zaman Ryu'yu başlatmadan **önce** yapın.

Önce temizlik:

**Nerede:** Sanal makine, 2. terminal
```bash
sudo mn -c
```

Sonra birinci terminalde Ryu'nun örnek anahtarlama uygulamasını başlatın:

**Nerede:** Sanal makine, 1. terminal
```bash
cd ~/Low_Rate_DDOS_Detect && source .venv/bin/activate
ryu-manager ryu.app.simple_switch_13
```

Hata vermeden "loading app ryu.app.simple_switch_13" ve "instantiating app" satırlarını gösterip beklemeye geçmeli. Bu terminali açık bırakın.

En son ikinci terminalde Mininet'i bu kontrolcüye bağlayın:

**Nerede:** Sanal makine, 2. terminal
```bash
sudo mn --topo tree,depth=2,fanout=3 --controller=remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13
```

Satır başı `mininet>` olunca bağlantıyı test edin:

**Nerede:** Mininet istemi (2. terminal, `mininet>`)
```
pingall
```

`Results: 0% dropped` görüyorsanız ortam hazır. İlk denemede birkaç kayıp normal olabilir (anahtarlayıcılar adresleri o sırada öğreniyor); `pingall`'ı bir kez daha çalıştırın, ikincide kayıp olmamalı.

Kapatmak için:

**Nerede:** Mininet istemi (2. terminal, `mininet>`)
```
exit
```

**Nerede:** Sanal makine, 2. terminal
```bash
sudo mn -c
```

Bu temizlik 1. terminaldeki Ryu'yu da kapatır; orada "Terminated" görmeniz normaldir. Kapanmadıysa **Ctrl+C** ile durdurun.

Not: `sudo mn --test pingall` gibi kontrolcü belirtmeyen komutlar Mininet'in varsayılan kontrolcüsünü (`ovs-testcontroller`) arar; bu paket bilerek kurulmadığı için hata verir. Testleri her zaman Ryu ile yapın.

---

## Sanal makineyi kapatma ve açma

Boşta duran sanal makine işlemciyi neredeyse hiç kullanmaz; asıl tüketim ayrılan RAM'dir (4 GB). Masaüstünde 16 GB veya daha fazla RAM varsa, oyun gibi ağır işler sırasında bile açık bırakmak çoğu zaman fark yaratmaz. Kapatmak gerekirse:

**Askıya alma (önerilen).** Sanal makinenin o anki hâli diske kaydedilir, RAM ve işlemci boşalır. Geri açınca kaldığı yerden devam eder; açık terminaller ve süreçler yerinde durur.

**Nerede:** Windows PowerShell (yönetici)
```powershell
Save-VM sdn-vm
```

**Nerede:** Windows PowerShell (yönetici)
```powershell
Start-VM sdn-vm
```

**Tamamen kapatma.** Ubuntu düzgün şekilde kapanır; geri açılış 20–30 saniye sürer. Açmak için yine `Start-VM sdn-vm`.

**Nerede:** Windows PowerShell (yönetici)
```powershell
Stop-VM sdn-vm
```

Durumu görmek için `Get-VM sdn-vm` (yine Windows PowerShell). Aynı işlemler **Hyper-V Yöneticisi**'nde `sdn-vm`'e sağ tıklayıp **Kaydet**, **Kapat** veya **Başlat** ile de yapılabilir.

### Kolaylaştırmak için

- **Yönetici yetkisi olmadan çalıştırmak:** Kendinizi bir kez Hyper-V yöneticileri grubuna ekleyin, sonra Windows oturumunu kapatıp açın. Bundan sonra yukarıdaki komutlar normal PowerShell'de de çalışır.

  **Nerede:** Windows PowerShell (yönetici)
  ```powershell
  Add-LocalGroupMember -SID "S-1-5-32-578" -Member $env:USERNAME
  ```
  Grubu adıyla değil kimliğiyle (SID) çağırıyoruz, çünkü grup adı Windows'un diline göre değişir (Türkçe Windows'ta "Hyper-V Yöneticileri"); `-Group "Hyper-V Administrators"` Türkçe Windows'ta "Group was not found" hatası verir.
- **Masaüstü kısayolu:** Windows masaüstünde sağ tık → **Yeni → Kısayol**. "VM Kaydet" ve "VM Başlat" adıyla iki kısayol oluşturup konum olarak şunları yazın:
  ```
  powershell -NoProfile -Command "Save-VM sdn-vm"
  powershell -NoProfile -Command "Start-VM sdn-vm"
  ```
- **Otomatik başlatmayı kapatmak:** Bilgisayar açılınca sanal makinenin kendiliğinden başlamasını istemiyorsanız:

  **Nerede:** Windows PowerShell (yönetici)
  ```powershell
  Set-VM sdn-vm -AutomaticStartAction Nothing
  ```

### Dikkat edilecekler

- **Kapatmadan önce:** Çalışan bir deney varsa bitmesini bekleyin. Tamamen kapatacaksanız önce sanal makinede `sudo mn -c` çalıştırın ve değişikliklerinizi commit edip push edin. Askıya alma bunları gerektirmez, ama push edilmemiş iş başka bilgisayardan görünmez.
- **Sanal makine kapalıyken uzaktan bağlanılamaz.** VS Code "Could not establish connection" hatası verir. Dışarıdan çalışacaksanız sanal makineyi açık bırakın.
- **Hyper-V ve oyunlar:** Hyper-V açıkken Windows hafif bir sanallaştırma katmanı üzerinde çalışır. Çoğu oyunda fark hissedilmez, ama bazı hile önleme yazılımları sanallaştırma açıkken sorun çıkarabilir. Böyle bir hata alırsanız sanal makineyi kapatmak yetmez; Hyper-V'nin kendisini devre dışı bırakmak gerekir.

---

## Ek: Ana makine Mac ise

Mac'te Hyper-V yok; Adım 1–5 yerine şunu yapın.

- **Apple Silicon (M1–M4):** En kolayı Multipass.

  **Nerede:** Mac Terminal
  ```bash
  brew install --cask multipass
  multipass launch 26.04 --name sdn-vm --cpus 2 --memory 4G --disk 40G
  multipass shell sdn-vm
  ```
  Son komut sizi sanal makinenin içine götürür (satır başı `ubuntu@sdn-vm:~$`). Mininet'in hazır sanal makine imajı yalnızca x86 içindir, M serisinde açılmaz; paketleri Adım 6'daki gibi apt ile kurun. VirtualBox'ın Apple Silicon desteği zayıf olduğundan önerilmez. Arayüz istenirse UTM veya VMware Fusion ile Ubuntu Server 26.04 ARM64 kurulabilir; o durumda Adım 4'ten itibaren rehber aynen geçerlidir.
- **Intel Mac:** Multipass, VirtualBox veya VMware Fusion sorunsuz çalışır.

Multipass'e özgü farklar:
- `multipass shell sdn-vm` zaten kopyala-yapıştır destekleyen bir terminal açar; Adım 5'e gerek yoktur. Adım 6'dan devam edin (disk büyütme komutu gerekmez). Rehberdeki "Sanal makine (SSH)" etiketli komutları bu terminalde çalıştırın.
- Kullanıcı adı `ubuntu`'dur ve şifresi yoktur. Bu yüzden Adım 8'deki `ssh-copy-id` çalışmaz; anahtarı şu komutla ekleyin:

  **Nerede:** Mac Terminal (sanal makinenin dışında, satır başı `...@MacBook ~ %`)
  ```bash
  ssh-keygen -t ed25519
  multipass exec sdn-vm -- bash -c "echo '$(cat ~/.ssh/id_ed25519.pub)' >> ~/.ssh/authorized_keys"
  ```
  Başka bilgisayarlardan da bağlanılacaksa onların açık anahtarlarını aynı dosyaya ekleyin.
- Mac uykuya geçince sanal makine de durur; bu kurulum, sanal makineye yalnızca o Mac'ten bağlanılacaksa uygundur.

## Sorun giderme

| Sorun | Nerede çözülür | Çözüm |
|---|---|---|
| Sanal makine açılmıyor, "No operating system was loaded" | Windows PowerShell (yönetici) | Adım 3'teki `SecureBootTemplate` satırının çalıştığını kontrol edin. |
| `'claude' is not recognized` | — | Komut Windows PowerShell'de çalıştırılmış. Claude Code sanal makinede çalışır: önce `ssh sdn`, sonra `claude` (bkz. Adım 12). |
| Adım 5'te `ssh` zaman aşımına uğruyor | Sanal makine penceresi | Ubuntu kurulumunda OpenSSH seçilmemiş olabilir: `sudo apt install -y openssh-server` çalıştırın. IP adresini yeniden kontrol edin. |
| `ssh: Could not resolve hostname sdn-vm` | Windows / Mac'te Tailscale uygulaması; sanal makinede `tailscale status` | İki cihazda da Tailscale açık mı, aynı hesapta mı, MagicDNS açık mı kontrol edin. Sanal makinede Tailscale kurulu ve `sudo tailscale up` yapılmış olmalı. |
| `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED` | Windows PowerShell (normal) / Mac Terminal | Sanal makine yeniden kurulduysa normaldir: `ssh-keygen -R sdn-vm` ile eski kaydı silip tekrar bağlanın. |
| `ssh sdn` hâlâ şifre soruyor | Sanal makine; Windows'ta Dosya Gezgini | Sanal makinede `chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys` çalıştırın. Windows'ta `config` dosyasının adında `.txt` uzantısı olmadığını kontrol edin. |
| Disk doldu, `df -h /` yaklaşık 19 GB gösteriyor | Sanal makine | Adım 6'daki `lvextend` komutunu çalıştırın. |
| Mininet "Exception: Error creating interface pair" veya artık kalan arayüzler | Sanal makine | `sudo mn -c` çalıştırın. |
| `Cannot find required executable ovs-testcontroller` | Sanal makine | Kontrolcü belirtmeden `mn` çalıştırılmış. Adım 13'teki gibi `--controller=remote,...` ile çalıştırın. |
| `ryu-manager` açılırken "Address already in use" (6653) | Sanal makine | Başka bir kontrolcü portu tutuyor: `sudo ss -ltnp | grep 6653` ile bulun; `openvswitch-testcontroller` ise `sudo systemctl disable --now openvswitch-testcontroller`. Önceki bir `ryu-manager` açık kaldıysa onu kapatın. |
| `ryu-manager` kendiliğinden "Terminated" yazıp kapanıyor | Sanal makine | Başka bir terminalde `sudo mn -c` çalıştırılmıştır; bu komut açık kontrolcüleri de kapatır. Sıra: önce `sudo mn -c`, sonra `ryu-manager`, en son `sudo mn ...`. `mn -c` çalıştırılmadan kapandıysa "Terminated" satırının üstündeki hata mesajına bakın. |
| `ryu-manager: command not found` | Sanal makine | Önce satır başında `(.venv)` olduğunu kontrol edin; yoksa depo klasöründe `source .venv/bin/activate`. Varsa Ryu kurulmamıştır (`pip show ryu` "not found" der): `pip install pbr` çalıştırıp Ryu kurulum komutunu tekrarlayın. |
| `pip install ryu` sırasında `get_script_args` veya setuptools hatası | Sanal makine, `.venv` etkin | Adım 11'deki gibi önce `setuptools==67.6.1` kurun ve Ryu'yu `--no-build-isolation` ile kurun. |
| `ryu-manager` açılırken `ALREADY_HANDLED` veya eventlet kaynaklı `ImportError` | Sanal makine, `.venv` etkin | eventlet yükselmiş: `pip install eventlet==0.30.2`. |
| `ryu-manager` açılırken `dns` modülüyle ilgili hata | Sanal makine, `.venv` etkin | eventlet 0.30.2 yeni `dnspython` sürümleriyle uyumsuz olabilir; `pip install "dnspython<2.3"` deneyin ve çalışırsa `requirements.txt`'ye kaydedin. |
| `python3.9: command not found` / paket bulunamadı | Sanal makine | deadsnakes PPA'sı eklenmemiş veya 3.9'u artık sunmuyor; Adım 11'deki `uv` yolunu kullanın. |
| Kontrolcü açık ama `pingall` başarısız | Sanal makine | Mininet komutunda `protocols=OpenFlow13` ve port `6653` olduğunu kontrol edin; kontrolcü terminalinde bağlantı mesajı görünmeli. İlk denemedeki birkaç kayıp normaldir. |
| `.sh` betiği Linux'ta `\r: command not found` hatası veriyor | Sanal makine | Dosya Windows satır sonlarıyla kaydedilmiş. `sed -i 's/\r$//' dosya.sh` ile düzeltin; kalıcı çözüm depoda `.gitattributes` kullanmaktır. |
