#!/bin/bash
# Läuft im Raspberry-Pi-OS-Abbild (arm64) während des Baus.
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
SRC=/tmp/src
apt-get update
apt-get install -y --no-install-recommends python3-venv python3-dev fonts-dejavu-core libhidapi-hidraw0 libusb-1.0-0 \
  labwc wlr-randr chromium curl caddy avahi-daemon rfkill

id station >/dev/null 2>&1 || useradd -m -s /bin/bash station
for g in video render input tty plugdev; do usermod -aG "$g" station; done
passwd -l station

install -d /opt/filament-station
cp -a $SRC/app $SRC/bridge $SRC/requirements.txt $SRC/requirements-scale.txt /opt/filament-station/
python3 -m venv /opt/filament-station/.venv
/opt/filament-station/.venv/bin/pip install --no-cache-dir -r /opt/filament-station/requirements.txt -r /opt/filament-station/requirements-scale.txt

F=$SRC/image/files
install -m755 $F/filament-config $F/filament-kiosk /usr/local/bin/
install -m644 $F/filament-station.service $F/filament-config.service $F/filament-kiosk.service /etc/systemd/system/
install -m644 $F/99-dymo.rules /etc/udev/rules.d/
install -d -o station -g station /home/station/.config /home/station/.config/labwc
install -m644 -o station -g station $F/rc.xml /home/station/.config/labwc/rc.xml
echo '/usr/local/bin/filament-kiosk &' > /home/station/.config/labwc/autostart
chown station:station /home/station/.config/labwc/autostart
install -m644 $F/filament-station.txt /boot/firmware/filament-station.txt

echo filament > /etc/hostname
sed -i 's/raspberrypi/filament/g' /etc/hosts
ln -sf /usr/share/zoneinfo/Europe/Berlin /etc/localtime
echo Europe/Berlin > /etc/timezone
# Kein Einrichtungsassistent beim ersten Start
systemctl mask userconfig.service
systemctl enable filament-station filament-config filament-kiosk caddy avahi-daemon

# Selbsttest: Server starten, Katalog prüfen
cd /opt/filament-station
DATA_DIR=/tmp/selftest .venv/bin/uvicorn app.main:app --port 8765 &
pid=$!
for i in $(seq 90); do curl -sf http://127.0.0.1:8765/api/status && break; sleep 2; done
curl -sf http://127.0.0.1:8765/api/catalog | python3 -c 'import sys,json; d=json.load(sys.stdin); n={b:len(c) for b,c in d["colors_by"].items()}; print(n); assert n["Sunlu"]>40 and n["Bambu Lab"]>30; assert list(d["brands"])[:3]==["Bambu Lab","Sunlu","Geeetech"]'
kill $pid
.venv/bin/python -c 'import hid'
/usr/local/bin/filament-config --caddyfile > /tmp/Caddyfile
caddy validate --adapter caddyfile --config /tmp/Caddyfile
rm -rf /tmp/selftest /tmp/Caddyfile
find /opt/filament-station -name __pycache__ -prune -exec rm -rf {} +
apt-get clean
rm -rf /var/lib/apt/lists/*
