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
| `alert.png` | optional still shown instead while a critical tell-tale blinks |

The dash does not *play* the clip, it **scrubs** it with the boost: at
**0.75 bar** the last frame comes up, the frames before it are spread evenly
from 0.08 bar to there — more boost, further through the clip, and back
again as the boost falls. The clip's own frame timing only sets how fast the
slot may run through the frames when the boost jumps (a launch still plays
as motion instead of teleporting to the last frame). The two numbers are
`MASCOT_POSE_START_BAR` / `MASCOT_POSE_FULL_BAR` in `decisions.py`; next to
them are the two that keep the character from trembling on a rippling boost
signal: a 0.1 s smoothing, and a frame is held until the boost is 0.03 bar
below the point where it came up (so the character first moves at 0.11 bar
and is back at rest at 0.08).

While a critical tell-tale blinks (lean/rich mixture, EGT, coolant, oil
pressure) the character goes back to its rest pose and a red ring pulses
around the slot — it never celebrates while the row says the engine is being
hurt — and it stays that way until a second after the last blink. If the
CAN feed drops out it simply rests, and picks up again a quarter of a second
after the data is back.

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
- A clip *without* transparency is shown as a round medallion (cropped to a
  circle so its corners cannot cover the boost ring).
- **Size:** 500×500 px is what the slot shows; bigger frames are scaled down
  once at startup. Keep the figure inside a circle of radius 240 px around
  the centre — the slot sits in a round ring.
- **Frames:** in order rest → boost, at least 2 and up to 72 (a longer clip
  is thinned evenly; a file with a single frame is not a clip — name a
  still `neutral.*`). Every frame should be a distinct pose: a repeated
  frame is a dead zone on the boost scale.
- **Timing:** how fast the slot may run through the frames when the boost
  jumps. A sheet has no timing of its own: rest pose → boost pose takes
  0.58 s, unless `mascot.json` sets `fps`. In a GIF the frame delays are the
  speed limit (20 ms a frame = 50 frames a second; a delay of 10 ms or less
  counts as "not set" and plays at 10 a second, as it does in a browser).
- **Weight:** the clip is cut into frames while the dash starts, and that
  may take 2 seconds at most. A clip too heavy for that is cut short — the
  frames cut by then are used, and the journal says so — so keep it at
  500×500 px.
- The dash tries `mascot.png`, `mascot.webp`, `mascot.gif` and then any
  other `.gif` in the folder, in that order, and uses the first one it can
  read; the journal has a line for each one it could not.

`mascot.json` is optional, and so is every key in it (a wrong value falls
back to its default):

| Key | Default | Meaning |
| --- | --- | --- |
| `rest` | `0` | frame shown off boost |
| `boost` | `-1` | frame at full boost (negative counts from the end) |
| `fps` | `0` | source frames per second for the speed limit; 0 = the clip's own timing |
| `frames` | `0` | sheet only: how many frames it holds; 0 = worked out from the picture |
| `shape` | `"auto"` | `"circle"` medallion, `"full"` frame, or `"auto"` (full if transparent) |
| `focus` | `[0.5, 0.5]` | centre of the crop, 0..1 across the frame |
| `zoom` | `1.0` | above 1 crops tighter around the focus |

`rest`/`boost` let you use just part of a longer clip, e.g.
`{"rest": 5, "boost": 12}`; `boost` may lie before `rest` (the clip then runs
backwards).

## One still per mood

| File | Shown when | Required |
| --- | --- | --- |
| `neutral.png` | no boost (idle, cruise, CAN dropout, boot) | yes |
| `happy.png` | on boost (above 0.15 bar, back to neutral below 0.08) | yes |
| `alert.png` | a blinking tell-tale is active (lean/rich mixture, EGT, coolant, oil pressure) | optional |

- **Format:** PNG with a transparent background is best (the dash is pure
  black). `.svg`, `.webp`, `.jpg`, `.jpeg` and `.gif` also load.
- **Size:** square, about 1000×1000 px. The image is fitted into the square
  slot keeping its aspect ratio and decoded at display size, so bigger files
  cost nothing at runtime.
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

Everything is read once at startup, so restart the service after changing
files (`./deploy.sh` does). The journal confirms what was loaded, e.g.
`[mascot] mascot.png: 30 frames 500x500, 50.0 fps, full frame, cut in 0.15s`.
The thresholds live in `decisions.py` (`MASCOT_*`), the file handling in
`mascot_art.py`, the slot itself in `qml/Mascot.qml`. How the clip in use was
made from a GIF (background removal, clean-up, in-between frames) is written
up in `tools/mascot_clip/`.
