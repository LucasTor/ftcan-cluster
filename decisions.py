"""Shared, UI-free decision logic for the cluster.

The frontend (cluster_qml.py SensorBridge) renders these decisions: which
tell-tales are lit, which critical alarms are active, the boot bulb-check
animation. This module is the single source for those decisions and their
thresholds. (It also fed the retired Kivy build, removed 2026-08-07 — that's
why it exists as a separate layer.) Pure Python: no Qt.
"""

import math
import os

# --- engine state gate ---
# Below this the engine is off / cranking: lambda pegs lean on ambient O2 and
# oil pressure is naturally low, so mixture/oil warnings are meaningless.
MIN_RUNNING_RPM = 500

# --- critical alarm thresholds (the bottom red banner) ---
ALARM_LEAN_LAMBDA = 1.05       # lean mixture
ALARM_OVERHEAT_C = 110         # coolant overheat
ALARM_OIL_PRESS_BAR = 1.0      # minimum oil pressure...
ALARM_OIL_PRESS_RPM = 1500     # ...only checked above this rpm (idle runs lower)
ALARM_EGT_C = 750              # any cylinder EGT above this is too hot

# --- tell-tale thresholds ---
EGT_HOT_C = ALARM_EGT_C        # hottest-cylinder EGT tell-tale
LAMBDA_LEAN = ALARM_LEAN_LAMBDA  # lambda above this = lean (red)
LAMBDA_RICH = 0.75             # lambda below this = over-rich (amber)
LAMBDA_HI = 9.99               # the wideband streams 9.999 (raw 9999) with a
                               # cold or absent sensor: readouts show "HI"
TEMP_WARN_C = 100              # coolant tell-tale (below the alarm threshold)
OIL_WARN_BAR = 0.8             # genuine loss of oil pressure (0 = no sender)
FUEL_LOW_PCT = 15              # low-fuel tell-tale (0 = no sender)
IAT_WARN_C = 58                # intake-air readout turns amber
BOOST_WARN_BAR = 1.32          # boost readout turns red
BATT_LOW_V = 11.5              # battery readout turns red
# With the throttle shut the ECU cuts fuel on overrun and lambda pegs lean
# by design (every lift-off), so "lean" only means something with the
# throttle open.
LEAN_MIN_TPS = 5.0             # % TPS above which a lean reading is a warning
# Shift point (shift lights flash, rpm readouts go red) and where the shift
# light starts filling — every layout reads these via `sensors.thr`.
SHIFT_RPM = 6000
SHIFT_LIGHT_START_RPM = 3500
# Readout colour thresholds, mirrored to QML as `sensors.thr` so the tiles
# and the tell-tales can never disagree.
THRESHOLDS = {
    "temp_warn": TEMP_WARN_C, "iat_warn": IAT_WARN_C,
    "boost_warn": BOOST_WARN_BAR, "batt_low": BATT_LOW_V,
    "egt_hot": EGT_HOT_C,
    "shift_rpm": SHIFT_RPM, "shift_start_rpm": SHIFT_LIGHT_START_RPM,
}

# --- timing ---
# After this many seconds with no CAN frame, run the animated demo loop so the
# cluster shows live values on a bench / when not connected to the car.
NO_CAN_DEMO_DELAY = 3.0

# --- ACC mode (the Pi is powered from ACC; the ECU from the ignition line) ---
# With the key at ACC only, the ECU is dead: no ignition sense, no CAN. The
# cluster then turns into a head unit (the fullscreen media screen) or, if a
# USB gamepad gets plugged in, hands the display to RetroArch (see
# tools/pi/start-can-cluster.sh). The car being ON always wins instantly.


def acc_active(state):
    """True when the car is in ACC only: the ignition line is the sole
    authority (owner's call 2026-09-29, once the wire was verified on GPIO 19).
    Key off -> media screen at once; key on -> gauges. CAN activity is NOT a
    fallback: with a broken ignition wire the dash shows the media screen even
    while driving, so keep that wire healthy."""
    return not state.io.ignition


def can_stale(state):
    """CAN was live this boot but has gone quiet: the engine readouts are
    blanked to their defaults (a frozen rpm would pass for data) until
    frames return."""
    return state.can_seen() and state.since_can() > NO_CAN_DEMO_DELAY


def demo_allowed(state):
    """The no-CAN demo drive only ever belongs on a bench: never once real
    CAN has been seen this boot, never with the ignition line live."""
    return not state.can_seen() and not state.io.ignition


def lambda_state(state):
    """'' / 'lean' / 'rich' / 'hi': the one mixture verdict every readout
    follows ('hi' = sensor not reading; never a warning)."""
    if can_stale(state):
        return ""
    if state.lambda_afr >= LAMBDA_HI:
        return "hi"
    if state.rpm <= MIN_RUNNING_RPM:
        return ""
    if state.lambda_afr > LAMBDA_LEAN:
        return "lean" if state.tps > LEAN_MIN_TPS else ""
    if state.lambda_afr < LAMBDA_RICH:
        return "rich"
    return ""


# Process exit code that asks the launcher loop to run the emulator and
# relaunch the cluster afterwards (any other code = normal systemd handling).
# Keep in sync with tools/pi/start-can-cluster.sh.
EXIT_GAME = 42


def gamepad_present():
    """True if a joystick/gamepad device is plugged in (Linux only).

    Matched via the udev by-id/by-path symlinks (`...-event-joystick`) —
    the Pi's Armbian kernel has no joydev module, so /dev/input/js* never
    exists there (kept as a fallback for other kernels). Keep in sync with
    pad_present() in tools/pi/start-can-cluster.sh.
    """
    import glob
    return bool(glob.glob("/dev/input/by-id/*-joystick")
                or glob.glob("/dev/input/by-path/*-joystick")
                or glob.glob("/dev/input/js*"))
# Start rendering live data once the gauges' startup sweep has finished.
RENDER_START_DELAY = 5.0
CHASE_HOLD = 1.6               # bulb check: seconds of everything-on after the chase

# --- startup intro sweep (both gauges and the big dial), milliseconds ---
# The whole intro must land before RENDER_START_DELAY unleashes live data.
INTRO_PAUSE_MS = 2500          # let the display come up so the sweep is visible
INTRO_SWEEP_MS = 700           # needle 0 -> full scale
INTRO_GAUGE_HOLD_MS = 600      # street gauges hold at full scale...
INTRO_DIAL_HOLD_MS = 700       # ...the detail dial holds a touch longer
INTRO_RETURN_MS = 700          # full scale -> 0
assert (INTRO_PAUSE_MS + INTRO_SWEEP_MS
        + max(INTRO_GAUGE_HOLD_MS, INTRO_DIAL_HOLD_MS)
        + INTRO_RETURN_MS) <= RENDER_START_DELAY * 1000

# --- session peaks ---
class PeakTracker:
    """Modern-car 'peak recall': highest rpm / boost / speed / EGT since
    power-on (session-only — the read-only Pi has nowhere to persist them).
    The bench demo does feed it so the tile animates, but the first real CAN
    frame after a demo episode resets the maxima, so a real drive never shows
    simulated peaks (same ownership rule as the demo media playlist)."""

    def __init__(self):
        self.reset()
        self._was_demo = False

    def reset(self):
        self.rpm = self.boost = self.speed = self.egt = 0.0

    def update(self, state, demo_active):
        if self._was_demo and not demo_active:
            self.reset()
        self._was_demo = demo_active
        self.rpm = max(self.rpm, state.rpm)
        self.boost = max(self.boost, state.map)
        self.speed = max(self.speed, state.wheel_speed_fl_kmh)
        self.egt = max(self.egt, state.egt1, state.egt2, state.egt3, state.egt4)


# --- clock ---
# The Pi has no RTC and the car no internet, so wall time comes from the GPS
# RMC sentences (gps_helper stamps gps_time_utc/_mono). RS runs UTC-3 all year
# (Brazil abolished DST in 2019).
CLOCK_UTC_OFFSET_H = -3


def clock_text(state, now_mono):
    """Wall clock 'HH:MM' extrapolated from the last GPS fix; '' before one."""
    if state.gps_time_utc <= 0:
        return ""
    t = (state.gps_time_utc + (now_mono - state.gps_time_mono)
         + CLOCK_UTC_OFFSET_H * 3600)
    m = int(t // 60) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


# --- GPS status banner (map layout) ---
# There is no mock position (removed 2026-08-13): with no module or no fix
# the map sits still, and this banner says why. "" = fix good, no banner.


def gps_banner(state):
    if not state.gps_present:
        return "NO GPS MODULE"
    if not state.gps_has_fix:
        # a fix was had this session and is gone (a tunnel, tall trees): the
        # map is standing at the last known place, not waiting for its first
        return "GPS SIGNAL LOST" if state.gps_fix_seq else "WAITING FOR GPS FIX"
    return ""


# Uncertainty (m) above which the map draws its accuracy halo and the HUD
# says "GPS ±N m": below it the marker is as good as on the spot.
GPS_ACC_SHOW_M = 10.0


def cross_text(name, dist_m):
    """'180 m' style distance to the next cross street ('' = none)."""
    if not name:
        return ""
    if dist_m >= 1000:
        return f"{dist_m / 1000:.1f} km"
    return f"{max(10, int(round(dist_m / 10.0)) * 10)} m"


# --- layouts ---
# Carousel order (the stalk gesture / 'L' key advance through it), and the
# first one is what the dash boots into. Owner's order (2026-12-26): the
# mascot, the turbo grid, then the older three and the cockpit. "turbo" and
# "cockpit" are the owner's "Turbo Dash" mockups: a grid race dash and a
# twin-dial cockpit; "mascot" is a character slot that reacts to the boost.
LAYOUT_NAMES = ["mascot", "turbo", "street", "detail", "map", "cockpit"]
STARTUP_LAYOUT = os.environ.get("LAYOUT", LAYOUT_NAMES[0])


def startup_index(names=None):
    """Resolve STARTUP_LAYOUT (a name or an index string) to a layout index."""
    names = LAYOUT_NAMES if names is None else names
    if STARTUP_LAYOUT in names:
        return names.index(STARTUP_LAYOUT)
    try:
        return int(STARTUP_LAYOUT) % len(names)
    except (ValueError, ZeroDivisionError):
        return 0


# --- tell-tale row spec ---
# (key, MDI codepoint, colour name, blinks) — icons are Material Design Icons
# codepoints; colour names resolve to each UI's theme (theme.TT_* / Theme.tt*).
# Between the turn arrows, ordered least -> most important left to right:
# plain status lights first, then armed modes, then warnings, ending with the
# you-are-breaking-the-engine criticals.
PILLS = [
    ("left",    0xF0731, "green", False),  # arrow-left-bold
    ("high",    0xF0C4C, "blue",  False),  # car-light-high
    ("fan",     0xF0210, "blue",  False),  # fan
    ("booster", 0xF0874, "amber", False),  # gauge-full (choke lever reused)
    ("2step",   0xF0238, "red",   False),  # fire
    ("fuel",    0xF0298, "red",   False),  # gas-station
    ("brake",   0xF0D5F, "red",   False),  # car-brake-parking
    ("batt",    0xF010C, "red",   False),  # car-battery
    ("lambda",  0xF0627, "red",   True),   # lambda (red lean / amber rich)
    ("egt",     0xF0E03, "red",   True),   # thermometer-chevron-up
    ("temp",    0xF03C8, "red",   True),   # coolant-temperature
    ("oil",     0xF03C7, "red",   True),   # oil (can)
    ("right",   0xF0734, "green", False),  # arrow-right-bold
]
PILL_KEYS = [p[0] for p in PILLS]


def compute_pills(state):
    """Which tell-tales are active, from the sensor state.

    Values are truthy/falsy; the lambda pill returns a colour name ("red" for
    lean / "amber" for over-rich) that overrides its default colour. Only
    signals we actually have are wired (BATT follows the alternator lamp line),
    which keeps the cluster calm rather than showing warnings we can't
    substantiate.
    """
    io = state.io
    engine = not can_stale(state)   # frozen CAN values must not light anything
    lam = {"lean": "red", "rich": "amber"}.get(lambda_state(state), False)
    return {
        "left":  io.left_indicator,
        "right": io.right_indicator,
        "high":  io.high_beam,
        "booster": io.choke,  # booster arm switch on the old choke lever
        "temp":  engine and state.engine_temp > TEMP_WARN_C,
        "egt":   engine and max(state.egt1, state.egt2, state.egt3, state.egt4) > EGT_HOT_C,
        "lambda": lam,
        # genuine loss of oil pressure only (avoid false alarms at rest)
        "oil":   engine and state.rpm > MIN_RUNNING_RPM
                 and 0 < state.oil_pressure_bar < OIL_WARN_BAR,
        "fuel":  engine and 0 < state.fuel_level < FUEL_LOW_PCT,
        "fan":   io.fan,          # relay-coil sense on GPIO (the ECU does not broadcast it)
        "2step": engine and state.two_step,
        "brake": io.parking_brake,
        "batt":  io.alternator,   # alternator warning line via GPIO (like the bulb)
    }


# --- mascot layout (`mascot`) ---
# The character in the middle of that layout mirrors the turbo: neutral off
# boost, happy on boost. Hysteresis plus a release delay keep a manifold
# pressure hovering around atmospheric (part-throttle cruise, the 2-step
# building) from strobing the face: it turns happy at once above
# MASCOT_HAPPY_ON_BAR, and goes back to neutral only after the boost has
# stayed below MASCOT_HAPPY_OFF_BAR for MASCOT_MIN_DWELL_S without a break.
# The delay is on the way out only, so the throttle cut of a gear change
# (0.15-0.3 s without boost) never drops the face in the middle of a pull,
# and the face is never late for the boost. The price: a single sample above
# the on threshold shows happy for the length of the dwell.
MASCOT_HAPPY_ON_BAR = 0.15     # boost above this -> happy, at once
MASCOT_HAPPY_OFF_BAR = 0.08    # neutral again once it has stayed below this...
MASCOT_MIN_DWELL_S = 0.5       # ...for this long without interruption
# A RED blinking tell-tale always wins -- the character must never look happy
# while the row says the engine is being hurt -- so the alert set is the
# blinking pills (one source of truth: retune a tell-tale threshold and the
# face follows). An AMBER verdict does not alert: amber is a caution, the
# only amber blinking verdict is lambda RICH, a rich mixture is ordinary
# enrichment under boost on this engine, and the owner's wish for this layout
# is "happy when there is boost" -- an amber pill must not send the character
# to its rest pose in the middle of a pull. (The pill and the LAMBDA digits
# still show the amber RICH.)
MASCOT_ALERT_KEYS = tuple(k for k, _icon, _color, blinks in PILLS if blinks)
MASCOT_CAUTION_VERDICTS = ("amber",)   # pill verdicts that do not alert
# The tell-tales are bare comparisons, so a reading sitting right at its
# threshold (coolant creeping through 100 °C, lambda hovering at the lean
# limit) switches one on and off many times a second. The alert is therefore
# entered at once but only left this long after the last sample that had it.
# The price: a tell-tale that is on for a single tick rests the character
# for this long, also in the middle of a pull.
MASCOT_ALERT_HOLD_S = 1.0
# When the boost reading becomes usable again (see map_fresh) the mascot
# still waits this long before it reacts to the boost: the readings the
# tell-tales judge come in other frames than MAP and may not be in yet, and
# a happy face must not come up ahead of a red tell-tale. (An alert needs no
# such wait: it shows in the very tick the row does.)
MASCOT_RESUME_GRACE_S = 0.25
# With a clip, the walk back to the rest pose runs this many times the
# clip's own frame rate when the character has to rest AT ONCE (an alert, or
# the engine data gone): at the clip's own rate the boost pose would stay up
# for the clip's whole length (0.58 s for the 30-frame clip) beside the red
# ring or beside readouts that already show dashes. Still a walk, not a cut:
# 0.19 s for that clip. Every other move keeps the clip's rate.
MASCOT_REST_HURRY = 3.0
MASCOT_MOODS = ("neutral", "happy", "alert")


def mascot_alert(pills):
    """True while a blinking (critical) tell-tale in ``pills`` is active with
    a red verdict. A pill's value is True, or the colour name that overrides
    its own ("red" lean / "amber" rich for lambda); amber does not alert."""
    for key in MASCOT_ALERT_KEYS:
        verdict = pills.get(key)
        if verdict and verdict not in MASCOT_CAUTION_VERDICTS:
            return True
    return False


def map_fresh(state):
    """True while the boost reading itself is current: a CAN frame carrying
    MAP arrived within NO_CAN_DEMO_DELAY. CAN activity alone does not say
    that -- the EGT-4 module and the fuel sender keep the bus alive with the
    ECU silent, and after a dropout their frames can be the first back."""
    return state.since_map() <= NO_CAN_DEMO_DELAY


class MascotGate:
    """Whether the mascot may react to the BOOST: not while there is no
    usable boost reading (the caller decides that: a CAN dropout, or the ECU
    alone silent -- ``map_fresh``), and not for the first
    MASCOT_RESUME_GRACE_S after that ends. Pure logic: feed ``sample()``
    every tick and hand the result to ``MascotMood`` as its ``boost_valid``
    and to ``MascotPose`` as its ``valid``."""

    def __init__(self):
        self._since = None    # when the readings became usable

    def sample(self, t, usable):
        if not usable:
            self._since = None
            return False
        if self._since is None:
            self._since = t
        return t - self._since >= MASCOT_RESUME_GRACE_S


class MascotMood:
    """The mascot's expression: 'neutral' / 'happy' / 'alert'.

    Pure logic (like ``BulbCheck``): feed ``sample()`` every tick and render
    the returned mood.

    * happy in the very sample the boost is above MASCOT_HAPPY_ON_BAR;
      neutral again in the first sample at which the boost has been below
      MASCOT_HAPPY_OFF_BAR for MASCOT_MIN_DWELL_S, every sample in between
      included (one sample at or above it starts the wait again). So a happy
      face lasts at least the dwell; a neutral one can be as short as the
      boost makes it.
    * ``alert`` (a red blinking tell-tale is on, ``mascot_alert``) shows at
      once and is held for MASCOT_ALERT_HOLD_S after the last sample that had
      it; what the boost did meanwhile shows when it ends.
    * ``boost_valid`` False -- no boost reading to go by (``MascotGate``) --
      or a boost that is not a finite number: never 'happy', and what the
      boost did before is forgotten. The alert is left alone: the tell-tale
      row is on screen all the same, and the character has to agree with it
      (the ECU silent while the EGT-4 module still reports a hot cylinder).
    * ``valid`` False -- nothing real to react to at all (a CAN dropout,
      where the row's engine tell-tales are dark too): 'neutral', and
      everything above is forgotten (the alert and its hold too; an alert
      input that is still on comes straight back with the next valid
      sample).
    """

    def __init__(self):
        self._happy = False
        self._low_t = None     # since when the boost has been below OFF
        self._alert_t = None   # time of the last sample with the alert on

    def sample(self, t, boost_bar, alert=False, valid=True, boost_valid=True):
        if not valid:
            self._happy = False
            self._low_t = self._alert_t = None
            return "neutral"
        if not boost_valid or not math.isfinite(boost_bar):
            self._happy = False
            self._low_t = None
        else:
            if boost_bar > MASCOT_HAPPY_ON_BAR:
                self._happy = True
            if not self._happy or boost_bar >= MASCOT_HAPPY_OFF_BAR:
                self._low_t = None
            else:
                if self._low_t is None:
                    self._low_t = t
                if t - self._low_t >= MASCOT_MIN_DWELL_S:
                    self._happy = False
                    self._low_t = None
        if alert:
            self._alert_t = t
        elif (self._alert_t is not None
              and t - self._alert_t >= MASCOT_ALERT_HOLD_S):
            self._alert_t = None
        if self._alert_t is not None:
            return "alert"
        return "happy" if self._happy else "neutral"


# With an animated clip in the slot (mascot_art.py) the POSE follows the boost
# itself, not the two-state mood: the clip's first frame is the rest pose,
# its last frame comes up at MASCOT_POSE_FULL_BAR (owner's number), and the
# frames in between are spread evenly over the boost range -- the more
# boost, the further through the clip. With 30 frames one frame is only
# 0.0231 bar wide, about the ripple of a MAP signal, so a frame, once shown,
# is held until the boost has fallen MASCOT_POSE_SLACK_BAR below where it
# came up: the character must not tremble at a steady pressure.
# The slack is wider than the ripple it has to ignore (+-0.02 bar = 0.04 bar
# peak to peak), and that makes it a guarantee, not a tuning: a pressure
# that stays inside a window narrower than the slack can move the pose one
# way only, whatever its shape or frequency (slow hunting, a square wave,
# white noise). At 0.03 bar it was narrower than the ripple, and only the
# low-pass hid that, for ripple faster than about 1.5 Hz. The low-pass stays
# for the spikes.
# What the slack costs, for the owner's 30-frame clip (bar; for another clip
# of n frames: step = 0.67 / (n - 1)):
#   leaves the rest pose at 0.125 (start + slack), back at rest at 0.080
#   frame k (2..29) comes up at 0.08 + k * 0.0231 and goes 0.045 lower
#   the last frame comes up at 0.750 and is kept down to 0.705
#   the mouth opens (frame 20 -> 21) at 0.565 and shuts again at 0.520
#   frame 1 is only ever passed through: up between 0.125 and 0.126, down
#   between 0.081 and 0.080
# From rest the character goes straight to the frame the boost has reached,
# and coming down it keeps the frame a slack above the boost until it is at
# the start, so frames 1 .. int(slack / step) - 1 are never asked for
# (slack / step is 1.95 for 30 frames): none for up to 30 frames, frame 1
# for 31-45, frames 1-2 for 46-60 (a 48-frame clip), frames 1-3 for 61-72
# (mascot_art.MAX_FRAMES). QML walks through them on the way, so nothing is
# skipped on screen.
# (at rest wherever the mood machine calls it "off boost": that also keeps
# the bench demo's 0.06 bar cruise at rest after a pull)
MASCOT_POSE_START_BAR = MASCOT_HAPPY_OFF_BAR   # at rest up to this...
MASCOT_POSE_FULL_BAR = 0.75    # ...and the last frame comes up at this
MASCOT_POSE_SMOOTH_S = 0.10    # low-pass time constant on the boost it follows
MASCOT_POSE_SLACK_BAR = 0.045  # a frame is held this far below its own boost
MASCOT_POSE_SETTLED_BAR = 0.001   # smoothed boost this close = arrived


def mascot_pose(boost_bar):
    """How far through the clip the mascot is at this boost: 0.0 .. 1.0."""
    span = MASCOT_POSE_FULL_BAR - MASCOT_POSE_START_BAR
    return min(1.0, max(0.0, (boost_bar - MASCOT_POSE_START_BAR) / span))


class MascotPose:
    """The clip frame to show: 0 (rest pose) .. count-1 (full boost).

    The boost is low-passed (MASCOT_POSE_SMOOTH_S) and measured in frames:
    x = (boost - MASCOT_POSE_START_BAR) / step, step = (MASCOT_POSE_FULL_BAR
    - MASCOT_POSE_START_BAR) / (count - 1), limited to 0 .. count-1; s is
    MASCOT_POSE_SLACK_BAR in the same unit. Then:

    * at or below the start (x <= 0) it is the rest pose, always;
    * the rest pose is kept until x reaches s (the boost is the slack above
      the start), and then the frame is int(x) at once -- which is frame 1
      only while s < 2;
    * a frame k above that one comes up when x reaches k (the last frame
      exactly at MASCOT_POSE_FULL_BAR) and goes when x falls below k - s
      (the boost is the slack below where the frame came up);
    * coming down the frame is therefore int(x + s) until the start is
      reached, which is never less than int(s): frames 1 .. int(s) - 1 are
      never returned, and frame int(s) goes only at the start (see the
      numbers above the constants).

    So a boost that stays inside any window narrower than the slack moves
    the frame in one direction only (the low-pass keeps the boost it
    follows inside the window of the boost it is given).

    Pure logic: feed ``sample()`` every tick. ``valid`` is False whenever the
    character must rest whatever the boost says: on alert (a red blinking
    tell-tale -- it must not celebrate while the row says the engine is being
    hurt), with no usable boost reading (``MascotGate``). A boost that is not
    a finite number counts as not valid for that sample: it must not get into
    the low-pass, which would never recover from it. After either, the next
    good sample is taken as it is (no blend with older ones).
    """

    def __init__(self):
        self._frame = 0
        self._boost = None     # the smoothed boost the pose follows
        self._t = 0.0

    def sample(self, now, boost_bar, count, valid=True):
        if count < 2 or not valid or not math.isfinite(boost_bar):
            self._frame, self._boost = 0, None
            return 0
        if self._boost is None or MASCOT_POSE_SMOOTH_S <= 0:
            self._boost = boost_bar          # first sample: no history to blend
        else:
            dt = max(0.0, now - self._t)
            self._boost += (boost_bar - self._boost) * (
                1.0 - math.exp(-dt / MASCOT_POSE_SMOOTH_S))
            if (not math.isfinite(self._boost)   # (1e308-size values overflow)
                    or abs(boost_bar - self._boost) < MASCOT_POSE_SETTLED_BAR):
                self._boost = boost_bar      # (a low-pass never quite arrives)
        self._t = now
        last = count - 1
        x = mascot_pose(self._boost) * last          # position, in frames
        slack = MASCOT_POSE_SLACK_BAR * last / (
            MASCOT_POSE_FULL_BAR - MASCOT_POSE_START_BAR)
        if x <= 0.0 or (self._frame == 0 and x < slack):
            self._frame = 0                           # at rest (see above)
        else:
            rising = int(x)                           # shown on the way up
            falling = min(last, int(x + slack))       # still held on the way down
            self._frame = min(max(self._frame, rising), falling)
        return self._frame


def compute_alarms(state):
    """Active critical alarms for the bottom banner."""
    alarms = []
    if state.rpm < MIN_RUNNING_RPM:
        return alarms
    if lambda_state(state) == "lean":
        alarms.append("LEAN")
    if state.engine_temp > ALARM_OVERHEAT_C:
        alarms.append("OVERHEAT")
    if (state.rpm > ALARM_OIL_PRESS_RPM
            and state.oil_pressure_bar < ALARM_OIL_PRESS_BAR):
        alarms.append("OIL PRESSURE")
    if max(state.egt1, state.egt2, state.egt3, state.egt4) > ALARM_EGT_C:
        alarms.append("EGT")
    return alarms


# --- turbo layouts: per-channel severity + the alert banner ---
# The turbo/cockpit layouts fill a readout's tile amber (warning) or red
# (critical) and spell the worst ones out in a banner. The levels reuse the
# tell-tale / readout thresholds above — never new numbers, and not the
# unused ALARM_* tier — so a tile is red exactly when the cluster already
# shows that channel red (the red pill, or the detail tile turning red) and
# amber only where it already shows amber (rich mixture, intake air).
LEVEL_OK, LEVEL_WARN, LEVEL_CRIT = 0, 1, 2
LEVEL_KEYS = ("boost", "lambda", "oil", "coolant", "iat", "egt",
              "fuel_press", "battery")
# banner order: engine-killers first — the cockpit's pill only fits two or
# three entries before it elides
ALERT_ORDER = ("oil", "coolant", "egt", "lambda", "boost", "battery",
               "iat", "fuel_press")


def channel_levels(state):
    """{channel: LEVEL_*} for the turbo layouts' tiles. All OK while CAN is
    stale (frozen values must not light anything — same rule as the
    tell-tales); a zero oil/battery reading means "no sender" and never
    alarms, and the cranking voltage dip isn't a low battery. fuel_press has
    no threshold: a low-fuel-pressure check needs the car's base pressure
    and regulator rate, which nobody has measured yet."""
    if can_stale(state):
        return dict.fromkeys(LEVEL_KEYS, LEVEL_OK)
    lam = lambda_state(state)
    oil = state.oil_pressure_bar
    egt = max(state.egt1, state.egt2, state.egt3, state.egt4)
    cranking = 0 < state.rpm <= MIN_RUNNING_RPM

    def crit(on):
        return LEVEL_CRIT if on else LEVEL_OK

    return {
        "boost": crit(state.map > BOOST_WARN_BAR),           # detail tile red
        "lambda": (LEVEL_CRIT if lam == "lean"               # pill red / amber
                   else LEVEL_WARN if lam == "rich" else LEVEL_OK),
        "oil": crit(state.rpm > MIN_RUNNING_RPM              # the OIL pill
                    and 0 < oil < OIL_WARN_BAR),
        "coolant": crit(state.engine_temp > TEMP_WARN_C),    # the TEMP pill
        "iat": LEVEL_WARN if state.air_temp > IAT_WARN_C else LEVEL_OK,
        "egt": crit(egt > EGT_HOT_C),                        # the EGT pill
        "fuel_press": LEVEL_OK,
        "battery": crit(0 < state.battery < BATT_LOW_V and not cranking),
    }


def _alert_text(key, state):
    """One banner entry, worded like the mockup (units only for °C)."""
    if key == "boost":
        return f"OVERBOOST {state.map:.2f}"
    if key == "lambda":
        verdict = "LEAN" if lambda_state(state) == "lean" else "RICH"
        return f"{verdict} MIXTURE {state.lambda_afr:.2f}"
    if key == "oil":
        return f"LOW OIL PRESSURE {state.oil_pressure_bar:.1f}"
    if key == "coolant":
        return f"COOLANT HOT {state.engine_temp:.0f}°C"
    if key == "iat":
        return f"IAT HIGH {state.air_temp:.0f}°C"
    if key == "egt":
        egt = max(state.egt1, state.egt2, state.egt3, state.egt4)
        return f"EGT HIGH {egt:.0f}°C"
    if key == "fuel_press":
        return f"FUEL PRESSURE LOW {state.fuel_pressure_bar:.1f}"
    return f"LOW VOLTAGE {state.battery:.1f}"


def alert_banner(state, levels):
    """(level, text) for the turbo layouts' banner: every critical channel —
    or, with none, every warning — worst first (ALERT_ORDER); (LEVEL_OK, "")
    when calm."""
    for level in (LEVEL_CRIT, LEVEL_WARN):
        hits = [_alert_text(k, state) for k in ALERT_ORDER
                if levels.get(k) == level]
        if hits:
            return level, " · ".join(hits)
    return LEVEL_OK, ""


class BulbCheck:
    """The boot bulb check: chase down the pill row, then everything on.

    Timed to span ``duration`` seconds total (chase + CHASE_HOLD of all-on) so
    it ends with the gauges' startup sweep. ``frame(t)`` returns
    ``(chase_running, active_dict)`` for ``t`` seconds into the check, or
    ``None`` once the single full cycle has completed.
    """

    def __init__(self, duration, keys=None, hold=CHASE_HOLD):
        self.keys = list(PILL_KEYS if keys is None else keys)
        self.step = max(0.05, (duration - hold) / len(self.keys))
        self.duration = len(self.keys) * self.step + hold

    def frame(self, t):
        if t >= self.duration:
            return None
        t %= self.duration
        if t < len(self.keys) * self.step:
            lit = int(t / self.step)
            # chase: each slot is shorter than a blink period, suspend blinking
            return True, {k: i == lit for i, k in enumerate(self.keys)}
        return False, {k: True for k in self.keys}  # all on — blink pills blink


# --- Bluetooth media toast ---
# Transient now-playing overlay along the bottom of every layout. Envelope:
# fade in, hold, fade out; a retrigger mid-display keeps the alpha continuous
# and restarts the hold.
TOAST_FADE_IN_S = 0.25
TOAST_HOLD_S = 6.0
TOAST_FADE_OUT_S = 0.6

# MDI "disc" — the album-art placeholder until AVRCP cover art lands (needs
# BlueZ >= 5.79; see CLAUDE.md "Bluetooth audio" entry)
MEDIA_ART_ICON = 0xF05EE


class MediaToast:
    """The transient now-playing / connection toast.

    Pure logic (like ``BulbCheck``): feed ``sample()`` every frame and render
    the returned ``(alpha, line1, line2)``. Fires on a track change
    (title / artist) and on phone connect (device / "CONNECTED"); hides
    instantly when the phone drops off.
    """

    def __init__(self):
        self._prev_track = None   # (title, artist) last seen (None = unseeded)
        self._connected = None    # None until the first sample
        self._t0 = None           # toast start time (None = hidden)
        self._lines = ("", "")

    def _alpha_at(self, t):
        if self._t0 is None:
            return 0.0
        dt = t - self._t0
        if dt < TOAST_FADE_IN_S:
            return dt / TOAST_FADE_IN_S
        dt -= TOAST_FADE_IN_S + TOAST_HOLD_S
        if dt < 0:
            return 1.0
        if dt < TOAST_FADE_OUT_S:
            return 1.0 - dt / TOAST_FADE_OUT_S
        return 0.0

    def _fire(self, t, line1, line2):
        # start so the fade-in resumes from the current alpha, not from 0
        self._t0 = t - TOAST_FADE_IN_S * self._alpha_at(t)
        self._lines = (line1, line2)

    def sample(self, t, connected, device, title, artist):
        """Toast alpha (0..1) and its two lines for monotonic time ``t``."""
        if connected != self._connected:
            was = self._connected
            self._connected = connected
            if connected and was is not None:
                self._fire(t, device or "BLUETOOTH", "CONNECTED")
            elif not connected:
                self._t0 = None
        track = (title, artist)
        if track != self._prev_track:
            self._prev_track = track
            if title:
                self._fire(t, title, artist)
        if self._t0 is None:
            return 0.0, "", ""
        if t - self._t0 >= TOAST_FADE_IN_S + TOAST_HOLD_S + TOAST_FADE_OUT_S:
            self._t0 = None
            return 0.0, "", ""
        return self._alpha_at(t), self._lines[0], self._lines[1]


def wifi_connected():
    """True if any wireless interface is associated/up (read from sysfs)."""
    base = "/sys/class/net"
    try:
        for iface in os.listdir(base):
            d = os.path.join(base, iface)
            if (os.path.isdir(os.path.join(d, "wireless"))
                    or os.path.exists(os.path.join(d, "phy80211"))):
                try:
                    with open(os.path.join(d, "operstate")) as f:
                        if f.read().strip() == "up":
                            return True
                except OSError:
                    continue
    except OSError:
        pass
    return False
