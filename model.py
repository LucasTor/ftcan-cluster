"""Typed, thread-safe sensor state shared between the reader threads and the UI.

The CAN and GPIO reader threads write into a single ``SensorState`` instance;
the UI bridge reads from it ~30x/s. Centralising the schema here (instead
of a bare dict of magic string keys) makes the producer/consumer contract
explicit and turns key typos into attribute errors instead of silent misses.
"""

import time
from dataclasses import dataclass, field, fields
from threading import Lock


@dataclass
class IoState:
    """Digital inputs read from the Raspberry Pi GPIO header."""

    left_indicator: bool = False
    right_indicator: bool = False
    high_beam: bool = False
    choke: bool = False
    parking_brake: bool = False
    # The ECU's 12 V supply sensed on a spare input (the Pi itself runs off
    # ACC): live = the car is ON, show gauges; dead = ACC-only, the cluster
    # drops into the media screen / game mode (see decisions.acc_active).
    ignition: bool = False
    # Alternator warning-lamp line: True = not charging (lights the BATT
    # tell-tale exactly like the original bulb: on at key-on, off once the
    # alternator excites, on again if it fails).
    alternator: bool = False
    fan: bool = False            # radiator-fan relay coil line (True = fan on)

    def update(self, values):
        """Merge a ``{pin_name: bool}`` mapping; unknown pins are ignored."""
        for key, value in values.items():
            if key in _IO_FIELDS:
                setattr(self, key, value)


@dataclass
class SensorState:
    # engine
    rpm: float = 0.0
    map: float = 0.0              # manifold pressure / boost (bar)
    tps: float = 0.0             # throttle position (%)
    air_temp: float = 0.0        # intake air temperature (°C)
    engine_temp: float = 0.0     # coolant temperature (°C)
    oil_temp: float = 0.0        # oil temperature (°C)
    oil_pressure_bar: float = 0.0
    fuel_pressure_bar: float = 0.0
    water_pressure_bar: float = 0.0
    lambda_afr: float = 1.0      # exhaust O2 / lambda
    gear: int = 0
    gear_label: str = "N"
    pit_limit: bool = False
    two_step: bool = False       # launch control / 2-step active (FTCAN launch mode)
    radiator_fan: bool = False   # cooling fan output on
    night: bool = False          # ECU day/night mode (night = dim the display)
    battery: float = 0.0         # battery voltage (V)
    fuel_level: float = 0.0      # %
    odometer_km: float = 0.0     # total distance from the ESP32 sender (0 = absent)
    ethanol: float = 0.0         # flex-fuel ethanol content (%) from the FuelTech flex sensor
    ignition_deg: float = 0.0    # ignition timing (° BTDC; negative = retard)
    # exhaust gas temperature, per cylinder (°C) — fed by the EGT-4 CAN module
    egt1: float = 0.0
    egt2: float = 0.0
    egt3: float = 0.0
    egt4: float = 0.0
    # GPS position (serial NMEA module, see gps_helper; no mock:
    # without a module/fix the fields hold their defaults and the map layout
    # shows a status banner from the two flags below)
    gps_present: bool = False    # a module is plugged in and talking
    gps_has_fix: bool = False    # last RMC was A-status (valid position)
    lat: float = 0.0             # WGS84 decimal degrees (0 = no fix yet)
    lon: float = 0.0
    heading_deg: float = 0.0     # course over ground, ° clockwise from true north
    gps_speed_kmh: float = 0.0   # ground speed from GPS
    gps_fix_seq: int = 0         # counts valid fixes (written last: a new value
                                 # means the fields above are that fix)
    gps_fix_mono: float = 0.0    # time.monotonic() when that fix was received
    gps_acc_m: float = 0.0       # horizontal uncertainty, ~1 sigma (0 = unknown)
    gps_sats: int = 0            # satellites used (GGA)
    gps_rate_hz: float = 0.0     # fixes per second actually received (0 = none)
    gps_time_utc: float = 0.0    # UTC epoch seconds from the last RMC (0 = none;
    gps_time_mono: float = 0.0   # the Pi has no RTC — GPS is the only time source)
                                 # + time.monotonic() at reception, to extrapolate
    # Bluetooth media — the paired iPhone's now-playing info over AVRCP
    # (fed by bt_media_helper; audio itself goes phone -> bluez-alsa -> ALSA)
    bt_connected: bool = False     # a phone is connected
    bt_device: str = ""            # the phone's Bluetooth name
    track_title: str = ""
    track_artist: str = ""
    track_album: str = ""
    track_status: str = ""         # "playing"/"paused"/"stopped" ("" = no player)
    track_position_s: float = 0.0  # last AVRCP position event — extrapolate while playing
    track_position_mono: float = 0.0  # monotonic stamp of that event (0 = don't
                                   # extrapolate; the demo writes fresh values
                                   # every tick so it keeps this at 0)
    track_duration_s: float = 0.0
    track_art_path: str = ""       # local JPEG of the cover (AVRCP BIP; "" = none)
    # wheel speeds (km/h)
    wheel_speed_fr_kmh: float = 0.0
    wheel_speed_fl_kmh: float = 0.0
    wheel_speed_rr_kmh: float = 0.0
    wheel_speed_rl_kmh: float = 0.0
    # digital io
    io: IoState = field(default_factory=IoState)

    def __post_init__(self):
        self._lock = Lock()
        self._last_can = 0.0  # monotonic time of the last CAN frame (0 = never)
        self._last_map = 0.0  # ...and of the last one that carried MAP (boost)
        self._last_bt = 0.0   # monotonic time a real phone was last seen connected

    def update(self, values):
        """Merge a partial mapping (e.g. a decoded CAN frame) into the state.

        Unknown keys are ignored. The CAN parser's ``lambda`` key is mapped to
        ``lambda_afr`` since ``lambda`` is a reserved word. The whole merge is
        applied under a lock so the dashboard never reads a half-updated frame.
        Also stamps the CAN-activity clock (see ``since_can``) and, when the
        mapping carries ``map``, the boost reading's own clock (``since_map``).
        """
        with self._lock:
            for key, value in values.items():
                attr = _KEY_ALIASES.get(key, key)
                if attr in _SCALAR_FIELDS:
                    setattr(self, attr, value)
        now = time.monotonic()
        if "map" in values:
            self._last_map = now
        self._last_can = now

    def can_seen(self):
        """True once any CAN frame has arrived this boot."""
        return bool(self._last_can)

    def since_can(self):
        """Seconds since the last CAN frame (``inf`` if none received yet)."""
        if not self._last_can:
            return float("inf")
        return time.monotonic() - self._last_can

    def since_map(self):
        """Seconds since the last CAN frame that carried MAP (``inf`` if none
        yet). Not the same as ``since_can``: the EGT-4 module and the fuel
        sender broadcast on their own, so the bus can be alive while the
        boost reading is old (see decisions.map_fresh)."""
        if not self._last_map:
            return float("inf")
        return time.monotonic() - self._last_map

    def stamp_bt(self):
        """Mark that a real phone is connected right now (bt_media_helper);
        the demo playlist backs off while this is fresh (see since_bt)."""
        self._last_bt = time.monotonic()

    def since_bt(self):
        """Seconds since a real phone was last seen (``inf`` if never)."""
        if not self._last_bt:
            return float("inf")
        return time.monotonic() - self._last_bt


_KEY_ALIASES = {"lambda": "lambda_afr"}
_IO_FIELDS = {f.name for f in fields(IoState)}
_SCALAR_FIELDS = {f.name for f in fields(SensorState)} - {"io"}
