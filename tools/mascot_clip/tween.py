"""Make the in-between frames: 6 distinct poses -> a 30-frame sequence.

  tween.py <cut_dir> <work_dir> <seq_dir> [--key-only]

The clip's frames 5-12 hold only six different drawings (6 repeats 5, 11
repeats 10). In-betweens are generated between neighbouring poses with the
RIFE v4.6 frame interpolator (official rife-ncnn-vulkan build, test-time
augmentation on), more of them where the pose changes more, 24 in all.

The interpolator takes RGB only, and the cut-outs are RGBA, so every
in-between is rendered TWICE, once with the poses on flat black and once on
flat green, and both renders then go down to the GIF's own size and back up
through the same cartoon upscaler the real frames went through (that turns
the interpolator's soft smears back into clean ink lines and flat colour).
Two renders over two known backdrops give the transparency exactly:

    black render = colour x alpha              (what the black dash will show)
    green render = that + (1 - alpha) x green  ->  alpha from the difference

This matters where the interpolator FADES a part out instead of moving it
(the ear that goes behind the head): over black that is simply a part
fading away, and it comes out as such -- keyed from a single green render it
came out as a teal patch, green having leaked into the blue.

One stretch is made differently. Between the fourth and fifth pose the
mouth opens -- shut in one drawing, wide open in the next -- and there the
interpolator can only fade the open mouth in (a pink smear, whatever model
or time is tried). Those six frames are ONE real drawing each, bent onto the
interpolator's pose (onesided.py): three with the mouth shut, three with it
open, so the mouth opens in one step, as it does in the original animation,
and every frame is as sharp as a real one.

--key-only redoes just that last step on an existing work dir. The
interpolator's own output (<work>/<g|k>/raw/<a>_<b>_<t x 1000>.png, about
a minute a frame on a CPU) is kept between runs, so an interrupted run
resumes and a changed plan only renders what is new; delete it to redo.

Real frames are copied through untouched. Output: seq_dir/f00..f29.png,
980x1200 RGBA, all in register.

Third pass. A review of every frame as a still found the interpolator's own
in-betweens wanting in more places than the mouth: the head tipping back
(8>9: no ink line on the ear, a ghosted eye, a second nose inside the nose)
and one frame of 5>7 whose eye highlight had faded out. Those frames are now
bent real drawings too, made with onesided3.py (bent3 below): the motion is
measured on the whole guide, not filled in across everything the two
drawings disagree about (between 8 and 9 that is the entire head, and the
frames hardly moved), and it is smoothed before the drawing is bent, which is
what keeps lines from tearing and highlights from being pulled to a point.
The interpolator and the upscaler are started at the lowest priority.
"""
import os, shutil, subprocess, sys
import numpy as np
import cv2
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # (python -I leaves the script's folder out)
from onesided import one_sided
from onesided3 import one_sided3

cv2.setNumThreads(2)

KEY_ONLY = "--key-only" in sys.argv
cut, work, seq = (os.path.abspath(p) for p in sys.argv[1:] if not p.startswith("--"))
HERE = os.path.dirname(os.path.abspath(__file__))
RIFE = os.path.join(HERE, "rife", "rife-ncnn-vulkan-20221029-ubuntu")
ESR = os.path.join(HERE, "realesrgan")
KEYS = [5, 7, 8, 9, 10, 12]          # the six distinct drawings


def even(n):
    return tuple(j / (n + 1) for j in range(1, n + 1))


def bent(t, keep, guide=None):
    """An in-between that is one real drawing ("a" the earlier, "b" the later)
    bent onto the interpolator's pose at time t -- see onesided.py. guide:
    measure the motion on the interpolator's frame at that time instead and
    carry it on in a straight line to t."""
    return ("bent", t, keep, t if guide is None else guide)


def bent3(t, keep, guide=None, smooth=16):
    """The same idea, the third-pass way (onesided3.py): the motion measured on
    the whole guide and smoothed over `smooth` px before the drawing is bent."""
    return ("bent3", t, keep, t if guide is None else guide, smooth)


# The in-betweens of each gap, by time (0 = the earlier pose, 1 = the later
# one): more of them where the pose changes more, evenly spaced. A plain
# number is the interpolator's own in-between at that time.
#
# 8>9 is the biggest change in the clip (the head tips back, an ear goes
# behind it, the mouth appears) and around its middle (0.45-0.55) the
# interpolator only has a smear to offer, eye and nose half one pose and
# half the other. The dash can rest on any frame, so no frame is taken from
# there, and none of this gap's frames is the interpolator's own any more
# (see "Third pass" below): the sequence steps over the middle like the
# original animation did.
#
# 9>10 is where the mouth opens, which the interpolator can only fade in
# (0.43-0.78 is a smear of one strength or another). All six are bent real
# drawings: the earlier one up to 3/7, the later one from 4/7. The two next
# to the step take their motion from the neighbouring guide, which is still
# all one drawing -- the guides at 3/7 and 4/7 are half each, in shape too,
# and a drawing bent onto them gets a torn ear base or a kinked jaw.
# Third pass, as judged frame by frame:
#  5>7   3 and 4 are drawing 7 bent (the interpolator loses the far eye's highlight at 0.6, and a soft frame between
#        two sharp ones shows); 1 and 2 stay the interpolator's, which lowers the eyelid gradually.
#  8>9   all five bent: drawing 8 up to 0.44, drawing 9 from 0.60 -- the drawing changes in ONE step (14 > 15), as in
#        the original animation. The frames next to the step take their motion from a guide further out (1/3, 0.75).
#  10>12 27 and 28 are drawing 12 bent (teeth stay cream, no smear in the gap under the ear); 25 and 26 stay the
#        interpolator's: drawing 10 bent that far keeps its ear too thin and the ear pops at the change of drawing.
PLAN = [(0.2, 0.4, bent3(0.55, "b", guide=0.6), bent3(0.75, "b", guide=0.8)),
        even(5),
        (bent3(0.15, "a", guide=1 / 6), bent3(0.30, "a"), bent3(0.44, "a", guide=1 / 3),
         bent3(0.60, "b", guide=0.75), bent3(0.80, "b")),
        (bent(1 / 7, "a"), bent(2 / 7, "a"), bent(3 / 7, "a", guide=2 / 7),
         bent(4 / 7, "b", guide=5 / 7), bent(5 / 7, "b"), bent(6 / 7, "b")),
        (0.2, 0.4, bent3(0.50, "b", guide=0.6), bent3(0.72, "b", guide=0.8))]
NATIVE = (245, 300)
BACKS = (("k", (0, 0, 0)), ("g", (0, 255, 0)))
CROSS = ndi.generate_binary_structure(2, 1)

plan, n = [], 0                       # (sequence number, key | (a, b, t) | (a, b, t, keep, guide time[, smooth]))
for gap, (a, b) in enumerate(zip(KEYS, KEYS[1:])):
    plan.append((n, a)); n += 1
    for step in PLAN[gap]:
        plan.append((n, (a, b) + (step[1:] if isinstance(step, tuple) else (step,)))); n += 1
plan.append((n, KEYS[-1]))
tweens = [(i, s) for i, s in plan if not isinstance(s, int) and len(s) == 3]      # the interpolator's own
bends = [(i, s[:5]) for i, s in plan if not isinstance(s, int) and len(s) >= 5]   # bent real drawings (either way)


def label(s):
    if isinstance(s, int):
        return "K%d" % s
    return "%d>%d@%.2f" % s[:3] + ("" if len(s) == 3 else "=%d bent%s" % (s[0] if s[3] == "a" else s[1], "3" if len(s) == 6 else ""))


print(len(plan), "frames:", " ".join(f"{i}:{label(s)}" for i, s in plan), flush=True)


def raw_path(tag, a, b, t):
    return os.path.join(work, tag, "raw", f"{a:02d}_{b:02d}_{round(t * 1000):03d}.png")


def interpolate(tag, a, b, t):
    """The interpolator's in-between of drawings a and b at time t, over one backdrop."""
    raw = raw_path(tag, a, b, t)
    if not readable(raw):
        base = os.path.join(work, tag)
        r = subprocess.run(["nice", "-n", "19", "./rife-ncnn-vulkan", "-0", os.path.join(base, "key", f"f{a:02d}.png"),
                            "-1", os.path.join(base, "key", f"f{b:02d}.png"), "-s", f"{t:.4f}",
                            "-o", raw, "-m", "rife-v4.6", "-x", "-z"],
                           cwd=RIFE, capture_output=True, text=True)
        assert readable(raw), r.stderr[-400:]
        print(f"{tag} {a}>{b}@{t:.3f} interpolated", flush=True)
    return raw


def readable(path):
    try:
        Image.open(path).load()
        return True
    except Exception:
        return False


def render(tag, back):
    """All in-betweens over one backdrop: interpolate, shrink, re-enlarge."""
    base = os.path.join(work, tag)
    for d in ("small", "up"):
        shutil.rmtree(os.path.join(base, d), ignore_errors=True)
    for d in ("key", "raw", "small", "up"):
        os.makedirs(os.path.join(base, d), exist_ok=True)
    for k in KEYS:
        c = Image.open(os.path.join(cut, f"f{k:02d}.png")).convert("RGBA")
        on = Image.new("RGB", c.size, back); on.paste(c, (0, 0), c)
        on.save(os.path.join(base, "key", f"f{k:02d}.png"))
    for i, (a, b, t) in tweens:
        Image.open(interpolate(tag, a, b, t)).convert("RGB").resize(NATIVE, Image.LANCZOS).save(
            os.path.join(base, "small", f"f{i:02d}.png"))
    if tag == "k":                    # the guides of the bent frames: black only, and used as they come
        for i, (a, b, t, keep, tg) in bends:
            interpolate(tag, a, b, tg)
    r = subprocess.run(["nice", "-n", "19", "./realesrgan-ncnn-vulkan", "-i", os.path.join(base, "small"), "-o", os.path.join(base, "up"),
                        "-n", "realesr-animevideov3", "-s", "4", "-f", "png"], cwd=ESR, capture_output=True, text=True)
    assert all(readable(os.path.join(base, "up", f"f{i:02d}.png")) for i, _ in tweens), r.stderr[-400:]
    print(f"{tag} re-enlarged", flush=True)


if not KEY_ONLY:
    for tag, back in BACKS:
        render(tag, back)

shutil.rmtree(seq, ignore_errors=True); os.makedirs(seq)
for i, s in plan:
    dst = os.path.join(seq, f"f{i:02d}.png")
    if isinstance(s, int):
        shutil.copy(os.path.join(cut, f"f{s:02d}.png"), dst)
        continue
    if len(s) == 6:                   # one real drawing, bent onto the interpolator's pose: third-pass way
        a, b, t, keep, tg, smooth = s
        scale = t / tg if keep == "a" else (1.0 - t) / (1.0 - tg)
        frame, mended, moved = one_sided3(os.path.join(cut, f"f{a if keep == 'a' else b:02d}.png"),
                                          raw_path("k", a, b, tg), scale, smooth=smooth)
        Image.fromarray(frame, "RGBA").save(dst)
        print(f"f{i:02d} {a}>{b} t={t:.2f}: drawing {a if keep == 'a' else b} bent (guide {tg:.3f} x {scale:.2f}, "
              f"smoothed {smooth} px), motion mended in {mended} px, largest move {moved:.0f} px", flush=True)
        continue
    if len(s) == 5:                   # one real drawing, bent onto the interpolator's pose
        a, b, t, keep, tg = s
        frame, _, _, _, info = one_sided(os.path.join(cut, f"f{a:02d}.png"), os.path.join(cut, f"f{b:02d}.png"),
                                         raw_path("k", a, b, tg), t, keep == "b", tg)
        Image.fromarray(frame, "RGBA").save(dst)
        print(f"f{i:02d} {a}>{b} t={t:.2f}: drawing {a if keep == 'a' else b} bent, {info}", flush=True)
        continue
    K = np.asarray(Image.open(os.path.join(work, "k", "up", f"f{i:02d}.png")).convert("RGB")).astype(np.float64)
    G = np.asarray(Image.open(os.path.join(work, "g", "up", f"f{i:02d}.png")).convert("RGB")).astype(np.float64)
    alpha = np.clip(1.0 - (G[..., 1] - K[..., 1]) / 255.0, 0.0, 1.0)
    # the two renders are two separate guesses: where they disagree about the
    # picture itself (red and blue do not depend on the backdrop) trust the
    # black one, which is the one that gets shown
    differ = int((np.maximum(abs(G[..., 0] - K[..., 0]), abs(G[..., 2] - K[..., 2])) > 48).sum())
    alpha = np.maximum(alpha, K.max(-1) / 255.0)      # never too thin to hold its colour
    alpha[alpha < 0.03] = 0; alpha[alpha > 0.97] = 1
    # Over black a pixel shows colour x alpha = the black render, whatever
    # alpha says, so alpha may be raised freely without changing the dash's
    # picture. Inside the silhouette it is made solid (the two renders'
    # small disagreements, and a part caught mid-fade, would otherwise be
    # see-through on any other backdrop); the measured alpha is kept for the
    # rim, edged like the real frames'.
    body = alpha > 0.5
    holes, nh = ndi.label(~body)
    for k in np.nonzero(ndi.sum(~body, holes, range(1, nh + 1)) < 30)[0]:
        body[holes == k + 1] = True
    alpha = np.maximum(alpha, np.clip(ndi.gaussian_filter(
        ndi.binary_erosion(body, CROSS).astype(np.float64), 0.8), 0, 1))
    alpha[alpha > 0.97] = 1
    # keep the one figure: whatever is not attached to the main body goes
    lab, m = ndi.label(alpha > 0.25)
    dropped = 0
    if m > 1:
        sizes = ndi.sum(alpha > 0.25, lab, range(1, m + 1))
        keep = ndi.binary_dilation(lab == (1 + int(np.argmax(sizes))), iterations=3)
        dropped = int(((alpha > 0.25) & ~keep).sum()); alpha[~keep] = 0
    ghost = int(((alpha > 0.1) & (alpha < 0.9) & ndi.binary_erosion(alpha > 0.1, iterations=4)).sum())
    col = K / np.maximum(alpha, 1e-6)[..., None]
    out = np.dstack([np.clip(col + 0.5, 0, 255), alpha * 255 + 0.5]).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    Image.fromarray(out, "RGBA").save(dst)
    print(f"f{i:02d} {s[0]}>{s[1]} t={s[2]:.2f}: area {int((alpha > 0.5).sum())}, stray px dropped {dropped}, "
          f"see-through px inside {ghost}, renders differ at {differ} px", flush=True)
