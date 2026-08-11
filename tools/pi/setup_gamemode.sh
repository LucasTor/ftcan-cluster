#!/usr/bin/env bash
# setup_gamemode.sh — provision ACC game mode: RetroArch + NES/SNES cores,
# the ROMs dir, FAT-backed save dirs, and the launcher with the game loop.
#
# Run ON the Pi, as root, while the filesystem is WRITABLE and online:
#
#     (Mac)  ./deploy.sh --no-ro
#     (Pi)   sudo bash /home/lucas/can-cluster/tools/pi/setup_gamemode.sh
#     (Mac)  ./deploy.sh --ro             # ALWAYS finish read-only
#
# Idempotent — safe to rerun.
set -euo pipefail

REPO="${REPO:-/home/lucas/can-cluster}"

[ "$(id -u)" = 0 ] || { echo "run as root (sudo)"; exit 1; }
if findmnt -nro FSTYPE / | grep -qx overlay; then
    echo "root is the read-only overlay — run './deploy.sh --rw' from the Mac first"
    exit 1
fi
[ -d "$REPO" ] || { echo "repo not found at $REPO"; exit 1; }

echo "== [1/3] RetroArch + cores"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq retroarch
# core package names drift between Debian releases — install what exists
for core in libretro-nestopia libretro-snes9x libretro-bsnes-mercury-balanced \
            libretro-core-info; do
    apt-get install -y -qq "$core" 2>/dev/null \
        || echo "   (no package $core — skipped)"
done

echo "== [2/3] dirs (ROMs on the rootfs, saves on the FAT boot partition)"
mkdir -p /home/lucas/roms
chown lucas:lucas /home/lucas/roms   # so plain scp as lucas can drop ROMs in
mkdir -p /boot/firmware/retroarch/saves /boot/firmware/retroarch/states

echo "== [3/3] launcher with the game-mode loop"
install -m 755 "$REPO/tools/pi/start-can-cluster.sh" \
    /usr/local/bin/start-can-cluster.sh
systemctl restart can-cluster.service
sleep 6
systemctl is-active can-cluster.service >/dev/null \
    || { echo "ERROR: can-cluster.service not active — check journalctl"; exit 1; }

echo "done — scp .nes/.sfc files into /home/lucas/roms (while still --rw!),"
echo "then: key at ACC, plug the pad -> RetroArch; unplug -> cluster."
