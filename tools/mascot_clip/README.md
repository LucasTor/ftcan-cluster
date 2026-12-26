# How the mascot clip was made (2026-12-26)

The scripts in this folder turned the owner's 245×300, 35-frame GIF into the
30-frame transparent clip (`mascot/mascot.png`, a sprite sheet) that the mascot
layout scrubs with the boost. They are the record of a one-off job — frame numbers, the dot's
position and a few clean-up boxes are hard-coded for that clip — but the
method is general, and the next clip will want most of it. **No artwork is
kept here or anywhere else in git** (see `mascot/README.md`).

They are not part of the app and never run on the Pi. They need a Linux box
with 16 GB of RAM; no GPU (everything ran on 4 CPU cores):

- a Python 3.11 venv with `pillow numpy scipy opencv-python-headless
  onnxruntime rembg pymatting`
- `mesa-vulkan-drivers` (lavapipe, a software Vulkan) for the two ncnn tools
- [Real-ESRGAN ncnn](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0)
  (`realesrgan-ncnn-vulkan-20220424-ubuntu.zip`), model `realesr-animevideov3`,
  unpacked next to the scripts as `realesrgan/`
- [rife-ncnn-vulkan](https://github.com/nihui/rife-ncnn-vulkan/releases/tag/20221029)
  (`rife-ncnn-vulkan-20221029-ubuntu.zip`), model `rife-v4.6`, unpacked as
  `rife/rife-ncnn-vulkan-20221029-ubuntu/`
- rembg's models `isnet-general-use` and `birefnet-general-lite` (it fetches
  them on first use into `U2NET_HOME`)

## The steps

| # | Command | What it does |
| - | ------- | ------------ |
| 1 | `split.py clip.gif all_src` | every frame as a PNG; copy the wanted range (here `f05`–`f12`) to `src/` |
| 2 | `dedot.py src clean` | removes the red dot **at the GIF's own resolution**: the blob is found by colour next to its known place and each of its pixels is replaced by a random clean body pixel from just around it (keeps the GIF's dither, so the upscaler sees nothing special); outline pixels under the glow are put back as outline |
| 3 | `realesrgan-ncnn-vulkan -n realesr-animevideov3 -s 4 -i clean -o up4c` (and `all_src` → `all_up4`) | 4× enlargement to 980×1200 |
| 4 | `plate.py all_up4 plate` | rebuilds the empty room ("clean plate"): the camera never moves, so the median of every frame's uncovered pixels is the backdrop |
| 5 | `cut.py up4c plate cut` | cuts the figure out: BiRefNet matte made binary, pockets of backdrop removed by subtracting the plate, edge pulled one pixel into the ink line and re-softened, rim colours re-estimated |
| 5b | `matte3.py cut up4c` | three pockets of backdrop that step 5 left opaque (found later, frame by frame, as white flecks): made transparent by box, edge and rim colours redone as in step 5. Only the transparency changes |
| 6 | `tween.py cut tw seq` | the in-betweens (see below): 6 distinct poses + 24 in-betweens = 30 frames. 9 are the interpolator's; 15 are real drawings bent into place (`onesided.py` where the mouth opens, frames 18-23; `onesided3.py` for the other nine, 3-4, 12-16 and 27-28; `tween.py` calls both) |
| 7 | `pack.py seq out --delay 20` | fits the smallest circle enclosing every frame's silhouette to radius 240 in a 500×500 canvas and writes the frames `out/f00.png`… and `out/mascot.webp` (lossless, every frame a keyframe) |
| 8 | `sheet.py out out/mascot.png` | the frames in rows in one PNG (6 × 5 here): **the file the dash loads** |

Trying things before they go into `tween.py`'s `PLAN`: `guide3.py cut tw
a:b:t ...` renders the interpolator's frame between drawings a and b at time t
(over black, cached in `tw/k/raw`), and `onesided3.py cut tw try
a:b:t:keep[:guide_t] --smooth=16` bends single frames onto such guides, to be
looked at next to their neighbours.

Then `out/mascot.png` → `mascot/mascot.png`, and restart the app. (The WebP of
step 7 plays on a desktop and in a browser, handy for looking at the clip —
but **not on the Pi**, whose Qt cannot load its WebP plugin; see the "Formats"
note in `CLAUDE.md`. The first two packs were handed over as WebP before that
was noticed.)

## What was learned (so it need not be learned twice)

- **Matting models, measured on these frames:** `isnet-general-use` left the
  ear and the teeth half transparent; `isnet-anime` and `u2net` were worse;
  `birefnet-general-lite` gave solid, correct silhouettes (6 s a frame,
  12 GB of RAM — the full `birefnet-general` ran out of memory on a 15 GB
  box). Matting the 245×300 originals fails; matte the 4× frames.
- **Every model fills tight pockets of backdrop** (the notch in the ear,
  between the toes, under the chin). Peeling "pale" pixels off the edge is
  the wrong fix — teeth have no ink line and get eaten. Subtracting the clean
  plate is the right one; the open mouth still needs a protect box (cream
  teeth on a white door), and where the figure never moves the plate was
  never seen (two leftover flecks are erased by box).
- **Upscaler:** Real-ESRGAN `realesr-animevideov3` makes clean cel art out of
  the dithered GIF; bicubic is mush, and waifu2x-ncnn's CPU mode output was
  noise.
- **Frames 5–12 hold only six drawings** (6 repeats 5, 11 repeats 10), so the
  in-betweens are made between the six, more where the pose changes more
  (`PLAN` in `tween.py`).
- **Interpolation:** RIFE v4.6 with test-time augmentation (`-x -z`; about a
  minute a frame on the CPU). Raw, its in-betweens are soft where things
  appear or disappear (the ear going behind the head, the mouth opening);
  sending them down to GIF size and back up through the cartoon upscaler
  restores ink lines and flat colour. `rife-anime`, plain v4.6 without the
  augmentation, and interpolating at GIF size were all clearly worse. The
  in-betweens are machine-made morphs, not drawings: fine in motion and as
  stills where the pose only *moves*. Around the middle of the biggest move
  (8>9, the head tipping back) there is only a smear on offer, so no frame
  is taken from 0.45-0.55 of that gap -- and in the end none of that gap's
  frames is the interpolator's (see "The third pass" below).
- **Where a part appears out of nothing, do not interpolate -- bend.** The
  mouth is shut in one drawing and wide open in the next (9>10), and an
  interpolator can only fade the open mouth in: a pink smear at every time
  from 0.43 to 0.78, with every model. The first pack had those frames and
  the owner spotted one at once on the sprite sheet ("blurry"). The fix
  (`onesided.py`): the interpolator's frame is used only as a guide to
  *where everything is* at that time, and ONE of the two real drawings is
  bent onto it with dense optical flow (OpenCV DIS, measured on grey and on
  each colour channel). Nothing is blended, so the frame is as sharp as the
  drawing it came from, and its transparency is bent along with it. Three
  frames keep the mouth shut, three have it open: it opens in one step
  (sequence frames 20 -> 21: 0.565 bar on the way up, 0.520 on the way down),
  which is how the original animation opens it, while the head keeps moving smoothly through
  that step. Two details that mattered: where the two drawings disagree
  about what is there, the guide says nothing about motion, so the motion
  there is filled in smoothly from around it; and the guides right next to
  the step (3/7, 4/7) are half one drawing and half the other in *shape*
  too, so those two frames take the motion measured on the next guide out
  and carry it on in a straight line. Bending the drawing onto its own
  half-and-half guide gave a torn ear base and a kinked jaw.
- **Transparency through an RGB-only interpolator:** render each in-between
  twice, over black and over green. The black render *is* the premultiplied
  colour (what a black dash shows), and the difference of the two green
  channels is the transparency. Keying a single green render instead leaves
  a teal patch wherever the interpolator fades a part out, because green
  mixed into blue cannot be told from a blue-green colour.
- **PNG sprite sheet:** decodes bit-identical to the WebP in the app (all 30
  frames, through `mascot_art` itself), 4.5 MB against 3.3 MB, 0.14 s to load
  against 0.09 s on x86. With no timing of its own the app gives it 0.58 s
  from rest to the boost pose, i.e. the same 50 frames a second. A single
  15000×500 row loads just the same, but a picture that long is refused by
  chat uploads and scaled down by many tools — `sheet.py` keeps every side
  under 8000 px and picks columns × rows with no common factor, which is
  what lets the app work the frame size out with no side file.
- **Animated WebP:** Pillow with `lossless=True, minimize_size=False,
  allow_mixed=False, kmin=1, kmax=1` (every frame a full keyframe) decodes
  bit-exact in Qt 6.7.3's `QImageReader`. `--delay 20` packs it at 50 fps,
  which the app takes as the speed limit for running through the frames:
  rest → full boost in 0.58 s (the GIF took 0.49 s). (A delay of 10 ms or
  less counts as "not set" and plays at 10 fps, as in browsers --
  `mascot_art.UNSET_DELAY_MAX_MS`.)
- **Checking a pack:** look at the frames on black AND on white. The
  interpolator's in-betweens carry a faint dark fringe that only shows on a
  light background (invisible on the dash); a frame that looks soft on the
  sprite sheet is soft on the dash too.

## The third pass (what a frame-by-frame review changed)

Every frame is a pose the dash can sit on at a steady boost, so the second
pack was reviewed as 30 stills, on black at 1:1 and enlarged. That found the
interpolator's in-betweens wanting in more places than the mouth: the head
tipping back (8>9: no ink line on the ear, a ghosted eye, a second nose
inside the nose, broken teeth), one frame of 5>7 whose eye highlight had
faded out, a smear under the ear in 10>12, and three flecks of backdrop.
What the third pack does, and what it taught:

- **15 of the 24 in-betweens are now bent real drawings, 9 the
  interpolator's.** Sequence: 0 K5 · 1-2 interpolated · 3-4 K7 bent · 5 K7 ·
  6-10 interpolated · 11 K8 · 12-14 K8 bent · 15-16 K9 bent · 17 K9 ·
  18-20 K9 bent · 21-23 K10 bent · 24 K10 · 25-26 interpolated · 27-28 K12
  bent · 29 K12 (`PLAN` in `tween.py`).
- **`onesided3.py` is the variant for a gap where the whole head changes
  drawing.** `onesided.py` mends the motion wherever the two drawings
  disagree; between 8 and 9 that is the entire head, so the head's motion
  was never measured and the bent frames hardly moved (steps of 9 where the
  neighbours make 20). `onesided3` measures the motion on the whole guide,
  mends it only where the kept drawing, bent onto the guide, still does not
  look like the guide, and then smooths it.
- **Smooth the motion over 16 px before bending.** At 8 px the eye
  highlights are pulled into a pointed drop; 30 px gives nothing more.
- **A guide up to about a third of the way from its own drawing is that
  drawing, moved.** For frames nearer the change of drawing, measure the
  motion on that guide and scale it (0.44 from the guide at 1/3 x 1.32, 0.60
  from 0.75 x 1.6): carried that far it gave no tear. Carrying the 0.8 guide
  of 5>7 back to 0.5 kinked the ear; bending drawing 8 back to the middle of
  7>8 creased the forehead.
- **A change of drawing costs one big step that timing cannot remove.** The
  head changes drawing at 14 > 15 (0.427 bar up, 0.382 down). Measured as
  the mean change of the largest channel over the two frames' joint
  silhouette, at dash size on black, that step is 38.9 with the bent frames
  at 0.44 and 0.60, and 37.7 at best; the old blurred frames measured 33.4
  only because blur hides the difference. Spend the timing on making the
  OTHER steps even: 8>9 now runs 18.5, 20.7, 17.8, 38.9, 25.1, 22.2 where it
  ran 23.3, 21.8, 10.8 (a stall), 33.4, 23.3, 22.9. The mouth step 20 > 21
  is 44.9, on purpose.
- **Do not leave one interpolated frame between two sharp ones.** The two
  kinds differ by about 2 % in brightness and by twice the edge width, and
  that alone makes the still lower body change twice as much in a step as
  between frames of one kind. Frame 4 was bent for this reason only.
- **Bending is not always better.** Where an eye changes shape (5>7, frames
  1-2) the interpolator lowers the lid gradually while a bent drawing keeps
  its round eye. Where one part slides over another that stays put (10>12:
  the ear coming down onto the foot) the smoothed motion cannot separate
  them: bent versions of 25-26 kept the ear 6 % too small and it popped by
  10 % at the change of drawing (4 % with the interpolated 25-26). Measure
  the pink ear's area along the run before choosing.
- **Matte corrections (`matte3.py`):** three pockets of backdrop that
  `cut.py` left opaque, because the plate never saw the room there and they
  are smaller than its pinhole limit -- between the hand and the claws in
  drawing 5, and two where the big ear lies over the body in drawing 12. On
  black they were white flecks. After such a correction re-interpolate the
  frames made from that drawing (delete their files in `tw/*/raw`); the
  guides of bent frames can stay, they only measure motion.
- **`pack.py`'s common circle moves when any frame's silhouette changes by a
  fraction of a pixel** (here 0.02 px), which changes every packed frame by
  2-3 levels: a hash comparison with the previous pack reports no identical
  frame. Compare at working size (bit-identical there) or with a tolerance.
- **The whole `tween.py` run is deterministic** on one box (RIFE and
  Real-ESRGAN on lavapipe, OpenCV DIS on 2 threads): two runs gave identical
  frames, so a changed plan can be checked by diffing against the previous
  sequence.
- **Known and left in the clip** (all need 2x or more to see): the far eye
  fades as a ghost in 7-8; a slight mint cast on the teeth in 25-26; the big
  ear's notch is a ragged slit in 20 and a lumpy blob in 27; in frame 3 the
  right eye's highlight is a flat lozenge; the interpolated runs (1-2, 6-10,
  25-26) are about 2 % brighter and softer-edged than the rest.
