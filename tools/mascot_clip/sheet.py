"""Pack numbered square frames (f00.png, f01.png, ...) into one PNG sprite
sheet -- the clip format every build of Qt reads (mascot_art.load_sheet):
the frames in rows, left to right, top to bottom, rest pose first.

  sheet.py <frames dir> <out.png> [--max 8000]

The app works the frame size out as the largest square that tiles the
picture, gcd(width, height), so the grid is chosen with a number of columns
and of rows that share no factor (30 frames -> 6 x 5), and with no side over
--max pixels (bigger pictures are refused or scaled by many viewers, chat
apps and upload forms). Squares left over at the end stay empty; the app
does not count them.
"""
import argparse
import glob
import math
import os

from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--max", type=int, default=8000)
a = ap.parse_args()

paths = sorted(glob.glob(os.path.join(a.src, "f[0-9][0-9].png")))
assert len(paths) >= 2, "need at least two frames"
frames = [Image.open(p).convert("RGBA") for p in paths]
side = frames[0].size[0]
assert all(f.size == (side, side) for f in frames), "frames must be equal squares"
n = len(frames)
grids = [(c, -(-n // c)) for c in range(1, n + 1)]
grids = [(c, r) for c, r in grids
         if math.gcd(c, r) == 1 and c * side <= a.max and r * side <= a.max]
assert grids, "no grid fits: raise --max or shrink the frames"
cols, rows = min(grids, key=lambda g: (g[0] * g[1] - n, abs(g[0] - g[1]), -g[0]))
sheet = Image.new("RGBA", (cols * side, rows * side), (0, 0, 0, 0))
for i, f in enumerate(frames):
    sheet.paste(f, (i % cols * side, i // cols * side))
sheet.save(a.out, compress_level=9)
print(f"{a.out}: {n} frames of {side} px, {cols} x {rows}, "
      f"{sheet.size[0]}x{sheet.size[1]}, {os.path.getsize(a.out)} bytes")
