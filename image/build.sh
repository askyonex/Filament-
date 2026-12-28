#!/bin/bash
# Baut filament-station-<Version>.img.xz. Als root auf einem arm64-Linux ausführen.
set -euxo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$ROOT/app/main.py")
WORK=$ROOT/build; MNT=$WORK/mnt; IMG=$WORK/filament-station-$VERSION.img
mkdir -p "$MNT"
URL=$(curl -fsSL -o /dev/null -w '%{url_effective}' -r 0-0 https://downloads.raspberrypi.com/raspios_lite_arm64_latest)
curl -fL -o "$WORK/base.img.xz" "$URL"
echo "$(curl -fsSL "$URL.sha256" | cut -d' ' -f1)  $WORK/base.img.xz" | sha256sum -c
xz -dc "$WORK/base.img.xz" > "$IMG"; rm "$WORK/base.img.xz"
truncate -s +2500M "$IMG"
parted -s "$IMG" resizepart 2 100%
LOOP=$(losetup -Pf --show "$IMG")
cleanup() { umount -R "$MNT" 2>/dev/null || true; losetup -d "$LOOP" 2>/dev/null || true; }
trap cleanup EXIT
e2fsck -fy "${LOOP}p2" || [ $? -le 1 ]
resize2fs "${LOOP}p2"
mount "${LOOP}p2" "$MNT"
mount "${LOOP}p1" "$MNT/boot/firmware"
for d in dev dev/pts proc sys; do mount --bind /$d "$MNT/$d"; done
mv "$MNT/etc/resolv.conf" "$WORK/resolv.orig" 2>/dev/null || true
cp -L /etc/resolv.conf "$MNT/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$MNT/usr/sbin/policy-rc.d"; chmod +x "$MNT/usr/sbin/policy-rc.d"
mkdir -p "$MNT/tmp/src"
cp -a "$ROOT/app" "$ROOT/bridge" "$ROOT/image" "$ROOT"/requirements*.txt "$MNT/tmp/src/"
echo "${BUILD:-0}" > "$MNT/tmp/src/BUILD"
chroot "$MNT" /bin/bash /tmp/src/image/chroot.sh
rm -rf "$MNT/tmp/src" "$MNT/usr/sbin/policy-rc.d" "$MNT/etc/resolv.conf"
mv "$WORK/resolv.orig" "$MNT/etc/resolv.conf" 2>/dev/null || true
cleanup; trap - EXIT
xz -T0 -6 "$IMG"
ls -lh "$IMG.xz"
