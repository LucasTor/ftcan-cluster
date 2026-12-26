#!/usr/bin/env bash
# setup_fastboot.sh — trim the Pi's boot to reach the first frame sooner.
#
# Run ON the Pi, as root, while the filesystem is WRITABLE:
#
#     (Mac)  ./deploy.sh --no-ro
#     (Pi)   sudo bash /home/lucas/can-cluster/tools/pi/setup_fastboot.sh
#     (Mac)  ./deploy.sh --ro             # ALWAYS finish read-only
#
# Idempotent — safe to rerun (rerun it after editing the launcher or the unit
# file; plain ./deploy.sh refreshes neither copy in /usr/local/bin or /etc).
#
# What it does (baseline measured 2026-10-05: first frame ~11 s after the
# kernel started; see CLAUDE.md "Boot time"):
#   1. launcher: exec the venv python directly instead of `poetry run` (-1.6 s)
#   2. unit: start at basic.target instead of multi-user.target (-0.4 s, and
#      no CPU contention with bluetooth/networkd/ssh during Qt's cold start)
#   3. cluster-prefetch.service (tools/pi/prefetch_tool.py run): fadvises the
#      exact page ranges the app touches at start (tools/pi/prefetch.list,
#      from `prefetch_tool.py gen` after a cold boot) into the page cache from
#      the moment systemd starts, and raises the SD read-ahead to 2 MB — cold
#      library faults were 2.5 s of the start.
#   4. disable units that are useless on a read-only overlay / headless car
#      box and sit on or near the critical chain:
#        armbian-ramlog + armbian-zram-config  /var/log on zram + zram swap;
#            journal-flush waited on var-log.mount. Under overlayroot every
#            write is already RAM. Journal stays at SystemMaxUse=20M.
#        keyboard-setup, console-setup        tty1 keymap/font — no keyboard
#        rpi-display-backlight                 DSI backlight — HDMI panel
#        e2scrub_reap, e2scrub_all.timer       LVM snapshot scrubbing — no LVM
#        cron + apt/dpkg/man-db/logrotate/fstrim timers — nothing to run on a
#            RO root with no internet
#      NOT touched: ssh/late-ssh, late-network (wifi for deploys), hciuart +
#      bluetooth stack (onboard BT is the A2DP sink), can0, timesyncd,
#      fake-hwclock.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)"; exit 1; }
REPO="${REPO:-/home/lucas/can-cluster}"

echo "== [1/4] launcher (venv python, no poetry)"
install -m 755 "$REPO/tools/pi/start-can-cluster.sh" /usr/local/bin/start-can-cluster.sh

echo "== [2/4] service unit (After=basic.target)"
install -m 644 "$REPO/tools/pi/can-cluster.service" /etc/systemd/system/can-cluster.service
systemctl daemon-reload
systemctl enable can-cluster.service >/dev/null

echo "== [3/4] page-cache prefetch unit + SD read-ahead"
install -m 644 "$REPO/tools/pi/cluster-prefetch.service" /etc/systemd/system/cluster-prefetch.service
systemctl daemon-reload
systemctl enable cluster-prefetch.service >/dev/null
[ -s "$REPO/tools/pi/prefetch.list" ] || echo "   WARNING: tools/pi/prefetch.list missing — run prefetch_tool.py gen"
# (an earlier revision countered armbian-hardware-optimization's "none"
# scheduler write with a drop-in here; it lost the race — the prefetch tool
# now re-asserts mq-deadline itself. Clean the drop-in up if present.)
rm -f /etc/systemd/system/armbian-hardware-optimize.service.d/ioscheduler.conf
rmdir /etc/systemd/system/armbian-hardware-optimize.service.d 2>/dev/null || true
systemctl daemon-reload

echo "== [4/4] disabling units off the boot path"
DISABLE=(armbian-ramlog.service armbian-zram-config.service
         keyboard-setup.service console-setup.service rpi-display-backlight.service
         e2scrub_reap.service e2scrub_all.timer cron.service
         apt-daily.timer apt-daily-upgrade.timer dpkg-db-backup.timer
         fstrim.timer logrotate.timer man-db.timer)
for u in "${DISABLE[@]}"; do
    if systemctl list-unit-files --no-legend "$u" 2>/dev/null | grep -q .; then
        systemctl disable "$u" >/dev/null 2>&1 && echo "   disabled $u" || echo "   (already) $u"
    fi
done
# armbian's own scripts also honour these flags (stop path, armbian-config)
sed -i 's/^ENABLED=.*/ENABLED=false/' /etc/default/armbian-ramlog /etc/default/armbian-zram-config 2>/dev/null || true

echo
echo "Done. Reboot to take effect, then check:"
echo "   systemd-analyze && systemd-analyze critical-chain can-cluster.service"
echo "   journalctl -b -u can-cluster -o short-monotonic | head"
