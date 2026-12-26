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
and a decoder that is there whenever the app runs at all. A still in a
format this build cannot read is passed over the same way (find_stills).

A clip is cut into frames here, once, on the GUI thread before the scene
loads: cropped, scaled and -- unless it has a transparent background --
masked to a round medallion that sits inside the boost ring. QML then only
flips between ready-made textures (image://mascot/<n>), so playback decodes
nothing.

WHAT THE DASH MAY WAIT FOR. All of this runs before the first frame, so
every step is bounded and none of it can raise out of MascotArt():

  - a candidate over MAX_FILE_BYTES is refused by its size alone; any other
    is read into memory once (the bytes are also its journal id);
  - what a file IS goes by its first bytes, never its name, and only a PNG,
    a GIF or a WebP is ever handed to a decoder (an SVG, an icon or a TIFF
    under a clip's name is refused unread);
  - a file with a single frame is refused before anything is decoded, and
    so are frames over MAX_FRAME_PX / a sheet over MAX_SHEET_PX;
  - reading, scanning and cutting share CUT_BUDGET_S -- ONE budget for all
    the candidates together: each gets what the ones before it left, and
    none is started once it is gone. When the time is up the frames cut so
    far are the clip. The clock is looked at between frames, so what one
    frame can cost has to be bounded some other way: a sheet's one picture
    and a WebP frame by the pixel caps above (their decoders do a fixed
    amount of work per pixel), a GIF frame by the clock itself (_Timed --
    its decoder works through whatever the data expands to, canvas or not,
    so no cap on the file or the canvas bounds it);
  - mascot.json over MAX_CONFIG_BYTES is not read, and nothing in it can
    cost the clip: an unusable value keeps its default, and says so;
  - every candidate that is passed over is looked at, but only the first
    MAX_REFUSAL_LINES get a journal line each (a folder full of stray .gif
    files must not flood the journal).

The journal ends with one line saying what the slot will show: the clip
(with an id that tells two versions of a file apart), the stills, or the
placeholder face.
"""
import json
import math
import os
import statistics
import time
import zlib
from itertools import takewhile

from PySide6.QtCore import QBuffer, QIODevice, QRect, QRectF, Qt, QUrl
from PySide6.QtGui import QBrush, QImage, QImageReader, QPainter
from PySide6.QtQuick import QQuickImageProvider

from decisions import MASCOT_MOODS

# MASCOT_DIR overrides the folder (capture harnesses)
MASCOT_DIR = os.environ.get("MASCOT_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "mascot")
# still formats, in order of preference when a mood has several files
STILL_EXTS = (".png", ".svg", ".webp", ".jpg", ".jpeg", ".gif")
# the Qt image format behind each of them (QImageReader.supportedImageFormats)
STILL_FORMATS = {".png": b"png", ".svg": b"svg", ".webp": b"webp",
                 ".jpg": b"jpeg", ".jpeg": b"jpeg", ".gif": b"gif"}
# what a clip can be, in order of preference: the PNG sheet (the one format
# every build of Qt reads, see above), then the animations Qt decodes frame
# by frame -- WebP before GIF, which only has on/off transparency
CLIP_EXTS = (".png", ".webp", ".gif")
CLIP_NAME = "mascot"            # mascot.* wins over any other file
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
GIF_MAGICS = (b"GIF87a", b"GIF89a")
CONFIG_NAME = "mascot.json"
PROVIDER_ID = "mascot"          # image://mascot/<frame number>

FRAME_PX = 500        # frames are cut no larger than the slot shows them
MAX_FRAMES = 72       # a longer clip is thinned evenly (memory: <1 MB a frame)
CUT_BUDGET_S = 2.0    # a clip too heavy to cut in this time is cut short
                      # (the frames cut so far are the clip): the dash must
                      # never wait on artwork at boot
# A candidate bigger than this is not opened at all (the real 30-frame sheet
# is 4.5 MB): the file is read whole, and from a cold SD card that alone is
# about a second at this size
MAX_FILE_BYTES = 64_000_000
MAX_CONFIG_BYTES = 64_000       # mascot.json is a few lines
# The candidates are tried in turn until one loads or CUT_BUDGET_S is used
# up (a folder full of stray .gif files must not be read end to end at
# boot). Each refusal is a journal line, but only this many of them: the
# rest are counted in one line
MAX_REFUSAL_LINES = 8
# A sheet is one picture and is decoded in one go, which no budget can
# interrupt, so its size is checked first (72 frames of 500 px are 18 MP)
MAX_SHEET_PX = 40_000_000
# The first frame of a WebP is decoded and cut whatever the clock says (the
# clock stops a GIF inside any frame, the first included: _Timed), and what
# a frame costs to cut goes by its size as well, so the size is checked
# before anything is decoded. 64 MP is an 8000x8000 canvas: the
# largest clip the reviews still counted as legal (a GIF with small frames
# on such a canvas), a little under what Qt itself allows a picture (256 MB
# = 67 MP). It is a bound, not a comfortable one: a FULL frame of that size
# takes about 0.6 s to decode and cut on a desktop CPU and 250 MB of memory,
# and the budget is only looked at between frames, so a clip of such frames
# can keep the dash waiting that much longer than CUT_BUDGET_S
MAX_FRAME_PX = 64_000_000
MIN_CELL_PX = 16      # smaller "frames" mean the picture is not a sheet
# A sheet has no timing of its own: unless mascot.json sets "fps", the slot
# may run from the rest pose to the boost pose in this long. (MAX_FPS is not
# applied to that: a sheet of more than 35 frames gets a rate above it, and
# the slot then steps over frames -- which is what keeps the time.)
SHEET_TRAVEL_S = 0.58
# ...and no clip, whatever its own timing or mascot.json says, may take longer
# than this from the rest pose to the boost pose: the clip's pace is the speed
# limit of the pose, and a pose that cannot keep up with the boost is wrong
MAX_TRAVEL_S = 1.5
MAX_FPS = 60.0        # the panel shows no more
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


def _show(text):
    """`text` as it may stand in ONE journal line: control characters (a
    newline in a file name would start a line of its own) and the bytes of a
    file name that is not valid UTF-8 are written as escapes."""
    if text.isprintable():
        return text
    out = []
    for c in text:
        o = ord(c)
        if 0xDC80 <= o <= 0xDCFF:       # an undecodable byte (surrogateescape)
            out.append(f"\\x{o - 0xDC00:02x}")
        elif c.isprintable():
            out.append(c)
        else:
            out.append(c.encode("unicode_escape").decode("ascii"))
    return "".join(out)


def _size(n):
    """A file size for the journal."""
    return f"{n / 1e6:.0f} MB" if n >= 1e6 else f"{n / 1e3:.0f} kB"


def _plain(x):
    """A duration or rate for the journal, without exponents where a
    person would not write one."""
    if x >= 1e6:
        return f"{x:.0e}"
    return f"{x:.0f}" if x >= 100 else f"{x:.3g}"


def _say(text):
    """One journal line, whatever is in `text`. It must never raise --
    nothing about the artwork may stop the dash from starting."""
    try:
        line = _show(str(text))
        try:
            print(line, flush=True)
        except UnicodeError:            # a stdout that cannot take the text
            print(line.encode("ascii", "backslashreplace").decode("ascii"),
                  flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------- pure parts
def _number(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except OverflowError:               # an integer no float can hold
        return False


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _brief(v):
    """A value of mascot.json as the journal may quote it."""
    if isinstance(v, (list, dict)):
        return "a list" if isinstance(v, list) else "an object"
    try:
        text = json.dumps(v)
    except Exception:
        return "?"
    return text if len(text) <= 24 else text[:21] + "..."


def clip_config(raw, ignored=None):
    """CLIP_DEFAULTS overlaid with whatever in the sidecar dict is usable.

    A wrong type or an out-of-range value keeps that setting's default: a
    typo in mascot.json must not cost the owner the whole clip. Each entry
    that is NOT used (wrong type, out of range, unknown name) is described
    in `ignored`, when the caller passes a list for it (read_config does,
    and puts them in the journal).
    """
    cfg = dict(CLIP_DEFAULTS)
    bad = [] if ignored is None else ignored
    if not isinstance(raw, dict):
        if raw is not None:
            bad.append('everything (it must be one {"name": value, ...} '
                       'object)')
        return cfg

    def take(key, good, want, as_=lambda v: v):
        if key not in raw:
            return
        v = raw[key]
        if good(v):
            cfg[key] = as_(v)
        else:
            bad.append(f'"{key}": {_brief(v)} ({want})')

    for key in ("rest", "boost"):
        take(key, _whole, "a whole number is needed")
    # 0 is the default for both: "the clip's own timing" / "work it out"
    take("fps", lambda v: _number(v) and 0 <= v <= 120,
         "a number from 0 to 120 is needed", float)
    take("frames", lambda v: _whole(v) and (v == 0 or 2 <= v <= 10000),
         "0 or a whole number from 2 to 10000 is needed")
    take("shape", lambda v: isinstance(v, str)
         and v in ("auto", "circle", "full"),
         'it is "auto", "circle" or "full"')
    take("focus", lambda v: isinstance(v, (list, tuple)) and len(v) == 2
         and all(_number(c) for c in v), "two numbers are needed",
         lambda v: tuple(min(1.0, max(0.0, float(c))) for c in v))
    take("zoom", lambda v: _number(v) and 1.0 <= v <= 8.0,
         "a number from 1 to 8 is needed", float)
    for key in raw:
        if key not in CLIP_DEFAULTS:
            name = str(key)
            bad.append(f'"{name if len(name) <= 24 else name[:21] + "..."}" '
                       "(not a setting)")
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


def _own_fps(delays_ms, plan, override=0.0):
    """clip_fps() before its limits: the rate that keeps the clip's own pace
    (0.0 when there is no clip)."""
    if len(plan) < 2:
        return 0.0
    lo, hi = min(plan[0], plan[-1]), max(plan[0], plan[-1])
    if override > 0:
        seconds = (hi - lo) / override
    else:
        held = [frame_delay(d) for d in delays_ms[lo:hi]] or [UNSET_DELAY_MS]
        seconds = statistics.median(held) * (hi - lo) / 1000.0
    return (len(plan) - 1) / max(seconds, 1e-3)


def clip_fps(delays_ms, plan, override=0.0):
    """Playback rate, in CUT frames per second, that keeps the clip's own pace
    (or `override` source frames per second) however much it was thinned.

    The pace is the MEDIAN frame delay times the number of steps: a clip that
    holds one frame for a while (its first one, usually) is not slow, and the
    hold must not slow the pose. Two limits: never above MAX_FPS, and never
    so slow that rest pose -> boost pose takes longer than MAX_TRAVEL_S.
    """
    own = _own_fps(delays_ms, plan, override)
    if own <= 0:
        return 0.0
    return min(MAX_FPS, max(own, (len(plan) - 1) / MAX_TRAVEL_S))


def _pace(name, delays_ms, plan, override=0.0):
    """clip_fps(), with a journal line when the MAX_TRAVEL_S limit made the
    clip faster than its file (or mascot.json) says."""
    own = _own_fps(delays_ms, plan, override)
    fps = clip_fps(delays_ms, plan, override)
    if own > 0 and fps > own * 1.001:
        whose = f'the "fps" of {CONFIG_NAME}' if override > 0 \
            else "its own timing"
        _say(f"[mascot] {name}: at {whose} rest pose -> boost pose would "
             f"take {_plain((len(plan) - 1) / own)} s; the slot allows "
             f"{MAX_TRAVEL_S:g} s, so it runs at {fps:.1f} fps instead of "
             f"{_plain(own)}")
    return fps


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


# How a GIF's data ends (gif_frames)
GIF_TRAILER = "trailer"     # with its trailer byte: the file is whole
GIF_CUT = "cut"             # before the trailer came: the file is cut short
GIF_JUNK = "junk"           # at a byte that starts no block: damaged
GIF_SLOW = "slow"           # not known: the walk ran out of time
_STRIDE = range(8192)


def _palette(flags):
    """Bytes of the colour table a GIF flags byte announces."""
    return 3 << ((flags & 7) + 1) if flags & 0x80 else 0


def gif_frames(data, deadline=None):
    """(number of COMPLETE pictures in a GIF, how its data ends).

    Qt's GIF reader hands out the picture whose data is cut off as if it
    were whole -- half drawn, and counted -- so a damaged copy would put a
    half-drawn frame up as the boost pose. This walks the block structure
    instead (header, screen descriptor, colour tables, extension blocks,
    image descriptors with their data sub-blocks, trailer) and counts a
    picture only once its last sub-block is there AND the next block, or
    the trailer, starts behind it. That second half is for the copy whose
    lost end reads as zeros (an interrupted copy, a hole in the file): the
    cut picture's chain of sub-blocks runs into the zeros and "ends" at the
    first of them, and only what follows gives it away. So a file without
    its trailer never keeps its last picture, and neither does a picture
    with a stray byte behind it -- which may well be whole (Qt would show
    it, and stop there): the two cannot be told apart. Bytes after the
    trailer are nobody's business: a file padded with zeros or junk is whole.
    `deadline` (time.monotonic()) bounds the walk: a file made of one-byte
    sub-blocks would otherwise take seconds.
    """
    if len(data) < 13 or bytes(data[:6]) not in GIF_MAGICS:
        return 0, GIF_CUT if bytes(data[:6]) in GIF_MAGICS else GIF_JUNK
    pos = 13 + _palette(data[10])
    frames = blocks = 0
    held = 0            # a picture whose end is there, not yet what follows
    try:
        while True:
            kind = data[pos]
            if kind == 0x3B:                    # trailer
                return frames + held, GIF_TRAILER
            if kind != 0x2C and kind != 0x21:
                return frames, GIF_JUNK
            frames += held                      # a block starts behind it
            held = 0
            if kind == 0x2C:                    # image descriptor, its
                pos += 10 + _palette(data[pos + 9]) + 1     # table, code size
            else:                               # extension: label, sub-blocks
                pos += 2
            while True:                         # sub-blocks up to the empty one
                for _ in _STRIDE:
                    size = data[pos]
                    if not size:
                        break
                    pos += size + 1
                else:
                    if deadline is not None and time.monotonic() > deadline:
                        return frames, GIF_SLOW
                    continue
                break
            pos += 1
            held = int(kind == 0x2C)
            blocks += 1
            if deadline is not None and not blocks & 0xFFF \
                    and time.monotonic() > deadline:
                return frames, GIF_SLOW
    except IndexError:                          # the data stops inside a block
        return frames, GIF_CUT


# ------------------------------------------------------------ finding files
def _listing(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


_FORMATS = None


def _reads(fmt):
    """True when this build of Qt can decode the image format `fmt`. (Asking
    loads every image plugin there is, so only ask when it matters.)"""
    global _FORMATS
    if _FORMATS is None:
        _FORMATS = {bytes(f).lower()
                    for f in QImageReader.supportedImageFormats()}
    return fmt in _FORMATS


NO_WEBP = ("this build of Qt cannot read WebP (on the Pi its plugin needs "
           "libwebp.so.6, which Debian 12 does not have)")


def _utf8(name):
    try:
        name.encode("utf-8")
        return True
    except UnicodeError:
        return False


def find_stills(folder):
    """{mood: file URL, or "" when that mood has no image}.

    A mood with several files gets the first in STILL_EXTS order that this
    build of Qt can show: one in a format it cannot read (.webp on the Pi),
    or with a name no URL can carry, is passed over with a journal line --
    QML would only fail on it, and the next file would never get its turn.
    """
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
            name = found.get(mood, {}).get(ext)
            if name is None:
                continue
            fmt = STILL_FORMATS[ext]
            if not _utf8(os.path.join(folder, name)):
                _say(f"[mascot] not using {name}: its name (or the "
                     "folder's) is not valid UTF-8 -- rename it")
            elif fmt != b"png" and not _reads(fmt):
                _say(f"[mascot] not using {name}: " + (
                    NO_WEBP if fmt == b"webp" else "this build of Qt cannot "
                    f"read {fmt.decode().upper()} pictures")
                    + " -- save it as PNG")
            else:
                art[mood] = QUrl.fromLocalFile(
                    os.path.join(folder, name)).toString()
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
    """The sidecar's settings, sanitised. Whatever is wrong with the file
    -- too big, not JSON, not an object, nested too deep, not a regular
    file -- the answer is the defaults and one journal line (no file: the
    defaults and no line); a single unusable entry costs only that entry
    (clip_config), and one line names them all."""
    path = os.path.join(folder, CONFIG_NAME)
    if not os.path.isfile(path):
        if os.path.lexists(path):   # a folder, a pipe, a dangling link, ...
            _say(f"[mascot] ignoring {CONFIG_NAME}: it is not a file that "
                 "can be read")
        return clip_config(None)
    ignored = []
    try:
        size = os.path.getsize(path)
        if size <= MAX_CONFIG_BYTES:
            with open(path, "rb") as f:
                blob = f.read(MAX_CONFIG_BYTES + 1)
            size = len(blob)
        if size > MAX_CONFIG_BYTES:
            raise ValueError(
                f"{_size(size)} is not a settings file (it may be "
                f"{_size(MAX_CONFIG_BYTES)} at most)")
        # utf-8-sig: Windows editors put a byte order mark in front
        cfg = clip_config(json.loads(blob.decode("utf-8-sig")), ignored)
    except Exception as e:      # RecursionError, MemoryError, ... included
        _say(f"[mascot] ignoring {CONFIG_NAME}: "
             + (str(e) or type(e).__name__)[:200])
        return clip_config(None)
    if ignored:
        more = len(ignored) - 6
        _say(f"[mascot] {CONFIG_NAME}: not using " + ", ".join(ignored[:6])
             + (f" and {more} more" if more > 0 else ""))
    return cfg


def read_file(path, limit=MAX_FILE_BYTES):
    """A candidate's bytes. Raises ClipError for a file over `limit` (judged
    by its size, before it is opened) or one that cannot be read. Python
    opens it, so a name Qt could not spell (not valid UTF-8) is no obstacle."""
    def too_big(size):
        return ClipError(
            f"a {_size(size)} file is too big to read at boot (over "
            f"{_size(limit)}): a clip is a few MB")
    try:
        size = os.path.getsize(path)
        if size > limit:
            raise too_big(size)
        with open(path, "rb") as f:
            data = f.read(limit + 1)
    except OSError as e:
        raise ClipError(f"it cannot be read ({e.strerror or type(e).__name__})")
    if len(data) > limit:
        raise too_big(len(data))
    return data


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


def _kind(data):
    """What a file is by its first bytes: "png", "gif", "webp", or "" for
    anything that cannot be a clip."""
    head = bytes(data[:16])
    if head.startswith(PNG_MAGIC):
        return "png"
    if head[:6] in GIF_MAGICS:
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return ""


def _stranger(data):
    """The refusal for a file that is no PNG, GIF or WebP; it names what the
    file looks like where that is plain to see. Nothing is decoded for it."""
    head = bytes(data[:256])
    low = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if not head:
        what = "the file is empty"
    elif low.startswith((b"<?xml", b"<svg", b"<!doctype svg")):
        what = "by its content it is an SVG or XML file"
    elif head.startswith(b"\xff\xd8\xff"):
        what = "by its content it is a JPEG picture"
    elif head.startswith((b"II*\x00", b"MM\x00*")):
        what = "by its content it is a TIFF picture"
    elif head.startswith((b"\x00\x00\x01\x00", b"\x00\x00\x02\x00")):
        what = "by its content it is an icon file"
    else:
        what = "its content is none of them"
    return (f"not a clip ({what}): a clip is a PNG sheet, an animated GIF "
            "or an animated WebP")


def _canvas(data, kind):
    """(width, height) an animation's header announces, or None when it
    does not say (a WebP without the extended header is a still)."""
    if kind == "gif" and len(data) >= 10:
        return int.from_bytes(data[6:8], "little"), \
            int.from_bytes(data[8:10], "little")
    if kind == "webp" and len(data) >= 30 and bytes(data[12:16]) == b"VP8X":
        return int.from_bytes(data[24:27], "little") + 1, \
            int.from_bytes(data[27:30], "little") + 1
    return None


def _too_many_px(w, h):
    return ClipError(
        f"its {w}x{h} frames are too big to decode at boot (over "
        f"{MAX_FRAME_PX // 1_000_000} megapixels): {FRAME_PX} px is all "
        "the slot shows")


ONE_FRAME = ("a single frame is not a clip (a still picture is named "
             "neutral.* / happy.*)")
SAME_FRAME = f"{CONFIG_NAME} makes rest and boost the same frame"
BROKEN = "not an animation Qt can decode (a damaged or incomplete file?)"


class _Timed(QBuffer):
    """A GIF's bytes for Qt's reader, which read as ended once `deadline`
    (time.monotonic()) has passed: the one way to stop that decoder INSIDE a
    frame. It works through every pixel a frame's data expands to, on the
    canvas or off it, so a 3 MB file can keep it busy for half a minute and
    a 64 MB one for ten (not a damaged file: one built for it). It fetches
    its data 4 kB at a time, and every fetch comes through readData().
    `late` says the reader was stopped here, not by the end of the file --
    what it hands out after that is not a frame."""

    def __init__(self, data, deadline):
        super().__init__()
        self._bytes = data
        self.setData(data)
        self.deadline = deadline
        self.late = False

    def readData(self, maxlen):
        # (QBuffer's own readData() is no help here: PySide hands its
        # result back as text)
        if self.late or time.monotonic() > self.deadline:
            self.late = True
            return b""
        at = self.pos()
        return self._bytes[at:at + maxlen]


def _late(device):
    """True when a _Timed device stopped its reader at the deadline."""
    return getattr(device, "late", False)


def _reader(data, kind, deadline=None):
    """(QImageReader over the file's bytes, the device it reads -- keep both).
    The format is the one the content showed, so Qt neither guesses by the
    file's name nor tries its other decoders on it. With a `deadline` a GIF
    is read through _Timed."""
    if kind == "gif" and deadline is not None:
        device = _Timed(bytes(data), deadline)
    else:
        device = QBuffer()
        device.setData(data)
    device.open(QIODevice.ReadOnly)
    return QImageReader(device, kind.encode()), device


def load_clip(path, cfg, budget_s=CUT_BUDGET_S, data=None, t0=None):
    """Cut the clip. Returns (frames ordered rest -> boost, fps, round), at
    least two frames; raises ClipError when the file holds no usable clip.
    What the file IS goes by its content, not its name: a PNG is a sprite
    sheet (load_sheet), a GIF or WebP an animation (load_animation), and
    nothing else is a clip. `data` is the file's bytes when the caller has
    read them already (read_file), `t0` when its budget started."""
    t0 = time.monotonic() if t0 is None else t0
    if data is None:
        data = read_file(path)
    if _kind(data) == "png":
        return load_sheet(path, cfg, budget_s, data, t0)
    return load_animation(path, cfg, budget_s, data, t0)


def _blank(img):
    """True when the picture is fully transparent."""
    if not img.hasAlphaChannel():
        return False
    a = img.convertToFormat(QImage.Format_Alpha8)
    line, w = a.bytesPerLine(), a.width()
    data = bytes(a.constBits())
    return not any(any(data[y * line:y * line + w])
                   for y in range(a.height()))


def _too_heavy(got):
    return ClipError(f"too heavy to cut at boot ({got}, not as far as a rest "
                     "pose and one more): shrink or trim it")


def _secs(s):
    """"2 s", "0.93 s": the budget in a journal line. A candidate behind
    others only has what they left of CUT_BUDGET_S."""
    return f"{s:.2g} s"


def load_sheet(path, cfg, budget_s=CUT_BUDGET_S, data=None, t0=None):
    """load_clip() for a sprite sheet: one PNG holding the frames as equal
    squares in rows, rest pose first (sheet_cells). The picture is decoded
    whole, then each planned frame is cut out of it; the budget covers the
    cutting. Empty (fully transparent) squares at the end are not frames."""
    t0 = time.monotonic() if t0 is None else t0
    name = os.path.basename(path)
    if data is None:
        data = read_file(path)
    reader, device = _reader(data, "png")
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
            # (a real sheet has a few of them; a big transparent picture
            # in tiny squares has a hundred thousand)
            if not count & 0xFF and time.monotonic() - t0 > budget_s:
                raise _too_heavy(f"{_secs(budget_s)} went on the empty "
                                 "squares at its end")
    plan = frame_plan(count, cfg["rest"], cfg["boost"])
    if len(plan) < 2:
        raise ClipError(
            "it holds a single frame, and that is not a clip" if count < 2
            else SAME_FRAME)
    round_ = cfg["shape"] == "circle" or (
        cfg["shape"] == "auto" and not _see_through(cell(0)))
    frames = []
    for n in plan:
        if frames and time.monotonic() - t0 > budget_s:
            break
        frames.append(cut_frame(cell(n), cfg, round_))
    if len(frames) < len(plan):
        got = (f"{_secs(budget_s)} got through {len(frames)} of {len(plan)} "
               "frames")
        if len(frames) < 2:
            raise _too_heavy(got)
        _say(f"[mascot] {name} is too heavy to cut at boot "
             f"({got}): using {len(frames)} of the {len(plan)} planned "
             "frames, so it stops short of its boost pose -- shrink or trim it")
    kept = plan[:len(frames)]
    if cfg["fps"] > 0:
        fps = _pace(name, [], kept, cfg["fps"])
    else:
        fps = (len(kept) - 1) / SHEET_TRAVEL_S
    return frames, fps, round_


def load_animation(path, cfg, budget_s=CUT_BUDGET_S, data=None, t0=None):
    """load_clip() for an animated file (GIF, WebP).

    The number of frames is settled BEFORE anything is decoded: for a GIF by
    walking its blocks (gif_frames -- only complete pictures count, so a file
    that is cut short loses the frame it was cut in, and the one before it
    when nothing shows that one is whole), for a WebP
    by its container. One frame is not a clip and is refused there and then.

    Frames build on one another, so the file is decoded front to back, as
    far as the last planned frame, and only the planned frames are kept,
    each cut straight away. Two things can end the reading early:

    - the time budget runs out (a clip too heavy for boot): the frames cut
      so far are the clip -- it then ends short of its boost pose -- as long
      as the rest pose is among them. Between frames that is a look at the
      clock; inside a GIF frame the reader's data stops coming (_Timed);
    - Qt cannot decode a frame the file's structure promised (damaged data
      inside a frame): the plan is made again on the frames that did decode.
      What was cut stays cut. Only when the new plan asks for a frame that
      was decoded but not kept (rest/boost counted from the end, or a
      thinned clip) is the file read a second time, for those frames alone.
    """
    t0 = time.monotonic() if t0 is None else t0
    name = os.path.basename(path)
    if data is None:
        data = read_file(path)
    kind = _kind(data)
    if kind not in ("gif", "webp"):
        raise ClipError(_stranger(data))
    # the header's word on the size first: Qt, asked for more than it allows
    # a picture, only says it cannot read the file
    canvas = _canvas(data, kind)
    if canvas and canvas[0] * canvas[1] > MAX_FRAME_PX:
        raise _too_many_px(*canvas)
    notes = []
    count = None
    short = ""      # for a refusal: how the file falls short of itself
    if kind == "gif":
        # half the budget at most: what is found by then is the clip
        count, end = gif_frames(data, t0 + budget_s / 2)
        how, using, where = {
            GIF_CUT: ("is cut short", f"its {count} complete frames",
                      "is left"),
            GIF_JUNK: ("is damaged", f"the {count} frames before the damage",
                       "comes before the damage"),
            GIF_SLOW: ("is too heavy to scan at boot",
                       f"the {count} frames found in {_secs(budget_s / 2)}",
                       f"was found in {_secs(budget_s / 2)}"),
        }.get(end, ("", "", ""))
        if how and count < 2:
            raise ClipError(
                f"it {how}: " + (f"one complete frame {where}, and a single "
                                 "frame is not a clip" if count else
                                 f"not one complete frame {where}"))
        if count < 2:
            raise ClipError(ONE_FRAME if count else "it holds no picture")
        if how:
            notes.append(f"[mascot] {name} {how}: using {using}")
            short = f" (of {using}: the file {how})"
    reader, device = _reader(data, kind, t0 + budget_s)

    def out_of_time(done, of):
        return _too_heavy(f"{_secs(budget_s)} got through {done} of {of} "
                          "frames")
    if not reader.canRead():
        if _late(device):
            raise out_of_time(0, count)
        if kind == "webp" and not _reads(b"webp"):
            raise ClipError(
                f"{NO_WEBP}: pack the clip as a PNG sheet, mascot.png -- see "
                "mascot/README.md")
        raise ClipError(BROKEN)
    if count is None:                       # WebP: the container's count
        count = reader.imageCount()
        if count == 1:                      # a still
            raise ClipError(ONE_FRAME)
    # (a WebP that is cut short has no frames at all for Qt, and is "not an
    # animation" to it)
    if count < 2 or not reader.supportsAnimation():
        raise ClipError(BROKEN)
    size = reader.size()
    w, h = size.width(), size.height()
    if _late(device):
        raise out_of_time(0, count)
    if w < 1 or h < 1:
        raise ClipError(BROKEN)
    if w * h > MAX_FRAME_PX:            # Qt's own word on it
        raise _too_many_px(w, h)

    plan = frame_plan(count, cfg["rest"], cfg["boost"])
    if len(plan) < 2:
        raise ClipError(SAME_FRAME + short)
    promised = count
    cut, delays, round_, late = {}, [], None, False
    for _ in range(2):
        wanted = set(plan)
        need = max(plan) + 1                # reads this plan takes
        got = 0
        for n in range(need):
            if n and time.monotonic() - t0 > budget_s:
                late = True
                break
            img = reader.read()
            if _late(device):               # stopped inside this frame:
                late = True                 # whatever came out is no frame
                break
            if img.isNull():
                break
            got += 1
            if n == len(delays):
                delays.append(reader.nextImageDelay())
            if round_ is None:              # decided on source frame 0
                round_ = cfg["shape"] == "circle" or (
                    cfg["shape"] == "auto" and not _see_through(img))
            if n in wanted and n not in cut:
                cut[n] = cut_frame(img, cfg, round_)
        if late or got >= need:
            break
        count = got                         # Qt stops here: plan on that
        plan = frame_plan(count, cfg["rest"], cfg["boost"])
        if len(plan) < 2 or all(n in cut for n in plan):
            break                           # nothing (more) to read for it
        reader, device = _reader(data, kind, t0 + budget_s)
    if not delays:
        raise out_of_time(0, need) if late else ClipError(BROKEN)
    if count < promised:
        if count < 2:
            raise ClipError(f"only {count} of its {promised} frames decodes, "
                            "and a single frame is not a clip")
        notes.append(f"[mascot] {name}: only {count} of its {promised} "
                     "frames decode: using those")
    if len(plan) < 2:
        raise ClipError(f"{SAME_FRAME} (of the {count} of its {promised} "
                        "frames that decode)")
    kept = list(takewhile(cut.__contains__, plan))
    if len(kept) < len(plan):
        if not late:                        # the second reading fell short
            raise ClipError(f"only {count} of its frames decode")
        got = f"{_secs(budget_s)} got through {got} of {need} frames"
        if len(kept) < 2:
            raise _too_heavy(got)
        notes.append(
            f"[mascot] {name} is too heavy to cut at boot ({got}): using "
            f"{len(kept)} of the {len(plan)} planned frames, so it stops "
            "short of its boost pose -- shrink or trim it")
    for note in notes:
        _say(note)
    return ([cut[n] for n in kept], _pace(name, delays, kept, cfg["fps"]),
            bool(round_))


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
    (in the end the placeholder face) and the journal says why. Its last
    line always says what the slot will show."""

    def __init__(self, folder=None):
        self.stills = dict.fromkeys(MASCOT_MOODS, "")
        self.frames, self.fps, self.round = [], 0.0, False
        folder = MASCOT_DIR if folder is None else folder
        try:
            self._load(folder)
        except Exception as e:      # artwork must never stop the dash
            self.frames, self.fps, self.round = [], 0.0, False
            _say("[mascot] artwork problem, carrying on without: "
                 + repr(e)[:300])
            try:
                _say(self._without_clip(folder))
            except Exception:
                pass

    def _load(self, folder):
        self.stills = find_stills(folder)
        paths = find_clips(folder)
        cfg = read_config(folder) if paths else None
        start = time.monotonic()
        refused = 0

        def the_rest():
            # the refusals that got no line of their own, in one
            more = refused - MAX_REFUSAL_LINES
            if more > 0:
                _say(f"[mascot] not using {more} more "
                     f"file{'s' if more > 1 else ''} either (looked at, and "
                     f"no clip; only the first {MAX_REFUSAL_LINES} get a "
                     "line each)")
        for tried, path in enumerate(paths):    # the first that loads is it
            name = os.path.basename(path)
            t0 = time.monotonic()
            left_s = CUT_BUDGET_S - (t0 - start)    # one budget for them all
            # a sliver is as good as nothing: a file started with it would
            # be stopped at once and called too heavy, which it may not be
            if left_s < 0.05:
                the_rest()
                left = len(paths) - tried
                _say(f"[mascot] not looking at {left} more "
                     f"file{'s' if left > 1 else ''} that might be a clip ("
                     + (f"{name}, ...; " if left > 1 else f"{name}; ")
                     + f"{CUT_BUDGET_S:g} s went on the {tried} before): "
                     "name the clip mascot.png or mascot.gif")
                break
            try:
                data = read_file(path)
                frames, fps, round_ = load_clip(path, cfg, left_s, data, t0)
            except ClipError as e:
                refused += 1
                if refused <= MAX_REFUSAL_LINES:
                    _say(f"[mascot] not using {name}: {e}")
                continue
            the_rest()
            self.frames, self.fps, self.round = frames, fps, round_
            f = frames[0]
            # the id tells two versions of a clip apart: same numbers in
            # this line, different drawing
            _say(f"[mascot] {name}: {len(frames)} frames "
                 f"{f.width()}x{f.height()}, {fps:.1f} fps, "
                 f"{'medallion' if round_ else 'full frame'}, cut in "
                 f"{time.monotonic() - t0:.2f}s, id {zlib.crc32(data):08x}")
            return
        else:
            the_rest()
        _say(self._without_clip(folder))

    def _without_clip(self, folder):
        """The journal's last line when no clip was loaded."""
        try:
            stills = [QUrl(url).fileName() for url in self.stills.values()
                      if url]
        except Exception:
            stills = []
        if stills:
            return "[mascot] no clip; stills: " + ", ".join(stills)
        there = "" if os.path.isdir(folder) else " (there is no such folder)"
        return (f"[mascot] no artwork in {folder}{there}: showing the "
                "placeholder face")

    @property
    def clip(self):
        """What QML needs to know about the clip (count 0 = there is none)."""
        return {"count": len(self.frames), "fps": self.fps,
                "round": self.round}

    def provider(self):
        return FrameProvider(self.frames)
