"""GPS position feeder for the map layout.

Runs as a reader thread (like ``can_helper.read_can`` / ``gpio_helper.read_io``)
and writes ``lat`` / ``lon`` / ``heading_deg`` / ``gps_speed_kmh`` straight into
the shared ``SensorState``. Fields are written directly (not via
``state.update()``) so GPS activity never stamps the CAN-activity clock and
break the no-CAN demo detection.

The module is the owner's **VK-162 dongle — verified a genuine u-blox 7**
(USB ``1546:01a7``; MON-VER: ROM CORE 1.00 (59842), HW 00070000, PROTVER
14.00). Its exact udev identity is the default device path; a ``*u-blox*``
glob and the ``GPS_DEV`` env remain as fallbacks for a swapped module. Reads
NMEA 0183 — the ``$..RMC`` sentence carries fix, speed and course, and
sentences failing their checksum are dropped. The baud is auto-detected
(replacement clones of this dongle ship u-blox, CASIC, MTK or SiRF silicon —
SiRF talks 4800, the rest 9600; ``GPS_BAUD`` pins it explicitly). On every
port open we send 5 Hz fix-rate commands in the u-blox, CASIC and MTK
dialects (RAM-only; each chip ignores the dialects it doesn't speak).

There is no mock/simulated position (removed 2026-08-13, owner's call):
with no module or no fix the map sits still and ``qml/MapLayout.qml`` shows
a status banner instead, driven by ``gps_present`` / ``gps_has_fix``.
"""

import calendar
import glob
import os
import time

GPS_DEV = os.environ.get("GPS_DEV")            # explicit device path override
# the owner's module, by exact udev identity (verified on the Pi 2026-08-12)
GPS_DEFAULT_DEV = ("/dev/serial/by-id/"
                   "usb-u-blox_AG_-_www.u-blox.com_u-blox_7_-_"
                   "GPS_GNSS_Receiver-if00")
GPS_ID_GLOB = "/dev/serial/by-id/*u-blox*"     # fallback: any u-blox dongle
GPS_BAUD = os.environ.get("GPS_BAUD")          # pin a baud; empty = auto-detect
# candidate bauds, likeliest first: 9600 (u-blox/CASIC/MTK), 4800 (SiRF — the
# BU-353S4-style receivers this dongle's listing claims to replace), then the
# occasional high-rate factory config
_BAUDS = [9600, 4800, 38400, 115200]

DEVICE_POLL_S = 3      # how often to look for the module while it's absent


def _gps_dev():
    """Path of the GPS serial device, or None if not plugged in."""
    if GPS_DEV:
        return GPS_DEV if os.path.exists(GPS_DEV) else None
    if os.path.exists(GPS_DEFAULT_DEV):
        return GPS_DEFAULT_DEV
    hits = sorted(glob.glob(GPS_ID_GLOB))
    return hits[0] if hits else None


def read_gps(state):
    """Feed GPS position into the state forever (thread entry point)."""
    announced = False
    while True:
        try:
            dev = _gps_dev()
            if dev:
                announced = False
                _read_nmea(state, dev)  # returns when the port drops
            else:
                state.gps_present = False
                state.gps_has_fix = False
                if not announced:
                    print("[gps] no GPS module — waiting", flush=True)
                    announced = True
                time.sleep(DEVICE_POLL_S)
        except Exception as e:
            # clear BEFORE the back-off: the map must not sit on a stale
            # "fix" with no banner while the port is gone
            state.gps_present = False
            state.gps_has_fix = False
            print("[gps] error:", e, flush=True)
            time.sleep(3)


# 5 Hz fix-rate commands, one per chipset family found in VK-162s (clones may
# carry CASIC or MediaTek silicon instead of u-blox). Each chip obeys its own
# dialect and silently ignores the others, so all three are sent at port open.
# RAM-only settings on every family, hence resent at each open.
_RATE_5HZ_CMDS = (
    bytes.fromhex("b56206080600c80001000100de6a"),  # u-blox UBX-CFG-RATE 200ms
    b"$PCAS02,200*1D\r\n",                          # CASIC AT6558 family
    b"$PMTK220,200*2C\r\n",                         # MediaTek family
)


def _nmea_ok(line):
    """Validate the NMEA '*hh' checksum (XOR of everything between $ and *)."""
    body, star, ck = line[1:].partition("*")
    if not star:
        return False
    x = 0
    for ch in body:
        x ^= ord(ch)
    try:
        return x == int(ck[:2], 16)
    except ValueError:
        return False


def _detect_baud(dev):
    """First baud that yields a checksum-valid NMEA sentence (None if none).

    Skipped when ``GPS_BAUD`` pins a rate. Reading garbage at a wrong baud is
    harmless — lines just never validate and we move on after ~3 s.
    """
    import serial

    if GPS_BAUD:
        return int(GPS_BAUD)
    for baud in _BAUDS:
        with serial.Serial(dev, baud, timeout=1) as port:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                line = port.readline().decode("ascii", errors="replace").strip()
                if line.startswith("$") and _nmea_ok(line):
                    return baud
        print(f"[gps] no NMEA at {baud} baud", flush=True)
    return None


def _read_nmea(state, dev):
    """Read RMC sentences from a USB NMEA module until the port fails."""
    import serial  # already a dependency (pyserial)

    state.gps_present = True   # "WAITING FOR GPS FIX" while we probe bauds
    state.gps_has_fix = False
    baud = _detect_baud(dev)
    if baud is None:
        state.gps_present = False  # plugged in but mute: as good as absent
        print(f"[gps] {dev}: no valid NMEA at any baud, retrying", flush=True)
        time.sleep(3)
        return

    with serial.Serial(dev, baud, timeout=2) as port:
        print(f"[gps] reading NMEA from {dev} @ {baud}", flush=True)
        try:
            for cmd in _RATE_5HZ_CMDS:
                port.write(cmd)
        except Exception as e:
            print("[gps] 5 Hz rate config not sent:", e, flush=True)
        while True:
            line = port.readline().decode("ascii", errors="replace").strip()
            if "RMC" not in line or not line.startswith("$") or not _nmea_ok(line):
                continue
            f = line.split("*")[0].split(",")
            # $GxRMC,time,status,lat,N/S,lon,E/W,speed(kn),course,...
            if len(f) < 9:
                continue
            if f[2] != "A":
                state.gps_has_fix = False
                continue  # V = no fix yet
            try:
                lat = _nmea_deg(f[3], f[4])
                lon = _nmea_deg(f[5], f[6])
                speed = float(f[7] or 0) * 1.852
                # course is empty when stationary — keep the last one
                heading = float(f[8]) if f[8] else None
                # UTC time (f[1] hhmmss[.sss]) + date (f[9] ddmmyy): the only
                # true time source on the car (no RTC, no internet). Taken from
                # A-status sentences only — before a fix the module may report
                # a firmware-default date.
                epoch = (_rmc_epoch(f[1], f[9])
                         if len(f) > 9 and f[1] and f[9] else None)
            except (ValueError, OverflowError):
                continue  # malformed field: the flag must not say "fix"
            state.lat, state.lon = lat, lon
            state.gps_speed_kmh = speed
            if heading is not None:
                state.heading_deg = heading
            if epoch is not None:
                state.gps_time_utc = epoch
                state.gps_time_mono = time.monotonic()
            state.gps_has_fix = True


def _rmc_epoch(hms, dmy):
    """RMC UTC time (hhmmss[.sss]) + date (ddmmyy) -> epoch seconds."""
    return calendar.timegm(
        (2000 + int(dmy[4:6]), int(dmy[2:4]), int(dmy[0:2]),
         int(hms[0:2]), int(hms[2:4]), 0)) + float(hms[4:] or "0")


def _nmea_deg(v, hemi):
    """NMEA ddmm.mmmm -> signed decimal degrees."""
    v = float(v)
    deg = int(v / 100)
    dec = deg + (v - deg * 100) / 60.0
    return -dec if hemi in ("S", "W") else dec
