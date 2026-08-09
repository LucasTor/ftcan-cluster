#!/usr/bin/env bash
# Make can0 come up automatically whenever the CANable (re)appears.
#
# Stock setup: can0.service (oneshot, boot-time) sets 1 Mbps and brings can0
# up — but only if the adapter is present at boot. A USB flap or late plug
# otherwise leaves can0 DOWN until the next reboot (seen live 2026-08-09).
# This installs a udev rule that starts can0.service every time the kernel
# creates the can0 net device.
#
# Run ON the Pi, as root, during a --rw window. Idempotent.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)"; exit 1; }

# The oneshot must not linger "active" after the device vanishes, or the
# udev-triggered start on replug is a no-op.
mkdir -p /etc/systemd/system/can0.service.d
cat > /etc/systemd/system/can0.service.d/hotplug.conf <<'EOF'
# Written by tools/pi/setup_can_hotplug.sh — allow re-running on USB replug
[Service]
RemainAfterExit=no
EOF

cat > /etc/udev/rules.d/70-can0-up.rules <<'EOF'
# Written by tools/pi/setup_can_hotplug.sh
# bring can0 up (1 Mbps, via can0.service) every time the adapter (re)enumerates
SUBSYSTEM=="net", ACTION=="add", KERNEL=="can0", TAG+="systemd", ENV{SYSTEMD_WANTS}+="can0.service"
EOF

systemctl daemon-reload
udevadm control --reload-rules
echo "done — can0 will be configured on every (re)plug"
