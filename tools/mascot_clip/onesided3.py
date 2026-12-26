"""One real drawing bent onto the interpolator's pose -- the variant used for
the gaps where the WHOLE head changes drawing (8>9, the head tipping back).

onesided.py mends the motion wherever the two drawings, both bent onto the
guide, show different things. Between drawings 9 and 10 that is the mouth;
between 8 and 9 it is the entire head (ear on top / ear at the side, mouth a
line / teeth showing), so the head's motion was not measured at all, only
continued from the body: the bent frames hardly moved (steps of 9 where the
neighbours make 20) and the whole move was left to the one step where the
drawing changes.

Here the guide is asked a narrower question: does it show the drawing that
is KEPT? A guide near its own drawing (up to about a third of the way) is
that drawing, moved, and the motion measured on it is right everywhere. Only
where the kept drawing, bent onto the guide, still does not look like the
guide (the other drawing showing through) is the motion filled in from
around it.

  one_sided3(keep_path, guide_path, scale) -> RGBA uint8, mended px, largest move
  scale: 1 = the guide's own time; more = the same motion carried on in a
         straight line (t / guide_t for the earlier drawing,
         (1 - t) / (1 - guide_t) for the later one)

Command line, to look at single frames:
  onesided3.py <cut_dir> <work_dir> <out_dir> a:b:t:keep[:guide_t] ...
"""
import os, sys
import numpy as np
import cv2
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from onesided import premult, flow_to, bend, fill


def mismatch(w, guide, tol):
    d = np.abs(w[..., :3] - guide).max(-1) > tol
    d = ndi.binary_opening(d, iterations=3)       # outlines a pixel apart do not count
    lab, n = ndi.label(d)
    if n:
        sizes = ndi.sum(d, lab, range(1, n + 1))
        d = np.isin(lab, 1 + np.nonzero(sizes >= 300)[0])
    return ndi.binary_dilation(d, iterations=14)


def squashed(f, lo, hi):
    """Where the motion squashes or stretches the picture: the area a small
    patch of the result takes up in the drawing, as a ratio (1 = only moved
    or turned)."""
    g = [cv2.GaussianBlur(f[..., c], (0, 0), 2) for c in range(2)]
    xx, xy = np.gradient(g[0], axis=1), np.gradient(g[0], axis=0)
    yx, yy = np.gradient(g[1], axis=1), np.gradient(g[1], axis=0)
    det = (1 + xx) * (1 + yy) - xy * yx
    return det, ndi.binary_dilation(ndi.binary_opening((det < lo) | (det > hi), iterations=1), iterations=8)


def one_sided3(keep_path, guide_path, scale=1.0, tol=0.16, fold=None, smooth=0.0):
    guide = np.asarray(Image.open(guide_path).convert("RGB")).astype(np.float32) / 255.0
    D = premult(keep_path)
    f = flow_to(guide, D[..., :3])
    far = ~ndi.binary_dilation(guide.max(-1) > 0.06, iterations=6)
    hole = np.zeros_like(far)
    for _ in range(2):
        hole = mismatch(bend(D, f), guide, tol)
        f = fill(f, hole | far)
    if fold:                                      # a part the interpolator shrinks away is not bent along: it rides on what carries it
        for _ in range(2):
            det, sq = squashed(f, *fold)
            hole |= sq & ~far
            f = fill(f, hole | far)
    if smooth:
        f = np.dstack([cv2.GaussianBlur(f[..., c], (0, 0), smooth) for c in range(2)])
    pm = bend(D, f * scale)
    alpha = pm[..., 3:4]
    rgb = np.where(alpha > 1e-4, pm[..., :3] / np.maximum(alpha, 1e-4), 0.0)
    out = (np.dstack([np.clip(rgb, 0, 1), alpha]) * 255.0 + 0.5).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    return out, int(hole.sum()), float(np.hypot(f[..., 0], f[..., 1])[~far].max() * scale)


if __name__ == "__main__":
    os.nice(19)
    cv2.setNumThreads(2)
    opts = {k: v for k, v in (x[2:].split("=") for x in sys.argv if x.startswith("--"))}
    sys.argv = [x for x in sys.argv if not x.startswith("--")]
    fold = tuple(float(v) for v in opts["fold"].split(",")) if "fold" in opts else None
    smooth = float(opts.get("smooth", 0)); tag = opts.get("tag", "n")
    cut, work, out = (os.path.abspath(p) for p in sys.argv[1:4])
    os.makedirs(out, exist_ok=True)
    for spec in sys.argv[4:]:
        p = spec.split(":")
        a, b, t, keep = int(p[0]), int(p[1]), float(p[2]), int(p[3])
        tg = float(p[4]) if len(p) > 4 else t
        name = f"{tag}{a:02d}_{b:02d}_{round(t * 1000):03d}_{keep:02d}" + (f"_g{round(tg * 1000):03d}" if tg != t else "")
        dst = os.path.join(out, name + ".png")
        if os.path.exists(dst):
            print("have", name, flush=True); continue
        scale = t / tg if keep == a else (1.0 - t) / (1.0 - tg)
        frame, mended, moved = one_sided3(os.path.join(cut, f"f{keep:02d}.png"),
                                          os.path.join(work, "k", "raw", f"{a:02d}_{b:02d}_{round(tg * 1000):03d}.png"), scale,
                                          fold=fold, smooth=smooth)
        Image.fromarray(frame, "RGBA").save(dst)
        print(f"{name}: motion mended in {mended} px, largest move {moved:.0f} px", flush=True)
