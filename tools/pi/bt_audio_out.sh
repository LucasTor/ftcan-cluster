#!/usr/bin/env bash
# Bluetooth playback launcher — resolves which ALSA output to use, then execs
# bluealsa-aplay on it. This is the ExecStart of bluealsa-aplay.service
# (written by tools/setup_bluetooth.sh).
#
# Output pick order:
#   1. $BT_ALSA_DEV if set (unit Environment= / manual override) — used verbatim
#   2. the car's USB DAC dongle, matched in /proc/asound/cards by product
#      string — never by card number, which shuffles as the vc4 HDMI cards
#      enumerate. The installed USB-A dongle (verified on the Pi 2026-08-12) is
#      a C-Media adapter, USB ID 0d8c:0014, header "USB-Audio - USB Audio
#      Device".
#   3. any other USB-Audio card (a replacement DAC just works)
#   4. "default" (bare Pi 5: HDMI)
# plughw:, not hw:, so ALSA converts rate/format (A2DP streams 44.1 kHz, the
# dongle is 48 kHz-native). Waits up to ~10 s for boot-time USB enumeration
# before falling back.
#
# Test on the Pi:  tools/pi/bt_audio_out.sh --resolve   (prints the PCM, exits)
set -u

MATCH="${BT_DAC_MATCH:-USB Audio Device}"
CARDS="${BT_PROC_CARDS:-/proc/asound/cards}"   # overridable for bench tests

find_card() {   # $1: regex to match a card header line; prints the card ID
    # header lines look like:  2 [GHW123P        ]: USB-Audio - GHW-123P
    grep -iE "^ *[0-9]+ \[.+\].*$1" "$CARDS" 2>/dev/null |
        head -n1 | sed -E 's/^ *[0-9]+ +\[([^] ]+).*/\1/'
}

CARD=""
if [ -z "${BT_ALSA_DEV:-}" ]; then
    for _ in $(seq 20); do
        CARD="$(find_card "$MATCH")"
        [ -n "$CARD" ] || CARD="$(find_card 'USB-Audio')"
        [ -n "$CARD" ] && break
        sleep 0.5
    done
fi

if [ -n "${BT_ALSA_DEV:-}" ]; then
    PCM="$BT_ALSA_DEV"
elif [ -n "$CARD" ]; then
    PCM="plughw:CARD=$CARD,DEV=0"
else
    PCM="default"
fi

if [ "${1:-}" = "--resolve" ]; then echo "$PCM"; exit 0; fi

# The overlay forgets ALSA mixer state every power cycle, and USB dongles can
# enumerate muted — best-effort full volume on whatever controls exist.
if [ -n "$CARD" ]; then
    for ctl in PCM Speaker Headphone Master; do
        amixer -q -c "$CARD" sset "$ctl" 100% unmute 2>/dev/null || true
    done
fi

echo "bt-audio: output PCM is $PCM"
# 00:00:00:00:00:00 = play audio from any connected device
exec bluealsa-aplay --pcm="$PCM" 00:00:00:00:00:00
