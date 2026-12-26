"""Pack numbered frames (f00.png, f01.png, ...) into one PNG film strip:
the frames side by side, rest pose first -- the clip format every build of
Qt reads (mascot_art.py). Usage: strip.py <frames dir> <out.png>"""
import glob
import os
import sys

from PIL import Image

src, out = sys.argv[1], sys.argv[2]
paths = sorted(glob.glob(os.path.join(src, "f[0-9][0-9].png")))
assert len(paths) >= 2, "need at least two frames"
frames = [Image.open(p).convert("RGBA") for p in paths]
w, h = frames[0].size
assert w == h, "frames must be square (or name the count in mascot.json)"
assert all(f.size == (w, h) for f in frames), "frames differ in size"
strip = Image.new("RGBA", (w * len(frames), h), (0, 0, 0, 0))
for i, f in enumerate(frames):
    strip.paste(f, (i * w, 0))
strip.save(out, compress_level=9)
print(f"{out}: {len(frames)} frames of {w}x{h}, {os.path.getsize(out)} bytes")
