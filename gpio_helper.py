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

def ignition_on():
    """One-shot synchronous ignition read, for the boot-page decision.

    The bridge calls this before the first frame renders so an ACC boot
    opens on the media screen and a car-on boot opens on the gauges — the
    reader thread's first sample would land a tick too late. Returns False
    when the pin is unwired (floating high + active-low) or off-Pi.
    """
    try:
        GPIO.setwarnings(False)  # read_io may have set the pin up already
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(Pin.IGNITION.value, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        raw = bool(GPIO.input(Pin.IGNITION.value))
        return raw if Pin.IGNITION in INVERTED else not raw
    except Exception:
        return False

def read_io(state=None):
    if state is None:
        state = SensorState()
    GPIO.setmode(GPIO.BCM)
    prev = {}
    try:
        for pin in Pin:
            GPIO.setup(pin.value, GPIO.IN, pull_up_down=GPIO.PUD_UP)

        print("[gpio] watching: " + ", ".join(f"{p.name}=GPIO{p.value}" for p in Pin),
              flush=True)

        while True:
            readings = {}
            for pin in Pin:
                raw = bool(GPIO.input(pin.value))
                active = raw if pin in INVERTED else not raw
                readings[pin.name.lower()] = active
                # log only on change so toggling a switch reveals its pin
                if prev.get(pin.name) != active:
                    prev[pin.name] = active
                    print(f"[gpio] {pin.name} (GPIO{pin.value}) -> {'ON' if active else 'off'}",
                          flush=True)
            state.io.update(readings)

            time.sleep(1 / 30)
    except Exception as e:
        print("[gpio] error:", e, flush=True)
