"""GPS position feeder for the map layout.

Runs as a reader thread (like ``can_helper.read_can`` / ``gpio_helper.read_io``)
and writes ``lat`` / ``lon`` / ``heading_deg`` / ``gps_speed_kmh`` straight into
the shared ``SensorState``. Fields are written directly (not via
``state.update()``) so GPS activity never stamps the CAN-activity clock and
break the no-CAN demo detection.

Two modules are known: the **Quectel LC29H(AA)** (dual-band L1+L5, a UART
module: on USB it shows up as whatever USB-serial bridge its carrier board
has; 115200 baud by default) that replaces the first one, the **VK-162
dongle — a genuine u-blox 7** (USB ``1546:01a7``, 9600 baud). Nothing here is
tied to either: the port is found by trying every serial device the Pi lists
under ``/dev/serial/by-id`` (``GPS_DEV`` names one outright, and is the way
to use a UART on the GPIO header, e.g. ``GPS_DEV=/dev/ttyAMA0``), and the
baud by listening for a checksum-valid NMEA sentence (``GPS_BAUD`` pins it).

Reads NMEA 0183 from any talker (``$GP``/``$GN``/...): ``RMC`` carries fix,
speed, course and time; ``GGA`` the satellite count and HDOP, from which
the position uncertainty shown on the map is estimated (``GST`` or Quectel's
``PQTMEPE`` give it directly when the module sends them). Sentences failing
their checksum are dropped.

On every port open the fix rate is asked for in each family's dialect (each
chip ignores the ones it does not speak; all are RAM-only): 10 Hz from the
Quectel, 5 Hz from u-blox 7 / CASIC / MediaTek. The Quectel is also told to
stop sending the satellite lists (GSV, GSA, GLL, VTG), which nothing here
reads and which do not fit ten times a second at 115200 baud. **The rate
actually received is measured and logged** (``[gps] fix rate 10.0 Hz``) —
that line, not the commands, says what the module does. The map does not
depend on it: the pose is dead-reckoned between fixes (map_geometry).

There is no mock/simulated position (removed 2026-08-13, owner's call):
with no module or no fix the map sits still and ``qml/MapLayout.qml`` shows
a status banner instead, driven by ``gps_present`` / ``gps_has_fix``.
"""

import calendar
import glob
import math
import os
import time

GPS_DEV = os.environ.get("GPS_DEV")            # explicit device path override
GPS_ID_DIR = "/dev/serial/by-id"
# tried first when present; any other serial device listed there comes after
_PREFERRED = ("quectel", "u-blox", "gnss", "gps")
GPS_BAUD = os.environ.get("GPS_BAUD")          # pin a baud; empty = auto-detect
# candidate bauds, likeliest first: 115200 (the LC29H's default — and a USB
# CDC receiver such as the u-blox dongle answers at any setting, so it is
# found here at once), 9600 (u-blox/CASIC/MTK UARTs), then the rarer ones
_BAUDS = [115200, 9600, 38400, 4800, 460800]

DEVICE_POLL_S = 3      # how often to look for the module while it's absent
FIX_TIMEOUT_S = 2.0    # no valid fix sentence for this long = no fix
SILENT_S = 6.0         # nothing at all from the port for this long: reopen
RATE_WINDOW_S = 10.0   # fix-rate measurement window

# position uncertainty (m, about 1 sigma) estimated as HDOP x this when the
# module reports nothing better: ~1.5 m for a dual-band L1+L5 receiver in
# the open, ~2.5 m for single-band — the larger one is the honest default
UERE_M = 2.5


def _gps_devs():
    """Candidate serial devices, likeliest first ([] = nothing plugged in)."""
    if GPS_DEV:
        return [GPS_DEV] if os.path.exists(GPS_DEV) else []
    hits = sorted(glob.glob(os.path.join(GPS_ID_DIR, "*")))

    def rank(path):
        low = os.path.basename(path).lower()
        for i, word in enumerate(_PREFERRED):
            if word in low:
                return i
        return len(_PREFERRED)
    return sorted(hits, key=rank)


def read_gps(state):
    """Feed GPS position into the state forever (thread entry point)."""
    announced = False
    turn = 0
    while True:
        try:
            devs = _gps_devs()
            if devs:
                announced = False
                dev = devs[turn % len(devs)]
                turn += 1
                _read_nmea(state, dev)  # returns when the port drops
            else:
                _clear(state, present=False)
                if not announced:
                    print("[gps] no GPS module — waiting", flush=True)
                    announced = True
                time.sleep(DEVICE_POLL_S)
        except Exception as e:
            # clear BEFORE the back-off: the map must not sit on a stale
            # "fix" with no banner while the port is gone
            _clear(state, present=False)
            print("[gps] error:", e, flush=True)
            time.sleep(3)


def _clear(state, present):
    state.gps_present = present
    state.gps_has_fix = False
    state.gps_rate_hz = 0.0


def _nmea(body):
    """Frame an NMEA command: ``$body*hh\\r\\n``."""
    x = 0
    for ch in body:
        x ^= ord(ch)
    return f"${body}*{x:02X}\r\n".encode("ascii")


# Sent at every port open; every setting is RAM-only, hence the resend. One
# family per line — a chip obeys its own dialect and ignores the others.
_SETUP_CMDS = (
    # Quectel LC29H (Airoha): 10 Hz fix. Which sentence sets it depends on
    # the firmware — $PAIR050 on most, $PQTMCFGFIXRATE on newer builds.
    _nmea("PAIR050,100"),
    _nmea("PQTMCFGFIXRATE,W,100"),
    # ... and only RMC + GGA: $PAIR062,<sentence>,<every N fixes>, with
    # 1 GLL, 2 GSA, 3 GSV, 5 VTG (0 GGA and 4 RMC stay on)
    _nmea("PAIR062,3,0"), _nmea("PAIR062,2,0"),
    _nmea("PAIR062,1,0"), _nmea("PAIR062,5,0"),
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


def _lines(port, deadline=None):
    """Yield the port's text lines; ``None`` whenever a read timed out.

    Reads whatever has arrived in one call — ``readline()`` takes the port a
    byte at a time, which at 10 Hz and 115200 baud is thousands of system
    calls a second."""
    buf = b""
    while deadline is None or time.monotonic() < deadline:
        data = port.read(max(1, min(4096, port.in_waiting or 1)))
        if not data:
            yield None
            continue
        buf += data
        if len(buf) > 8192:             # noise at a wrong baud: no line ends
            buf = buf[-256:]
        while True:
            line, nl, rest = buf.partition(b"\n")
            if not nl:
                break
            buf = rest
            yield line.decode("ascii", errors="replace").strip()


def _detect_baud(dev):
    """First baud that yields a checksum-valid NMEA sentence (None if none).

    Skipped when ``GPS_BAUD`` pins a rate. Reading garbage at a wrong baud is
    harmless — lines just never validate and we move on after ~3 s.
    """
    import serial

    if GPS_BAUD:
        return int(GPS_BAUD)
    for baud in _BAUDS:
        with serial.Serial(dev, baud, timeout=0.5) as port:
            for line in _lines(port, time.monotonic() + 3.0):
                if line and line.startswith("$") and _nmea_ok(line):
                    return baud
        print(f"[gps] {os.path.basename(dev)}: no NMEA at {baud} baud",
              flush=True)
    return None


class NmeaFeed:
    """Turns NMEA sentences into ``SensorState`` fields. No I/O: feed it
    lines and the time they arrived (``handle``), and call ``idle`` when
    none came — it is what the tests drive."""

    def __init__(self, state, log=print):
        self.state = state
        self._log = log
        self._last_fix = None       # monotonic time of the last valid fix
        self._hdop = 0.0
        self._acc = 0.0             # from GST / PQTMEPE, when sent
        self._acc_at = -1e9
        self._win_t0 = None
        self._win_n = 0
        self._rate = None
        self._acks = 0

    def handle(self, line, now):
        if not line.startswith("$") or not _nmea_ok(line):
            return
        f = line[1:].split("*")[0].split(",")
        tag = f[0]
        try:
            if tag[2:] == "RMC" and len(tag) == 5:
                self._rmc(f, now)
            elif tag[2:] == "GGA" and len(tag) == 5:
                self._gga(f)
            elif tag[2:] == "GST" and len(tag) == 5 and len(f) > 7:
                self._acc = math.hypot(float(f[6]), float(f[7]))
                self._acc_at = now
            elif tag == "PQTMEPE" and len(f) > 5:
                self._acc = float(f[5])     # EPE_2D
                self._acc_at = now
            elif tag[:4] in ("PAIR", "PQTM") and self._acks < 12:
                self._acks += 1             # the Quectel's replies, for the
                self._log(f"[gps] module says {line}", flush=True)  # journal
        except (ValueError, IndexError, OverflowError):
            pass                            # a malformed field: skip it
        self.idle(now)

    def idle(self, now):
        """No fix sentence for a while = no fix (a module that keeps
        talking but stopped fixing, or one that fell silent)."""
        if (self.state.gps_has_fix and self._last_fix is not None
                and now - self._last_fix > FIX_TIMEOUT_S):
            self.state.gps_has_fix = False
            self.state.gps_rate_hz = 0.0
            self._win_t0 = None

    def _gga(self, f):
        # $GxGGA,time,lat,N,lon,E,quality,sats,hdop,alt,M,...
        if len(f) < 9:
            return
        self.state.gps_sats = int(f[7] or 0)
        self._hdop = float(f[8] or 0)

    def _rmc(self, f, now):
        # $GxRMC,time,status,lat,N/S,lon,E/W,speed(kn),course,date,...
        if len(f) < 9:
            return
        state = self.state
        if f[2] != "A":
            state.gps_has_fix = False       # V = no fix yet
            state.gps_rate_hz = 0.0
            self._win_t0 = None
            return
        lat = _nmea_deg(f[3], f[4])
        lon = _nmea_deg(f[5], f[6])
        speed = float(f[7] or 0) * 1.852
        # course is empty when stationary — keep the last one
        heading = float(f[8]) if f[8] else None
        # UTC time (f[1] hhmmss[.sss]) + date (f[9] ddmmyy): the only true
        # time source on the car (no RTC, no internet). Taken from A-status
        # sentences only — before a fix the module may report a
        # firmware-default date.
        epoch = (_rmc_epoch(f[1], f[9])
                 if len(f) > 9 and f[1] and f[9] else None)
        if now - self._acc_at < 3.0:
            acc = self._acc
        else:
            acc = self._hdop * UERE_M       # 0 = unknown (no GGA yet)
        # the fields first, the counter last: a reader that sees a new
        # gps_fix_seq finds the whole fix in place
        state.lat, state.lon = lat, lon
        state.gps_speed_kmh = speed
        if heading is not None:
            state.heading_deg = heading
        state.gps_acc_m = acc
        if epoch is not None:
            state.gps_time_utc = epoch
            state.gps_time_mono = now
        state.gps_fix_mono = now
        state.gps_fix_seq += 1
        state.gps_has_fix = True
        self._last_fix = now
        self._count(now)

    def _count(self, now):
        if self._win_t0 is None:
            self._win_t0, self._win_n = now, 0
            return
        self._win_n += 1
        span = now - self._win_t0
        if span >= RATE_WINDOW_S or (self._rate is None and span >= 3.0):
            rate = self._win_n / span
            self.state.gps_rate_hz = rate
            if self._rate is None or abs(rate - self._rate) > 0.2 * self._rate:
                self._log(f"[gps] fix rate {rate:.1f} Hz", flush=True)
                self._rate = rate
            self._win_t0, self._win_n = now, 0



def _read_nmea(state, dev):
    """Read a serial NMEA module until the port fails or falls silent."""
    import serial  # already a dependency (pyserial)

    state.gps_present = True   # "WAITING FOR GPS FIX" while we probe bauds
    state.gps_has_fix = False
    baud = _detect_baud(dev)
    if baud is None:
        state.gps_present = False  # plugged in but mute: as good as absent
        print(f"[gps] {dev}: no valid NMEA at any baud, retrying", flush=True)
        time.sleep(3)
        return

    with serial.Serial(dev, baud, timeout=0.5) as port:
        print(f"[gps] reading NMEA from {dev} @ {baud}", flush=True)
        try:
            for cmd in _SETUP_CMDS:
                port.write(cmd)
        except Exception as e:
            print("[gps] fix-rate setup not sent:", e, flush=True)
        feed = NmeaFeed(state)
        heard = time.monotonic()
        for line in _lines(port):
            now = time.monotonic()
            if line is None:
                feed.idle(now)
                if now - heard > SILENT_S:
                    _clear(state, present=False)
                    print(f"[gps] {dev}: silent for {SILENT_S:.0f}s, "
                          "reopening", flush=True)
                    return
                continue
            heard = now
            feed.handle(line, now)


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
