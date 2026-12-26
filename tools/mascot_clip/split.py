"""Split an animated GIF (or WebP) into full frames.

  split.py <clip> <out_dir>

Writes out_dir/f00.png, f01.png, ... as RGB at the clip's own size (PIL
composes partial GIF frames, so every file is the whole picture).
"""
import os, sys
from PIL import Image, ImageSequence

clip, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
im = Image.open(clip)
n = 0
for n, frame in enumerate(ImageSequence.Iterator(im), 1):
    frame.convert("RGB").save(os.path.join(out, f"f{n - 1:02d}.png"))
print(f"{n} frames {im.size[0]}x{im.size[1]}, {im.info.get('duration', '?')} ms each")
