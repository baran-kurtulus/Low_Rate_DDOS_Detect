#!/usr/bin/env bash
# Geliştirme ortamı kurulumu (sanal makinede, depo kökünden çalıştırın):
#   bash env/setup.sh
# Ayrıntılar: docs/ortam_kurulumu.md (Adım 6 ve 11).
# Betik tekrar çalıştırılabilir; kurulu olanları atlar. sudo şifresi sorabilir.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="$REPO_DIR/.venv"
REQ_FILE="$REPO_DIR/env/requirements.txt"

log() { printf '\n==> %s\n' "$*"; }

if [[ "$(uname -s)" != "Linux" ]]; then
    echo "Bu betik yalnızca Ubuntu sanal makinesinde çalışır." >&2
    exit 1
fi

# --- 1. Sistem paketleri ------------------------------------------------------
log "Sistem paketleri kuruluyor"
# Kurulum sırasında çıkan soruları önceden yanıtla:
#   iperf3 servis olarak başlamasın, tshark root olmadan yakalayabilsin.
echo "iperf3 iperf3/start_daemon boolean false" | sudo debconf-set-selections
echo "wireshark-common wireshark-common/install-setuid boolean true" | sudo debconf-set-selections
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    mininet openvswitch-switch hping3 iperf3 tshark git \
    python3-pip python3-venv python3-scapy curl software-properties-common

# 6653 portunu tutan test kontrolcüsü Ryu ile çakışır.
if systemctl cat openvswitch-testcontroller >/dev/null 2>&1; then
    log "openvswitch-testcontroller kapatılıyor (Ryu ile çakışır)"
    sudo systemctl disable --now openvswitch-testcontroller || true
fi

if ! id -nG "$USER" | grep -qw wireshark; then
    log "$USER wireshark grubuna ekleniyor (yeni oturumda geçerli olur)"
    sudo usermod -aG wireshark "$USER"
fi

# --- 2. Python 3.9 (Ryu + ML) -------------------------------------------------
if ! command -v python3.9 >/dev/null 2>&1; then
    log "Python 3.9 deadsnakes PPA'sından kuruluyor"
    sudo add-apt-repository -y ppa:deadsnakes/ppa
    sudo apt-get update
    sudo apt-get install -y python3.9 python3.9-venv python3.9-dev
fi
python3.9 --version

# --- 3. Sanal ortam ve Python paketleri ---------------------------------------
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    log ".venv oluşturuluyor"
    python3.9 -m venv "$VENV_DIR"
fi

PY="$VENV_DIR/bin/python"
if ! "$PY" --version 2>&1 | grep -q "Python 3.9"; then
    echo "$VENV_DIR Python 3.9 değil. Klasörü silip betiği tekrar çalıştırın." >&2
    exit 1
fi

log "Python paketleri kuruluyor (requirements.txt)"
# Eski setuptools ve --no-build-isolation: Ryu 4.34 yeni setuptools ile kurulamaz.
# pbr önceden kurulmalı; --no-build-isolation pip'in onu kendisi indirmesini engeller.
"$PY" -m pip install --upgrade pip wheel pbr "setuptools==67.6.1"
"$PY" -m pip install --no-build-isolation -r "$REQ_FILE"

# --- 4. Doğrulama -------------------------------------------------------------
log "Doğrulama"
"$VENV_DIR/bin/ryu-manager" --version
"$PY" -c "import eventlet, sklearn, xgboost, pandas; print('eventlet', eventlet.__version__, '| sklearn', sklearn.__version__, '| xgboost', xgboost.__version__)"
/usr/bin/python3 -c "import mininet, scapy; print('sistem Python: mininet ve scapy hazır')"

cat <<'EOF'

Kurulum tamam. Son kontrol için docs/ortam_kurulumu.md Adım 13'ü uygulayın:
  1. sudo mn -c
  2. source .venv/bin/activate && ryu-manager ryu.app.simple_switch_13
  3. (başka terminalde) sudo mn --topo tree,depth=2,fanout=3 \
       --controller=remote,ip=127.0.0.1,port=6653 --switch ovsk,protocols=OpenFlow13
     mininet> pingall
Şifresiz sudo izni (mn, ovs-vsctl, ovs-ofctl, hping3) için Adım 12'ye bakın.
EOF
