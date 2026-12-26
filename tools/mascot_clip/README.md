# How the mascot clip was made (2026-12-26)

The scripts in this folder turned the owner's 245×300, 35-frame GIF into the
30-frame transparent `mascot/mascot.webp` that the mascot layout scrubs with
the boost. They are the record of a one-off job — frame numbers, the dot's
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
| 6 | `tween.py cut tw seq` | the in-betweens (see below): 6 distinct poses + 24 in-betweens = 30 frames |
| 7 | `pack.py seq out --delay 20` | fits the smallest circle enclosing every frame's silhouette to radius 240 in a 500×500 canvas and writes `out/mascot.webp` (lossless, every frame a keyframe) |

Then `out/mascot.webp` → `mascot/mascot.webp`, and restart the app.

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
  (`TWEENS` in `tween.py`).
- **Interpolation:** RIFE v4.6 with test-time augmentation (`-x -z`; about a
  minute a frame on the CPU). Raw, its in-betweens are soft where things
  appear or disappear (the ear going behind the head, the mouth opening);
  sending them down to GIF size and back up through the cartoon upscaler
  restores ink lines and flat colour. `rife-anime`, plain v4.6 without the
  augmentation, and interpolating at GIF size were all clearly worse. The
  in-betweens are machine-made morphs, not drawings: fine in motion and as
  stills, a little odd at the two biggest jumps if you look for it.
- **Transparency through an RGB-only interpolator:** render each in-between
  twice, over black and over green. The black render *is* the premultiplied
  colour (what a black dash shows), and the difference of the two green
  channels is the transparency. Keying a single green render instead leaves
  a teal patch wherever the interpolator fades a part out, because green
  mixed into blue cannot be told from a blue-green colour.
- **Animated WebP:** Pillow with `lossless=True, minimize_size=False,
  allow_mixed=False, kmin=1, kmax=1` (every frame a full keyframe) decodes
  bit-exact in Qt 6.7.3's `QImageReader`. The app treats frame delays under
  20 ms as "not set" (`mascot_art.MIN_DELAY_MS`), hence `--delay 20`: 50 fps
  as the speed limit, rest → full boost in 0.58 s (the GIF took 0.49 s).
