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
    # The ECU's 12V line sensed on a spare input: the Pi runs off ACC, so
    # this is what says the car is ON (vs. ACC-only head-unit mode).
    # Journal 2026-09-29: this input follows the key (ON from key-on through
    # cranking and idle, off at key-off) — the wires landed swapped vs. the
    # first guess (ignition on old D, alternator on old B).
    IGNITION = 19
    # Alternator charge state, via a ready-made PC817 module (input GND-
    # referenced) sensing D+ on the alternator side of the 33 ohm excitation
    # resistor: module input on = D+ high = CHARGING. The field must read
    # True = NOT charging (lights the BATT pill like the lamp), so depending
    # on the module's output polarity it is in INVERTED (2026-09-29: raw
    # reading off with key on / engine off, so inverted = lamp lit there).
    # Whether it trips once the alternator charges is still to be seen
    # with the engine running — if the pill never goes out, the module is
    # not seeing D+ high (wire its input across the 33 ohm instead).
    ALTERNATOR = 20
    # Radiator-fan relay coil sensed through a PC817 module (same pattern as
    # the alternator): the ECU broadcasts NOTHING that follows the fan output
    # (verified 2026-09-29 across relay on/off with a live 90 s trace), so
    # the FAN pill reads this wire. Unwired = pull-up = off = pill dark.
    # Polarity depends on the module: if it reads ON with the relay off, add
    # it to INVERTED.
    FAN = 26

# Switches read active-low (pull-up + switch to ground) by default. Pins listed
# here are wired the opposite way and read active-high (inverted).
# PARKING_BRAKE: read inverted on the car 2026-09-29 (owner's report).
# ALTERNATOR: the module senses D+ (high = charging), but the field means
# "not charging" (lamp lit), so the raw reading is inverted.
INVERTED = {Pin.CHOKE, Pin.PARKING_BRAKE, Pin.ALTERNATOR}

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
