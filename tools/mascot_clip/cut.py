"""Cut the character out of each enlarged frame.

  cut.py <frames_dir> <plate_dir> <out_dir> [--tol 22] [--tol2 40]

1. Matte: BiRefNet (general, lite) on the 4x frame -- measured far better
   here than isnet/u2net (solid ears and teeth, no pinholes in the eyes). It
   is made binary: the figure is opaque cel art.
2. The model fills tight pockets of backdrop (the notch in the ear, between
   the toes, under the chin). Those are removed by BACKGROUND SUBTRACTION
   against the clean plate (plate.py): a pixel that shows the empty room
   (within --tol of the plate) and is connected to the outside through such
   pixels is backdrop; inside a pocket the model filled, the rest of the
   pocket may differ a little more (--tol2). Where the plate was never seen
   (right beside the parts of the body that never move) it is extended from
   its surroundings.
3. What that test cannot decide is settled by hand-placed boxes for this
   clip (PROTECT / ERASE below): the open mouth's cream teeth stand in front
   of a white door with no ink line between them, and two flecks of backdrop
   sit where the plate was never seen.
4. Pale crumbs left clinging to the edge go, pinholes of a few pixels are
   closed, one pixel is taken off all round so the edge sits in the ink, the
   edge is re-softened and the rim's colours re-estimated (pymatting), so no
   backdrop colour survives in it. Only the largest connected piece is kept.
Real holes in the matte are reported, never filled. Writes RGBA frames in
register with the input, plus debug views (ml_*: the model's matte, dbg_*:
green = kept, red = taken off the model's matte).

Needs about 12 GB of RAM for the 980x1200 frames (the full, non-lite
BiRefNet does not fit in 15 GB).
"""
import argparse, glob, os
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
import cv2
from rembg import new_session, remove
from pymatting import estimate_foreground_ml

p = argparse.ArgumentParser()
p.add_argument("src"); p.add_argument("plate"); p.add_argument("out")
p.add_argument("--tol", type=float, default=22)
p.add_argument("--tol2", type=float, default=40)
p.add_argument("--model", default="birefnet-general-lite")
a = p.parse_args()
os.makedirs(a.out, exist_ok=True)
sess = new_session(a.model)
CROSS = ndi.generate_binary_structure(2, 1)
# Hand-placed boxes (x0, y0, x1, y1 in 4x pixels) for this clip, found by
# looking at the result:
# PROTECT -- the open mouth: cream teeth with no ink line stand in front of
#   the white door, too close to it in colour for the plate test, and the
#   model's matte is right there. No subtraction inside these boxes.
PROTECT = {9: ((560, 440, 700, 560),), 10: ((430, 420, 690, 700),),
           11: ((430, 420, 690, 700),), 12: ((470, 430, 700, 740),)}
# ERASE -- backdrop the plate test cannot reach: a wood-grain fleck in the
#   "V" between the feet (the feet never move, so the plate never saw the
#   floor there) and the tip of the ear's notch in frame 8. Only bright
#   room-coloured pixels (green channel > 175) in the box are removed; body,
#   ear and ink are all darker than that.
ERASE = {"all": ((262, 776, 306, 812),), 8: ((98, 526, 126, 554),)}
plate = np.asarray(Image.open(os.path.join(a.plate, "plate.png")).convert("RGB"))
seen = np.asarray(Image.open(os.path.join(a.plate, "known.png"))) >= 3
# extend the plate a little way into the never-seen area
plate = cv2.inpaint(plate, (~seen).astype(np.uint8) * 255, 5, cv2.INPAINT_TELEA).astype(np.float64)
usable = seen | (ndi.distance_transform_edt(~seen) < 60)


def largest(mask):
    lab, n = ndi.label(mask)
    if n <= 1:
        return mask, 0
    sizes = ndi.sum(mask, lab, range(1, n + 1))
    keep = lab == (1 + int(np.argmax(sizes)))
    return keep, int(mask.sum() - keep.sum())


for f in sorted(glob.glob(os.path.join(a.src, "f[0-9][0-9].png"))):
    name = os.path.basename(f)
    im = Image.open(f).convert("RGB")
    rgb = np.asarray(im).astype(np.float64)
    ml = np.asarray(remove(im, session=sess, only_mask=True)).astype(np.float32) / 255
    Image.fromarray((ml * 255).astype(np.uint8)).save(os.path.join(a.out, "ml_" + name))
    dist = np.abs(rgb - plate).max(-1)
    room = usable & (dist < a.tol)            # looks like the empty room
    weak = usable & (dist < a.tol2)
    n = int(name[1:3])
    for x0, y0, x1, y1 in PROTECT.get(n, ()):
        room[y0:y1, x0:x1] = False
        weak[y0:y1, x0:x1] = False
    b0 = ml > 0.5
    seed = ~ndi.binary_dilation(b0, iterations=2) | (room & (ml < 0.9))
    out_ = ndi.binary_propagation(seed, structure=CROSS, mask=seed | room)
    # inside a pocket the model filled (backdrop found 3+ px inside its
    # matte) the rest of the pocket may differ a little more from the plate:
    # the upscaler renders the room slightly differently next to ink
    pocket = out_ & ndi.binary_erosion(b0, iterations=3)
    out_ |= ndi.binary_propagation(pocket, structure=CROSS,
                                   mask=pocket | (weak & b0))
    b, drop1 = largest(b0 & ~out_)
    # a pale crumb left clinging to the edge (a wood-grain fleck, 2-4 px):
    # pale pixels that no 5 px disc inside the figure covers
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    disc = ndi.iterate_structure(CROSS, 2)
    crumbs = b & (lum > 150) & ~ndi.binary_opening(b, disc)
    # ...and tiny pale islands on the edge (in a corner of the ink, where no
    # disc test reaches): every real pale part of the figure is far larger
    pale, npale = ndi.label(b & (lum > 150))
    touch = np.unique(pale[ndi.binary_dilation(~b, CROSS) & (pale > 0)])
    sizes = ndi.sum(b, pale, touch) if len(touch) else []
    for k, sz in zip(touch, sizes):
        if sz < 60:
            crumbs |= pale == k
    for x0, y0, x1, y1 in ERASE.get(n, ()) + ERASE.get("all", ()):
        box = np.zeros_like(b); box[y0:y1, x0:x1] = True
        crumbs |= b & box & (rgb[..., 1] > 175)
    b, drop2 = largest(b & ~crumbs)
    drop1 += drop2 + int(crumbs.sum())
    # pinholes (a few px of highlight the plate test nicked) are closed
    bg, nb = ndi.label(~b)
    sizes = ndi.sum(~b, bg, range(1, nb + 1))
    for k in np.nonzero(sizes < 30)[0]:
        b[bg == k + 1] = True
    peeled = int(b0.sum() - b.sum())
    b = ndi.binary_erosion(b, CROSS)
    holes = []
    bg, nb = ndi.label(~b)
    border = set(np.unique(np.concatenate([bg[0], bg[-1], bg[:, 0], bg[:, -1]])))
    for k in range(1, nb + 1):
        if k not in border:
            ys, xs = np.nonzero(bg == k)
            holes.append(f"{len(xs)}px@({int(xs.mean())},{int(ys.mean())})")
    alpha = np.clip(ndi.gaussian_filter(b.astype(np.float64), 0.8), 0, 1)
    alpha[alpha < 0.02] = 0; alpha[alpha > 0.98] = 1
    fg = estimate_foreground_ml(rgb / 255, alpha)
    out = np.dstack([np.clip(fg * 255 + 0.5, 0, 255), alpha * 255 + 0.5]).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    Image.fromarray(out, "RGBA").save(os.path.join(a.out, name))
    # debug: red = model said figure but peeled off, green = kept, on the frame
    dbg = (rgb * 0.35).astype(np.uint8)
    dbg[b] = (rgb[b] * 0.6 + np.array([0, 100, 0])).clip(0, 255).astype(np.uint8)
    dbg[b0 & ~b] = (255, 0, 0)
    Image.fromarray(dbg).save(os.path.join(a.out, "dbg_" + name))
    ys, xs = np.nonzero(b)
    print(f"{name}: bbox x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()}, area {int(b.sum())}, "
          f"backdrop removed {peeled}px (model {int(b0.sum())} -> {int(b.sum())}), pieces dropped {drop1}px, "
          f"holes: {', '.join(holes) or 'none'}", flush=True)
