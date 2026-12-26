"""Rebuild the clip's empty backdrop ("clean plate") from all its frames.

  plate.py <all_frames_4x_dir> <out_dir>

The camera does not move, so wherever the character is NOT in a frame, that
frame shows the room. A rough matte (isnet, grown generously) says where the
character is; the plate is the per-pixel median of every frame's uncovered
samples. Pixels the character never leaves stay "unknown".
Writes plate.png, known.png (how many samples: 0 = unknown) and spread.png
(how much the samples disagree -- should be near zero for a static camera).
"""
import glob, os, sys
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from rembg import new_session, remove

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
files = sorted(glob.glob(os.path.join(src, "f[0-9][0-9].png")))
sess = new_session("isnet-general-use")
stack, cover = [], []
for f in files:
    im = Image.open(f).convert("RGB")
    a = np.asarray(remove(im, session=sess, only_mask=True))
    cover.append(ndi.binary_dilation(a > 20, iterations=14))
    stack.append(np.asarray(im))
stack = np.stack(stack).astype(np.float32)          # n, h, w, 3
cover = np.stack(cover)
count = (~cover).sum(0)
masked = np.where(cover[..., None], np.nan, stack)
with np.errstate(all="ignore"):
    plate = np.nanmedian(masked, axis=0)
    spread = np.nanmax(np.nanpercentile(masked, 90, axis=0) - np.nanpercentile(masked, 10, axis=0), axis=-1)
plate = np.nan_to_num(plate, nan=0)
Image.fromarray(plate.astype(np.uint8)).save(os.path.join(out, "plate.png"))
Image.fromarray(np.minimum(count, 255).astype(np.uint8)).save(os.path.join(out, "known.png"))
sp = np.nan_to_num(spread, nan=0)
Image.fromarray(np.clip(sp * 4, 0, 255).astype(np.uint8)).save(os.path.join(out, "spread.png"))
k = count >= 3
print(f"{len(files)} frames; plate known for {k.mean()*100:.1f}% of the picture; "
      f"sample spread (10-90%) where known: median {np.median(sp[k]):.1f}, 95th pct {np.percentile(sp[k], 95):.1f}, max {sp[k].max():.1f}")
