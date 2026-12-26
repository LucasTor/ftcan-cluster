#!/usr/bin/env bash
# build_small_initrd.sh — build a trimmed initramfs and stage it for a SAFE
# one-shot test via the Pi firmware's tryboot mechanism.
#
# Run ON the Pi as root. Works under the read-only overlay: it writes only to
# /tmp and the FAT partition, and never touches the stock
# /boot/firmware/initrd.img (we use mkinitramfs -o, not update-initramfs,
# whose post-update hooks would overwrite the known-good image).
#
#     sudo bash /home/lucas/can-cluster/tools/pi/build_small_initrd.sh
#     sudo reboot '0 tryboot'        # ONE boot from tryboot.txt
#
# After that boot, from the Mac, check `/proc/device-tree/chosen/bootloader/
# tryboot` is 1, the overlay is active, the cluster is healthy, and compare
# `systemd-analyze` / the `[boot] first frame` journal line. If the Pi never
# comes back, a POWER CYCLE restores the stock boot (the tryboot flag clears
# on reset; config.txt is untouched). To make it permanent: edit the
# `initramfs ...` line in /boot/firmware/config.txt to initrd-small.img
# (keep initrd.img as the fallback), and run it again after kernel updates.
#
# Why it is smaller (7.5 MB vs 14.5 MB, 6 modules vs 389): mmc, sdhci, ext4,
# usb-storage and xhci are built into the Armbian bcm2711 kernel, so the root
# mount needs no modules at all; only `overlay` (for overlayroot) is one.
# MODULES=list with that single entry drops the rest.
#
# TRAP (cost one hung boot, 2026-10-05): under overlayroot the stock fsck
# hook cannot identify the root fs type ("W: Couldn't identify type of root
# file system for fsck hook") and silently omits /sbin/fsck and logsave;
# scripts/local then panics into the initramfs shell. The hook below forces
# them in. Verify with: lsinitramfs <img> | grep -E 'sbin/(fsck|logsave)$'
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)"; exit 1; }
K="${1:-$(uname -r)}"
CONF=/tmp/itconf
OUT=/tmp/initrd-small.img
FW=/boot/firmware

rm -rf "$CONF"; cp -r /etc/initramfs-tools "$CONF"
sed -i 's/^MODULES=.*/MODULES=list/' "$CONF/initramfs.conf"
grep -qx overlay "$CONF/modules" || echo overlay >> "$CONF/modules"
cat > "$CONF/hooks/zz-fsck-force" <<'HOOK'
#!/bin/sh
PREREQ=""
prereqs() { echo "$PREREQ"; }
case "$1" in prereqs) prereqs; exit 0;; esac
. /usr/share/initramfs-tools/hook-functions
copy_exec /sbin/fsck /sbin
copy_exec /sbin/logsave /sbin
copy_exec /sbin/e2fsck /sbin
copy_exec /sbin/fsck.ext4 /sbin
HOOK
chmod +x "$CONF/hooks/zz-fsck-force"

mkinitramfs -d "$CONF" -o "$OUT" "$K"
for f in sbin/fsck sbin/logsave sbin/e2fsck scripts/init-bottom/overlayroot; do
    lsinitramfs "$OUT" | grep -q "$f$" || { echo "ERROR: $f missing from $OUT"; exit 1; }
done
echo "built $OUT ($(stat -c %s "$OUT") bytes, $(lsinitramfs "$OUT" | grep -c '\.ko$') modules)"

cp "$OUT" "$FW/initrd-small.img"
sed 's/^initramfs initrd.img followkernel/initramfs initrd-small.img followkernel/' \
    "$FW/config.txt" > "$FW/tryboot.txt"
grep -q "initrd-small.img" "$FW/tryboot.txt" || { echo "ERROR: tryboot.txt has no initramfs line"; exit 1; }
sync
echo "staged $FW/initrd-small.img + $FW/tryboot.txt — now: sudo reboot '0 tryboot'"
