#!/usr/bin/env python3
"""Virtual USB gamepad — bench-test ACC game mode without a real pad.

Creates a uinput gamepad (needs python3-evdev, apt) that udev classifies as
a joystick, so the cluster's pad detection and RetroArch's udev input driver
both see it exactly like a plugged-in controller. Run ON the Pi:

    sudo modprobe uinput joydev
    sudo python3 tools/pi/virtual_pad.py

Starting it = plugging the pad (the cluster hands off to RetroArch within a
few seconds at ACC); stopping it (Ctrl-C / 'quit' / kill) = unplugging (the
launcher's watcher kills RetroArch and the cluster returns).

While running, it reads commands from stdin to press buttons remotely —
one per line: a b x y l r select start up down left right, quit. Feed it
from a FIFO to drive it from another ssh session:

    mkfifo /tmp/padpipe && sleep 100000 > /tmp/padpipe &
    sudo python3 tools/pi/virtual_pad.py < /tmp/padpipe &
    echo start > /tmp/padpipe        # presses Start
"""
import sys
import time

from evdev import AbsInfo, UInput, ecodes as e

# vendor/product of the ubiquitous DragonRise SNES clone, so RetroArch's
# autoconfig profiles have a chance of mapping it out of the box
CAPS = {
    e.EV_KEY: [e.BTN_SOUTH, e.BTN_EAST, e.BTN_NORTH, e.BTN_WEST,
               e.BTN_TL, e.BTN_TR, e.BTN_SELECT, e.BTN_START],
    e.EV_ABS: [
        (e.ABS_X, AbsInfo(value=128, min=0, max=255,
                          fuzz=0, flat=15, resolution=0)),
        (e.ABS_Y, AbsInfo(value=128, min=0, max=255,
                          fuzz=0, flat=15, resolution=0)),
    ],
}
BTN = {"a": e.BTN_SOUTH, "b": e.BTN_EAST, "x": e.BTN_NORTH, "y": e.BTN_WEST,
       "l": e.BTN_TL, "r": e.BTN_TR, "select": e.BTN_SELECT,
       "start": e.BTN_START}
AXIS = {"up": (e.ABS_Y, 0), "down": (e.ABS_Y, 255),
        "left": (e.ABS_X, 0), "right": (e.ABS_X, 255)}


def main():
    ui = UInput(CAPS, name="Virtual SNES Pad", vendor=0x0079, product=0x0011)
    print("[pad] virtual gamepad up (Ctrl-C or 'quit' unplugs)", flush=True)
    try:
        for line in sys.stdin:
            cmd = line.strip().lower()
            if cmd in ("quit", "exit"):
                break
            if cmd in BTN:
                ui.write(e.EV_KEY, BTN[cmd], 1)
                ui.syn()
                time.sleep(0.09)
                ui.write(e.EV_KEY, BTN[cmd], 0)
                ui.syn()
                print(f"[pad] pressed {cmd}", flush=True)
            elif cmd in AXIS:
                axis, value = AXIS[cmd]
                ui.write(e.EV_ABS, axis, value)
                ui.syn()
                time.sleep(0.09)
                ui.write(e.EV_ABS, axis, 128)
                ui.syn()
                print(f"[pad] pressed {cmd}", flush=True)
            elif cmd:
                print(f"[pad] unknown: {cmd}", flush=True)
    finally:
        ui.close()
        print("[pad] unplugged", flush=True)


if __name__ == "__main__":
    main()
