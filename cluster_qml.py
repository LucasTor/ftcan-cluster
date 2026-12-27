"""Car Cluster Dashboard — QML/Qt Quick build.

The CAN/GPIO/GPS reader threads write into ``model.SensorState``; here a
30 Hz timer mirrors that state into a ``SensorBridge`` QObject whose
properties QML binds to, and Qt repaints only what changed. Every property
has its own change signal and ``tick()`` emits only the ones whose value
actually moved, so a steady sensor costs no QML binding re-evaluations. All
*decision* logic lives in the shared ``decisions`` module (tell-tale states
incl. the boot bulb check, the thresholds, the media toast) plus
``demo``/``gesture``; QML is presentation only. There is no bottom alarm
banner — the critical alarms blink in the tell-tale row (owner's call,
2026-08-05).

Run standalone (gauges self-animate via the no-CAN demo; the map needs a
real GPS module — there is no mock position) or through
``start_cluster_qml.py`` for the full reader-thread setup.
"""

import os
import signal
import sys
import time

# Python-implemented updatePaintNode (map_item/ring_item) needs the
# single-threaded render loop — the threaded loop crashes into the GIL.
os.environ.setdefault("QSG_RENDER_LOOP", "basic")

from PySide6.QtCore import Property, QTimer, QUrl, Signal, Slot, QObject, Qt
from PySide6.QtGui import QGuiApplication, QCursor
from PySide6.QtQml import qmlRegisterType
from PySide6.QtQuick import QQuickView

import dial_spec
from decisions import (GPS_ACC_SHOW_M, EXIT_GAME, LAYOUT_NAMES, NO_CAN_DEMO_DELAY,
                       RENDER_START_DELAY, LEVEL_KEYS, LEVEL_OK,
                       alert_banner, channel_levels,
                       INTRO_PAUSE_MS, INTRO_SWEEP_MS, INTRO_GAUGE_HOLD_MS,
                       INTRO_DIAL_HOLD_MS, INTRO_RETURN_MS, MEDIA_ART_ICON,
                       MASCOT_REST_HURRY,
                       PILLS, BulbCheck, MascotGate, MascotMood, MascotPose,
                       MediaToast, PeakTracker,
                       THRESHOLDS, acc_active, can_stale,
                       clock_text, compute_pills, demo_allowed,
                       cross_text, gamepad_present, gps_banner, lambda_state, map_fresh,
                       mascot_alert,
                       startup_index, wifi_connected)
from map_geometry import Navigator, RoadMap
from model import SensorState
from demo import DemoFeed
from gesture import FlashHold
from map_item import MapItem
from mascot_art import MascotArt, PROVIDER_ID as MASCOT_PROVIDER
from ring_item import RingItem

DEV = os.environ.get('DEV', 'true').lower() == 'true'
# Bench preview of the ACC media screen (production enters it by itself when
# the ignition sense + CAN both say the car is off — decisions.acc_active).
ACC_FORCE = os.environ.get('ACC', '').lower() == 'true'

WIFI_POLL_MS = 3000
TICK_MS = 33            # ~30 Hz, matching the Kivy render loop
PAD_EVERY = 30          # gamepad-presence poll every N ticks (~1 Hz)

# QML-side intro sweep timing (ms), from the shared spec
_INTRO_QML = {
    "pause": INTRO_PAUSE_MS, "sweep": INTRO_SWEEP_MS,
    "gaugeHold": INTRO_GAUGE_HOLD_MS, "dialHold": INTRO_DIAL_HOLD_MS,
    "back": INTRO_RETURN_MS,
}

# state fields mirrored 1:1 as float properties (each gets its own
# <name>Changed signal; see the generation loop in SensorBridge)
_SENSOR_FLOATS = (
    "rpm", "map", "tps", "air_temp", "engine_temp", "oil_temp",
    "oil_pressure_bar", "fuel_pressure_bar", "lambda_afr", "battery",
    "fuel_level", "ethanol", "ignition_deg", "egt1", "egt2", "egt3", "egt4",
    "wheel_speed_fl_kmh",
)
# CAN-fed mirrors: shown at their defaults while CAN is stale (see
# decisions.can_stale) so a dropout never leaves a frozen rpm on screen
_CAN_FLOATS = frozenset((
    "rpm", "map", "tps", "air_temp", "engine_temp", "oil_temp",
    "oil_pressure_bar", "fuel_pressure_bar", "lambda_afr", "battery",
    "fuel_level", "ethanol", "ignition_deg", "egt1", "egt2", "egt3", "egt4",
    "wheel_speed_fl_kmh",
))
_CAN_DEFAULTS = {"lambda_afr": 1.0}


class SensorBridge(QObject):
    """QML-facing mirror of SensorState; decisions come from ``decisions``."""

    layoutChanged = Signal()
    wifiChanged = Signal()

    # ---- sensor mirror: one property + change signal per field. tick()
    # compares against the previously emitted value and fires only the signals
    # whose value moved, so bindings on steady sensors never re-evaluate ----
    _ns = locals()
    for _f in _SENSOR_FLOATS:
        _ns[_f + "Changed"] = Signal()
        # QML reads the value last mirrored by tick() (blanked while CAN
        # is stale), falling back to the raw state before the first tick
        _ns[_f] = Property(
            float, (lambda a: lambda s: s._prev.get(
                a, float(getattr(s._state, a))))(_f),
            notify=_ns[_f + "Changed"])
    del _ns, _f

    gear_labelChanged = Signal()
    gear_label = Property(str, lambda s: s._prev.get(   # "N" while CAN is stale
        "gear_label", str(s._state.gear_label)),
                          notify=gear_labelChanged)
    track_titleChanged = Signal()
    track_title = Property(str, lambda s: str(s._state.track_title),
                           notify=track_titleChanged)
    track_artistChanged = Signal()
    track_artist = Property(str, lambda s: str(s._state.track_artist),
                            notify=track_artistChanged)
    track_albumChanged = Signal()
    track_album = Property(str, lambda s: str(s._state.track_album),
                           notify=track_albumChanged)
    track_statusChanged = Signal()
    track_status = Property(str, lambda s: str(s._state.track_status),
                            notify=track_statusChanged)
    bt_deviceChanged = Signal()
    bt_device = Property(str, lambda s: str(s._state.bt_device),
                         notify=bt_deviceChanged)
    # playback position (s), extrapolated between AVRCP events in tick()
    media_posChanged = Signal()
    media_pos = Property(float, lambda s: s._media_pos, notify=media_posChanged)
    track_duration_sChanged = Signal()
    track_duration_s = Property(float,
                                lambda s: float(s._state.track_duration_s),
                                notify=track_duration_sChanged)
    # ACC head-unit mode: the car is off, the cluster is a media screen
    acc_modeChanged = Signal()
    acc_mode = Property(bool, lambda s: s._acc, notify=acc_modeChanged)
    track_art_pathChanged = Signal()
    track_art_path = Property(str, lambda s: str(s._state.track_art_path),
                              notify=track_art_pathChanged)
    bt_connectedChanged = Signal()
    bt_connected = Property(bool, lambda s: bool(s._state.bt_connected),
                            notify=bt_connectedChanged)
    # media toast (decisions.MediaToast runs in tick(); QML just renders)
    toast_alphaChanged = Signal()
    toast_alpha = Property(float, lambda s: s._toast_alpha,
                           notify=toast_alphaChanged)
    toast_line1Changed = Signal()
    toast_line1 = Property(str, lambda s: s._toast_line1,
                           notify=toast_line1Changed)
    toast_line2Changed = Signal()
    toast_line2 = Property(str, lambda s: s._toast_line2,
                           notify=toast_line2Changed)
    peak_rpmChanged = Signal()
    peak_rpm = Property(float, lambda s: s._peaks.rpm, notify=peak_rpmChanged)
    peak_boostChanged = Signal()
    peak_boost = Property(float, lambda s: s._peaks.boost,
                          notify=peak_boostChanged)
    peak_speedChanged = Signal()
    peak_speed = Property(float, lambda s: s._peaks.speed,
                          notify=peak_speedChanged)
    peak_egtChanged = Signal()
    peak_egt = Property(float, lambda s: s._peaks.egt, notify=peak_egtChanged)
    street_nameChanged = Signal()
    street_name = Property(str, lambda s: s._street_name,
                           notify=street_nameChanged)
    clock_textChanged = Signal()
    clock_text = Property(str, lambda s: s._clock_text,
                          notify=clock_textChanged)
    # map-layout GPS status banner ("" = fix good, hidden)
    # next cross street ahead on the road being driven, and how far
    cross_nameChanged = Signal()
    cross_name = Property(str, lambda s: s._cross_name,
                          notify=cross_nameChanged)
    cross_distChanged = Signal()
    cross_dist = Property(str, lambda s: s._cross_dist,
                          notify=cross_distChanged)
    # GPS uncertainty in metres, 0 while it is good (decisions.GPS_ACC_SHOW_M)
    gps_accChanged = Signal()
    gps_acc = Property(float, lambda s: s._gps_acc, notify=gps_accChanged)
    gps_bannerChanged = Signal()
    gps_banner = Property(str, lambda s: s._gps_banner,
                          notify=gps_bannerChanged)
    # mixture verdict shared by the tell-tale and every lambda readout
    # ("" / "lean" / "rich" / "hi" — hi = wideband reporting 9.999, no sensor)
    # CAN went quiet after being live: readouts show "—" (decisions.can_stale)
    can_staleChanged = Signal()
    can_stale = Property(bool, lambda s: s._can_stale, notify=can_staleChanged)
    lambda_stateChanged = Signal()
    lambda_state = Property(str, lambda s: s._lambda_state,
                            notify=lambda_stateChanged)
    # turbo/cockpit layouts: per-tile severity {channel: 0 ok / 1 warn /
    # 2 crit} and the banner spelling out the worst (decisions.channel_levels)
    levelsChanged = Signal()
    levels = Property('QVariantMap', lambda s: s._levels,
                      notify=levelsChanged)
    alert_levelChanged = Signal()
    alert_level = Property(int, lambda s: s._alert_level,
                           notify=alert_levelChanged)
    alert_textChanged = Signal()
    alert_text = Property(str, lambda s: s._alert_text,
                          notify=alert_textChanged)
    # mascot layout: the character's expression (decisions.MascotMood —
    # "neutral" off boost / "happy" on boost / "alert" under a red blinking
    # pill)
    mascot_moodChanged = Signal()
    mascot_mood = Property(str, lambda s: s._mascot_mood,
                           notify=mascot_moodChanged)
    # ...and, with an animated clip installed, which of its frames is up
    # (decisions.MascotPose: 0 = rest pose .. last = full boost)
    mascot_frameChanged = Signal()
    mascot_frame = Property(int, lambda s: s._mascot_frame,
                            notify=mascot_frameChanged)
    # readout colour thresholds (decisions.THRESHOLDS): the tiles never
    # hard-code a number the tell-tales could disagree with
    thr = Property('QVariantMap', lambda s: dict(THRESHOLDS), constant=True)
    nightChanged = Signal()
    night = Property(bool, lambda s: bool(s._state.night), notify=nightChanged)
    liveChanged = Signal()
    live = Property(bool, lambda s: s._live, notify=liveChanged)
    pill_activeChanged = Signal()
    pill_active = Property('QVariantMap', lambda s: s._pill_active,
                           notify=pill_activeChanged)
    pill_chaseChanged = Signal()
    pill_chase = Property(bool, lambda s: s._pill_chase,
                          notify=pill_chaseChanged)
    wifi = Property(bool, lambda s: s._wifi, notify=wifiChanged)

    # ---- constants for QML (colour names resolve via Theme in TopAlerts) ----
    pill_model = Property('QVariantList', lambda s: [
        {"key": k, "icon": icon, "color": color, "blinks": blinks}
        for k, icon, color, blinks in PILLS], constant=True)
    dial = Property('QVariantMap', lambda s: dict(dial_spec.QML_SPEC),
                    constant=True)
    intro = Property('QVariantMap', lambda s: dict(_INTRO_QML), constant=True)
    media_art_icon = Property(int, lambda s: MEDIA_ART_ICON, constant=True)
    # owner-supplied character artwork (mascot_art.py; resolved once at
    # startup — restart the app after changing the files): one still per
    # mood ("" = none), and the animated clip's cut frames, which QML loads
    # as image://mascot/<n> (count 0 = no clip). The clip's map also carries
    # how it is played: its own frame rate, and how much faster the walk
    # back to the rest pose runs when it has to rest at once
    # (decisions.MASCOT_REST_HURRY).
    mascot_art = Property('QVariantMap', lambda s: dict(s._art.stills),
                          constant=True)
    mascot_clip = Property('QVariantMap',
                           lambda s: dict(s._art.clip,
                                          rest_hurry=MASCOT_REST_HURRY),
                           constant=True)

    active_layout = Property(int, lambda s: s._active_layout,
                             notify=layoutChanged)
    layout_name = Property(str, lambda s: LAYOUT_NAMES[s._active_layout],
                           notify=layoutChanged)
    # carousel order: Main.qml places each layout slot by name
    layout_names = Property('QVariantList', lambda s: list(LAYOUT_NAMES),
                            constant=True)

    def __init__(self, state):
        super().__init__()
        self._state = state
        self._active_layout = startup_index(LAYOUT_NAMES)
        self._flash_hold = FlashHold()
        self._demo = DemoFeed()
        self._media_toast = MediaToast()
        self._toast_alpha = 0.0
        self._toast_line1 = ""
        self._toast_line2 = ""
        self._live = False
        self._pill_active = {}
        self._pill_chase = False
        self._wifi = False
        # the boot page is decided by a synchronous ignition read BEFORE the
        # first frame renders: car on -> gauges, ACC -> media screen, always
        # correct from frame one (with the pin unwired this reads off, so an
        # in-car boot shows media <1s until the first CAN frame; at runtime
        # CAN stays a safety net that can only ever force the gauges ON)
        if ACC_FORCE:
            self._acc = True
        elif DEV:
            self._acc = False
        else:
            try:
                from gpio_helper import ignition_on
                ign = ignition_on()
            except Exception:
                ign = False
            state.io.ignition = ign   # seed so the first ticks agree
            self._acc = not ign
        self._media_pos = 0.0
        self._pad_tick = 0
        self._peaks = PeakTracker()
        # the map's motion model (map_item reads .nav every frame); fed one
        # GPS fix at a time from tick()
        self.nav = Navigator(RoadMap())
        self._fix_seq = 0
        self._fix_pos = (0.0, 0.0)
        self._street_name = ""
        self._cross_name = ""
        self._cross_dist = ""
        self._gps_acc = 0.0
        self._clock_text = ""
        self._gps_banner = ""
        self._lambda_state = ""
        self._levels = dict.fromkeys(LEVEL_KEYS, LEVEL_OK)
        self._alert_level = LEVEL_OK
        self._alert_text = ""
        self._can_stale = False
        self._mascot_gate = MascotGate()
        self._mascot = MascotMood()
        self._mascot_mood = "neutral"
        self._pose = MascotPose()
        self._mascot_frame = 0
        self._art = MascotArt()
        self._prev = {}   # last-emitted value per property (change detection)

        # boot bulb check: chase down the row + all-on, timed to end with the
        # gauges' startup sweep (RENDER_START_DELAY), cancelled by real CAN
        self._boot_t0 = time.monotonic()
        self._bulb = BulbCheck(RENDER_START_DELAY)

    def mascot_frames(self):
        """A new image provider serving the mascot clip's frames to QML."""
        return self._art.provider()

    @Slot()
    def next_layout(self):
        """Advance to the next registered layout (wraps around)."""
        self._active_layout = (self._active_layout + 1) % len(LAYOUT_NAMES)
        self.layoutChanged.emit()

    @Slot()
    def toggle_night(self):
        """Bench/dev: flip night mode ('N' key). On the car the ECU's
        day/night broadcast overwrites this on the next frame."""
        self._state.night = not self._state.night

    # ---- 30 Hz tick ----

    def tick(self):
        now = time.monotonic()
        state = self._state

        # ACC head-unit mode (production only — the bench keeps its demo;
        # ACC=true previews). Decided from the very first tick so an ACC
        # boot opens straight into the media screen with no gauge-intro
        # flash; the ignition sense alone decides (see decisions.acc_active).
        acc = ACC_FORCE or (not DEV and acc_active(state))
        if acc != self._acc:
            print(f"[acc] {'media screen (ignition off)' if acc else 'gauges (ignition on)'}",
                  flush=True)
        self._acc = acc

        # playback position for the media screen: extrapolate from the last
        # AVRCP position event while playing (the demo re-writes the position
        # every tick and keeps the stamp at 0, so it passes through raw)
        pos = state.track_position_s
        if state.track_status == "playing" and state.track_position_mono:
            pos += now - state.track_position_mono
        dur = state.track_duration_s
        self._media_pos = min(pos, dur) if dur > 0 else pos

        # gamepad handoff: pad present at ACC hands the display to the
        # emulator via the launcher loop. Level-triggered (owner's call):
        # pad in = games, pad out = media screen — so quitting RetroArch
        # with the pad still plugged just relaunches it; unplugging (or the
        # car turning ON, which ends ACC) is what brings the cluster back.
        self._pad_tick += 1
        if self._pad_tick >= PAD_EVERY:
            self._pad_tick = 0
            if self._acc and not DEV and gamepad_present():
                print("[game] gamepad present in ACC -> emulator handoff",
                      flush=True)
                QGuiApplication.instance().exit(EXIT_GAME)

        if self._bulb is not None:
            frame = self._bulb.frame(now - self._boot_t0)
            if frame is None:         # one full cycle, then done
                self._bulb = None
                self._pill_chase, self._pill_active = False, {}
            else:
                self._pill_chase, self._pill_active = frame

        if not self._live and now - self._boot_t0 >= RENDER_START_DELAY:
            self._live = True   # gauges' startup sweep done: render live data

        if self._live:
            if self._flash_hold.sample(state.io.high_beam, now):
                print("[gesture] flash+hold -> next layout", flush=True)
                self.next_layout()
            # in production ACC the demo must stay out: the media screen shows
            # the real Bluetooth state, not the fake playlist / fake gauges
            if (state.since_can() > NO_CAN_DEMO_DELAY and demo_allowed(state)
                    and not (self._acc and not DEV)):
                demo_t = self._demo.feed(state, now)
            else:
                self._demo.reset(state)
                demo_t = None
            self._set_pills(state, demo_t)
            self._toast_alpha, self._toast_line1, self._toast_line2 = \
                self._media_toast.sample(now, state.bt_connected,
                                         state.bt_device, state.track_title,
                                         state.track_artist)
            self._peaks.update(state, demo_t is not None)
            self._feed_nav(state, now)
            self._clock_text = clock_text(state, now)
            self._gps_banner = gps_banner(state)
            self._lambda_state = lambda_state(state)
            self._can_stale = can_stale(state)
            self._levels = channel_levels(state)
            self._alert_level, self._alert_text = alert_banner(
                state, self._levels)
            # The mascot reacts to the boost only while that reading is
            # real: the demo feeding it this very tick, or a MAP frame from
            # the ECU recent enough (a live bus is not enough: the EGT-4
            # module and the fuel sender keep it alive on their own).
            # Its alert is the tell-tale row's own verdict and needs no
            # boost: it shows whenever the row does, so the two cannot
            # disagree (in a CAN dropout the row's engine tell-tales are
            # dark, and the character rests at neutral). The demo keeps
            # the row dark (see _set_pills), so it never alerts the mascot
            # either. The pose rests for as long as the mood says "alert"
            # (the mood debounces it), so those two always agree as well.
            usable = demo_t is not None or (
                not self._can_stale and map_fresh(state))
            fresh = self._mascot_gate.sample(now, usable)
            self._mascot_mood = self._mascot.sample(
                now, state.map,
                alert=demo_t is None and mascot_alert(self._pill_active),
                valid=not self._can_stale, boost_valid=fresh)
            self._mascot_frame = self._pose.sample(
                now, state.map, len(self._art.frames),
                valid=fresh and self._mascot_mood != "alert")

        self._emit_changes()

    def _feed_nav(self, state, now):
        """Hand the navigator each new GPS fix, and mirror what it knows."""
        nav = self.nav
        seq = state.gps_fix_seq
        if state.gps_has_fix:
            if seq != self._fix_seq:
                self._fix_seq = seq
                self._fix_pos = (state.lat, state.lon)
                nav.fix(state.gps_fix_mono or now, state.lat, state.lon,
                        state.gps_speed_kmh, state.heading_deg,
                        state.gps_acc_m)
            elif (state.lat, state.lon) != self._fix_pos:
                # a position written without the fix counter (bench
                # harnesses that set the fields directly)
                self._fix_pos = (state.lat, state.lon)
                nav.fix(now, state.lat, state.lon, state.gps_speed_kmh,
                        state.heading_deg, state.gps_acc_m)
        self._street_name = nav.street
        name, dist = nav.cross
        self._cross_name = name
        self._cross_dist = cross_text(name, dist)
        acc = state.gps_acc_m if state.gps_has_fix else 0.0
        self._gps_acc = float(round(acc)) if acc >= GPS_ACC_SHOW_M else 0.0

    def _emit_changes(self):
        """Fire the change signal of every property whose value moved."""
        prev = self._prev
        state = self._state
        stale = self._can_stale
        for name in _SENSOR_FLOATS:
            if stale and name in _CAN_FLOATS:
                v = _CAN_DEFAULTS.get(name, 0.0)
            else:
                v = float(getattr(state, name))
            if v != prev.get(name):
                prev[name] = v
                getattr(self, name + "Changed").emit()
        for name, v in (("gear_label", "N" if stale else str(state.gear_label)),
                        ("lambda_state", self._lambda_state),
                        ("levels", self._levels),
                        ("alert_level", self._alert_level),
                        ("alert_text", self._alert_text),
                        ("mascot_mood", self._mascot_mood),
                        ("mascot_frame", self._mascot_frame),
                        ("can_stale", self._can_stale),
                        ("night", bool(state.night)),
                        ("live", self._live),
                        ("pill_chase", self._pill_chase),
                        ("pill_active", self._pill_active),
                        ("track_title", str(state.track_title)),
                        ("track_artist", str(state.track_artist)),
                        ("track_album", str(state.track_album)),
                        ("track_status", str(state.track_status)),
                        ("track_art_path", str(state.track_art_path)),
                        ("track_duration_s", float(state.track_duration_s)),
                        ("bt_connected", bool(state.bt_connected)),
                        ("bt_device", str(state.bt_device)),
                        ("media_pos", self._media_pos),
                        ("acc_mode", self._acc),
                        ("toast_alpha", self._toast_alpha),
                        ("toast_line1", self._toast_line1),
                        ("toast_line2", self._toast_line2),
                        ("street_name", self._street_name),
                        ("cross_name", self._cross_name),
                        ("cross_dist", self._cross_dist),
                        ("gps_acc", self._gps_acc),
                        ("clock_text", self._clock_text),
                        ("gps_banner", self._gps_banner),
                        ("peak_rpm", self._peaks.rpm),
                        ("peak_boost", self._peaks.boost),
                        ("peak_speed", self._peaks.speed),
                        ("peak_egt", self._peaks.egt)):
            if v != prev.get(name):
                prev[name] = v
                getattr(self, name + "Changed").emit()

    def poll_wifi(self):
        wifi = wifi_connected()
        if wifi != self._wifi:
            self._wifi = wifi
            self.wifiChanged.emit()

    def _set_pills(self, state, demo_t):
        """Recompute the active tell-tales; with the no-CAN demo running the
        row stays dark instead (the simulated drive would light warnings on
        every lap, drowning out the boot bulb check — left running if still
        in progress)."""
        if demo_t is not None:
            if self._bulb is None:    # boot check done — dark in demo mode
                self._pill_chase = False
                self._pill_active = {}
            return
        self._bulb = None             # first real update ends the boot check
        self._pill_chase = False
        self._pill_active = compute_pills(state)


def create_app(state):
    """Build the Qt app + view + bridge (also used by capture harnesses)."""
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    qmlRegisterType(MapItem, "Cluster", 1, 0, "MapItem")
    qmlRegisterType(RingItem, "Cluster", 1, 0, "RingItem")

    bridge = SensorBridge(state)
    view = QQuickView()
    # the mascot clip's frames (the engine takes ownership of the provider;
    # the bridge keeps the frames themselves alive)
    view.engine().addImageProvider(MASCOT_PROVIDER, bridge.mascot_frames())
    # 4x MSAA smooths every drawn edge (arcs, ticks, needles, map ribbons).
    # Well within the Pi's V3D budget at 1920x720, but check the journal's
    # [map] redraw log after first deploy anyway.
    fmt = view.format()
    fmt.setSamples(4)
    view.setFormat(fmt)
    scale = 0.5 if DEV else 1.0
    view.rootContext().setContextProperty("sensors", bridge)
    view.rootContext().setContextProperty("dev_scale", scale)
    qml_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qml")
    view.setSource(QUrl.fromLocalFile(os.path.join(qml_dir, "Main.qml")))
    if view.status() == QQuickView.Error:
        raise RuntimeError("\n".join(e.toString() for e in view.errors()))
    view.resize(int(1920 * scale), int(720 * scale))
    if not DEV:
        view.setCursor(QCursor(Qt.BlankCursor))

    ticker = QTimer(bridge)
    ticker.setInterval(TICK_MS)
    ticker.timeout.connect(bridge.tick)
    ticker.start()
    wifi_timer = QTimer(bridge)
    wifi_timer.setInterval(WIFI_POLL_MS)
    wifi_timer.timeout.connect(bridge.poll_wifi)
    wifi_timer.start()
    QTimer.singleShot(1000, bridge.poll_wifi)

    return app, view, bridge


def run_cluster(state):
    """Run the cluster application against the provided sensor state.

    Returns the Qt exit code — decisions.EXIT_GAME asks the launcher loop
    (tools/pi/start-can-cluster.sh) to run the emulator and come back.
    """
    try:
        app, view, _bridge = create_app(state)
        # Ctrl-C: a KeyboardInterrupt raised inside a Qt-invoked Python slot
        # can't unwind through the C++ event loop, so SIGINT must quit the app
        # directly. The 30 Hz tick keeps Python bytecode running, which is
        # what gets the handler serviced.
        signal.signal(signal.SIGINT, lambda *_: app.quit())
        view.show()

        # one-shot boot marker: kernel uptime when the first frame hit the
        # screen — the number every boot-time change is judged by (compare
        # with the service's "Started" line in the journal). Linux only.
        def _first_frame(_done=[]):
            if _done:
                return
            _done.append(True)
            try:
                with open("/proc/uptime") as f:
                    up = float(f.read().split()[0])
            except OSError:
                return
            print(f"[boot] first frame at uptime {up:.2f}s", flush=True)
        view.frameSwapped.connect(_first_frame)
        return app.exec()
    except Exception:
        # full stack into the journal — it's the only diagnostic channel on
        # the headless Pi
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    # Standalone run: feed the map layout's position from the GPS thread as
    # well (real USB module only — without one the map shows its banner).
    from threading import Thread
    from gps_helper import read_gps

    state = SensorState()
    Thread(target=read_gps, args=(state,), daemon=True).start()
    run_cluster(state)
