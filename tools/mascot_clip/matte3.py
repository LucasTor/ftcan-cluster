"""Matte corrections found by the frame-by-frame review of the 30-frame clip.

  matte3.py <cut_dir> <up4c_dir>            (rewrites f05.png and f12.png in cut_dir)

Three pockets of BACKDROP that cut.py left opaque (its plate never saw the
room there, and two of them are enclosed, smaller than its pinhole limit):
  drawing 5  -- the pale sliver between the hand and the claws
  drawing 12 -- two pale specks where the big ear lies over the body
Only the transparency changes: the pocket (pale pixels of the enlarged source
inside a hand-placed box, plus the usual pixel into the ink line) becomes
transparent, the new edge is softened and its colours re-estimated exactly as
cut.py does it. Nothing is painted.
"""
import os, sys
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from pymatting import estimate_foreground_ml

cut, up = (os.path.abspath(p) for p in sys.argv[1:3])
CROSS = ndi.generate_binary_structure(2, 1)
# drawing: (box x0 y0 x1 y1, test on the source's R and G)
POCKETS = {5: (((322, 895, 345, 908), lambda r, g: (r > 140) & (g > 140)),),
           12: (((316, 783, 331, 795), lambda r, g: g > 165),
                ((280, 801, 290, 809), lambda r, g: g > 165))}
for n, pockets in POCKETS.items():
    path = os.path.join(cut, f"f{n:02d}.png")
    c = np.array(Image.open(path).convert("RGBA"))
    src = np.asarray(Image.open(os.path.join(up, f"f{n:02d}.png")).convert("RGB")).astype(np.float64)
    b = c[..., 3] > 127
    for (x0, y0, x1, y1), test in pockets:
        box = np.zeros_like(b); box[y0:y1, x0:x1] = True
        seed = box & b & test(src[..., 0], src[..., 1])
        pocket = ndi.binary_dilation(seed, CROSS, iterations=2)
        win = ndi.binary_dilation(pocket, iterations=5)
        alpha = np.clip(ndi.gaussian_filter((b & ~pocket).astype(np.float64), 0.8), 0, 1)
        alpha[alpha < 0.02] = 0; alpha[alpha > 0.98] = 1
        ys, xs = np.nonzero(win)
        Y0, Y1, X0, X1 = ys.min() - 30, ys.max() + 31, xs.min() - 30, xs.max() + 31
        old = c[..., 3].astype(np.float64) / 255
        new = np.where(win, np.minimum(alpha, old), old)        # only ever more transparent, only here
        fg = estimate_foreground_ml(src[Y0:Y1, X0:X1] / 255, new[Y0:Y1, X0:X1])
        w = win[Y0:Y1, X0:X1]
        sub = c[Y0:Y1, X0:X1]
        changed = w & (np.abs(new[Y0:Y1, X0:X1] - old[Y0:Y1, X0:X1]) > 1e-6)
        sub[..., :3][changed] = np.clip(fg * 255 + 0.5, 0, 255).astype(np.uint8)[changed]
        sub[..., 3][w] = (new[Y0:Y1, X0:X1] * 255 + 0.5).astype(np.uint8)[w]
        sub[sub[..., 3] == 0] = 0
        b = c[..., 3] > 127
        print(f"f{n:02d} box {x0},{y0}-{x1},{y1}: {int(seed.sum())} pale px, pocket {int(pocket.sum())} px, "
              f"{int(changed.sum())} px changed", flush=True)
    Image.fromarray(c, "RGBA").save(path)
