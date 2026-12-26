"""One-sided in-betweens: the interpolator's MOTION, one real drawing's PICTURE.

Used by tween.py; on its own it makes single frames to look at:

  onesided.py <cut_dir> <tw_work> <out_dir> a:b:t:keep[:guide_t] ...     (keep = a or b)

Where a part appears out of nothing between two poses (the mouth opening:
shut in one drawing, wide open in the next, nothing in between), a frame
interpolator has nothing to move, so it cross-fades -- its in-between shows
the open mouth half faded in, a pink smear. No interpolation model tried
does better, and no choice of time avoids it without leaving a big jump.

So for those frames the interpolator's in-between is used only as a GUIDE
for where everything is at time t, and ONE of the two real drawings is bent
onto it (dense optical flow, OpenCV's DIS). Nothing is blended, so the
result is as sharp as the drawing it came from, and the cut-out's own
transparency is bent along with it (no keying needed). The mouth then opens
in one step, the way the original animation opens it, while the head keeps
moving smoothly through that step.

Where the two drawings disagree about what is there (mouth shut / mouth
open) the guide is a smear and says nothing about motion, so the motion in
that area is filled in smoothly from its surroundings.

guide_t: the guide half-way through is itself half one drawing and half the
other, in shape too, and a drawing bent onto it gets a kinked jaw or a torn
ear base. A frame there takes the motion measured on a cleaner guide nearer
its own drawing (guide_t) and carries it on in a straight line to t.
"""
import os, sys
import numpy as np
import cv2
from PIL import Image
from scipy import ndimage as ndi


def premult(path):
    """RGBA cut-out -> float32 premultiplied RGBA (0..1)."""
    a = np.asarray(Image.open(path).convert("RGBA")).astype(np.float32) / 255.0
    a[..., :3] *= a[..., 3:4]
    return a


def gray(rgb01):
    return cv2.cvtColor((rgb01 * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)


def flow_to(ref_rgb, src_rgb):
    """For every pixel of ref: where that point is in src (dx, dy)."""
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    dis.setFinestScale(0)
    dis.setVariationalRefinementIterations(20)
    # the figure is all blues, with red and pink in the mouth: one grey does
    # not tell them apart, so the flow is measured on grey and on each
    # colour channel, and averaged
    refs = [gray(ref_rgb)] + [(ref_rgb[..., c] * 255).astype(np.uint8) for c in range(3)]
    srcs = [gray(src_rgb)] + [(src_rgb[..., c] * 255).astype(np.uint8) for c in range(3)]
    acc = np.zeros(ref_rgb.shape[:2] + (2,), np.float32)
    for r, s in zip(refs, srcs):
        acc += dis.calc(r, s, None)
    return acc / len(refs)


def bend(src, flow):
    h, w = flow.shape[:2]
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    o = cv2.remap(src, gx + flow[..., 0], gy + flow[..., 1], cv2.INTER_CUBIC,
                  borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return np.clip(o, 0.0, 1.0)


def fill(flow, hole):
    """Replace the flow inside `hole` by a smooth continuation of its surroundings."""
    f = flow.copy()
    keep = (~hole).astype(np.float32)
    den = np.maximum(cv2.GaussianBlur(keep, (0, 0), 25), 1e-4)
    for c in range(2):
        f[..., c][hole] = (cv2.GaussianBlur(flow[..., c] * keep, (0, 0), 25) / den)[hole]
    for _ in range(150):                         # relax towards a harmonic fill
        for c in range(2):
            f[..., c][hole] = cv2.GaussianBlur(f[..., c], (0, 0), 4)[hole]
    return f


def disputed(wa, wb):
    """Where the two drawings, both bent onto the guide, show different things."""
    d = np.abs(wa[..., :3] - wb[..., :3]).max(-1) > 0.16
    d = ndi.binary_opening(d, iterations=3)       # outlines a pixel apart do not count
    lab, n = ndi.label(d)
    if n:
        sizes = ndi.sum(d, lab, range(1, n + 1))
        d = np.isin(lab, 1 + np.nonzero(sizes >= 300)[0])
    return ndi.binary_dilation(d, iterations=14)


def one_sided(path_a, path_b, guide_path, t, keep_b, guide_t=None):
    """-> (RGBA uint8 frame, the guide as float RGB, both bent drawings, the disputed area, a line of numbers)."""
    tg = t if guide_t is None else guide_t
    guide = np.asarray(Image.open(guide_path).convert("RGB")).astype(np.float32) / 255.0
    A, B = premult(path_a), premult(path_b)
    fa, fb = flow_to(guide, A[..., :3]), flow_to(guide, B[..., :3])
    # off the figure there is nothing to measure: the motion there is
    # whatever continues the figure's own
    far = ~ndi.binary_dilation(guide.max(-1) > 0.06, iterations=6)
    for _ in range(2):                            # find the disputed area, mend the motion there, look again
        hole = disputed(bend(A, fa), bend(B, fb))
        fa, fb = fill(fa, hole | far), fill(fb, hole | far)
    if tg != t:                                   # the same motion, carried on in a straight line to time t
        fa, fb = fa * (t / tg), fb * ((1.0 - t) / (1.0 - tg))
    wa, wb = bend(A, fa), bend(B, fb)
    pm = wb if keep_b else wa
    alpha = pm[..., 3:4]
    rgb = np.where(alpha > 1e-4, pm[..., :3] / np.maximum(alpha, 1e-4), 0.0)
    out = (np.dstack([np.clip(rgb, 0, 1), alpha]) * 255.0 + 0.5).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    info = "-"
    if tg == t:                                   # how well each bent drawing sits on the guide, off the disputed area
        solid = (guide.max(-1) > 0.08) & ~hole
        info = "off the guide by %.1f / %.1f levels" % tuple(
            float(np.abs(w[..., :3] - guide).max(-1)[solid].mean() * 255) for w in (wa, wb))
    moved = float(np.hypot(*np.moveaxis((fb if keep_b else fa)[~far], -1, 0)).max())
    return out, guide, (wa, wb), hole, f"disputed area {int(hole.sum())} px, {info}, largest move {moved:.0f} px"


if __name__ == "__main__":
    cut, work, out = (os.path.abspath(p) for p in sys.argv[1:4])
    os.makedirs(out, exist_ok=True)
    for spec in sys.argv[4:]:
        parts = spec.split(":")
        a, b, t, keep = int(parts[0]), int(parts[1]), float(parts[2]), int(parts[3])
        tg = float(parts[4]) if len(parts) > 4 else t
        name = f"{a:02d}_{b:02d}_{round(t * 1000):03d}_{keep:02d}" + (f"_g{round(tg * 1000):03d}" if tg != t else "")
        frame, guide, (wa, wb), hole, info = one_sided(
            os.path.join(cut, f"f{a:02d}.png"), os.path.join(cut, f"f{b:02d}.png"),
            os.path.join(work, "k", "raw", f"{a:02d}_{b:02d}_{round(tg * 1000):03d}.png"), t, keep == b, tg)
        Image.fromarray(frame, "RGBA").save(os.path.join(out, name + ".png"))
        print(f"{name}: {info}", flush=True)
        box = (300, 340, 820, 820)                # guide | earlier drawing bent | later drawing bent | disputed area
        tiles = [guide, wa[..., :3], wb[..., :3], np.dstack([hole * 1.0] * 3) * 0.6 + guide * 0.4]
        sheet = np.concatenate([x[box[1]:box[3], box[0]:box[2]] for x in tiles], axis=1)
        Image.fromarray((np.clip(sheet, 0, 1) * 255).astype(np.uint8)).save(os.path.join(out, f"check_{name}.png"))
