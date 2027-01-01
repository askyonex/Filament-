#!/bin/bash
# Spielt Programm und Systemdateien aus einem Quellordner ein (beim Image-Bau und bei jedem Update).
set -euo pipefail
SRC=$(cd "$(dirname "$0")/.." && pwd)
export DEBIAN_FRONTEND=noninteractive

if ! cmp -s "$SRC/image/packages.txt" /etc/filament-packages.txt; then
  apt-get update
  apt-get install -y --no-install-recommends $(cat "$SRC/image/packages.txt")
  cp "$SRC/image/packages.txt" /etc/filament-packages.txt
fi

[ -x /opt/filament-venv/bin/python ] || python3 -m venv /opt/filament-venv
if ! cat "$SRC"/requirements*.txt | cmp -s - /etc/filament-requirements.txt; then
  /opt/filament-venv/bin/pip install --no-cache-dir -r "$SRC/requirements.txt" -r "$SRC/requirements-scale.txt"
  cat "$SRC"/requirements*.txt > /etc/filament-requirements.txt
fi

F=$SRC/image/files
install -m755 $F/filament-config $F/filament-kiosk $F/filament-update $F/filament-touch $F/filament-netz /usr/local/bin/
install -m644 $F/filament-*.service $F/filament-update.timer $F/filament-update.path $F/filament-netz.path /etc/systemd/system/
install -m644 $F/99-dymo.rules $F/99-filament-backlight.rules /etc/udev/rules.d/
install -d -o station -g station /home/station/.config /home/station/.config/labwc
echo '/usr/local/bin/filament-kiosk &' > /home/station/.config/labwc/autostart
chown station:station /home/station/.config/labwc/autostart

rm -rf /opt/filament-station.new
install -d /opt/filament-station.new
cp -a "$SRC/app" "$SRC/bridge" "$SRC/BUILD" /opt/filament-station.new/
rm -rf /opt/filament-station.old
[ -d /opt/filament-station ] && mv /opt/filament-station /opt/filament-station.old
mv /opt/filament-station.new /opt/filament-station
systemctl enable filament-station filament-config filament-kiosk filament-update.timer filament-update.path filament-netz.path
# Beim Update im laufenden System: neue Auslöser sofort starten (nicht beim Image-Bau)
if [ -d /run/systemd/system ]; then
  systemctl daemon-reload
  udevadm control --reload
  udevadm trigger --action=add --subsystem-match=backlight --settle
  systemctl start filament-netz.path filament-update.path filament-update.timer
fi
