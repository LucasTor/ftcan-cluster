"""Pack cut-out frames (RGBA, all on one canvas) into the clip the dash plays.

  pack.py <frames_dir> <out_dir> [--canvas 500] [--radius 240] [--delay 70]

The dash shows the clip in a square slot (--canvas px) inside a round gauge
ring, so the character is fitted to a CIRCLE: the smallest circle enclosing
the silhouettes of ALL frames is centred on the canvas and scaled to --radius
px. Every frame gets the same placement, so nothing jumps and no pose pokes
through the ring. Scaling is premultiplied Lanczos (no edge fringes).
Writes out_dir/f??.png, out_dir/mascot.webp (lossless, every frame a full
keyframe) and out_dir/strip_black.png for a look.
"""
import argparse, glob, os
import numpy as np
import cv2
from PIL import Image

p = argparse.ArgumentParser()
p.add_argument("src"); p.add_argument("out")
p.add_argument("--canvas", type=int, default=500)
p.add_argument("--radius", type=float, default=240)
p.add_argument("--delay", type=int, default=70)
a = p.parse_args()
os.makedirs(a.out, exist_ok=True)
files = sorted(glob.glob(os.path.join(a.src, "f[0-9][0-9].png")))
ims = [Image.open(f).convert("RGBA") for f in files]
pts = []
for im in ims:
    al = (np.asarray(im)[..., 3] > 8).astype(np.uint8)
    cs, _ = cv2.findContours(al, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    pts.extend(c.reshape(-1, 2) for c in cs)
pts = np.concatenate(pts).astype(np.float32)
(cx, cy), r = cv2.minEnclosingCircle(cv2.convexHull(pts))
s = a.radius / r
print(f"enclosing circle: centre ({cx:.1f}, {cy:.1f}) radius {r:.1f} px -> scale {s:.4f}")
out = []
for f, im in zip(files, ims):
    # source square that maps onto the canvas, centred on the circle
    half = a.canvas / 2 / s
    pad = int(half) + 2                 # the square may reach past the frame
    big = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    big.paste(im, (pad, pad))
    box = (cx + pad - half, cy + pad - half, cx + pad + half, cy + pad + half)
    c = big.convert("RGBa").resize((a.canvas, a.canvas), Image.LANCZOS, box=box).convert("RGBA")
    arr = np.array(c); arr[arr[..., 3] == 0] = 0           # clear RGB under alpha 0
    c = Image.fromarray(arr, "RGBA")
    c.save(os.path.join(a.out, os.path.basename(f)))
    out.append(c)
out[0].save(os.path.join(a.out, "mascot.webp"), save_all=True, append_images=out[1:],
            duration=a.delay, loop=0, lossless=True, quality=100, method=6,
            minimize_size=False, allow_mixed=False, kmin=1, kmax=1)
strip = Image.new("RGB", (a.canvas * len(out), a.canvas), (0, 0, 0))
for i, c in enumerate(out):
    strip.paste(c, (i * a.canvas, 0), c)
strip.save(os.path.join(a.out, "strip_black.png"))
print("wrote", len(out), "frames,", os.path.getsize(os.path.join(a.out, "mascot.webp")), "bytes webp")
