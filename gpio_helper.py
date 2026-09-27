import threading
import time
from enum import Enum
import RPi.GPIO as GPIO

from model import SensorState

class Pin(Enum):
    HIGH_BEAM = 6
    LEFT_INDICATOR = 21
    RIGHT_INDICATOR = 16
    CHOKE = 13
    PARKING_BRAKE = 5
    # The ECU's 12V line sensed on the old input B: the Pi runs off ACC, so
    # this is what says the car is ON (vs. ACC-only head-unit mode). If the
    # wire lands on another input, rename that one instead (`./logs.sh gpio`).
    IGNITION = 20
    D = 19
    E = 26

# Switches read active-low (pull-up + switch to ground) by default. Pins listed
# here are wired the opposite way and read active-high (inverted).
INVERTED = {Pin.CHOKE}

_gpio_lock = threading.Lock()   # setup and reads never interleave across threads
_setup_done = False


def _setup_all():
    global _setup_done
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    for pin in Pin:
        GPIO.setup(pin.value, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    _setup_done = True


def _read(pin):
    raw = bool(GPIO.input(pin.value))
    return raw if pin in INVERTED else not raw


def ignition_on():
    """One-shot synchronous ignition read, for the boot-page decision.

    The bridge calls this before the first frame renders so an ACC boot
    opens on the media screen and a car-on boot opens on the gauges — the
    reader thread's first sample would land a tick too late. Returns False
    when the pin is unwired (floating high + active-low) or off-Pi. Shares
    the reader's lock: re-running setup() while read_io polls would make
    its input() raise mid-reclaim.
    """
    try:
        with _gpio_lock:
            if not _setup_done:
                _setup_all()
            return _read(Pin.IGNITION)
    except Exception as e:
        print("[gpio] ignition read failed (treated as off):", e, flush=True)
        return False


def read_io(state=None):
    """Poll the switch inputs at 30 Hz forever (thread entry point). Any
    error (a second instance holding the lines, a driver hiccup) is logged
    and retried — the tell-tales must never silently stick."""
    if state is None:
        state = SensorState()
    prev = {}
    announced = False
    last_err = None
    while True:
        try:
            with _gpio_lock:
                _setup_all()
            if not announced:
                print("[gpio] watching: "
                      + ", ".join(f"{p.name}=GPIO{p.value}" for p in Pin),
                      flush=True)
                announced = True
            last_err = None
            while True:
                with _gpio_lock:
                    readings = {pin.name.lower(): _read(pin) for pin in Pin}
                for pin in Pin:
                    active = readings[pin.name.lower()]
                    # log only on change so toggling a switch reveals its pin
                    if prev.get(pin.name) != active:
                        prev[pin.name] = active
                        print(f"[gpio] {pin.name} (GPIO{pin.value}) -> "
                              f"{'ON' if active else 'off'}", flush=True)
                state.io.update(readings)
                time.sleep(1 / 30)
        except Exception as e:
            if str(e) != last_err:
                print("[gpio] error:", e, "— retrying every 2s", flush=True)
                last_err = str(e)
            time.sleep(2)
