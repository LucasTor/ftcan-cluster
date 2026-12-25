# Mascot layout artwork

The fourth layout (`mascot`) shows a character in the middle of the dash whose
expression follows the turbo. The artwork is **yours**: drop one image per mood
into this folder and redeploy.

| File | Shown when | Required |
| --- | --- | --- |
| `neutral.png` | no boost (idle, cruise, CAN dropout, boot) | yes |
| `happy.png` | on boost (above 0.15 bar, back to neutral below 0.08) | yes |
| `alert.png` | a blinking tell-tale is active (lean/rich mixture, EGT, coolant, oil pressure) | optional |

- **Format:** PNG with a transparent background is best (the dash is pure
  black). `.svg`, `.jpg` and `.jpeg` also load; WebP does not (the Pi's Qt
  build has no WebP plugin).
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
- With no files at all the layout shows a plain placeholder face.

The files are read once at startup, so restart the service after changing them
(`./deploy.sh` does). The thresholds live in `decisions.py` (`MASCOT_*`); the
slot itself is `qml/Mascot.qml`.
