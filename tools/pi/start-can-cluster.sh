#!/bin/bash
# QML cluster launcher (Qt eglfs on KMS) + ACC game mode.
# This is the ExecStart of can-cluster.service — installed to
# /usr/local/bin/start-can-cluster.sh by make_permanent.sh / setup_gamemode.sh.
#
# Game mode: at ACC (car off) the cluster exits with code 42
# (decisions.EXIT_GAME) when a USB gamepad is plugged in; we then hand the
# display to RetroArch and relaunch the cluster when the session ends. The
# session is killed the moment the pad unplugs or CAN traffic appears —
# the car being ON always brings the gauges back.
REPO="${REPO:-/home/lucas/can-cluster}"

export DEV=false
export CAN_DEBUG=false
export QT_QPA_PLATFORM=eglfs
export QT_QPA_EGLFS_KMS_CONFIG=$REPO/tools/pi/eglfs_kms.json
export QSG_RENDER_LOOP=basic

# any one glob matching means a pad is here (keep in sync with
# decisions.gamepad_present) — compgen, NOT `ls glob1 glob2`: ls exits
# nonzero when ANY operand is an unmatched literal glob, even if another
# matched, which read as "unplugged" and killed RetroArch after 1s
pad_present() {
    compgen -G "/dev/input/by-id/*-joystick" >/dev/null \
    || compgen -G "/dev/input/by-path/*-joystick" >/dev/null \
    || compgen -G "/dev/input/js*" >/dev/null
}
can_rx() { cat /sys/class/net/can0/statistics/rx_bytes 2>/dev/null || echo 0; }

game_session() {
    if ! command -v retroarch >/dev/null; then
        echo "[game] retroarch not installed (run tools/pi/setup_gamemode.sh)"
        sleep 3   # don't hot-loop if the pad stays plugged
        return
    fi
    echo "[game] starting RetroArch"
    retroarch --config "$REPO/tools/pi/retroarch.cfg" &
    local ra=$! rx0
    rx0=$(can_rx)
    while kill -0 "$ra" 2>/dev/null; do
        sleep 1
        if ! pad_present; then
            echo "[game] gamepad unplugged -> back to the cluster"
            kill "$ra" 2>/dev/null
        elif [ "$(can_rx)" != "$rx0" ]; then
            echo "[game] CAN traffic (car is ON) -> back to the cluster"
            kill "$ra" 2>/dev/null
        fi
    done
    wait "$ra" 2>/dev/null
    echo "[game] RetroArch ended"
}

# Run the venv interpreter directly: `poetry run` costs ~1.6 s from a cold SD
# (0.7 s warm) just to locate the venv and exec python — measured 2026-10-05.
# The venv is wherever poetry created it (make_permanent.sh installs PySide6
# into it); fall back to poetry if the glob finds nothing.
VENV_PY=$(compgen -G "/root/.cache/pypoetry/virtualenvs/can-cluster-*/bin/python" | head -1)
run_cluster() {
    if [ -n "$VENV_PY" ]; then
        "$VENV_PY" start_cluster_qml.py
    else
        echo "[launcher] poetry venv not found — falling back to 'poetry run'"
        /root/.local/bin/poetry run python start_cluster_qml.py
    fi
}

cd "$REPO"
while true; do
    run_cluster
    rc=$?
    if [ "$rc" -eq 42 ]; then     # decisions.EXIT_GAME
        game_session
    else
        exit "$rc"   # normal exit / crash: systemd's restart policy decides
    fi
done
