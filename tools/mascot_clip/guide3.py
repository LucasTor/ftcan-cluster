"""The interpolator's frames used as GUIDES for bent frames (black backdrop only).

  guide3.py <cut_dir> <work_dir> a:b:t ...

Writes <work>/k/key/fNN.png (the drawings over black) and
<work>/k/raw/<a>_<b>_<t x 1000>.png, skipping what is there already.
RIFE is started at the lowest priority.
"""
import os, subprocess, sys
from PIL import Image
cut, work = (os.path.abspath(p) for p in sys.argv[1:3])
HERE = os.path.dirname(os.path.abspath(__file__))
RIFE = os.path.join(HERE, "rife", "rife-ncnn-vulkan-20221029-ubuntu")
key = os.path.join(work, "k", "key"); raw = os.path.join(work, "k", "raw")
os.makedirs(key, exist_ok=True); os.makedirs(raw, exist_ok=True)
for k in (5, 7, 8, 9, 10, 12):
    c = Image.open(os.path.join(cut, f"f{k:02d}.png")).convert("RGBA")
    on = Image.new("RGB", c.size, (0, 0, 0)); on.paste(c, (0, 0), c)
    on.save(os.path.join(key, f"f{k:02d}.png"))
for spec in sys.argv[3:]:
    a, b, t = spec.split(":"); a, b, t = int(a), int(b), float(t)
    out = os.path.join(raw, f"{a:02d}_{b:02d}_{round(t * 1000):03d}.png")
    if os.path.exists(out):
        print("have", out, flush=True); continue
    r = subprocess.run(["nice", "-n", "19", "./rife-ncnn-vulkan", "-0", os.path.join(key, f"f{a:02d}.png"),
                        "-1", os.path.join(key, f"f{b:02d}.png"), "-s", f"{t:.4f}", "-o", out,
                        "-m", "rife-v4.6", "-x", "-z"], cwd=RIFE, capture_output=True, text=True)
    assert os.path.exists(out), r.stderr[-400:]
    print("made", out, flush=True)
