#!/bin/bash
# Läuft im Raspberry-Pi-OS-Abbild (arm64) während des Baus.
set -euxo pipefail
export LANG=C.UTF-8
SRC=/tmp/src

id station >/dev/null 2>&1 || useradd -m -s /bin/bash station
passwd -l station
bash $SRC/image/install.sh
for g in video render input tty plugdev; do usermod -aG "$g" station; done
install -m644 $SRC/image/files/filament-station.txt /boot/firmware/filament-station.txt

echo filament > /etc/hostname
sed -i 's/raspberrypi/filament/g' /etc/hosts
ln -sf /usr/share/zoneinfo/Europe/Berlin /etc/localtime
echo Europe/Berlin > /etc/timezone
# Kein Einrichtungsassistent beim ersten Start
systemctl mask userconfig.service
systemctl enable caddy avahi-daemon

# Selbsttest: Server starten, Katalog prüfen
cd /opt/filament-station
DATA_DIR=/tmp/selftest /opt/filament-venv/bin/python -m uvicorn app.main:app --port 8765 &
pid=$!
for i in $(seq 90); do curl -sf http://127.0.0.1:8765/api/status && break; sleep 2; done
curl -sf http://127.0.0.1:8765/api/catalog | python3 -c 'import sys,json; d=json.load(sys.stdin); n={b:len(c) for b,c in d["colors_by"].items()}; print(n); assert n["Sunlu"]>40 and n["Bambu Lab"]>30; assert list(d["brands"])[:3]==["Bambu Lab","Sunlu","Geeetech"]'
curl -sf http://127.0.0.1:8765/api/update
kill $pid
/opt/filament-venv/bin/python -c 'import hid'
/usr/local/bin/filament-config --caddyfile > /tmp/Caddyfile
caddy validate --adapter caddyfile --config /tmp/Caddyfile
rm -rf /tmp/selftest /tmp/Caddyfile
find /opt/filament-station -name __pycache__ -prune -exec rm -rf {} +
apt-get clean
rm -rf /var/lib/apt/lists/*
