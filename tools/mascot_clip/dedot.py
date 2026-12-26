"""Remove the red dot from the clip's frames, at the GIF's own resolution.

  dedot.py <src_dir> <out_dir>          (frames f??.png, RGB, native size)

The dot is a soft red blob that stays put on screen while the character moves
under it. It is found per frame as the red-tinted connected region nearest its
known place, grown by one pixel (the faintest ring of the glow), and every
pixel of it is replaced by the colour of a randomly picked clean body pixel
from just around it -- the body there is one flat, dithered blue, so this
keeps the GIF's own dither texture and the upscaler sees nothing special.
Outline and light-fur pixels are never sampled and never overwritten.
"""
import glob, os, sys
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
EXPECT = (116.0, 181.5)          # x, y of the dot, native pixels
rng = np.random.default_rng(7)
for f in sorted(glob.glob(os.path.join(src, "f[0-9][0-9].png"))):
    im = np.asarray(Image.open(f).convert("RGB")).astype(np.int16)
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    tint = (r >= 100) & (r - g > -25)            # red-tinted (body blue: R-G ~ -40)
    win = np.zeros_like(tint); win[150:215, 85:150] = True
    lab, n = ndi.label(tint & win)
    best, bd = 0, 1e9
    for k in range(1, n + 1):
        ys, xs = np.nonzero(lab == k)
        d = np.hypot(xs.mean() - EXPECT[0], ys.mean() - EXPECT[1])
        if d < bd and len(xs) >= 20:
            best, bd = k, d
    assert best and bd < 6, (f, n, bd)
    core = lab == best
    # body blue = the dominant colour around the dot
    ring = ndi.binary_dilation(core, iterations=7) & ~ndi.binary_dilation(core, iterations=2)
    med = np.median(im[ring], axis=0)
    body = (np.abs(im - med).max(-1) <= 22)
    # grow by one pixel, but only over body-coloured pixels (never the
    # outline or its darker anti-aliasing)
    mask = core | (ndi.binary_dilation(core, iterations=1) & body)
    clean = body & ~ndi.binary_dilation(mask, iterations=1)
    cy, cx = np.nonzero(clean)
    # a red-tinted pixel that is darker than the glow can be is the body
    # outline showing through it: it becomes outline again, not body
    lum = 0.3 * r + 0.59 * g + 0.11 * b
    line = mask & (lum < 92) & (r < 200)
    dark = (im.sum(-1) < 330) & ~tint & ndi.binary_dilation(mask, iterations=4)
    ink = np.median(im[dark], axis=0).astype(np.int16) if dark.any() else None
    res = im.copy()
    for y, x in zip(*np.nonzero(mask)):
        if line[y, x] and ink is not None:
            res[y, x] = ink
            continue
        near = np.nonzero((np.abs(cy - y) <= 7) & (np.abs(cx - x) <= 7))[0]
        k = near[rng.integers(len(near))]
        res[y, x] = im[cy[k], cx[k]]
    if line.any():
        print("   outline pixels restored:", [(int(x), int(y)) for y, x in zip(*np.nonzero(line))], "ink", ink.tolist())
    Image.fromarray(res.astype(np.uint8)).save(os.path.join(out, os.path.basename(f)))
    ys, xs = np.nonzero(mask)
    print(f"{os.path.basename(f)}: dot {mask.sum():3d} px at ({xs.mean():.1f},{ys.mean():.1f}) "
          f"x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()}, body colour {med.astype(int).tolist()}, "
          f"red left in window: {int(((res[...,0] >= 100) & (res[...,0]-res[...,1] > -25) & ndi.binary_dilation(mask, iterations=3)).sum())}")
    if False:
        y0, y1, x0, x1 = ys.min() - 3, ys.max() + 4, xs.min() - 4, xs.max() + 5
        dark = im.sum(-1) < 330
        for y in range(y0, y1):
            print("   " + "".join("#" if mask[y, x] else ("|" if dark[y, x] else ("." if body[y, x] else "o")) for x in range(x0, x1)))
