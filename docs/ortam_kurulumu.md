# Geliştirme Ortamı Kurulumu

Mininet ve Open vSwitch Linux çekirdeği gerektirir; Windows'ta da macOS'ta da doğrudan çalışmaz. Bu yüzden projede herkes **Ubuntu 22.04 sanal makinesi** kullanır ve ona kendi bilgisayarından SSH ile bağlanır.

Bu rehber, sanal makinenin her zaman açık duran bir **Windows masaüstünde** (Hyper-V ile) çalıştığı ve hem o masaüstünden hem de başka bir bilgisayardan (ör. Mac dizüstü) bağlanıldığı kurulumu anlatır. Ana bilgisayarı Mac olanlar için bkz. [Ek: Ana makine Mac ise](#ek-ana-makine-mac-ise).

```
Dizüstü (Mac/Win) ─┐
                   ├── Tailscale (özel ağ) ──► Windows masaüstü ─► Hyper-V ─► Ubuntu 22.04 (sdn-vm)
Masaüstü (Win) ────┘                                                         Mininet, OVS, os-ken, Claude Code, proje deposu
```

Aşağıda `kullanici` yazan her yere Ubuntu'da oluşturduğunuz kullanıcı adını yazın.

---

## Adım 1 — Hyper-V'yi açın (Windows)

Hyper-V, Windows 10/11 **Pro, Enterprise veya Education** sürümlerinde vardır. Home sürümünde yoktur; o durumda VirtualBox kullanın.

PowerShell'i **yönetici olarak** açın:

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All
```

Bilgisayarı yeniden başlatın. Hata alırsanız BIOS'ta sanallaştırmanın (Intel VT-x / AMD-V, AMD kartlarda "SVM") açık olduğunu kontrol edin.

## Adım 2 — Ubuntu Server ISO dosyasını indirin

ubuntu.com/download/server adresinden **Ubuntu Server 22.04 LTS** sürümünü indirin (dosya adı `ubuntu-22.04.x-live-server-amd64.iso` biçimindedir). Masaüstü sürümü değil, Server sürümü olmalı.

## Adım 3 — Sanal makineyi oluşturun

Yönetici PowerShell'de çalıştırın. `$iso` satırını kendi dosya adınıza göre düzeltin:

```powershell
$iso = "$env:USERPROFILE\Downloads\ubuntu-22.04.5-live-server-amd64.iso"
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
- Secure Boot ayarını Ubuntu'nun açılabileceği şablona çevirir.
- Windows açıldığında sanal makineyi otomatik başlatır.

## Adım 4 — Ubuntu'yu kurun

Açılan pencerede kurulumu yapın. Çoğu ekranda varsayılan yeterli; şunlara dikkat edin:
- **Dil:** English (hata mesajlarını aramak kolaylaşır). Klavye düzeni Turkish olabilir.
- **Kurulum türü:** Ubuntu Server (minimized değil).
- **Profil:** Kullanıcı adı ve şifre belirleyin. **Sunucu adı (server's name): `sdn-vm`**
- **"Install OpenSSH server" kutusunu mutlaka işaretleyin.**
- Önerilen snap paketlerinin hiçbirini seçmeyin.

Kurulum bitince "Reboot Now" deyin. Ubuntu açıldıktan sonra ISO'yu çıkarın:

```powershell
Get-VMDvdDrive sdn-vm | Remove-VMDvdDrive
```

## Adım 5 — Sanal makineyi hazırlayın

`vmconnect` penceresinden giriş yapıp çalıştırın:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y mininet openvswitch-switch hping3 iperf3 tshark git python3-pip python3-venv python3-scapy curl
```

`tshark` kurulurken "Should non-superusers be able to capture packets?" sorusuna **Yes** deyin.

## Adım 6 — Tailscale ile özel ağ

Tailscale, cihazlarınızı internet üzerinden birbirini görebilen özel bir ağa bağlar. Evde de dışarıda da aynı adla bağlanırsınız; modem ayarı gerekmez.

1. tailscale.com üzerinden ücretsiz hesap açın (GitHub veya Google hesabıyla girilebilir).
2. **Sanal makinede:**
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   ```
   Ekranda çıkan bağlantıyı tarayıcıda açıp onaylayın.
3. **Bağlanacağınız her bilgisayara** (Windows, Mac) Tailscale uygulamasını kurun ve **aynı hesapla** giriş yapın.
4. Test edin:
   ```bash
   ssh kullanici@sdn-vm
   ```
   `sdn-vm` adı çözülmezse Tailscale yönetim panelinde **MagicDNS**'in açık olduğunu kontrol edin.

Bundan sonra `vmconnect` penceresine ihtiyaç kalmaz.

## Adım 7 — Şifresiz SSH girişi

Bağlanacağınız her bilgisayarda bir kez yapılır.

**Windows:**
```powershell
ssh-keygen -t ed25519
```
```powershell
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh kullanici@sdn-vm "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

**Mac / Linux:**
```bash
ssh-keygen -t ed25519
ssh-copy-id kullanici@sdn-vm
```

Ardından SSH ayar dosyasına (`~/.ssh/config`; Windows'ta `%USERPROFILE%\.ssh\config`) şunu ekleyin:

```
Host sdn
    HostName sdn-vm
    User kullanici
```

Artık `ssh sdn` yazarak şifresiz bağlanırsınız.

## Adım 8 — VS Code Remote-SSH

1. VS Code'a **Remote - SSH** eklentisini (Microsoft) kurun.
2. `Ctrl+Shift+P` (Mac'te `Cmd+Shift+P`) → **Remote-SSH: Connect to Host** → `sdn`.
3. İlk bağlantıda VS Code kendi sunucu parçasını sanal makineye kurar.
4. Sol alt köşede **SSH: sdn** yazısı görünüyorsa bağlısınız. Bu penceredeki terminal ve dosyalar sanal makinededir.

Python eklentisini bu uzak pencerede kurun; uzak pencerede kurulan eklentiler sanal makinede çalışır.

## Adım 9 — GitHub ve depo

VS Code'un uzak terminalinde:

```bash
git config --global user.name "GITHUB_KULLANICI_ADINIZ"
git config --global user.email "GITHUB_EPOSTANIZ"
git config --global core.autocrlf input
ssh-keygen -t ed25519 -C "sdn-vm"
cat ~/.ssh/id_ed25519.pub
```

Çıkan satırı GitHub → Settings → SSH and GPG keys → **New SSH key** sayfasına ekleyin. Sonra depoyu klonlayın:

```bash
git clone git@github.com:baran-kurtulus/Low_Rate_DDOS_Detect.git ~/Low_Rate_DDOS_Detect
```

VS Code'da **File → Open Folder** ile `~/Low_Rate_DDOS_Detect` klasörünü açın. Geliştirmeyi yalnızca bu kopyada yapın; ana bilgisayarda ayrı bir kopyada çalışmak iki kopyanın birbirinden ayrılmasına yol açar.

### Python sanal ortamı (os-ken ve ML)

Kontrolcü (os-ken) ve makine öğrenmesi kodu depo kökündeki `.venv` ortamında çalışır. Mininet topolojisi ve saldırı betikleri ise `sudo` ile sistem Python'unda çalışır; onlar için ek kurulum gerekmez.

```bash
cd ~/Low_Rate_DDOS_Detect
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r env/requirements.txt
```

`env/requirements.txt` henüz depoda yoksa (2. hafta öncesi) paketleri doğrudan kurun:

```bash
pip install os-ken scikit-learn xgboost pandas numpy matplotlib seaborn joblib psutil jupyter
```

VS Code'da `Ctrl+Shift+P` → **Python: Select Interpreter** → `.venv` seçin ki editör ve terminal bu ortamı kullansın.

## Adım 10 — Mininet için sudo izni ve Claude Code

**Sudo izni** (yalnızca proje komutları için şifresiz):

```bash
which mn ovs-vsctl ovs-ofctl hping3
sudo visudo -f /etc/sudoers.d/mininet
```

Açılan dosyaya şu satırı yazıp kaydedin. Yollar `which` çıktısından farklıysa düzeltin:

```
kullanici ALL=(root) NOPASSWD: /usr/bin/mn, /usr/bin/ovs-vsctl, /usr/bin/ovs-ofctl, /usr/sbin/hping3
```

**Claude Code** (isteğe bağlı):

```bash
curl -fsSL https://claude.ai/install.sh | bash
cd ~/Low_Rate_DDOS_Detect && claude
```

Claude, depodaki `CLAUDE.md` dosyasını otomatik okur.

## Adım 11 — Windows masaüstünün uyumaması

Yönetici PowerShell'de:

```powershell
powercfg /change standby-timeout-ac 0
```
```powershell
powercfg /change hibernate-timeout-ac 0
```

Ekranın kapanması sorun değil; bilgisayar uykuya geçmemeli. Windows güncelleme sonrası yeniden başlarsa sanal makine kendiliğinden açılır. Yalnızca elektrik kesintisinden sonra masaüstünü elle açmak gerekir.

## Adım 12 — Son kontrol

Uzak terminalde:

```bash
sudo mn --test pingall --switch ovsk,protocols=OpenFlow13
sudo mn -c
```

Ardından os-ken kontrolcüsüyle deneyin. Birinci terminalde:

```bash
cd ~/Low_Rate_DDOS_Detect && source .venv/bin/activate
osken-manager os_ken.app.simple_switch_13
```

İkinci terminalde:

```bash
sudo mn --topo tree,depth=2,fanout=3 --controller=remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13
```

Mininet istemcisinde `pingall` yazın. İki testte de `0% dropped` görüyorsanız ortam hazır. `exit` ile çıkıp `sudo mn -c` çalıştırın.

---

## Sanal makineyi kapatma ve açma

Boşta duran sanal makine işlemciyi neredeyse hiç kullanmaz; asıl tüketim ayrılan RAM'dir (4 GB). Masaüstünde 16 GB veya daha fazla RAM varsa, oyun gibi ağır işler sırasında bile açık bırakmak çoğu zaman fark yaratmaz. Kapatmak gerekirse:

**Askıya alma (önerilen).** Sanal makinenin o anki hâli diske kaydedilir, RAM ve işlemci boşalır. Geri açınca kaldığı yerden devam eder; açık terminaller ve süreçler yerinde durur.

```powershell
Save-VM sdn-vm
```
```powershell
Start-VM sdn-vm
```

**Tamamen kapatma.** Ubuntu düzgün şekilde kapanır; geri açılış 20–30 saniye sürer. Açmak için yine `Start-VM sdn-vm`.

```powershell
Stop-VM sdn-vm
```

Durumu görmek için `Get-VM sdn-vm`. Aynı işlemler **Hyper-V Yöneticisi**'nde `sdn-vm`'e sağ tıklayıp **Kaydet**, **Kapat** veya **Başlat** ile de yapılabilir.

### Kolaylaştırmak için

- **Yönetici yetkisi olmadan çalıştırmak:** Kendinizi bir kez Hyper-V yöneticileri grubuna ekleyin (yönetici PowerShell'de çalıştırın, sonra Windows oturumunu kapatıp açın). Bundan sonra yukarıdaki komutlar normal PowerShell'de çalışır.
  ```powershell
  Add-LocalGroupMember -Group "Hyper-V Administrators" -Member $env:USERNAME
  ```
- **Masaüstü kısayolu:** "VM Kaydet" ve "VM Başlat" adıyla iki kısayol oluşturup hedef olarak şunları yazın:
  ```
  powershell -NoProfile -Command "Save-VM sdn-vm"
  powershell -NoProfile -Command "Start-VM sdn-vm"
  ```
- **Otomatik başlatmayı kapatmak:** Bilgisayar açılınca sanal makinenin kendiliğinden başlamasını istemiyorsanız:
  ```powershell
  Set-VM sdn-vm -AutomaticStartAction Nothing
  ```

### Dikkat edilecekler

- **Kapatmadan önce:** Çalışan bir deney varsa bitmesini bekleyin. Tamamen kapatacaksanız önce `sudo mn -c` çalıştırın ve değişikliklerinizi commit edip push edin. Askıya alma bunları gerektirmez, ama push edilmemiş iş başka bilgisayardan görünmez.
- **Sanal makine kapalıyken uzaktan bağlanılamaz.** VS Code "Could not establish connection" hatası verir. Dışarıdan çalışacaksanız sanal makineyi açık bırakın.
- **Hyper-V ve oyunlar:** Hyper-V açıkken Windows hafif bir sanallaştırma katmanı üzerinde çalışır. Çoğu oyunda fark hissedilmez, ama bazı hile önleme yazılımları sanallaştırma açıkken sorun çıkarabilir. Böyle bir hata alırsanız sanal makineyi kapatmak yetmez; Hyper-V'nin kendisini devre dışı bırakmak gerekir.

---

## Ek: Ana makine Mac ise

Mac'te Hyper-V yok; Adım 1–4 yerine şunu yapın, Adım 5'ten itibaren her şey aynıdır.

- **Apple Silicon (M1–M4):** En kolayı Multipass.
  ```bash
  brew install --cask multipass
  multipass launch 22.04 --name sdn-vm --cpus 2 --memory 4G --disk 40G
  multipass shell sdn-vm
  ```
  Mininet'in hazır sanal makine imajı yalnızca x86 içindir, M serisinde açılmaz; paketleri Adım 5'teki gibi apt ile kurun. VirtualBox'ın Apple Silicon desteği zayıf olduğundan önerilmez. Arayüz istenirse UTM veya VMware Fusion ile Ubuntu Server 22.04 ARM64 kurulabilir.
- **Intel Mac:** Multipass, VirtualBox veya VMware Fusion sorunsuz çalışır.

Multipass ile oluşturulan sanal makinede OpenSSH zaten kuruludur; Adım 7'deki anahtarı `~/.ssh/authorized_keys` dosyasına eklemeniz yeterli.

## Sorun giderme

| Sorun | Çözüm |
|---|---|
| Sanal makine açılmıyor, "No operating system was loaded" | Adım 3'teki `SecureBootTemplate` satırının çalıştığını kontrol edin. |
| `ssh: Could not resolve hostname sdn-vm` | İki cihazda da Tailscale açık mı, aynı hesapta mı, MagicDNS açık mı kontrol edin. `tailscale status` ile cihazları listeleyin. |
| Mininet "Exception: Error creating interface pair" veya artık kalan arayüzler | `sudo mn -c` çalıştırın. |
| `osken-manager: command not found` | Sanal ortam etkin değil: `source .venv/bin/activate`. |
| Kontrolcü açık ama `pingall` başarısız | Mininet komutunda `protocols=OpenFlow13` ve port `6653` olduğunu kontrol edin; kontrolcü terminalinde bağlantı mesajı görünmeli. |
| İnternetteki bir Ryu örneği çalışmıyor | `from ryu...` satırlarını `from os_ken...` olarak değiştirin; `ryu-manager` yerine `osken-manager` kullanın. |
| `.sh` betiği Linux'ta `\r: command not found` hatası veriyor | Dosya Windows satır sonlarıyla kaydedilmiş. `sed -i 's/\r$//' dosya.sh` ile düzeltin; kalıcı çözüm depoda `.gitattributes` kullanmaktır. |
