#!/usr/bin/env bash
# Pin the ECU's undocumented odometer broadcast (car must be ON).
#
# The FT firmware has an "Hodômetro" (total + trip) that the rev-043 FTCAN
# spec table doesn't list; the real ECU broadcasts an undocumented DataID gap
# 0x01B9-0x01BF (dump.txt showed 0x01BE = 271 there). This captures the live
# bus and inventories every DataID — compare the candidates against the dash
# odometer reading (note both total AND trip, in km, before running).
#
# Usage:  tools/odo_hunt.sh [seconds]        (default 20)
# Then:   drive a bit and run it again — the DataID that grew by the distance
#         driven is the odometer; the ratio gives the scale.
#         python3 decode_dump.py --diff <first capture> <second capture>
set -euo pipefail
cd "$(dirname "$0")/.."
DUR="${1:-20}"
PI_HOST="${PI_HOST:-192.168.0.153}"
PI_USER="${PI_USER:-lucas}"
export SSHPASS="${PI_PASS:-lucas}"

out="$(mktemp -t odo_hunt).txt"
echo "capturing can0 on $PI_HOST for ${DUR}s..."
sshpass -e ssh -o StrictHostKeyChecking=no -o ConnectTimeout=8 \
    "$PI_USER@$PI_HOST" "python3 - $DUR" < tools/pi/can_snoop.py > "$out"
echo "captured $(wc -l < "$out" | tr -d ' ') frames -> $out"
echo
python3 decode_dump.py "$out"
