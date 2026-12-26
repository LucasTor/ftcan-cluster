# Mascot layout artwork

The `mascot` layout — the first in the carousel, the one the dash boots
into — shows a character in the middle of the dash that reacts to the turbo.
The artwork is **yours**: drop it into this folder and redeploy. Two ways to
do it — an animated clip, or one still per mood.

> **This folder is git-ignored** (everything but this README and
> `mascot.json`): the repo is public and the artwork is your own business.
> `./deploy.sh` copies the working folder, so ignored files still reach the
> Pi. Delete the rule in `.gitignore` if you do want your files in git.

## A clip that follows the boost

| File | What it is |
| --- | --- |
| `mascot.png` | the clip as a **sprite sheet**: one PNG holding the frames in rows, first frame = rest pose, last frame = full boost |
| `mascot.gif` | instead of the sheet: an animated GIF (256 colours, hard-edged transparency) |
| `mascot.json` | optional tuning, see below |
| `alert.png` | optional still shown instead while a critical tell-tale blinks red |

The dash does not *play* the clip, it **scrubs** it with the boost: at
**0.75 bar** the last frame comes up, the frames before it are spread evenly
from 0.08 bar to there — more boost, further through the clip, and back
again as the boost falls. The clip's own frame timing only sets how fast the
slot may run through the frames when the boost jumps (a launch still plays
as motion instead of teleporting to the last frame). The two numbers are
`MASCOT_POSE_START_BAR` / `MASCOT_POSE_FULL_BAR` in `decisions.py`; next to
them are the two that keep the character from trembling on a rippling boost
signal: a 0.1 s smoothing, and a frame, once shown, is held until the boost
is 0.045 bar below the point where it came up. With a 30-frame clip that
means: the character first moves at 0.125 bar and is back at rest at 0.08;
the last frame comes up at 0.75 and stays until 0.705.

While a critical tell-tale blinks **red** (lean mixture, EGT, coolant, oil
pressure) the character goes back to its rest pose — quickly, in about a
fifth of a second — and a red ring pulses around the slot: it never
celebrates while the row says the engine is being hurt. It stays that way
until a second after the tell-tale went out. The amber RICH warning does
*not* do this: a rich mixture under boost is this engine's normal
enrichment, and the lambda readout and its tell-tale already show it. If the
CAN feed drops out, or the ECU stops sending the boost, the character simply
rests, and picks up again a quarter of a second after the reading is back.

At boot the layout runs the same self-test as the other gauges: the RPM bar,
the shift LEDs and the boost ring sweep to full scale and back, and the clip
runs once to its last frame and back with them.

- **Format: a PNG sprite sheet.** All the frames in one PNG, as equal
  squares in rows — left to right, top to bottom, rest pose first. 30 frames
  of 500 px in 6 columns and 5 rows are one 3000×2500 picture. Transparent
  background, exact colours, and it is the one format the dash can always
  read. `tools/mascot_clip/sheet.py` packs numbered frames into one;
  ImageMagick does too (`magick montage f*.png -tile 6x5 -geometry +0+0
  -background none mascot.png`). The dash works the frame size out by itself
  (the largest square that tiles the picture) and does not count empty
  squares at the end. That works for a single row or column and for any grid
  whose numbers of columns and rows share no factor (6×5, 9×4, 7×3); for
  other grids (8×4, 6×6) say how many frames there are: `"frames": 32` in
  `mascot.json`.
- **An animated GIF** works too (256 colours and on/off transparency, so a
  cut-out character gets a hard edge). **Animated WebP does not work on the
  car**, although it plays on a desktop: the Pi's Qt cannot load its WebP
  plugin (it wants `libwebp.so.6`; Debian 12 has `.so.7`). The journal says
  so (`[mascot] not using mascot.webp: this build of Qt cannot read WebP`)
  and the dash moves on to the next file.
- What a file *is* goes by its content, not its name: a PNG is read as a
  sheet, a GIF as an animation, and anything else under a clip's name (a
  JPEG, an SVG) is passed over with a line in the journal.
- A clip *without* transparency is shown as a round medallion (cropped to a
  circle so its corners cannot cover the boost ring).
- **Size:** 500×500 px is what the slot shows; bigger frames are scaled down
  once at startup. Keep the figure inside a circle of radius 240 px around
  the centre — the slot sits in a round ring.
- **Frames:** in order rest → boost, at least 2 and up to 72 (a longer clip
  is thinned evenly; a file with a single frame is not a clip — name a
  still `neutral.*`). Every frame should be a distinct pose: a repeated
  frame is a dead zone on the boost scale. And every frame is a pose the
  dash can *sit on* at a steady boost, so each one has to look right as a
  still.
- **Timing:** how fast the slot may run through the frames when the boost
  jumps. A sheet has no timing of its own: rest pose → boost pose takes
  0.58 s, unless `mascot.json` sets `fps`. In a GIF the frame delays are the
  speed limit (20 ms a frame = 50 frames a second; a delay of 10 ms or less
  counts as "not set" and plays at 10 a second, as it does in a browser).
  Two limits apply to a GIF's own timing and to `fps` in `mascot.json`: no
  more than 60 frames a second, and rest pose → boost pose never takes longer
  than 1.5 s — a character that cannot keep up with the boost gauge next to it
  would be showing the wrong thing. The journal says when that made a clip
  faster than its file.
- **Weight:** the clip is cut into frames while the dash starts, and that
  may take about 2 seconds at most. A clip too heavy for that is cut short —
  the frames cut by then are used, and the journal says so — so keep it at
  500×500 px. A file over 64 MB is not read at all; a sheet over 40
  megapixels or an animation whose canvas is over 64 megapixels (8000×8000)
  is refused before it is decoded.
- **A damaged file:** a GIF that was cut off (an interrupted copy) loses the
  frame it was cut in — and the one before it, when nothing shows that one
  is whole — and plays the rest; a damaged PNG or WebP is not used. Either
  way the journal says so.
- The dash tries `mascot.png`, `mascot.webp`, `mascot.gif` and then other
  `.gif` files in the folder, in that order, and uses the first one it can
  read; the journal has a line for each one it could not (for the first
  eight; a count for the rest). The 2 seconds are for all of them together,
  so name the clip `mascot.*`: it is then looked at first.

`mascot.json` is optional, and so is every key in it. A value the dash cannot
use falls back to its default, and the journal names it (`[mascot]
mascot.json: not using "rest": 5.0 (a whole number is needed)`):

| Key | Default | Meaning |
| --- | --- | --- |
| `rest` | `0` | frame shown off boost (a whole number) |
| `boost` | `-1` | frame at full boost (negative counts from the end) |
| `fps` | `0` | source frames per second for the speed limit, up to 120; 0 = the clip's own timing |
| `frames` | `0` | sheet only: how many frames it holds; 0 = worked out from the picture |
| `shape` | `"auto"` | `"circle"` medallion, `"full"` frame, or `"auto"` (full if transparent) |
| `focus` | `[0.5, 0.5]` | centre of the crop, 0..1 across the frame |
| `zoom` | `1.0` | 1 to 8; above 1 crops tighter around the focus |

`rest`/`boost` let you use just part of a longer clip, e.g.
`{"rest": 5, "boost": 12}`; `boost` may lie before `rest` (the clip then runs
backwards).

## One still per mood

| File | Shown when | Required |
| --- | --- | --- |
| `neutral.png` | no boost (idle, cruise, CAN dropout, boot) | recommended (a missing one is stood in for by the other) |
| `happy.png` | on boost: from 0.15 bar, until the boost has been below 0.08 for half a second | recommended |
| `alert.png` | a tell-tale blinks red (lean mixture, EGT, coolant, oil pressure) | optional |

- **Format:** PNG with a transparent background (the dash is pure black).
  `.svg`, `.jpg`, `.jpeg` and `.gif` also load. **`.webp` does not load on
  the car** (see above): the journal says so and the next file of that mood,
  if there is one, is used instead.
- **Size:** square, about 1000×1000 px. The image is fitted into the square
  slot keeping its aspect ratio. Stills are decoded in the background, so a
  big file does not hold the boot — but the slot stays empty until its
  picture is decoded, so there is nothing to gain from very large files.
- Keep the character the same size and position in every file, or it will
  appear to jump when the mood changes (the images cross-fade in place).
- Keep the figure inside the circle inscribed in the square: the slot sits in
  a round boost ring, and anything in the corners of the image is drawn over
  that ring.
- Without `alert.png` the neutral image is used for alerts; the red pulse ring
  around the slot is what signals the alarm.

A clip wins over `neutral`/`happy` stills when both are present. With no files
at all the layout shows a plain placeholder face; a file that fails to decode
is skipped (the journal says which).

## Checking what the dash loaded

Everything is read once at startup, so restart the service after changing
files (`./deploy.sh` does). The journal (`./logs.sh`) always ends its
`[mascot]` lines with one that says what the slot shows:

```
[mascot] mascot.png: 30 frames 500x500, 50.0 fps, full frame, cut in 0.13s, id a4e022bb
[mascot] no clip; stills: neutral.png, happy.png
[mascot] no artwork in /home/lucas/can-cluster/mascot: showing the placeholder face
```

The `id` is a checksum of the clip file. `./deploy.sh` prints the same id for
the file it sends (`character artwork: mascot.png (id a4e022bb)`), so if the
two numbers match the Pi is showing the file you just deployed. Lines before
it explain any file that was not used (`[mascot] not using <file>: <why>`).

The thresholds live in `decisions.py` (`MASCOT_*`), the file handling in
`mascot_art.py`, the slot itself in `qml/Mascot.qml`. How the clip in use was
made from a GIF (background removal, clean-up, in-between frames) is written
up in `tools/mascot_clip/`.
