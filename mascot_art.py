"""Owner-supplied artwork for the mascot layout's character slot.

The app does not draw the character: the slot (qml/Mascot.qml) shows the
owner's own files from mascot/ (see mascot/README.md), resolved ONCE at
startup -- restart the app after changing them. Two kinds:

  stills  one image per mood: neutral.* / happy.* / alert.*
  clip    one file holding the frames: mascot.png (a sprite sheet: the
          frames in rows in one PNG), mascot.webp or mascot.gif (an
          animation), else any other .gif in the folder. Its rest frame is
          shown off boost and the pose then follows the boost through the
          clip, the boost frame being reached at
          decisions.MASCOT_POSE_FULL_BAR (decisions.MascotPose picks the
          frame; the clip's own timing only limits how fast the slot may run
          through the frames). A clip replaces the neutral and happy stills;
          alert.* still applies. Optional tuning (which frames, speed, crop)
          lives next to it in mascot/mascot.json.

Decoding is Qt's own (QImageReader). WHAT THE PI CAN READ: PNG always (the
decoder is inside QtGui itself) and GIF (its plugin needs nothing else).
NOT WebP: the aarch64 PySide6-Essentials 6.7.3 wheel does carry libqwebp.so,
but that plugin is linked against the system's libwebp.so.6, and Debian 12
only has libwebp.so.7 -- it cannot load on the Pi (the wheel's x86_64 and
macOS builds have libwebp built in, so a WebP that plays on the desk shows
the placeholder in the car). Hence the PNG sheet: full alpha, exact colours,
and a decoder that is there whenever the app runs at all.

A clip is cut into frames here, once, on the GUI thread before the scene
loads: cropped, scaled and -- unless it has a transparent background --
masked to a round medallion that sits inside the boost ring. QML then only
flips between ready-made textures (image://mascot/<n>), so playback decodes
nothing.
"""
import json
import math
import os
import time

from PySide6.QtCore import QRect, QRectF, Qt, QUrl
from PySide6.QtGui import QBrush, QImage, QImageReader, QPainter
from PySide6.QtQuick import QQuickImageProvider

from decisions import MASCOT_MOODS

# MASCOT_DIR overrides the folder (capture harnesses)
MASCOT_DIR = os.environ.get("MASCOT_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "mascot")
# still formats, in order of preference when a mood has several files
STILL_EXTS = (".png", ".svg", ".webp", ".jpg", ".jpeg", ".gif")
# what a clip can be, in order of preference: the PNG sheet (the one format
# every build of Qt reads, see above), then the animations Qt decodes frame
# by frame -- WebP before GIF, which only has on/off transparency
CLIP_EXTS = (".png", ".webp", ".gif")
CLIP_NAME = "mascot"            # mascot.* wins over any other file
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CONFIG_NAME = "mascot.json"
PROVIDER_ID = "mascot"          # image://mascot/<frame number>

FRAME_PX = 500        # frames are cut no larger than the slot shows them
MAX_FRAMES = 72       # a longer clip is thinned evenly (memory: <1 MB a frame)
CUT_BUDGET_S = 2.0    # a clip too heavy to cut in this time is cut short
                      # (the frames cut so far are the clip): the dash must
                      # never wait on artwork at boot
# A sheet is one picture and is decoded in one go, which no budget can
# interrupt, so its size is checked first (72 frames of 500 px are 18 MP)
MAX_SHEET_PX = 40_000_000
MIN_CELL_PX = 16      # smaller "frames" mean the picture is not a sheet
# A sheet has no timing of its own: unless mascot.json sets "fps", the slot
# may run from the rest pose to the boost pose in this long
SHEET_TRAVEL_S = 0.58
# A frame delay of 10 ms or less means "unset" -- GIF tools write 0 or 1
# hundredths for "as fast as possible" -- and plays at 10 fps, in browsers
# and in Qt's GIF reader alike. Real durations start above that: 16-17 ms a
# frame is an ordinary 60 fps WebP.
UNSET_DELAY_MAX_MS = 10
UNSET_DELAY_MS = 100

CLIP_DEFAULTS = {
    "rest": 0,            # frame shown off boost
    "boost": -1,          # frame at full boost (negative = from the end)
    "fps": 0.0,           # source frames per second; 0 = the clip's own timing
    "frames": 0,          # sheet only: how many frames it holds; 0 = work
                          # it out from the picture (see sheet_cells)
    "shape": "auto",      # "circle" medallion, "full" frame, or "auto":
                          # full for a transparent background, else circle
    "focus": (0.5, 0.5),  # centre of the crop, 0..1 across the frame
    "zoom": 1.0,          # >1 crops tighter around the focus
}


class ClipError(Exception):
    """Why a file is not a usable clip; the text goes to the journal."""


def _say(text):
    """One journal line. It must never raise -- a file name that is not valid
    UTF-8 would, on a strict stdout -- because nothing about the artwork may
    stop the dash from starting."""
    try:
        print(text.encode("utf-8", "backslashreplace").decode("utf-8"),
              flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------- pure parts
def _number(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def clip_config(raw):
    """CLIP_DEFAULTS overlaid with whatever in the sidecar dict is usable.

    A wrong type or an out-of-range value keeps that setting's default: a
    typo in mascot.json must not cost the owner the whole clip.
    """
    cfg = dict(CLIP_DEFAULTS)
    if not isinstance(raw, dict):
        return cfg
    for key in ("rest", "boost"):
        v = raw.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            cfg[key] = v
    v = raw.get("fps")
    if _number(v) and 0 < v <= 120:
        cfg["fps"] = float(v)
    v = raw.get("frames")
    if isinstance(v, int) and not isinstance(v, bool) and 2 <= v <= 10000:
        cfg["frames"] = v
    if raw.get("shape") in ("auto", "circle", "full"):
        cfg["shape"] = raw["shape"]
    v = raw.get("focus")
    if (isinstance(v, (list, tuple)) and len(v) == 2
            and all(_number(c) for c in v)):
        cfg["focus"] = tuple(min(1.0, max(0.0, float(c))) for c in v)
    v = raw.get("zoom")
    if _number(v) and 1.0 <= v <= 8.0:
        cfg["zoom"] = float(v)
    return cfg


def frame_plan(count, rest, boost, limit=MAX_FRAMES):
    """Source frame numbers to cut, ordered rest pose -> boost pose.

    Negative numbers count from the end (-1 = the last frame), out-of-range
    ones are clamped. boost may lie before rest (the clip then plays
    backwards). More than `limit` frames are thinned evenly, both poses kept.
    """
    if count <= 0:
        return []

    def at(i):
        return min(count - 1, max(0, count + i if i < 0 else i))

    a, b = at(rest), at(boost)
    step = 1 if b >= a else -1
    plan = list(range(a, b + step, step))
    if len(plan) > limit >= 2:
        last = len(plan) - 1
        plan = [plan[round(i * last / (limit - 1))] for i in range(limit)]
    return plan


def sheet_cells(w, h, frames=0):
    """How a w x h sprite sheet divides into frames: (side, columns, rows).

    The frames are square and fill the picture in rows, left to right, top
    to bottom. Their size is not written anywhere, so it is the largest
    square that tiles the picture: side = gcd(w, h). That is right for one
    row or one column of frames and for any grid whose columns and rows
    share no factor (6 x 5). For other grids (8 x 4) mascot.json names the
    number of frames, and the side is the largest that gives at least that
    many. Raises ClipError when no such division exists.
    """
    g = math.gcd(w, h)
    sides = [g]
    if frames:
        sides = sorted((d for d in range(1, g + 1) if g % d == 0),
                       reverse=True)
    for side in sides:
        if side < MIN_CELL_PX:
            break
        if (w // side) * (h // side) >= max(1, frames):
            return side, w // side, h // side
    raise ClipError(
        f"a {w}x{h} picture does not divide into " + (
            f"the {frames} square frames {CONFIG_NAME} names" if frames
            else "square frames") + ": a sheet is rows of equal squares")


def frame_delay(ms):
    """A source frame's display time; an unset one plays at 10 fps."""
    return ms if ms > UNSET_DELAY_MAX_MS else UNSET_DELAY_MS


def clip_fps(delays_ms, plan, override=0.0):
    """Playback rate, in CUT frames per second, that keeps the clip's own pace
    (or `override` source frames per second) however much it was thinned."""
    if len(plan) < 2:
        return 0.0
    lo, hi = min(plan[0], plan[-1]), max(plan[0], plan[-1])
    if override > 0:
        seconds = (hi - lo) / override
    else:
        seconds = sum(frame_delay(d) for d in delays_ms[lo:hi]) / 1000.0
    return min(60.0, (len(plan) - 1) / max(seconds, 1e-3))


def crop_rect(w, h, focus, zoom, square):
    """(x, y, cw, ch) of the source region to keep: the frame's short side
    (square) or the whole frame, shrunk by `zoom` around `focus` and pushed
    back inside the frame where the focus sits too close to an edge."""
    if square:
        cw = ch = min(w, h) / zoom
    else:
        cw, ch = w / zoom, h / zoom
    cw, ch = max(1, round(cw)), max(1, round(ch))
    x = min(max(round(focus[0] * w - cw / 2), 0), w - cw)
    y = min(max(round(focus[1] * h - ch / 2), 0), h - ch)
    return x, y, cw, ch


# ------------------------------------------------------------ finding files
def _listing(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def find_stills(folder):
    """{mood: file URL, or "" when that mood has no image}."""
    found = {}
    for name in _listing(folder):
        stem, ext = os.path.splitext(name)
        # case-insensitive: phones and Windows exports write NEUTRAL.PNG
        stem, ext = stem.lower(), ext.lower()
        if stem in MASCOT_MOODS and ext in STILL_EXTS \
                and os.path.isfile(os.path.join(folder, name)):
            found.setdefault(stem, {}).setdefault(ext, name)
    art = {}
    for mood in MASCOT_MOODS:
        art[mood] = ""
        for ext in STILL_EXTS:
            if ext in found.get(mood, {}):
                art[mood] = QUrl.fromLocalFile(
                    os.path.join(folder, found[mood][ext])).toString()
                break
    return art


def find_clips(folder):
    """Paths that may hold the clip, best first: mascot.png / mascot.webp /
    mascot.gif, then every other .gif by name (a file named after a mood is
    that mood's still, never the clip; hidden files are nobody's artwork).
    The first one that loads is the clip."""
    named, others = [], []
    for name in _listing(folder):
        stem, ext = os.path.splitext(name)
        stem, ext = stem.lower(), ext.lower()
        if ext not in CLIP_EXTS or stem in MASCOT_MOODS \
                or name.startswith(".") \
                or not os.path.isfile(os.path.join(folder, name)):
            continue
        if stem == CLIP_NAME:
            named.append((CLIP_EXTS.index(ext), name))
        elif ext == ".gif":
            others.append(name)
    return [os.path.join(folder, n)
            for n in [name for _, name in sorted(named)] + others]


def find_clip(folder):
    """The first candidate of find_clips(), or ""."""
    return next(iter(find_clips(folder)), "")


def read_config(folder):
    """The sidecar's settings, sanitised (no file / bad JSON = defaults)."""
    path = os.path.join(folder, CONFIG_NAME)
    if not os.path.isfile(path):
        return clip_config(None)
    try:
        with open(path, encoding="utf-8") as f:
            return clip_config(json.load(f))
    except (OSError, ValueError) as e:
        _say(f"[mascot] ignoring {CONFIG_NAME}: {e}")
        return clip_config(None)


# ----------------------------------------------------------- cutting frames
def _see_through(img):
    """True when the frame has a transparent background (any clear corner)."""
    if not img.hasAlphaChannel():
        return False
    w, h = img.width() - 1, img.height() - 1
    return any(img.pixelColor(x, y).alpha() < 128
               for x, y in ((0, 0), (w, 0), (0, h), (w, h)))


def cut_frame(img, cfg, round_):
    """One source frame -> the texture the slot shows: cropped around the
    focus, never larger than FRAME_PX, and for a medallion masked to an
    anti-aliased disc (the corners must not cover the boost ring)."""
    x, y, cw, ch = crop_rect(img.width(), img.height(), cfg["focus"],
                             cfg["zoom"], round_)
    part = img.copy(QRect(x, y, cw, ch)).convertToFormat(
        QImage.Format_ARGB32_Premultiplied)
    if max(cw, ch) > FRAME_PX:      # shrink only: the GPU does any upscaling
        part = part.scaled(FRAME_PX, FRAME_PX, Qt.KeepAspectRatio,
                           Qt.SmoothTransformation)
    if not round_:
        return part
    side = part.width()
    disc = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
    disc.fill(Qt.transparent)
    p = QPainter(disc)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(part))        # the frame itself is the fill
    p.drawEllipse(QRectF(0, 0, side, side))
    p.end()
    return disc


def _head(path, n=16):
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def _reads(fmt):
    """True when this build of Qt can decode the image format `fmt`."""
    return fmt in (bytes(f).lower() for f in QImageReader.supportedImageFormats())


def load_clip(path, cfg, budget_s=CUT_BUDGET_S):
    """Cut the clip. Returns (frames ordered rest -> boost, fps, round), at
    least two frames; raises ClipError when the file holds no usable clip.
    What the file IS goes by its content, not its name: a PNG is a sprite
    sheet (load_sheet), anything else an animation (load_animation)."""
    if _head(path).startswith(PNG_MAGIC):
        return load_sheet(path, cfg, budget_s)
    return load_animation(path, cfg, budget_s)


def _blank(img):
    """True when the picture is fully transparent."""
    if not img.hasAlphaChannel():
        return False
    a = img.convertToFormat(QImage.Format_Alpha8)
    line, w = a.bytesPerLine(), a.width()
    data = bytes(a.constBits())
    return not any(any(data[y * line:y * line + w])
                   for y in range(a.height()))


def load_sheet(path, cfg, budget_s=CUT_BUDGET_S):
    """load_clip() for a sprite sheet: one PNG holding the frames as equal
    squares in rows, rest pose first (sheet_cells). The picture is decoded
    whole, then each planned frame is cut out of it; the budget covers the
    cutting. Empty squares at the end of the last row are not frames."""
    t0 = time.monotonic()
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    size = reader.size()
    w, h = size.width(), size.height()
    if w < 1 or h < 1:
        raise ClipError("not a picture Qt can decode")
    side, cols, rows = sheet_cells(w, h, cfg["frames"])
    if cols * rows < 2:
        raise ClipError(
            "a single frame is not a clip (a still picture is named "
            "neutral.* / happy.*; a sheet holds its frames as equal squares "
            f'in rows -- one whose columns and rows share a factor needs '
            f'"frames" in {CONFIG_NAME})')
    if w * h > MAX_SHEET_PX:
        raise ClipError(
            f"a {w}x{h} sheet is too big to read at boot (over "
            f"{MAX_SHEET_PX // 1_000_000} megapixels): {FRAME_PX} px a "
            "frame is all the slot shows")
    sheet = reader.read()
    if sheet.isNull():
        raise ClipError(f"not a picture Qt can decode ({reader.errorString()})")

    def cell(n):
        return sheet.copy(QRect(n % cols * side, n // cols * side, side, side))

    count = cfg["frames"] or cols * rows
    if not cfg["frames"]:
        while count > 1 and _blank(cell(count - 1)):
            count -= 1
    plan = frame_plan(count, cfg["rest"], cfg["boost"])
    if len(plan) < 2:
        raise ClipError(
            "it holds a single frame, and that is not a clip" if count < 2
            else f"{CONFIG_NAME} makes rest and boost the same frame")
    round_ = cfg["shape"] == "circle" or (
        cfg["shape"] == "auto" and not _see_through(cell(0)))
    frames = []
    for n in plan:
        if frames and time.monotonic() - t0 > budget_s:
            break
        frames.append(cut_frame(cell(n), cfg, round_))
    if len(frames) < len(plan):
        got = f"{budget_s:g} s got through {len(frames)} of {len(plan)} frames"
        if len(frames) < 2:
            raise ClipError(f"too heavy to cut at boot ({got}, not as far "
                            "as a rest pose and one more): shrink or trim it")
        _say(f"[mascot] {os.path.basename(path)} is too heavy to cut at boot "
             f"({got}): using {len(frames)} of the {len(plan)} planned "
             "frames, so it stops short of its boost pose -- shrink or trim it")
    kept = plan[:len(frames)]
    if cfg["fps"] > 0:
        fps = clip_fps([], kept, cfg["fps"])
    else:
        fps = (len(kept) - 1) / SHEET_TRAVEL_S
    return frames, fps, round_


def load_animation(path, cfg, budget_s=CUT_BUDGET_S):
    """load_clip() for an animated file (WebP, GIF).

    GIF frames build on one another, so the file is decoded front to back,
    as far as the last planned frame, and only the planned frames are kept,
    each cut straight away. Two things can end the reading early:

    - the file stops before the frames its header promises (a broken copy):
      the plan is made again on the frames it really has, once;
    - the time budget runs out (a clip too heavy for boot): the frames cut
      so far are the clip -- it then ends short of its boost pose -- as long
      as the rest pose is among them.
    """
    t0 = time.monotonic()
    count = QImageReader(path).imageCount()
    late = False
    for _ in range(2):
        reader = QImageReader(path)
        reader.setDecideFormatFromContent(True)
        plan = frame_plan(count, cfg["rest"], cfg["boost"])
        wanted = set(plan)
        need = max(plan, default=-1) + 1    # reads this plan takes
        cut, delays, round_ = {}, [], False
        for n in range(need):
            if n and time.monotonic() - t0 > budget_s:
                late = True
                break
            img = reader.read()
            if img.isNull():
                break
            delays.append(reader.nextImageDelay())
            if n == 0:
                round_ = cfg["shape"] == "circle" or (
                    cfg["shape"] == "auto" and not _see_through(img))
            if n in wanted:
                cut[n] = cut_frame(img, cfg, round_)
        if late or len(delays) >= need:
            break
        count = len(delays)         # the file ends early: plan on what it has
    if not delays:
        if _head(path)[8:12] == b"WEBP" and not _reads(b"webp"):
            raise ClipError(
                "this build of Qt cannot read WebP (on the Pi its plugin "
                "needs libwebp.so.6, which Debian 12 does not have): pack "
                "the clip as a PNG sheet, mascot.png -- see mascot/README.md")
        raise ClipError("not an animation Qt can decode")
    if len(plan) < 2:
        raise ClipError(
            "a single frame is not a clip (a still picture is named "
            "neutral.* / happy.*)" if count < 2 else
            f"{CONFIG_NAME} makes rest and boost the same frame")
    kept = [n for n in plan if n in cut]
    if late:
        got = f"{budget_s:g} s got through {len(delays)} of {need} frames"
        if len(kept) < 2 or kept[0] != plan[0]:
            raise ClipError(f"too heavy to cut at boot ({got}, not as far "
                            "as a rest pose and one more): shrink or trim it")
        _say(f"[mascot] {os.path.basename(path)} is too heavy to cut at boot "
             f"({got}): using {len(kept)} of the {len(plan)} planned frames, "
             "so it stops short of its boost pose -- shrink or trim it")
    elif len(kept) < 2 or kept[0] != plan[0]:
        raise ClipError(f"only {len(delays)} of its frames decode")
    frames = [cut[n] for n in kept]
    return frames, clip_fps(delays, kept, cfg["fps"]), round_


class FrameProvider(QQuickImageProvider):
    """Hands the cut frames to QML as image://mascot/<n>."""

    def __init__(self, frames):
        super().__init__(QQuickImageProvider.Image)
        self._frames = frames

    def requestImage(self, id, size, requestedSize):
        try:
            n = int(id)
        except ValueError:
            return QImage()
        if not 0 <= n < len(self._frames):
            return QImage()
        img = self._frames[n]
        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        return img


class MascotArt:
    """Everything the slot can show, resolved once at startup. Nothing in
    here can fail the app: whatever goes wrong, the slot gets less artwork
    (in the end the placeholder face) and the journal says why."""

    def __init__(self, folder=None):
        self.stills = dict.fromkeys(MASCOT_MOODS, "")
        self.frames, self.fps, self.round = [], 0.0, False
        try:
            self._load(MASCOT_DIR if folder is None else folder)
        except Exception as e:      # artwork must never stop the dash
            self.frames, self.fps, self.round = [], 0.0, False
            _say(f"[mascot] artwork problem, carrying on without: {e!r}")

    def _load(self, folder):
        self.stills = find_stills(folder)
        paths = find_clips(folder)
        cfg = read_config(folder) if paths else None
        for path in paths:              # the first one that loads is the clip
            name = os.path.basename(path)
            t0 = time.monotonic()
            try:
                frames, fps, round_ = load_clip(path, cfg)
            except ClipError as e:
                _say(f"[mascot] not using {name}: {e}")
                continue
            self.frames, self.fps, self.round = frames, fps, round_
            f = frames[0]
            _say(f"[mascot] {name}: {len(frames)} frames "
                 f"{f.width()}x{f.height()}, {fps:.1f} fps, "
                 f"{'medallion' if round_ else 'full frame'}, cut in "
                 f"{time.monotonic() - t0:.2f}s")
            return

    @property
    def clip(self):
        """What QML needs to know about the clip (count 0 = there is none)."""
        return {"count": len(self.frames), "fps": self.fps,
                "round": self.round}

    def provider(self):
        return FrameProvider(self.frames)
