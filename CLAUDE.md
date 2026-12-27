# CLAUDE.md — working notes for AI sessions

Context and hard-won facts for working on this repo. Read this before making changes.

## What this is

A digital gauge cluster for a **1992 VW Gol G1** (turbo, "Azul Boreal" blue). It runs on a
**Raspberry Pi 5** (Armbian, Debian bookworm) on a **1920×720** display, reading engine data
from a **FuelTech ECU over CAN (FTCAN 2.0)** and switch inputs over **GPIO**. UI is
**QML/Qt Quick** (PySide6, eglfs KMS-DRM, no desktop) — see "The UI (QML build)" below.
The look is minimal/dark with an Azul Boreal blue accent (modelled on a Claude Design
mockup, "Painel Gol Minimal").

**History:** the cluster was originally built in Kivy; a QML twin was written 2026-08-04,
became the car's boot service 2026-08-06, and the **Kivy build (`cluster.py`,
`start_cluster.py`, `widgets/`) was removed from the repo 2026-08-07** — it lives in git
history (last commit with it: the one before the removal). The Pi still has a
`start-can-cluster.sh.kivy` launcher from the permanent install, but it is **dead as a
fallback once a post-removal deploy runs** (rsync `--delete` removes the Kivy sources);
rolling back to Kivy would mean checking out a pre-removal commit and deploying that.

## The deployment is the tricky part — read this

- **Target Pi:** `192.168.0.153`, user `lucas`, password `lucas` (also baked as defaults in
  `deploy.sh`/`logs.sh`, overridable via `PI_HOST`/`PI_USER`/`PI_PASS`). Needs `sshpass`
  locally (`brew install sshpass`).
- **The root filesystem is READ-ONLY in normal operation.** The car cuts power to the Pi the
  instant the ignition goes off, so an unclean power loss must never corrupt the SD. Read-only
  is done with Armbian's **overlayroot** (writes go to a tmpfs in RAM and are discarded on
  power loss). It is toggled purely by the presence of an `overlayroot=tmpfs` token in
  **`/boot/firmware/cmdline.txt`** (on the always-writable FAT partition, recoverable by
  mounting the SD on any machine).
- **Use `./deploy.sh`** for everything — it cycles the overlay for you:
  - `./deploy.sh` — full: make writable → rsync the repo → re-enable read-only (2 reboots).
  - `./deploy.sh --no-ro` — deploy but leave it writable (iterate, then `--ro` when done).
  - `./deploy.sh --rw` / `--ro` — just flip the mode. `--status` — report mode.
  It preserves `.git`, sets `DEV=false` in the launcher, restarts the service, and confirms
  every reboot actually happened via the kernel **`boot_id`** (don't replace that check with a
  plain "is it up" ping — a reboot that didn't fire would look "up").
- **You cannot physically reset the Pi** (owner is usually away). Never run a change that could
  leave it unbootable without a recovery path. cmdline/config edits are safe (FAT, recoverable);
  initramfs changes are the risky ones. Always verify SSH returns after a reboot before the next
  irreversible step.
- **End every deploy with the Pi read-only.** After any `--no-ro`/`--rw` work, run `./deploy.sh --ro`.

## You cannot see the screen — how to verify

- The app runs headless via systemd `can-cluster.service` → `/usr/local/bin/start-can-cluster.sh`
  → the poetry venv's own `python start_cluster_qml.py` (`poetry run` only as a fallback —
  see "Boot time"). Confirm health with the journal (you're in the
  `systemd-journal` group, no sudo): `./logs.sh`, `./logs.sh gpio`, `./logs.sh 100`.
  "Service active, 0 restarts, no traceback" = it built the scene and is running.
- **For visual checks, render locally and screenshot.** This Mac has a real display: run a
  `scratchpad/qml_capture.py`-style harness — a real window at `DEV=true` half-scale
  (960×360); the Retina grab is exactly 1920×720. The offscreen platform **cannot** render
  the map/ring (it forces the software backend, which skips custom geometry nodes) — a real
  window is required for those. Mac-only gotcha: grabs can flakily lose custom-node regions
  when other windows occlude the test window (compositor artifact — re-run with the window
  unobstructed before believing a bad grab). Irrelevant on the Pi (eglfs fullscreen, no
  compositor). Throwaway harness files: keep them in the scratchpad, never deploy them.
- **No Mac? A headless Linux box renders it too (verified 2026-12-25 in a cloud session,
  Ubuntu 24.04 x86_64):** Xvfb + Mesa llvmpipe gives Qt a real OpenGL window, so the
  ring/map custom nodes DO render (unlike `offscreen`), with the 4x MSAA, on the Pi's own
  Qt version. Recipe: `apt-get install libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4
  libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 libegl1
  libgl1 libopengl0`; a python3.11 venv with `pyside6-essentials==6.7.3`; then
  `xvfb-run -a -s "-screen 0 1920x1080x24" env QT_SCALE_FACTOR=2 LIBGL_ALWAYS_SOFTWARE=1
  DEV=true python harness.py` — `QT_SCALE_FACTOR=2` stands in for the Retina factor, so
  `view.grabWindow()` is exactly 1920×720. To put the app in a known state, feed
  `state.update({...})` from a `QTimer` every ~40 ms (that IS a CAN frame: demo off,
  tell-tales live; stop feeding for >3 s to get the dropout state) and wait out the 5 s
  intro first. `view.frameSwapped` counts repaints (0/s = a truly static scene). End the
  harness with `os._exit()` — a normal teardown destroys the bridge before the scene and
  spams harmless "Cannot read property … of null" TypeErrors.
- **A video of the dash (done 2026-12-26 for the owner, same headless box):** never
  capture in real time — render frame by frame on a virtual clock, so the result is
  smooth however slow the software renderer is (a 48 s 1920×720 clip took 60 s).
  `QSG_FIXED_ANIMATION_STEP=yes` makes every Qt animation advance exactly 16 ms per
  animation tick (verified on 6.7.3; `QAnimationDriver` is NOT exposed by PySide6, the
  env var is the way). The harness: patch `time.monotonic` to a variable BEFORE
  importing the app (the bridge, `decisions` and the map read it); stop the bridge's
  own `QTimer`s (`bridge.findChildren(QTimer)`) and call `bridge.tick()` by hand every
  second animation tick; hook the ticks with a one-line QML `FrameAnimation` whose
  `onTriggered` calls a Python slot, which queues the work with
  `QTimer.singleShot(0, …)` (now and then — 5 times in a 48 s clip, whenever an
  animation restarts — Qt runs two animation ticks before the queued call: do the work
  once per tick number, or the clip gets the same picture twice); per tick: advance the clock 16 ms, `state.update({...})`
  from a scripted drive (plus the GPS fields written directly, a position walked along
  `RoadMap().route`, plus `gps_fix_mono` and `gps_fix_seq += 1` per fix), `view.grabWindow()` → `Format_RGB888` → raw frames into
  `ffmpeg -f rawvideo -pix_fmt rgb24 -framerate 60 … libx264 -pix_fmt yuv420p` (bt709
  tags, `+faststart`). Declared 60 fps for 16 ms steps = plays 4 % slow, which nobody
  sees; a 62.5 fps file would judder on 60 Hz screens. A static apt ffmpeg is enough.

## Data flow (how a value reaches a pixel)

```
CAN thread (can_helper.read_can) ─┐
                                  ├─→ SensorState (model.py, thread-safe) ─→ SensorBridge.tick() @30Hz ─→ QML bindings
GPIO thread (gpio_helper.read_io)─┘        (start_cluster_qml.py spawns the reader threads)
```

- `model.SensorState` is the single shared state (a `@dataclass` with a lock). `update(dict)`
  merges decoded CAN frames and stamps a CAN-activity clock (`since_can()`); reader threads
  write it, the bridge's 30 Hz tick reads it. `IoState` is the GPIO sub-state.
- **No-CAN demo mode:** if `since_can() > 3s` (bench / not in car), `demo.DemoFeed` feeds
  simulated values into the state so the cluster animates. Real CAN frames take over instantly.
  Running `cluster_qml.py` standalone (no CAN) therefore self-animates.

## Wiring GPIO → tell-tale (3 names must line up)

`gpio_helper.Pin.<NAME>` (lowercased) **must equal** an `IoState` field name **must equal** the
key used in `decisions.compute_pills` / `PILLS`. `IoState.update()` silently drops readings whose
pin name has no matching field. Then `compute_pills` maps `io.<field>` → a pill key. To add one:
add the `Pin`, add the `IoState` field, add the `compute_pills` line, add/keep the `PILLS` entry,
deploy.

## FTCAN 2.0 (the CAN side) — important

- `can_helper.py` reads the **real-time *tagged* broadcast** (every frame whose low byte is
  `0xFF`, any sender; segmented FTCAN packets reassembled) and maps DataIDs via `MEASURE_MAP`,
  plus the EGT-4 module's fixed simplified frame. The ECU's own simplified broadcast
  (`0x14080600..`) is NOT used — it was absent from the 2026-09-25 key-on capture anyway.
- The protocol spec (`Protocol_FTCAN20.pdf`, has a text layer — extract with PyMuPDF/`fitz`,
  `page.get_text()`; this copy's DataID table is longer than the older repo one, reaching
  `0x0290 Vehicle Speed`, brake temps, TPMS) also defines a **real-time *tagged* broadcast**
  (MessageID `0x_FF`, frame IDs like
  `0x140011FF`) where each measure is `MeasureID(2B)+Value(2B)`, `MeasureID = (DataID<<1)|statusbit`.
  Fan, 2-step/launch, and ECU output states only live here.
  - **2-step / launch:** `DataID 0x0007` "ECU Launch Mode" (nonzero = a launch mode armed), or
    `DataID 0x0048` "2 Step Signal" (Note 7 = 0:off/1:on).
  - **Radiator fan:** `SensorState.radiator_fan` = bit 2 (gray output 3) of the **Generic
    outputs state** bitmask `DataID 0x0152` (Note 9: bit N = Output N+1) since 2026-09-29.
    The dedicated `DataID 0x004D` "ECU Eletro Fan" measure is NOT the output state: the
    real ECU streams it as 1 whenever powered (engine off, coolant 17 °C, captures months
    apart) while 0x0152 reads 0 — it kept the FAN pill permanently lit. Both are logged on
    change (`[can] outputs bitmask`, `[can] eletro-fan measure`). **Then verified
    2026-09-29 with the fan threshold forced to -2 °C (relay on, fan unplugged) vs
    normal, incl. a 90 s timestamped trace across the toggle: NO DataID follows the
    relay — 0x004D stays 1, 0x0152 stays 0, only analog noise moves. The ECU does not
    publish the fan output on this firmware.** So the FAN pill now reads a GPIO:
    `Pin.FAN=26` (old E), the relay coil sensed through a PC817 module like the
    alternator — pill dark until wired; check polarity with `./logs.sh gpio`.
- **The sender is identifiable per frame:** bits 28–14 of the 29-bit arbitration ID are the
  ProductID (`(ProductTypeID << 5) | unique`, so `arbitration_id >> 19` = ProductTypeID). When two
  devices broadcast the same DataID, gate on the sender via `SOURCE_GATE` in `can_helper.py`
  (DataID → required ProductTypeID). Used for **fuel level** (`DataID 0x0281`, %×10 by our own
  convention — the spec's unit is TBD): the owner's ESP32 sender at ProductID `0x7F00`
  (ProductTypeID `0x03F8`, CAN ID `0x1FC003FF`, 10 Hz, DLC 4) is the trusted source; the spec
  lists the same DataID as a PowerFT ECU measure, which the gate drops. `log_realtime()` prints
  each measure's sender ProductID for discovery.

## The map layout (`map`, fifth in the carousel — rebuilt 2026-12-27, NOT yet deployed)

- **NFS-style perspective street map** at the car's GPS position (owner, 2026-12-27:
  "the whole idea was always Need for Speed style" — phone map apps are the bar for
  behaviour and smoothness, never for the look): heading-up, car chevron fixed near the
  bottom, glowing tapered road ribbons over a night-city ground. **Coverage: 100 × 100 km
  around São Marcos** (±50 km — Caxias do Sul, Farroupilha, Bento Gonçalves, Flores da
  Cunha, Gramado/Canela are inside; owner's call, he drives to Caxias). Pieces:
  `map_geometry.py` (everything that decides: projection, data readers, `Navigator`,
  label placement), `map_item.py` (scene-graph renderer), `qml/MapLayout.qml`
  (fog/marker/HUD), `qml/MapLabel.qml` (one street/place tag), `gps_helper.py` (position
  feed), `map_roads.bin` + `map_ground.bin` (baked offline data — the Pi has no
  internet), `tools/bake_map.py` (the bake). A satellite ground-texture layer was built
  and removed long ago at the owner's request (didn't like it).
- **What is drawn**, bottom to top: ground cells (forest, green areas, water, building
  footprints + a one-pixel neon outline per building) → roads (2 glow layers + core;
  5 render classes: highway / main street / street / service / **unpaved street** —
  sand-coloured and without glow, a fact worth knowing out there) → up to 9 tags
  (street names; a blue shield for a route number such as BR-116 on highways; town and
  neighbourhood names as bare spaced capitals; fuel stations with a pump icon) → fog →
  car marker (+ an uncertainty disc around it while the fix is poor) → HUD: wheel speed
  bottom-left, **the road being driven** in a chip bottom-centre, **the next cross
  street and the distance to it** top-centre, a compass with a north needle top-right
  (+ `GPS ±N m` in amber under it while `gps_acc` ≥ `decisions.GPS_ACC_SHOW_M` 10 m),
  NowPlaying top-left.
- **The motion model is `map_geometry.Navigator`** (pure, owned by the bridge as
  `bridge.nav`; `MapItem.source: sensors` hands it to the item). The bridge's tick gives
  it each new GPS fix (`SensorState.gps_fix_seq` — written last by the reader; a
  position written without the counter, as old harnesses do, is taken as a fix "now");
  `MapItem.frame()`, called by a QML `FrameAnimation` once per display frame while the
  item is visible, asks it for the pose. What it does:
  - *An estimate, not the last fix.* The estimate is dead-reckoned on the fix's speed
    and course (at most `DR_MAX_S` 1.5 s past the last fix) and each fix moves it only
    part of the way (`TAU_FIX_S` 0.45 s, never faster than 1.2 fix intervals;
    `TAU_FIX_STOPPED_S` 4 s below `MOVING_KMH` 4): a receiver measures speed and course
    far better than position, so the fix-to-fix scatter is averaged out without lag.
    The display then follows the estimate with `TAU_POS_S` / `TAU_HDG_S` and aims
    `v·tau` ahead to cancel its own lag. All of it is in seconds, not frames (the old
    per-frame 0.30 factor made the marker trail its position whenever the frame rate
    dropped).
  - *Heading is held below 4 km/h* (a GPS course at standstill is noise).
  - **Soft snap to the road** (owner's spec: "not too strong, so when I enter a field
    it unsticks"). Every fix is matched to the nearest road segment it is travelling
    along (cost = distance + 0.22 m per degree of misalignment, − 5 m for the road
    already matched, + 3 m for a service alley; more than `SNAP_MAX_ANGLE` 50° across
    a road = not on it). The pull is 1 within `SNAP_FULL_M` 7 m of the road and falls
    linearly to 0 at `SNAP_OFF_M` 20 m (both widened by 0.4 × the fix's uncertainty,
    at most 8 m), and what is shown moves to the asked pull with `TAU_SNAP_S` 0.45 s —
    so leaving the road peels the marker off, nothing pops. While pulled, the shown
    heading leans to the road's bearing by the same weight.
  - *Speed zoom:* scale 1.0 up to 45 km/h → 0.58 at 110 km/h (`ZOOM_*`, 2 s time
    constant). Zoom scales the world about the car before the projection, so road
    widths, tags and the HUD keep their pixel sizes.
  - *Street name* = the matched road's name (its route number when it has no name),
    after it has held for `NAME_HOLD_S` 0.4 s; blank off the roads. *Next cross street*
    = the first differently-named street (class ≤ 2) met walking on along the matched
    road, across the joints between chains of the same street, up to 600 m
    (`roads_at()`: roads share their junction vertices exactly — the bake never
    simplifies a junction away).
  Measured with simulated drives (scratchpad `t_nav.py`, 1 m of position noise): shown
  position within 1.2 m of the truth at 10 Hz, 1.9 m at 5 Hz, 2.3 m at 1 Hz, at
  29/50/101 km/h; per-frame step never above 1.6× the true one at 10 Hz; 3 m of noise
  shows as 0.9 m on a road; leaving a road sideways at 4 m/s: fully free 24 m out.
- **Rendering.** The projection is a plane homography, so it is also ONE 4×4 matrix
  (`map_geometry.ground_matrix`, checked against `project()` to half a pixel). The
  **ground is drawn by the GPU through that matrix**: static indexed triangles per 500 m
  cell under a `QSGTransformNode` — Python sets one matrix per frame and touches no
  ground vertex. Cells within `GROUND_R` 1150 m (÷ zoom) of the view centre are read
  from the file and uploaded, at most `CELLS_PER_FRAME` 2 per frame, and dropped a cell
  further out; the cells hang under a local anchor that is re-centred every 4 km, so
  float32 never sees coordinates of tens of km. Points behind the camera get w ≤ 0 and
  the GPU clips them. **Roads stay on the CPU** (their width is in screen pixels and
  must not change with zoom): per frame `RoadMap.visible()` culls (the index query is
  cached until the view has moved 60 m; long chains are cut to the blocks of 16 points
  near the view) and clips, `ribbon_frame()` works out each ribbon's spine and mitred
  normals ONCE, and each of the 11 passes (2 glow layers × 3 glowing classes + 5 cores)
  only scales that — one `array('f')` → `memmove` per node. **Street-name tags are OFF by default since 2026-12-27** (owner: not NFS style — its maps name districts and mark places, never streets; the driven road and the next cross street stay in the HUD). `map_geometry.LABEL_KINDS` / env `MAP_LABELS=road,ref,city,town,hood,fuel` picks the kinds; default is everything but `road`. **Place markers (2026-12-27, owner asked for all of them):** besides fuel stations (icon + name) the bake now carries hospitals (icon + name; only places filed as hospital whose NAME says hospital/pronto/UPA — Overture's categories are loose) and four bare round icon badges without a name: workshops (wrench), restaurants (fork-knife), markets (cart), pharmacies (pill), car parks (P). `tools/bake_map.py` `POI_CATEGORY` / `POI_BY_NAME` decide the kind; markers of a kind within 40 m of each other are one. Shown within 300 m, nearest first, at most `ICON_MAX` 8 on top of the `LABEL_MAX` 9 named tags (pool of 17 = `LABEL_POOL`, the Repeater count in MapLayout.qml); places are looked up through a 500 m grid (`RoadMap.places_near`). Counts: 2,122 food, 1,148 repair, 319 market, 290 pharmacy, 33 hospital, 32 parking. **Tags** are a pool of 17 (was 9)
  `MapLabel` items inside the `MapItem`: Python picks the set every 0.35 s
  (`place_labels`: a road's tag goes where it comes nearest the line ahead of the car;
  a tag keeps its anchor while that stays usable; greedy, no overlaps, HUD areas kept
  clear) and moves them every frame with plain `setX/setY/setScale`.
- **Frame rate:** the map now moves at the display rate (it used to repaint only on
  the 30 Hz bridge tick). A frame in which the pose did not change repaints nothing: 0
  repaints/s stopped, 0 while the layout is hidden (the FrameAnimation is gated on
  `map.visible`; verified with a paint counter through a full layout lap), ~60/s
  moving. Cost per frame on the x86 box (pose + culling + strips), measured: 1.0 ms in
  São Marcos centre, 0.6 ms in Caxias centre, 1.4 ms in Caxias zoomed out, 0.1 ms in
  the country — the old roads-only map cost 0.7 ms there against ~2 ms on the Pi, so
  expect roughly 3× on the Pi. **Safety net:** the journal's
  `[map] redraw avg X.Xms over 600 frames, N ground cells` now covers the whole
  per-frame cost, and above `SLOW_MS` 8 ms the item draws every other frame (and says
  so in that line) until it is back under 60 % of that.
- **Position source:** `gps_helper.read_gps` thread, parsing checksum-validated NMEA
  (`RMC` from any talker — `$GP`/`$GN`; `GGA` for satellites and HDOP; `GST` /
  `PQTMEPE` when sent) from a serial module. **The owner is moving to a Quectel
  LC29H(AA)** (dual-band L1+L5; said 2026-12-27, not yet on the car). What was done for
  it, none of it tested on the real module: (1) *discovery* — the LC29H is a UART
  module, so on USB it is whatever bridge chip its carrier board has: every entry of
  `/dev/serial/by-id` is a candidate (names with quectel/u-blox/gnss/gps first), each
  validated by actually hearing NMEA; a UART on the GPIO header needs
  `GPS_DEV=/dev/ttyAMA0` in the launcher. **How the owner will wire it is not known
  yet — ask.** (2) *baud* — 115200 is tried first (the LC29H's default; the u-blox
  dongle is USB CDC and answers at any setting), then 9600/38400/4800/460800.
  (3) *10 Hz* (owner: "it should make 10 Hz as per the spec") — at every open the
  reader sends `$PAIR050,100*22` and `$PQTMCFGFIXRATE,W,100*69` (which of the two sets
  the rate depends on the firmware — Quectel forum, thread "Can't set LC29HAA to a 10 Hz
  fix rate"; both checksums match the ones quoted there), plus `$PAIR062,<n>,0` for GSV,
  GSA, GLL and VTG: nothing here reads them and the full sentence set does not fit ten
  times a second at 115200 baud. The u-blox/CASIC/MTK 5 Hz commands are still sent too.
  **The journal says what the module really does: `[gps] fix rate 10.0 Hz`** (measured
  from the fixes received; logged at start and when it changes by 20 %), and
  `[gps] module says $PAIR001,…` shows its replies. **If that line says 1 Hz**: some
  firmwares apply a new rate only after a save and a restart (`$PQTMSAVEPAR*5A` /
  `$PAIR513*3D`, said on the same forum) — that writes the module's flash, was not
  implemented blind, and needs Quectel's protocol spec, which this session could not
  read (quectel.com and its forum were outside the session's network allowlist; the
  facts above come from search-result excerpts). The map does not need 10 Hz to look
  smooth — see `Navigator`. (4) *accuracy* — `SensorState.gps_acc_m` = HDOP × 2.5 m
  unless GST/PQTMEPE gave it. (5) the port is read in chunks, not `readline()` (a byte
  per system call at 10 Hz); a module that goes on talking but stops fixing loses its
  fix after 2 s, a silent port is reopened after 6 s. Banner texts: `NO GPS MODULE`,
  `WAITING FOR GPS FIX`, and **`GPS SIGNAL LOST`** once a fix has been had this
  session. Tested with LC29H-style sentences and an end-to-end fake serial port
  (scratchpad `t_gps.py`, 26 checks). *The paragraphs below are the history of the
  first module, the VK-162, which the code still serves:* **There is NO mock position (removed 2026-08-13, owner's
  call):** with no module or no fix the map sits still and `qml/MapLayout.qml` shows an
  amber status banner ("NO GPS MODULE" / "WAITING FOR GPS FIX", from `decisions.gps_banner`
  via `SensorState.gps_present`/`gps_has_fix` → bridge `gps_banner` prop); the bench clock
  is blank too (mock used to feed system time). The owner's module is a **VK-162** (u-blox 7,
  USB CDC, 9600 baud); its exact by-id path used to be the default (`GPS_DEFAULT_DEV`, gone)
  — superseded 2026-12-27 by the by-id scan above; still never a bare ttyACM number.
  (Verified on the Pi 2026-07-29: the CANable runs candleLight/gs_usb — `1d50:606f`, no CDC
  serial at all — so there is no tty conflict today, but identity-based discovery stays: it
  is robust to any future device shuffle. `GPS_DEV` env overrides the path explicitly.)
  **Real module verified live on the Pi 2026-08-12: a GENUINE u-blox 7** (USB `1546:01a7`,
  `by-id` glob matched, baud autodetect locked 9600, UBX 5 Hz took effect — 15 RMC/3 s
  counted; MON-VER reply: ROM CORE 1.00 (59842), HW 00070000, PROTVER 14.00,
  GPS;SBAS;GLO;QZSS). The AliExpress listing's u-blox-6-class spec table was wrong.
  Baud auto-detect (9600 → 4800 SiRF → 38400 → 115200; `GPS_BAUD` pins it) and the
  three-dialect 5 Hz commands (UBX, CASIC `$PCAS02`, MediaTek `$PMTK220`) stay — cheap
  insurance if the module is ever swapped. **First real fix 2026-08-13 (owner's window
  sill): 5 sats, HDOP 2.25, alt 745 m, A-status consumed by the app — the whole chain
  (discovery → autodetect → 5 Hz → parse → SensorState) verified end-to-end, no code
  changes needed.** Deep indoors it never fixes (sats heard at 22–24 dBHz, needs ~28+);
  on a window sill it fixes but only via the window's sky sector — the patch antenna's
  top face must aim at that sector (a wrong tilt drops the solution to 0 sats). Cold
  fix with sky view: ~30 s–2 min. Debug trick used: the app's reader wins every tty byte
  (competing `cat` reads nothing) — `apt install strace` (tmpfs, evaporates on reboot) and
  trace the reader with `-P /dev/ttyACM0 -e trace=read`, reassemble the 1-byte reads;
  UBX polls can be written to the port from a shell while the app holds it. It writes `lat/lon/heading_deg/gps_speed_kmh`
  directly into `SensorState` fields (NOT via `state.update()` — that would stamp the CAN
  clock and kill no-CAN demo detection). The map HUD's speed is `wheel_speed_fl_kmh` (owner:
  wheel speed is the trusted source).
- **Baked data (`tools/bake_map.py`, 2026-12-27):** from **Overture Maps** (a public
  release on S3 — roads/water/land are OpenStreetMap, ODbL; buildings OSM plus the open
  Microsoft/Google footprint sets; places CDLA), because Overpass was not reachable from
  the cloud session and Overture has buildings OSM lacks here. Needs
  `pip install pyarrow shapely mapbox_earcut` on the bake machine; the download (110 MB
  for 100 × 100 km, ~1.5 min) is kept in `~/.cache/ftcan-map` (outside the repo:
  `deploy.sh` rsyncs the whole working folder); the bake itself takes ~70 s. `--radius`
  is the one knob for coverage. Projection origin −28.970008, −51.071114; local metres
  via equirectangular.
  - `map_roads.bin` (4.7 MB): 32,232 road chains / 376k points, 8,544 names, 1,109
    places (15 cities, 347 localities, 461 neighbourhoods, 286 fuel stations). Segments
    of the same street are chained end to end at bake time (straightest pair first, at
    most 60° of deflection) — separate ribbons would overlap at every joint and show a
    bright blob there; junction vertices survive the Douglas-Peucker pass; unnamed
    dead-end street stubs under 30 m are demoted to "service". Class 0 = trunk/primary,
    1 = secondary/tertiary, 2 = residential/unclassified/living street, 3 =
    service/track; a flag marks unpaved. The header also carries `route`, the 683-point
    demo drive kept for harnesses (`RoadMap().route`).
  - `map_ground.bin` (42.6 MB): 499,765 buildings, forest, green areas, water (rivers
    and streams are buffered lines) — 1.6 M triangles in 500 m cells, 16-bit indices,
    plus the buildings' outline index pairs. Buildings are never cut at a cell edge
    (their outline is drawn); everything else is clipped to its cell.
  - Both are read by area: loading is a few bulk reads (18 ms + 21 ms on x86), so
    **file size costs no start-up time** — the old JSONs were parsed whole. A missing
    file is an empty map / roads only, with one `[map]` line.
  - `map_data.json`, `map_names.json`, `tools/bake_map_names.py` and
    `map_geometry.StreetNamer` / `SmoothedPose` are gone (names now come from the road
    the navigator matched). `tools/pi/prefetch.list` no longer lists the JSONs; the two
    `.bin` files are deliberately not in it (they are read by area, not at start-up).
- **Verified headlessly only** (the Linux recipe at the top: stills in São Marcos,
  Caxias, the country, at night, with a poor fix; a 62 s frame-by-frame video of a
  drive that ends off-road). **Pending on the Pi:** eyes on the panel; the per-frame
  cost (`[map] redraw avg` — and whether "every other frame" ever shows up); the GPU
  with ~75k ground triangles in view in Caxias (nothing for a V3D 7.1, unmeasured);
  how the one-pixel building outlines look at 1:1 (the renders are at 2× — on the
  panel they are relatively twice as thick; `OUTLINE_STYLE` alpha is the knob); the
  first cold read of a ground cell from the SD (10 µs warm here); and the real LC29H.
  Open for the owner: the unpaved-road colour, and whether tags should be fewer/more
  (`LABEL_MAX`).

## The mascot layout (`mascot`, the first in the carousel — written 2026-12-25/26, NOT yet deployed)

- **What it is:** a character slot dead centre that reacts to the turbo, inside a boost
  "charge ring", with two digital wings: left = RPM number, gear box (doubles as the shift
  lamp), 20 shift LEDs over a segmented RPM bar with the redline, big SPEED; right = big
  BOOST + LAMBDA and a 3×3 vitals grid (oil press / engine temp / EGT max · fuel press /
  oil temp / intake temp · battery / fuel level / ethanol). Owner picked this composition
  from rendered candidates.
- **The character artwork is the OWNER'S OWN files — not drawn in code and NOT in git.**
  (The session that built this would not draw the character the owner wanted, so the slot
  takes files. The repo is public, so `.gitignore` excludes `mascot/*` except its README
  and `mascot.json`; `deploy.sh` rsyncs the working folder, so ignored files still reach
  the Pi. **Consequence: the artwork exists only in the owner's working copy — a fresh
  clone shows the placeholder face until `mascot/mascot.png` is put back**; a deploy from
  a checkout without artwork leaves the Pi's own files alone and says so.) All of it is
  resolved ONCE at startup by `mascot_art.py` (`MascotArt`; restart after changing files;
  `MASCOT_DIR` env overrides the folder for harnesses). Two kinds:
  - **a clip** — `mascot/mascot.png`, **a PNG sprite sheet** (all frames in one picture,
    equal squares in rows, rest pose first; the clip in use is 6×5 frames of 500 px =
    3000×2500 — a 15000×500 one-row strip is just as valid for the loader, but pictures
    over 8000 px a side are refused by chat uploads and scaled by many tools, which is
    how the grid came about), else `mascot.webp` / `mascot.gif` (animations), else any
    other `.gif`: the candidates are tried in that order and the first that loads is the
    clip (`find_clips` / `load_clip`). **What a file IS goes by its first bytes, never
    its name:** PNG = sheet, GIF / WebP = animation, anything else (an SVG, a JPEG, an
    icon under a clip's name) is refused without a decoder being made. **The sheet
    exists because the Pi cannot read WebP — see "Formats" below.** The frames are
    decoded at startup on the GUI thread with `QImageReader`, cut to ≤ `FRAME_PX` 500
    and handed to QML by a `QQuickImageProvider` as `image://mascot/<n>`
    (`sensors.mascot_clip` = `{count, fps, round, rest_hurry}`; count is 0 or at least
    2); `qml/Mascot.qml` keeps one `Image` per frame and flips which one is visible, so
    playback decodes and uploads nothing. Optional `mascot/mascot.json`: `rest`/`boost`
    (use part of a longer clip), `fps`, `frames`, `shape`, `focus`, `zoom`. A clip with
    no transparency becomes a round medallion.
    **The journal always ends with ONE line saying what the slot shows:**
    `[mascot] mascot.png: 30 frames 500x500, 50.0 fps, full frame, cut in 0.13s, id
    a4e022bb` — or `[mascot] no clip; stills: neutral.png, happy.png` — or `[mascot] no
    artwork in <folder>: showing the placeholder face`. **The id is the crc32 of the
    file; `deploy.sh` prints the same id for the file it sends** (`character artwork:
    mascot.png (id …)`), so "is the Pi showing the clip I just made" is a comparison of
    two numbers. Before that line: one per file passed over (`[mascot] not using <file>:
    <reason>` — the reason says what to do) and one per thing worth knowing (`… is cut
    short: using its N complete frames`, `… would take 2.8 s; the slot allows 1.5 s, so
    it runs at 23.3 fps instead of 12.5`, `[mascot] mascot.json: not using "rest": 5.0
    (a whole number is needed)`).
    **Loader rules (hardened after three code reviews and an independent check of the
    fixes, 2026-12-26) — nothing in that folder may stop the boot or hold it for long:**
    - *Bounded.* A candidate over `MAX_FILE_BYTES` 64 MB is refused by its size, unread;
      an animation's canvas over `MAX_FRAME_PX` 64 MP and a sheet over `MAX_SHEET_PX`
      40 MP are refused before anything is decoded; a single-frame file is refused
      before any pixel is decoded; `mascot.json` over 64 kB is not parsed. Reading,
      scanning and cutting share `CUT_BUDGET_S` 2 s — **one budget for all the
      candidates together**: each gets what the ones before it left, and none is
      started once it is gone (`mascot.*` always comes first, so the named clip always
      has all of it). A clip that cannot be cut in its time is cut SHORT, not dropped:
      the frames cut by then are the clip, provided the rest pose and one more are among
      them (it then stops short of its boost pose, and the journal says so). The clock
      is looked at between frames, so what ONE frame can cost is bounded otherwise: a
      sheet's single decode and a WebP frame by the pixel caps (those decoders do a
      fixed amount of work per pixel); a GIF frame by the clock itself — Qt's GIF
      decoder works through whatever the frame's data expands to, on the canvas or off
      it (a crafted 3 MB file kept it busy for 29 s), so a GIF is read through
      `_Timed`, a `QBuffer` whose `readData()` stops handing out data at the deadline
      (the decoder fetches 4 kB at a time; PNG and WebP keep the plain `QBuffer`).
      **PySide trap:** `QBuffer.readData()` called from Python returns TEXT (cut at the
      first NUL, UnicodeDecodeError on the rest), so the subclass slices its own bytes
      at `pos()`. Every refused candidate is looked at, but only the first
      `MAX_REFUSAL_LINES` 8 get a journal line each; one line counts the rest.
      Measured on x86, warm cache (expect 2–3× on the Pi plus the SD read): the real
      sheet 0.13 s; a 39.7 MP sheet 1.1 s; a pathological WebP of full 8000×8000 frames
      2.3 s and 1 GB of memory (the one overrun left: one frame at the pixel cap).
    - *A damaged GIF.* Qt hands out the picture a GIF was cut off in as if it were whole
      (half drawn, and counted), which used to put a half-drawn frame up as the boost
      pose. `gif_frames()` walks the file's block structure first, and a picture counts
      only when its last sub-block is there AND the next block (or the trailer) starts
      behind it. The second half is for the copy whose lost end reads as zeros (an
      interrupted copy, a hole): the cut picture's chain of sub-blocks "ends" at the
      first zero, and only what follows gives it away. The price: a file without its
      trailer, or with a stray byte between two blocks, loses the last picture before
      that point even when it is whole — the two cannot be told apart. Bytes after the
      trailer change nothing.
    - *Speed.* The rate is (frames − 1) / (MEDIAN frame delay × steps): a first frame
      held for 2 s does not slow the clip. A delay of 10 ms or less is "unset" and
      counts as 100 ms, as in a browser (`UNSET_DELAY_MAX_MS`; 16–17 ms is an ordinary
      60 fps WebP). Two limits: `MAX_FPS` 60, and rest → boost pose never slower than
      `MAX_TRAVEL_S` 1.5 s — that floor applies to the file's own timing and to `"fps"`
      in `mascot.json` alike, because the clip's pace is the speed limit of the pose and
      a pose that cannot keep up with the boost is wrong. A sheet has no timing of its
      own: rest → boost in `SHEET_TRAVEL_S` 0.58 s unless `mascot.json` sets `fps` (that
      default is not capped at 60: a sheet of more than 35 frames steps over frames).
    - *`mascot.json`.* UTF-8 with or without a byte order mark; a file that is too big,
      not JSON or nested too deep gives the defaults and one line; a single unusable
      entry costs only that entry, and one line names them (`rest`/`boost` must be whole
      numbers, key names are lower case).
    - *Never raises.* `MascotArt.__init__` catches everything (`[mascot] artwork
      problem, carrying on without: …`, then the closing line), `_say()` cannot raise,
      and control characters or non-UTF-8 bytes in a file name are printed as escapes —
      no file name can start a journal line of its own.
  - **stills** — `neutral.*`, `happy.*`, optional `alert.*` → the constant
    `sensors.mascot_art` map, cross-faded by mood. A clip replaces neutral/happy. Each
    mood takes the first file, in the order `.png .svg .webp .jpg .jpeg .gif`, that this
    build of Qt can read; one it cannot (`.webp` on the Pi) is passed over with a
    journal line and the next file gets its turn — **stills for the car should be PNG.**
  **Formats — what the Pi's Qt can read (checked 2026-12-26 against the real
  `PySide6_Essentials-6.7.3-cp39-abi3-manylinux_2_31_aarch64.whl`, ELF `NEEDED` of each
  plugin): PNG always (libpng 1.6.44 is built into `libQt6Gui.so.6` itself) and GIF
  (`libqgif.so` needs only Qt). NOT WebP and not TIFF: the wheel does ship
  `libqwebp.so`, but the aarch64 build is a 40 kB shim linked against the SYSTEM's
  `libwebp.so.6` / `libwebpdemux.so.2` / `libwebpmux.so.3` (and `libqtiff.so` against
  `libtiff.so.5`); Debian 12 only has `libwebp.so.7` / `libtiff.so.6`, so the plugin
  cannot load — which is exactly why `tools/pi/prefetch.list` (generated on the Pi from
  the running app's maps) lists gif/icns/ico/jpeg/svg/tga/wbmp and no webp/tiff. The
  x86_64 and macOS wheels have libwebp built in (their `libqwebp` is 0.5 / 1.1 MB; so
  has the aarch64 wheel from 6.11 on, but that one needs glibc 2.39), so
  **a WebP that plays in every desktop/headless check shows the placeholder in the
  car.** An earlier version of this note said "the wheel ships the WebP plugin, checked
  in its file list" — true and useless: the file list is not the link map. The first
  two clips handed to the owner were WebP; the loader now says
  `[mascot] not using mascot.webp: this build of Qt cannot read WebP …` and moves on to
  the next candidate. To test "as on the Pi" on x86: `QCoreApplication.setLibraryPaths`
  to a copy of the plugin folder without `imageformats/libqwebp.so`.** (Desktop only:
  an animated WebP must be packed with every frame a full keyframe — Pillow `kmin=1,
  kmax=1`, as `tools/mascot_clip/pack.py` does. Qt 6.7.3 does not clear an OPAQUE
  sub-frame flagged dispose-to-background, so later frames can show pixels the source
  never had; libwebp writes such frames at default settings for blocky artwork.) With
  no files a placeholder icon-font face is shown. A sheet is one `QImageReader.read()`
  and has no timing of its own (see *Speed*). **The frame size is not stored anywhere:**
  `sheet_cells` takes the largest square that tiles the picture, gcd(w, h) — right for
  one row/column and for grids whose columns and rows share no factor (the packer
  `tools/mascot_clip/sheet.py` only makes such grids); any other grid needs
  `"frames": N` in `mascot.json` (then: the largest square giving at least N). Empty
  squares at the end are not counted. A truncated PNG is refused outright (libpng read
  error). Trap: a STILL picture saved as `mascot.png` is refused as "a single frame"
  only when it is square — a 1000×1500 one divides into six 500 px squares and is
  taken for a six-frame sheet.
  See `mascot/README.md` for the art spec (keep the figure inside radius 240 of the
  500 px slot — the ring has radius 270).
- **With a clip the POSE follows the boost itself** (owner's spec 2026-12-26: "the last
  frame at 0.75 bar"). `decisions.MascotPose` → bridge int prop `sensors.mascot_frame`:
  frame k of n comes up at the k-th of n−1 equal steps from `MASCOT_POSE_START_BAR`
  (= `MASCOT_HAPPY_OFF_BAR`, 0.08 — keeps the bench demo's 0.06 bar cruise at rest) to
  `MASCOT_POSE_FULL_BAR` 0.75 (so the last frame comes up exactly at 0.75 bar). One
  frame of a 30-frame clip is only 0.0231 bar wide — MAP ripple territory — so the boost
  is low-passed (`MASCOT_POSE_SMOOTH_S` 0.1 s) and a frame, once shown, is held until
  the boost is `MASCOT_POSE_SLACK_BAR` **0.045** below where it came up. **The slack has
  to stay wider than the ripple it must ignore** (±0.02 bar = 0.04 peak to peak): then a
  boost that stays inside any window narrower than the slack can move the pose one way
  only, whatever its shape or frequency. (It was 0.03 until the third review — narrower
  than that ripple; only the low-pass hid it, and only above ~1.5 Hz: slow hunting made
  the pose step back and forth.) What the slack costs, for the 30-frame clip: the
  character leaves the rest pose at 0.125 bar (START + SLACK) and is back at rest at
  0.080; the last frame comes up at 0.750 and is kept down to 0.705; the mouth opens
  (frame 20 → 21) at 0.565 and shuts at 0.520; frame 1 is only ever passed through.
  Longer clips never REST on their first frames (frame 1 for 31–45 frames, 1–2 for
  46–60, 1–3 for 61–72; QML still walks through them). Tested: ±0.02 bar of ripple
  never makes it step back and forth, at 141 held pressures and 8 ripple shapes, for
  30/48/72-frame clips; a 1.5 bar/s spool has the last frame up 0.07–0.12 s after crossing
  0.75. A boost that is not a finite number counts as "no reading" for that sample and
  never gets into the low-pass. Alert, CAN dropout or no boost reading (see the gate
  below) → frame 0 in that tick. QML walks its `pos` to the wanted frame at no more than
  the clip's own frame rate (`clip.fps`: the current clip plays at 50 fps, rest → full
  in 0.58 s; the source GIF took 0.49 s), so a launch plays as motion instead of
  teleporting. **One move is faster: the walk back to rest on an alert or a dropout
  runs `decisions.MASCOT_REST_HURRY` (3) times the clip's rate** (0.19 s) — at the
  clip's own rate the boost pose stayed up for 0.58 s beside the red ring, or beside
  readouts already showing "—". **While the layout is hidden the slot does not touch
  `pos` at all** and is put on the wanted frame the moment it is shown: a frame flipped
  in a hidden slot still makes Qt redraw the whole window (the hidden clip used to add
  2–12 repaints per boost step to whatever layout was on screen).
- **The clip in use (2026-12-26, third pack: journal id `a4e022bb`, 4,443,477 bytes)**
  was made from a 245×300, 35-frame GIF the owner supplied (frames 5–12: the character
  sitting, then looking back and opening its mouth). Those eight frames hold only **six
  distinct drawings**; the other 24 of the 30 frames are machine-made — **15 are a real
  drawing bent into place, 9 an interpolator's in-betweens.** Pipeline: red-dot retouch
  at native size → Real-ESRGAN 4× → clean backdrop plate from all 35 frames → BiRefNet
  matte + plate subtraction (+ `matte3.py`: three pockets of backdrop the plate never
  saw, white flecks on the black dash) → RIFE v4.6 in-betweens rendered over black AND
  green (two-backdrop keying gives exact alpha) and passed back through the upscaler →
  packed to 500×500 frames, as a PNG sprite sheet (`sheet.py`; the first two packs were
  lossless animated WebP, which the Pi cannot read).
  **Where the drawing itself changes, an interpolator can only cross-fade** — the mouth
  opening (9 → 10: a pink smear, which the owner spotted at once as "the blurry frame"),
  the head tipping back (8 → 9: no ink line on the ear, a ghosted eye, a second nose
  inside the nose). There the frames are one REAL drawing each, bent onto the
  interpolator's pose with optical flow (`onesided.py`, `onesided3.py`), so the drawing
  changes in ONE step, as in the original animation: the head at frame 14 → 15
  (0.427 bar on the way up, 0.382 coming down), the mouth at 20 → 21 (0.565 up, 0.520
  down). Sequence map: 0 K5 · 1–2 interpolated · 3–4 K7 bent · 5 K7 · 6–10 interpolated ·
  11 K8 · 12–14 K8 bent · 15–16 K9 bent · 17 K9 · 18–20 K9 bent · 21–23 K10 bent ·
  24 K10 · 25–26 interpolated · 27–28 K12 bent · 29 K12. An independent frame-by-frame
  check passed it ("no frame worse than before, nothing shows at 1× on black"); what it
  left as low findings, all needing 2× or more: a ghosted far eye in 7–8, a mint cast on
  the teeth in 25–26, the ear notch in 20 and 27, the highlight shape in 3 — and the
  14 → 15 step itself, which is big (the whole head changes drawing between two sharp
  frames): a boost swinging by more than the 0.045 bar hold band around 0.4 bar shows
  it as a head pop. Scripts and the hard-won details are in **`tools/mascot_clip/`**
  (its README); they are a record of that one job, not part of the app. Lesson: judge
  the frames one by one, on black at 1:1 and enlarged, not only in motion — a soft frame
  is a pose the dash can sit on at a steady boost.
- **Mood logic is in `decisions.py`** (`MascotMood`, pure like `BulbCheck`): happy in
  the very sample the boost is above `MASCOT_HAPPY_ON_BAR` 0.15; neutral again only
  once the boost has stayed below `MASCOT_HAPPY_OFF_BAR` 0.08 for `MASCOT_MIN_DWELL_S`
  0.5 s without a break (the gap keeps the bench demo's 0.06 bar cruise neutral). The
  delay is one-sided since the third review: it used to apply to both flips, so the
  throttle cut of a gear change (0.15–0.3 s) dropped the face mid-pull and the face came
  up to 0.5 s late for the boost. Known price, stills/placeholder only: a lift of about
  0.57–0.7 s shows neutral for a few ticks (raise the dwell if it ever bothers).
  **"alert" = a blinking tell-tale is on with a RED verdict** (`mascot_alert`:
  `MASCOT_ALERT_KEYS` is derived from `PILLS`' blinks flag — lambda/egt/temp/oil — and
  `MASCOT_CAUTION_VERDICTS`, amber, is left out: the only amber blinking verdict is
  lambda RICH, which is ordinary enrichment under boost on this engine, and it used to
  send the character to its rest pose in the middle of every rich pull). It is read
  from the bridge's own `_pill_active` — so the face can never look happy while the row
  blinks red, and retuning a tell-tale threshold retunes the face. The alert is entered
  at once and **held `MASCOT_ALERT_HOLD_S` 1 s after the last sample that had it**: the
  tell-tales are bare comparisons, so a reading sitting on its threshold (coolant
  creeping through 100 °C, lambda at the lean limit) flips one many times a second, and
  the character used to flap between rest and the boost pose with it. **The alert needs
  no boost reading** — whenever the row shows red the character does (the ECU silent
  while the EGT-4 module still reports a hot cylinder: red ring, rest pose).
  **What counts as a boost reading: `MascotGate`.** The bridge feeds it "the demo is
  feeding this tick, or the bus is not stale AND a frame that carried MAP arrived within
  3 s" (`decisions.map_fresh` ← `SensorState.since_map()`; `update()` stamps that clock
  whenever the mapping has `map`). CAN activity alone is not enough: the EGT-4 module
  and the fuel sender keep the bus alive with the ECU silent, and after a dropout their
  frames can be the first back — the pre-dropout boost used to be shown as happy / full
  boost pose. The gate opens `MASCOT_RESUME_GRACE_S` 0.25 s after the reading is back
  (the readings the tell-tales judge come in other frames, and a happy face must not
  come up ahead of a red tell-tale). Its verdict is `MascotPose`'s `valid` and
  `MascotMood`'s `boost_valid` (no happy; the alert still works); `MascotMood`'s `valid`
  is `not can_stale` — in a dropout the row's engine tell-tales are dark, and the face
  is neutral at once, hold dropped. **Unmeasured: how often the ECU broadcasts MAP**
  (dump.txt has no timestamps; MAP is in it as often as RPM). If the character ever
  rests under steady boost on the car, look there first — the gate needs one MAP frame
  per 3 s.
  Consequence of the alert rule: the open `EGT_HOT_C` = 750 °C question (pre-turbine
  probes run 800–950 °C) would also put the face in alert on every pull — settle that
  threshold first if the EGT pill blinks under boost. The demo never alerts (its row is
  dark). Without `alert.*` art the neutral image (or the clip's rest pose) is shown and
  the slot's red pulse ring is the signal. With a clip installed the mood only matters
  for that alert state — neutral/happy are the pose's job.
- **Files:** `qml/MascotLayout.qml` (grid + the `Primary` readout component),
  `qml/Mascot.qml` (the slot), `qml/MascotRing.qml` (boost ring, 4 `Shape`s — same cost
  class as the street gauges' arcs), `qml/MascotTach.qml` (LEDs + RPM bar),
  `qml/MascotVital.qml` (grid cell), `mascot_art.py` (artwork loader + frame provider),
  `decisions.py` (`MascotGate`, `MascotMood`, `MascotPose`, `mascot_alert`,
  `map_fresh`). Every readout goes through one gate, `showing: sensors.live &&
  !sensors.can_stale` ("—", bars empty, LEDs dark). Oil-pressure and fuel-level digits
  take their red from the tell-tale's own verdict (`sensors.pill_active`), BATTERY from
  the bridge's `levels.battery` (`decisions.channel_levels`, as on the turbo layouts:
  0.0 V is "no reading yet" and the dip while cranking is not a flat battery — the bare
  `< thr.batt_low` it had showed both in red), the rest from `sensors.thr` (shift point
  and LED start included: `thr.shift_rpm` / `thr.shift_start_rpm`) — the only numbers
  in the QML are the redline mark 5500 and the oil-temp 120, both mirroring the street
  layout. `MediaToast` keeps its default bottom-left strip on this layout (nothing in it
  reaches below y = 662). **Stills are decoded off the GUI thread** (`asynchronous`,
  one file at a time, the one the mood wants first — three 4096 px PNGs used to put
  1.2–1.4 s in front of the first frame, now 0.10–0.16 s); the slot shows a still only
  once it is decoded and never the placeholder in its place, so with stills the slot
  can be empty for the first moment after boot. A hidden slot animates nothing: every
  Behavior and animation in `Mascot.qml` is gated on `visible`.
- **Boot self-test (added 2026-12-26, when it became the boot layout — every other
  layout sweeps, and this one sat blank for 5 s):** on the shared intro timing the RPM
  bar with its LEDs and the boost ring run 0 → full scale → 0, and the clip runs once
  rest → boost pose → rest with them (`Mascot.selfTest` 0..1; stills and the placeholder
  do nothing); the digits stay "—" until live. It is TurboLayout's pattern line for line
  (`introPos` / `introDone`, the `SequentialAnimation` keyed on `layout.visible`, the
  `onLiveChanged` hook) and inherits its rules: only a slot on screen at boot plays it,
  it finishes on its own clock, and a slot re-shown during boot starts over — so after a
  layout switch INSIDE the first 5 s the bar/ring can still be sweeping for up to ~3 s
  while the digits are already live (same as turbo/cockpit; boot-only). **Trap found
  doing it:** the bar and ring smooth their value with a `Behavior`, and a Behavior
  restarts at every change — fed a value that changes every frame (the sweep) it never
  gets anywhere (bar frozen, then a jump). Hence `smoothed` on both: the sweep is drawn
  as it comes, live data gets the Behavior. **The hand-over has its own flag,
  `introSmooth`, set by `introEnd()` BEFORE `introDone`** — bound to `introDone` itself
  the Behaviors were still off in the moment the value changed, so a sweep that ended
  with the engine data already there (a slow start, a slot shown late) jumped to the
  live value in one frame; and the character waits on its rest pose during the test
  (`Mascot.testing`) and walks up to the live pose from there. The shift indication
  (strobe, SHIFT caption, red gear box) is live-data only; the self-test lights the bar
  and LEDs solid red at the top.
- **Adding a layout is two edits:** a name in `decisions.LAYOUT_NAMES` + one
  `LayoutSlot { name: "…" }` in `qml/Main.qml` (slots find their place by name; the
  carousel is n-slot). Verified by a full lap + wrap through `bridge.next_layout()` with
  no `LAYOUT` env: boots `mascot`, then turbo → street → detail → map → cockpit → mascot
  → turbo, every switch slides up and settles on the right slot. **When the two edits
  disagree the journal says so once at startup** (`Main.qml`'s `checkSlots()`):
  `qml: Main.qml: LayoutSlot "x" is not in decisions.LAYOUT_NAMES (…): it is never
  shown` (such a slot stays hidden — it used to be drawn on top of the last layout),
  `… layout "x" of decisions.LAYOUT_NAMES has no LayoutSlot: it is an empty screen`,
  `… more than one LayoutSlot is named "x": they are drawn over each other`.
- **Verified headlessly only** (the Linux recipe above; fed states, boost sweeps, the
  bench demo, the boot intro and full layout laps, with the real 30-frame clip, with
  stills and with no artwork: zero QML warnings). Repaints with constant data are 0/s —
  at rest, at part boost and at full boost alike, since a held pose is a still image —
  ~31/s while an alert blinks, 7–9/s while the shift strobe runs, and the hidden layout
  adds nothing to the other layouts' frame counts, with a clip installed too. The sheet
  decodes bit-exact in Qt 6.7.3 and is cut in ~0.13 s on x86.
  **Three rounds of code review (2026-12-26): every finding was checked by a second,
  independent agent before anything was changed, and every batch of fixes was checked
  again by agents that had not written it.** What they changed is described where it
  lives: the loader rules, the hold band, the one-sided mood delay, the red-only alert
  and its hold, `MascotGate`, the hand-over from the boot sweep, the hidden slot, the
  stills decoded off the GUI thread, `checkSlots()`.
  **Pending — nothing of this layout has run on the Pi:** eyes on the real panel; the
  Pi's frame budget during a pull (the ring re-tessellates per boost change and the pose
  steps up to 50 times a second — check `./logs.sh` for anything unusual); the boot
  sweep on the Pi (30 frame textures of 1 MB each are first uploaded during it — should
  be nothing on a Pi 5, unmeasured) and the sheet's cut time there (the `cut in …s` of
  the journal line; it is in front of the first frame); and the real MAP signal — its
  ripple (if the pose trembles, raise `MASCOT_POSE_SLACK_BAR` / `_SMOOTH_S`) and how
  often the ECU sends it (`MascotGate`).
  **First deploy, step by step** (the turbo and cockpit layouts go out with it for the
  first time too):
  1. The working copy must hold the clip: `mascot/mascot.png` (git-ignored — it does
     not come with a pull; delete any `mascot/mascot.webp`, the Pi cannot read it).
  2. `./deploy.sh --status` (expect read-only), then `./deploy.sh`. It prints
     `character artwork: mascot.png (id a4e022bb)`.
  3. `./logs.sh`: `[mascot] mascot.png: 30 frames 500x500, 50.0 fps, full frame, cut
     in …s, id a4e022bb` — the same id, or the Pi is not showing the file just sent;
     `[boot] first frame at uptime …` (7.7–7.9 s before this layout; the cut time is
     in it now); no `qml:` line, no traceback, 0 restarts.
  4. After the first cold boot, in a `--no-ro` window: regenerate
     `tools/pi/prefetch.list` (`prefetch_tool.py gen`) — the Barlow fonts, the new QML,
     `mascot_art.py` and the sheet are not in it. End with `./deploy.sh --ro`.
  Scratchpad-only checks used (not in the repo): `t_pose.py` (148 checks: ramps, held
  pressures, launch, ripple shapes for 30/48/72 frames, the hold band, alert hold, the
  gate, mood with and without a boost reading), `t_bridge.py` (the wired bridge: fed
  states through `SensorBridge.tick()`, with a clip / stills / no artwork, `DEV` on and
  off), `t_mascot_art.py` (213 checks: delay rule, frame ranges read once, the budget
  on a fake clock, single-frame and mis-named files, every loader stage failing, GIFs
  cut at every kind of place with and without zeros behind the cut, a frame built to
  decode for 14 s, a non-UTF-8 file name, exact decode), `t_sheet_cases.py` (49: grids,
  `"frames"`, empty squares, damaged PNGs), two fuzzers (mutated GIFs / sheets /
  `mascot.json`: must never raise, never show a frame that is not the file's),
  `t_selftest.py` (the boot sweep in five boot situations: stay / slot hidden at boot /
  leave mid-sweep / switch in during the intro / a whole lap mid-sweep — each must end
  showing live data), `t_handover.py` (the sweep ending with live data already there),
  `t_hidden.py` / `t_reshow.py` (a hidden slot repaints nothing and comes back on the
  right frame), `t_rest.py` (alert and dropout: at rest within 0.2 s), `t_stills.py`,
  `t_batt.py`, `t_slots.py`, `capture.py --sweep`, and `record.py` (the video recipe at
  the top of this file, as a script).

## Boot time (measured + trimmed 2026-10-05)

Judge every change by the `[boot] first frame at uptime X.XXs` journal line
(one-shot, printed by `run_cluster` on the first `frameSwapped`); the firmware
stage before the kernel is NOT in that number (no log of it exists — stopwatch
power-on → first pixels if it matters; EEPROM has `BOOT_UART=1`, `BOOT_ORDER=0xf461`
= SD first, so nothing obvious to gain there without a stopwatch).

- **Baseline (stock, RW root):** service started @5.6 s, first frame ≈ 11 s.
  Kernel+initrd 2.8 s (SD card detected 1.6 s, root mounted 2.5 s; 14 MB gzip
  initrd, MODULES=most), userspace→service 2.7 s (`After=multi-user.target`,
  critical chain through armbian-ramlog/zram `var-log.mount` and the
  bluetooth→bluealsa chain), `poetry run` 1.6 s cold, python→first frame 3.8 s
  cold / 1.3 s warm. The QML disk cache was tested and saves NOTHING (~1.2 s
  warm either way — the warm floor is eglfs/EGL + Qt init). RoadMap/StreetNamer
  JSON loads are ~30 ms, irrelevant (since 2026-12-27 the map data is binary, read by
  area: ~40 ms on x86 for a map 16× the size).
- **Now (RO overlay boot, 2 boots):** service @4.3–4.6 s, **first frame
  @7.7–7.9 s** (±0.15 s boot-to-boot — never judge a change on one boot).
  Done by `tools/pi/setup_fastboot.sh` (idempotent, run in a `--no-ro`
  window; it is the thing that refreshes the launcher copy in /usr/local/bin
  AND the unit files in /etc — plain `./deploy.sh` refreshes neither):
  1. launcher execs the poetry venv's python directly (glob
     `/root/.cache/pypoetry/virtualenvs/can-cluster-*/bin/python`, falls back
     to `poetry run`);
  2. `tools/pi/can-cluster.service` (now in-repo) orders `After=basic.target
     dev-dri-card1.device` instead of multi-user — all reader threads retry
     until can0 / GPS tty / bluetoothd exist, so nothing else is needed;
  3. disabled: armbian-ramlog, armbian-zram-config (no zram log/swap any more —
     under overlayroot every write is RAM anyway; journal persists at
     `SystemMaxUse=20M` in RW windows), keyboard/console-setup,
     rpi-display-backlight, e2scrub, cron, apt/dpkg/man-db/logrotate/fstrim
     timers. Kept: ssh/late-ssh, late-network (wifi for deploys), hciuart +
     bluetooth stack, can0, timesyncd, fake-hwclock;
  4. `start_cluster_qml.py` imports the reader modules lazily inside their
     threads (`reader()` wrapper — python-can/pyserial/lgpio/dbus cost ~0.5 s
     cold on the main thread before Qt even started; the wrapper also prints
     a traceback if a reader dies, which used to vanish inside the Future);
  5. `cluster-prefetch.service` → `tools/pi/prefetch_tool.py run`
     (DefaultDependencies=no, starts with systemd @3.3 s): fadvises the exact
     page ranges in `tools/pi/prefetch.list` (484 files / 166 MB, generated by
     `prefetch_tool.py gen` on the Pi right after a COLD boot — regenerate
     after PySide6/mesa/python upgrades or a venv path change) at IDLE I/O
     priority under mq-deadline (it switches the SD's scheduler itself and
     re-asserts it per batch: `armbian-hardware-optimization` writes "none"
     back at ~4.7 s from a backgrounded part of its script, after systemd
     reported it finished — a drop-in ExecStartPost lost that race) and sets
     `read_ahead_kb=2048`. **Worth only ~0.3 s** — see below. Iterations that
     did NOT work: saturating prefetch at normal priority (SD busy 2 s,
     basic.target +1.3 s, first frame unchanged); `IOSchedulingClass=idle` on
     the unit (the interpreter's own start then lost 0.8 s behind other
     readers — the tool drops itself to idle AFTER startup via ioprio_set).
  6. config.txt: `camera_auto_detect=0 display_auto_detect=0 boot_delay=0
     disable_splash=1`, `dtparam=audio=on` removed (Pi 5 has no analog audio
     card anyway — `/proc/asound/cards` was identical). Firmware-stage, so
     unmeasured; backup at `/boot/firmware/config.txt.bak-2026-10-05`.
- **Why the cold reads can't be hidden on this card:** the app's cold start
  reads 166 MB; the SD streams 66–83 MB/s and demand paging of big libraries
  is already near-sequential (2.4 s cold penalty ≈ 166 MB / 70 MB/s). The
  disk is busy for the entire boot (kernel modules, systemd, then the app),
  so a prefetch has few idle gaps to use — the transfer time is the floor.
  **Only reading fewer bytes helps:** the biggest item is **Mesa's
  `libLLVM-15.so.1` — 44–50 MB of a 106 MB file touched purely by the dynamic
  linker** (relocations/symbols; the v3d driver never calls LLVM, but
  `libgallium` links it). Options: a mesa built with `-Dllvm=disabled
  -Dgallium-drivers=v3d,vc4,kmsro` into /usr/local for the cluster only
  (`LD_LIBRARY_PATH`/`LIBGL_DRIVERS_PATH` in the launcher; ~1 h build on the
  Pi, reversible) ≈ −0.8 s; or a generated stub libLLVM exporting the symbols
  libgallium references (hack, same gain, abort() if ever called). Next in
  size: Qt libs 31 MB, PySide modules 16 MB, stdlib 13 MB (337 small .pyc) —
  all needed.
- **Still open (not the SD):** (a) **trimmed initramfs — IN PROGRESS, paused
  2026-10-05 evening.** `tools/pi/build_small_initrd.sh` builds it (7.5 MB /
  6 modules vs 14.5 MB / 389: mmc/sdhci/ext4/usb are built-in, only `overlay`
  is a module) and stages `initrd-small.img` + `tryboot.txt` on the FAT
  partition for a one-shot `sudo reboot '0 tryboot'` test — a hung boot is
  fixed by a power cycle (flag clears, config.txt wins), proven live: the
  FIRST attempt hung because under overlayroot the fsck hook omits
  `/sbin/fsck`+`logsave` (script now forces them); the owner power-cycled
  and the stock boot came back untouched. **State left on the Pi: the fixed
  image and tryboot.txt are staged on FAT (inert — normal boots ignore
  tryboot.txt) but the fixed image has NOT been tryboot-tested yet.** Next
  session: `sudo reboot '0 tryboot'` with the owner able to power-cycle,
  check `/proc/device-tree/chosen/bootloader/tryboot` = 1 + health + kernel
  time + `[boot] first frame`; if good, point config.txt's `initramfs` line
  at initrd-small.img (keep initrd.img as fallback). Expected −0.5–1 s off
  the 2.65 s kernel stage (1.75 s of it is the initramfs: card detect 1.6 s,
  root mount 2.4–2.5 s, systemd 2.9 s). Also worth a tryboot-style test via
  a separate `cmdline=` file: `fsck.mode=skip` (the lower root is never
  written under overlayroot, so the per-boot e2fsck buys nothing).
  (b) EEPROM `BOOT_UART=0` (bootloader
  serial logging; needs a stopwatch to prove). (c) Hardware: A2-class card
  (2–3× random reads) or NVMe HAT (cold penalty gone, kernel loads faster
  too — first frame ≈ 5–6 s).
- 2026-10-05 the Pi was found running **writable** (no overlayroot token after
  a `--no-ro` session on 2026-09-29) — the deploy that ended this work put it
  back read-only. Check `./deploy.sh --status` at the start of a session.

## The display panel (verified on the Pi 2026-07-29)

- EDID identifies as "GRA (Graphica Computer) HD Display", 2020, preferred mode 1920×720.
- **DDC/CI is NOT implemented** — the panel serves EDID but "DDC communication failed"
  (`ddcutil detect` → Invalid display; `ddcutil` is already installed on the Pi). So HDMI
  brightness control is off the table; night dimming stays the palette-level `Theme.d()`
  dim, and the only hardware route would be a backlight-PWM pin mod on the panel's driver
  board.
- The EDID **does** advertise HDR10 (PQ EOTF, max-luminance code 96 ≈ 400 nits claimed) —
  moot for us: our stack has no HDR path and the cluster's dark flat UI wouldn't benefit.
- 1920×720 is a non-CEA mode, so the KMS driver defaults to **full-range RGB** output —
  the near-black theme background renders correctly (no washed-grey limited-range issue).

## Dual-display experiment (2026-08-11, RAN LIVE, then REVERTED — full recipe here)

A second HDMI screen on the Pi rendering the map while the panel showed the gauges.
**It works, with headroom**: panel 60 fps + second map ~30 fps, map redraw 1.7 + 2.0 ms/frame,
python ~25% of one core, `QSG_RENDER_LOOP=basic` drives both windows from the GUI thread
without issue. All code was reverted (this section is the surviving artifact); the Pi
was cycled back to stock. Rebuild from these notes:

- **The second screen:** iPistBit 7" 1024×600 IPS, **capacitive touch** (quick-start PDF
  in `~/Downloads/S21841b9cfbdb43fcb224c62f6458313ek.pdf` on the Mac). HDMI in + a
  Micro-USB that carries BOTH power and touch: powered from a charger it's display-only;
  plugged into a Pi USB-A port (data cable!) it enumerates as a class-compliant USB HID
  touchscreen, no drivers. Touch was never live-tested (the Micro-USB was never moved to
  the Pi during the experiment). **Its EDID lies**: preferred mode 3440×1440, modes up to
  4K, and NO 1024×600 — the panel's scaler downscales whatever you feed it (16:9 input =
  ~4% horizontal stretch on the 17:10 panel). Native 1024×600 exists only if the kernel
  forces it: append `video=HDMI-A-2:1024x600@60` to `/boot/firmware/cmdline.txt` (FAT →
  persistent, NOT overlay-protected — this was the experiment's only persistent change,
  reverted after) and reboot; the mode then appears at the END of
  `/sys/class/drm/card1-HDMI-A-2/modes` and eglfs can select it.
- **eglfs multi-screen (the hard-won part):** every connected connector becomes a QScreen
  — no config needed for that. In `tools/pi/eglfs_kms.json` the connector names are
  `HDMI1`/`HDMI2` (not HDMI-A-1); pin the second screen's mode there or Qt picks the
  EDID-preferred 3440×1440: `{"device": "/dev/dri/card1", "outputs": [{"name": "HDMI1",
  "mode": "1920x720"}, {"name": "HDMI2", "mode": "1024x600"}]}`. Screens form a
  horizontal virtual desktop: HDMI1 at (0,0), HDMI2 at (1920,0). **THE TRAP: never
  `showFullScreen()` a second GL window** — it re-resolves geometry to (0,0), lands on
  the primary screen, and eglfs qFatals "EGLFS: OpenGL windows cannot be mixed with
  others" (SIGABRT, service crash-loop). The working recipe, verified:
  `view2.setScreen(screen); view2.setGeometry(screen.geometry()); view2.show()`.
  One GL window per screen is the eglfs limit; windows cannot span or move after show.
- **Implementation sketch (all in git history of nothing — it was reverted uncommitted;
  ~80 lines):** (1) `DUAL_MAP` env in `cluster_qml.py`: forces `self._acc = False` (else
  the car-off bench state puts the ACC media screen over the main window) and gates a
  `_spawn_second_map(app, bridge, screen)` — a second `QQuickView`, 4x MSAA, SAME
  `SensorBridge` instance as context property `sensors` (one bridge feeds N engines
  fine), loading `qml/SecondMap.qml`; pick the panel screen as
  `next(s for s in screens if s.geometry().height() == 720)` and give the other one to
  the map. (2) `SecondMap.qml`: `Rectangle { color: Theme.bg }` + a 1920×720 Item
  (MapLayout hard-codes its pixel geometry) `anchors.centerIn` + `scale:
  Math.min(parent.width/1920, parent.height/720)` + `clip: true`, containing
  `MapLayout {}` and a `Binding` of Theme.night to sensors.night (each engine has its
  own Theme singleton). (3) An `[fps]` logger: connect each window's `frameSwapped` to a
  counter, print per-screen fps every 5 s. (4) Tag `map_item.py`'s `[map]` redraw log
  with `self.window().screen().name()` to tell the two MapItem instances apart.
  (5) Launcher env: `DUAL_MAP=true` + `LAYOUT=street` (or `map`) picks the main-panel
  layout. Two MapItems coexist safely — all their state is per-instance (each loads its
  own RoadMap copy).
- **Measured:** HDMI2 window swaps ~29–30 fps because the map only repaints on the 30 Hz
  bridge tick — that's the data ceiling, not a GPU limit; HDMI1 held 60.0 solid.
  **Surprise finding — CONFIRMED PRE-EXISTING on the stock build (2026-08-11):** the
  main window's HIDDEN map slot (street layout active, carousel slot at y=-720,
  `visible: false`) still runs `updatePaintNode` ~20×/s — verified twice: during the
  experiment, and again on the fully reverted stock single-screen build (journal showed
  `[map] redraw avg ~2ms over 600 frames` every ~30 s from boot, street layout up,
  ACC media screen on top). The "off-screen slots stop rendering entirely" claim in the
  QML section does NOT hold for scene-graph paint work: the GPS pose setters call
  `self.update()` and Qt runs the paint node anyway (~2 ms × 20/s ≈ 4% of a core wasted
  on the car today, always). **FIXED + DEPLOYED 2026-08-11** in `map_item.py` AND
  `ring_item.py` (BigDial lives on both street and detail, so the hidden layout's ring
  had the same leak): value/dim setters only call `update()` `if self.isVisible()`
  (effective visibility, ancestor-aware), plus a repaint on re-show, so a layout
  switched back to after driving shows the CURRENT pose, not the one from when it
  was hidden. **The re-show hook was an `itemChange` override until 2026-09-26 —
  DEAD CODE: PySide6 never dispatches `QQuickItem::itemChange` to Python (verified
  on 6.7.3 and 6.11; `geometryChange` does dispatch), so the first frame after a
  layout switch showed the ring/map as last painted. It is now
  `self.visibleChanged.connect(...)` in `__init__` (`visibleChanged` reports
  EFFECTIVE, ancestor-aware visibility).** Verified on the
  Mac with a paint-counting harness (monkeypatched `updatePaintNode`, cycled layouts via
  `bridge.next_layout()`): hidden steady-state = exactly 0 paints, visible ≈ 18/s, and
  ~12 paints right after leaving the map are CORRECT (the 600 ms carousel slide-out —
  the item really is on screen). On the Pi: `[map]` log silent on street/detail, present
  on map.
- **Touch, when we get to it:** add `"touchDevice": "/dev/input/eventN"` to the HDMI2
  entry in `eglfs_kms.json` (resolve by identity at launcher start, not a bare eventN)
  — without it Qt maps absolute-touch devices to the PRIMARY screen and second-screen
  taps land on the cluster. Qt reads it via libinput (already installed); QML hit-testing
  goes through item transforms, so handlers inside the scaled stage just work. At native
  1024×600 touch maps 1:1 (no aspect skew).
- **The RO-overlay experiment workflow (use it again):** with overlayroot active, scp
  files to /tmp, `sudo install` them over `/home/lucas/can-cluster` + sed the launcher
  in `/usr/local/bin`, `sudo systemctl restart can-cluster` — all of it lives in tmpfs,
  a power cycle restores stock, the SD is never touched, no deploy.sh RW cycle. Caveats:
  a reboot (e.g. for a cmdline change) wipes the staged files — re-push after; and
  `journalctl`/`lsusb`/`/proc` reads need no sudo but `/proc/<pid>/environ` does.

## Layout switching on the car

- **Flash-and-hold gesture** on the high-beam stalk cycles layouts: one short flash
  (<0.45 s), release (<0.9 s), then pull and hold (≥0.6 s). Detector is `gesture.py`
  (pure logic, unit-tested against normal high-beam / single & double flash-to-pass —
  none of them fire); the bridge's tick samples `state.io.high_beam` through it. The
  owner rejected touch input (fingerprints on the display). **Live-verified 2026-07-30** —
  the owner fired it 6 times in a row on the real stalk (first tries were rapid flicks,
  which correctly did NOT fire; flash-then-hold fired every time).
- **Order (owner's, 2026-12-26):** mascot → turbo → street → detail → map → cockpit →
  mascot (`decisions.LAYOUT_NAMES`). **The dash boots into the first one** (`mascot`;
  `STARTUP_LAYOUT` defaults to `LAYOUT_NAMES[0]` — it used to be a hard-coded "street")
  unless `LAYOUT=<name>` in the launcher env picks another. Main.qml's carousel is
  n-slot and each `LayoutSlot { name: ... }` finds its place by name — a new layout is
  a LAYOUT_NAMES entry + a slot, and reordering is a one-line edit of the list (nothing
  in QML or Python depends on a layout's index; `MediaToast` and friends go by
  `sensors.layout_name`).

## The turbo layouts (`turbo` / `cockpit`, 2026-10-22 — NOT deployed yet)

- Ported from the owner's Claude Design mockups **"Turbo Dash"** (grid race dash:
  16-segment shift light, alert banner, GEAR | RPM+SPEED | BOOST/LAMBDA | six channel
  tiles → `qml/TurboLayout.qml`) and **"Turbo Dash Cockpit"** (twin 270° dials, gear+rpm
  / boost, around speed + lambda pill + 3x2 tiles → `qml/CockpitLayout.qml` +
  `qml/CockpitDial.qml`). The mockup bundle (HTML + inline JS, "Industry" design
  system) isn't in the repo; everything needed from it is in the code + here.
  Ported at one design pixel per screen pixel (text placed on baselines computed from
  the mockup CSS: Barlow ascent 1.0 em / descent 0.2 em); verified against the mockup
  re-rendered in headless Chrome at the same sensor values — ink boxes within ±1 px.
- **Top band y 0..72 belongs to the global overlays** (wifi, tell-tale row, clock —
  Main.qml draws them over every layout); the mockups had none, so both are re-fit
  vertically: turbo rows at 72/132/184 (main grid 536 px instead of 600, type sizes
  kept), cockpit centre column from y 80 with 16 px gaps (was 22) and the dials
  re-centred on it.
- **Tile colours + the banner = `decisions.channel_levels` / `alert_banner`** (bridge
  `levels`, `alert_level`, `alert_text`), built ONLY from the existing tell-tale /
  readout thresholds: a tile is red exactly when the cluster already shows that channel
  red (TEMP/OIL/EGT pills, lean; boost >1.32 and battery <11.5 V like the detail tiles)
  and amber only where it already shows amber (rich, IAT >58) — scenario-checked pill ⇔
  tile both ways. NOT the ALARM_* tier: `compute_alarms` has had no caller since the
  bottom banner went, and its oil rule (>1500 rpm & <1.0 bar) isn't nested with the
  pill's, so tiering on it contradicted the pills. The mockups' numbers (1.75 bar, AFR
  12.6, 108 °C, ...) were demo values and are NOT used either. Zero oil/battery = no
  sender, never alarms; no low-voltage alarm while cranking (0 < rpm ≤ 500); everything
  OK while CAN is stale. Banner entries go worst-first (`ALERT_ORDER`: oil, coolant,
  EGT, lambda, boost, battery, IAT) — the cockpit's pill fits only 2–3 before eliding.
  Open for the owner: **fuel pressure has no threshold** (the mockup's "base + boost"
  rising-rate check needs the car's real base pressure), and EGT goes red at 750 °C
  (same open question as the probe location — on the bench demo every pull shows
  CRITICAL EGT).
- The banner/pill doubles as the **now-playing slot** when calm (an alert wins it);
  the global MediaToast hides on map/turbo/cockpit (`MediaToast.ownSlot`).
- **The shift point is one constant now:** `decisions.SHIFT_RPM` (6000) /
  `SHIFT_LIGHT_START_RPM` (3500) via `sensors.thr.shift_rpm` / `shift_start_rpm` — the
  street SHIFT!, the detail LEDs and both turbo layouts read it (the mockups' 6500/4000
  were editable defaults). Turbo bar / cockpit dial scale = ceil((shift+1000)/1000)*1000.
- Fonts: **Barlow Condensed** (Regular 400 + SemiBold 600) and **Barlow** (Regular 400 +
  Medium 500), SIL OFL (`fonts/Barlow-OFL.txt`, from github.com/google/fonts). Unlike
  Compagnon their weights are labelled right — one family each; pick the face with
  `font.weight` (Font.Normal/Font.DemiBold, Font.Normal/Font.Medium), never
  `font.bold`. Numerals use `font.features: ({ "tnum": 1 })` (Qt ≥ 6.6).
- Colours `turbo*`/`cockpit*` in theme.py + Theme.qml (the mockup's oklch warn/crit
  converted: #fab72a / #ee343b). Status colours (warn/crit fills, lit shift segments,
  banner, crit frame) stay full-brightness at night; the rest goes through `d()` — and
  text ON a status fill is undimmed white/ink (dimmed paper vanished on the red).
- The cockpit dial numerals never showed in the mockup's own preview (an export bug:
  `<sc-for>` inside `<svg>` doesn't render) but its code specifies them, so they're
  drawn. If the owner prefers the bare arcs they previewed, drop the Repeater in
  CockpitDial.qml.
- Boot self-test (not in the mockups; every other layout sweeps): rpm bar + shift light
  / both arcs, on `sensors.intro` timing, only in a slot on screen at boot. Each layout
  keeps its own `introDone` flag. **Traps:** a binding on a SequentialAnimation's
  `running` sticks in a slot hidden at boot (Qt flips it during creation without a
  change signal), and the bridge's first tick emits `liveChanged` with live still false.
- Demo drive now sets `gear_label` (N → 1 → 1..3 through the pull → 5 → 4/2/N);
  `DemoFeed.reset` puts "N" back.
- **Verified on the Mac only** (the Pi was off): offscreen + real-window renders of every
  scenario, 60–96 fps in a window. Still to check on the Pi: frame rate with two more
  layouts' bindings live in hidden slots, the cockpit's full-screen gradient Shape, and
  how the 400 px / 260 px distance-field numerals look at 1:1 — if soft, try
  `renderType: Text.CurveRendering` (Qt 6.7+) on those Texts. After the first deploy,
  regenerate `tools/pi/prefetch.list` (the Barlow fonts and new QML aren't in it). Harness gotcha: the
  offscreen software renderer redraws the cockpit's gradient very slowly (~10x real
  time) — use `--window` for animated cockpit captures.

## In-flight / TODO

- **(Superseded 2026-12-27 for the street name: it now comes from `Navigator`, see
  "The map layout"; the clock part below still holds.)**
- **Street name + GPS clock (2026-08-06, DEPLOYED same day —
  eyes-on-screen pending; real GPS data verified flowing 2026-08-13, and with the
  mock drive removed the clock/street name stay blank until a fix):** map layout shows the current road name bottom-left
  (under KM/H) and every layout gets a wall clock top-right (Main.qml overlay,
  right-aligned with the map compass below it). Pieces: `map_names.json` (separate
  name layer — the render bake strips names; baked by `tools/bake_map_names.py`,
  needs internet, same origin/projection as map_data), `map_geometry.StreetNamer`
  (nearest-named-road with ON 30 m / OFF 45 m hysteresis + 2-sample debounce,
  sampled at ~2 Hz by the bridge), `decisions.clock_text` (UTC-3 hardcoded — RS
  has no DST since 2019) fed by new `SensorState.gps_time_utc/_mono` stamped from
  RMC time+date (A-status sentences only; the Pi has no RTC, GPS is the only true
  time source — clock shows blank until first fix, on the bench too now that the
  mock drive is gone).
- **Session peaks (2026-08-06, DEPLOYED same day):**
  `decisions.PeakTracker` (max rpm/boost/speed/EGT since power-on; demo feeds it
  on the bench but the first real CAN frame after a demo episode resets it) →
  bridge `peak_*` props → `qml/PeaksTile.qml` in the detail grid's bottom-right
  corner (1594, 480); LAMBDA moved inward to (1296, 480), **replacing the MAP
  tile, which duplicated BOOST** (both bound `layout.boost`).
  The (700, 480) slot must STAY empty — it's clearance for the big RPM readout's
  right edge at 4-digit values (a tile there clips the readout).
- **Ethanol % + ignition timing (2026-09-25/26):** `ethanol` (DataID `0x021C`,
  %×0.1) read 0 because the ECU **did not broadcast it** — a 15 s unfiltered
  capture (`ssh ... "python3 - 15" < tools/pi/can_snoop.py`, then
  `decode_dump.py`) showed 52 DataIDs topping out at `0x01BF`. The spec only
  added `0x021C` in rev 043 (2026-07-06, MeasureID "TBD"), and no FTManager
  changelog through 5.70 mentions it (the full cumulative PowerFT changelog is
  NOT on the web — it ships inside the FTManager NSIS installer,
  `Updater/Notes_EN.htm`; `7zz x` the exe). **The owner updated the FT600's
  firmware and the value appeared** — so it needs a 2026 firmware; keep that in
  mind for any other "new" DataID. Same session: `ignition_deg` (DataID
  `0x0047` "ECU Ignition Advance/Retard", °×0.1, 1 kHz; ECU sends 100 = 10.0°
  at key-on) → **IGNITION tile on the detail grid.** The grid was then
  reordered to the owner's spec (2026-09-26): row 1 SPEED (wheel FL) / BOOST /
  LAMBDA / INTAKE TEMP; row 2 OIL PRESS / FUEL PRESS / ETHANOL / BATTERY; row 3
  (empty) / ENGINE TEMP / IGNITION / PEAKS. **TPS and FUEL LEVEL tiles are gone**
  (fuel stays on the street micro-grid); (700, 480) still stays empty. Demo
  feeds a timing curve too (and battery / fuel pressure / ethanol now).
- **Pre-drive review 2026-09-26 (6 parallel review agents over the whole repo;
  everything below ships together with the ignition tile):**
  - **ACC = ignition wire ONLY** (`decisions.acc_active`, owner's call
    2026-09-29 once `IGNITION=19` was verified): key off → media screen at
    once, key on → gauges; CAN is no longer a fallback (a broken ignition
    wire = media screen while driving). The bridge logs `[acc] ...` on every
    switch. **CAN dropout** (`decisions.can_stale`): once CAN has been seen
    this boot, silence >3 s blanks the engine readouts (StatTiles show "—",
    bridge mirrors CAN floats at their defaults via `_CAN_FLOATS`, gear "N",
    engine-derived pills off, no lambda verdict) while the gauges stay up.
    **The demo drive is gated
    on "CAN never seen this boot AND ignition line off"** — it used to start on
    the car after any 3 s CAN loss once the ignition pin is wired. Bench
    behaviour (no CAN ever) is unchanged. The street micro-grid shows zeros
    while stale (only the tiles have the "—" treatment).
  - **Lambda:** one verdict `decisions.lambda_state` (""/lean/rich/hi) feeds
    the pill, the LEAN alarm, the street card and the detail tile. Lean needs
    rpm > 500 AND `tps > LEAN_MIN_TPS` (5 %): the ECU cuts fuel on overrun, so
    every lift-off pegged λ lean and blinked the red pill. **"HI"** is shown
    (owner's call) when the wideband streams 9.999 (raw 9999 = cold/absent
    sensor, i.e. at every key-on) — it used to render a red "10.00" on the
    detail tile. Readout colour thresholds live in `decisions.THRESHOLDS`
    (bridge `sensors.thr`), so the tiles can't disagree with the tell-tales
    (they did: pill at >100 °C, tile red at >104).
  - **Gesture bounce:** `gesture.py` rejects pulses <60 ms and gaps <120 ms
    (a stalk contact bounce at the start of a normal high-beam pull could
    fire the layout switch). Scenario-tested; the flash+hold still fires.
  - **Reader-thread resilience:** `read_io` retries forever (was: one
    exception = tell-tales frozen till reboot) and shares a lock with
    `ignition_on()` (its re-`setup()` could make the poller's `input()` raise
    mid-reclaim); `read_bt_media` wraps the parse/presenter in try/except (any
    odd BlueZ reply shape killed it → media screen frozen); GPS clears
    present/fix flags in the `except` (was: 3 s of stale "fix", no banner)
    and only sets `gps_has_fix` after a good parse; CAN decoder guards DLC<3
    segment-0 frames and drops a packet whose segment index skips (a lost
    segment used to decode garbage into rpm/gear); unmapped gear → "-".
  - **UI:** MediaToast is now a slim 40 px strip along the bottom edge
    (bottom-left on street, x=352 on detail to clear the dial band — it used to
    cover the street LAMBDA digits and the detail shift LEDs for 7 s per
    track); StatTile bars empty under "—"; BigDial needle clamped to
    redline; compass never "N 360°"; NowPlaying moved down 12 px (wifi
    glyph overlap); hidden-layout timers/strobes stop (`running: visible`);
    IGNITION shows whole degrees (1 kHz feed churned the tenths).
  - Open design questions from the review, NOT changed: `EGT_HOT_C` = 750 °C
    will blink the EGT pill on every pull if the EGT-4 probes are pre-turbine
    (800–950 °C is normal there) — confirm probe location; the map HUD speed
    is intentionally Compagnon Light.
  - Verification harnesses live in the session scratchpad only
    (`t_verify_backend.py`, `t_readers.py`, `verify_capture.py`).
- **Odometer (owner wants the FT ECU's "Hodômetro" exclusively — no ESP32
  accumulator):** the rev-043 spec table (0x0000–0x02DF, fully extracted
  2026-08-06) lists NO odometer measure, **but the real ECU broadcasts an
  undocumented DataID gap 0x01B9–0x01BF** (right after `0x01B3 Fuel Total
  Consumption`; dump.txt shows `0x01BE = 271` there) — prime suspects, since
  the firmware's Hodômetro postdates the spec revision. To pin it: note the
  dash odometer (total AND trip, km), run `tools/odo_hunt.sh` with the car ON
  (stdlib-only capture via ssh — no root, no python-can needed), drive, run
  again, `decode_dump.py --diff` the two captures; the DataID that grew by the
  distance driven is it (ratio = scale; watch for a 16-bit wrap / hi-lo pair —
  `0x01B9 = 0x8000` in the dump may be a pair half). Then map it in
  `can_helper.MEASURE_MAP` → `SensorState.odometer_km` (field already exists)
  and add the display. **Live findings 2026-08-06 (car on, engine off):** the
  hunt tool works; dash shows Total 25.8 / Parcial 25.8 km and its Odômetro
  "Ativado" toggle is ON; `0x01BE` is STATIC at 271 across months with the dash
  at 25.8 → NOT the odometer (maybe total fuel L ×0.1); enabling the toggle
  added no new measure at idle; the undocumented simplified frames
  0x14080604–08 broadcast all-zeros. Next: capture → short drive → capture,
  `decode_dump.py --diff` — a counter that grew by the km driven is it. If
  nothing moves even when driving, it isn't broadcast and would need the
  FTManager request/response protocol.

- **ACC head-unit + game mode (2026-08-10 — DEPLOYED + PROVISIONED, verified
  live on the bench Pi same day; only the ignition-line wiring and DAC audio
  are pending):** the owner is rewiring the Pi's power to the
  ignition's **ACC** circuit (ECU stays on the ignition-ON line; push-to-start,
  so no crank dropout), and the **ECU's 12 V line gets sensed on a spare GPIO
  input** → `Pin.IGNITION` (=20, old input B; rename D/E instead if the wire
  lands there — discover via `./logs.sh gpio`; if it reads ON with the car off,
  add it to `gpio_helper.INVERTED`). Mode logic (`decisions.acc_active`): car ON
  = ignition sense OR CAN activity → gauges, always; both dead >3 s → **ACC
  mode**, production only (`DEV=false`; bench preview via `ACC=true` env —
  demo playlist feeds it). The BOOT page comes from a synchronous ignition
  read (`gpio_helper.ignition_on`) in the bridge's __init__, BEFORE QML
  loads — car on boots to gauges, ACC boots to the media screen, correct
  from the very first frame with zero flash either way (owner's calls
  2026-08-10/11; a first-tick decision still flashed the gauges through the
  500 ms fade). Until the pin is wired the read returns off, so an in-car
  boot shows media <1 s until the first CAN frame flips it; at runtime CAN
  stays in the OR as a safety net (broken/unwired ignition wire while
  driving still forces gauges; it can never delay the media screen at
  boot). In ACC:
  - **No gamepad → fullscreen OEM-style now-playing** (`qml/MediaScreen.qml`,
    fades over the carousel; the tell-tale row hides in ACC — owner's call —
    and only the clock overlay stays on top):
    art left (440px, placeholder disc without art), BLUETOOTH·device line,
    title/artist/album, progress bar. Position extrapolates in the bridge's
    tick from `track_position_mono` (stamped in `bt_media_helper` on AVRCP
    position events; demo keeps it 0 = raw passthrough). The demo feed is
    suppressed in production ACC so the screen shows the real BT state
    ("waiting for phone" idle). New bridge props: `acc_mode, track_album,
    track_status, bt_device, media_pos, track_duration_s`.
  - **Gamepad plugged in → RetroArch.** The bridge polls pad presence at 1 Hz
    (`decisions.gamepad_present`); pad present while in ACC exits the app
    with code 42 (`decisions.EXIT_GAME`). The launcher — now the in-repo
    `tools/pi/start-can-cluster.sh`, a loop installed by
    `make_permanent.sh`/`setup_gamemode.sh` — runs
    `retroarch --config tools/pi/retroarch.cfg` and relaunches the cluster
    when it ends; a 1 Hz watcher kills RetroArch if the pad unplugs or can0
    `rx_bytes` grows (car turned ON → gauges win). **Level-triggered
    (owner's call 2026-08-10, was edge at first):** pad in = games, pad out
    = media screen — quitting via the RetroArch menu with the pad still
    plugged just relaunches RetroArch; unplugging or turning the car on is
    the way back to the cluster.
  - **Provisioned 2026-08-10** via `sudo tools/pi/setup_gamemode.sh` (apt
    retroarch 1.14 + nestopia/snes9x/bsnes-mercury cores, `/home/lucas/roms`
    — owned by lucas so plain scp works — saves/states on the FAT
    `/boot/firmware/retroarch/` so they survive overlayroot, installs the
    launcher). NOTE: `./deploy.sh` does NOT refresh the installed launcher
    copy in /usr/local/bin — rerun `tools/pi/setup_fastboot.sh` (installs the
    launcher + the unit file; setup_gamemode.sh also installs the launcher)
    after changing it.
  - **Verified live on the bench (2026-08-10):** RetroArch finds card1 +
    the native 1920×720@60 mode by itself; handoff → RetroArch → unplug →
    cluster loop ran end-to-end first with `tools/pi/virtual_pad.py` (uinput
    bench tool — `sudo modprobe uinput joydev` first, presses buttons from
    stdin; starting it = plugging a pad) and then with the owner's real pad,
    a **ShanWan Twin USB Joystick** (`20bc:5500`, a twin-port adapter that
    enumerates as TWO joysticks, js1+js2). Super Mario World runs. Traps
    found: the Pi kernel ships joydev as a module nobody loads, so
    `/dev/input/js*` doesn't exist for real pads — detection matches the
    udev `by-id`/`by-path` `*-joystick` symlinks instead; and in the
    launcher, `ls glob1 glob2` exits nonzero when ANY glob is unmatched
    (read as "pad unplugged", killed RetroArch after 1 s) — pad_present()
    uses `compgen -G` per pattern. Cover art on the media screen surfaced a
    latent `_ArtFetcher` bug (session death left `_primed` set → iOS never
    re-attached ImgHandle → art gone until restart); fixed by re-priming
    after a failed fetch, verified fetching on every track change.
  - Still pending: ignition-line wiring to input B (until then only CAN
    proves the car on — gauges appear ~1 s after ECU boot), and RetroArch
    audio out via the USB DAC / sharing with bluealsa-aplay (the DAC is on
    the Pi and working for BT audio since 2026-08-12 — the open question is
    only RetroArch's ALSA config and device sharing with bluealsa-aplay).
  (`DATAID_LAUNCH 0x0008` → `two_step`, `DATAID_FAN 0x004D` "ECU Eletro Fan" → `radiator_fan`).
  **Live-verified 2026-07-30:** the real ECU (ProductID 0x5020) broadcasts both — fan observed
  as 1 with ignition on, 0x0008/0x0048 present at 0. Pill-level check (fan pill actually lit)
  still pending owner eyes-on-screen.
- **GPIO pin map is being discovered** by the owner via `./logs.sh gpio` (toggle a switch, see
  which GPIO logs `-> ON`). Known: `HIGH_BEAM=6, LEFT_INDICATOR=21, RIGHT_INDICATOR=16, CHOKE=13,
  PARKING_BRAKE=5`; **`IGNITION=19`** (old D — journal 2026-09-29: ON from key-on
  through cranking/idle, off at key-off; the earlier `B=20` guess was wrong);
  `ALTERNATOR=20` (old B — a ready-made PC817 module, input ground-referenced, sensing
  D+ on the alternator side of the 33 Ω excitation resistor, so raw ON = charging;
  it is in `INVERTED` so the field/BATT pill mean "not charging" — lit with key on /
  engine off, verified 2026-09-29. **Whether it goes OUT once the alternator charges
  is NOT yet verified** (engine never run during the test); if it stays lit while
  driving, the module isn't seeing D+ high — put its input across the 33 Ω instead);
  `PARKING_BRAKE` is in `INVERTED` (read backwards on the car, 2026-09-29);
  `FAN=26` (old E, reserved for the fan-relay coil sense — see the FTCAN fan note; not
  wired yet); the old `B=20` was renamed `IGNITION` for the
  ECU-line sense (see the ACC entry below — if the wire lands on D/E instead, rename that one). `PARKING_BRAKE` → BRAKE pill, `HIGH_BEAM` →
  HIGH pill, `CHOKE` → BOOSTER pill, indicators → ◄ ► arrows. **CHOKE is active-high** — it's in
  `gpio_helper.INVERTED`, so its reading is inverted vs. the active-low default of the other pins.
- **Bluetooth audio + now-playing (stage 1, 2026-08-05 — code written, Pi NOT provisioned,
  no widget yet, layout TBD):** the iPhone as A2DP source. Audio: bluez-alsa → ALSA (never
  touches Python). Metadata: `bt_media_helper.py` polls bluetoothd's `org.bluez.MediaPlayer1`
  via `busctl --json` at 1 Hz (zero new deps; pure parser `parse_managed_objects` is
  fixture-tested) into new `SensorState` fields `bt_connected/bt_device/track_*` — direct
  field writes like GPS, never `state.update()`. Run `poetry run python bt_media_helper.py`
  on the Pi as a live monitor. To provision: `sudo tools/setup_bluetooth.sh [pcm]` then
  `tools/bt_pair.sh`, BOTH during a `--rw` window with internet — **pairing keys in
  `/var/lib/bluetooth` are tmpfs under overlayroot**, so pairing while read-only evaporates
  at power-off. **Audio out: the owner's USB DAC dongle ("GHW-123P", USB ID `0020:0b21`,
  serial 20210726905926 — class-compliant 2ch in/out 48 kHz, verified working on the Mac
  2026-08-08).** `tools/pi/bt_audio_out.sh` (the ExecStart of bluealsa-aplay.service since
  2026-08-08) auto-routes to it at service start: product-string match in
  `/proc/asound/cards` (never card number — the vc4 HDMI cards shuffle numbering), fallback
  any USB-Audio card, then `default`/HDMI; `plughw:` so ALSA converts 44.1 kHz A2DP to the
  DAC's 48 kHz; unmutes/maxes the card's mixer every start (overlayroot forgets ALSA state).
  Test with `tools/pi/bt_audio_out.sh --resolve`; force a PCM via the unit's
  `BT_ALSA_DEV` env (`setup_bluetooth.sh [pcm]` bakes it). **DAC audio is DONE — provisioned
  AND sound-verified by the owner 2026-08-12.** The car's DAC is a USB-A C-Media adapter
  (USB ID `0d8c:0014`, `/proc/asound/cards` header "USB-Audio - USB Audio Device", card ID
  `Device`); it is the resolver's `BT_DAC_MATCH` default (`USB Audio Device` — the earlier
  USB-C "GHW-123P" was dropped: 2026-08-08 showed it could only reach the Pi's USB-C port,
  which is power/gadget only, never a host port). `sudo tools/setup_bluetooth.sh` was rerun
  in a `--rw` window 2026-08-12, so `bluealsa-aplay.service` now execs
  `tools/pi/bt_audio_out.sh` (no more hardcoded `--pcm=default`); cold boot into read-only
  logs `bt-audio: output PCM is plughw:CARD=Device,DEV=0` and the owner confirmed audio
  plays out of the dongle. NOTE: like the game-mode launcher, the unit points at the repo
  copy of `bt_audio_out.sh` — plain `./deploy.sh` refreshes it (it lives in
  `/home/lucas/can-cluster`), no reprovisioning needed for script changes. (Pi 5 has no analog jack,
  hence the USB dongle.) **Cover art: WORKING (verified on the car with the owner's
  iPhone 2026-08-06). PERMANENT since 2026-08-06: `tools/pi/make_permanent.sh` was
  executed on the real disk (docs/permanent-deploy.md is the runbook) — phone paired
  as trusted under the new stack, alias "Gol 🚙💨" stored, all of it verified surviving
  a reboot into read-only mode.** The recipe it implements (for future reference /
  re-provisioning):
  1. Build **BlueZ 5.87** (kernel.org tarball) with **`tools/pi/patch_bluez_cover_art.py`
     applied first** — per AVRCP 1.6.2 a target only returns the cover-art handle when
     *specifically* requested, so stock BlueZ (which sends count-0 "all attributes")
     never receives an ImgHandle, on BOTH request paths: `avrcp_get_element_attributes`
     AND `avrcp_get_item_attributes` (the browsing-channel one — that's what actually
     runs on track change for browsing players like iPhones). Configure:
     `--prefix=/usr/local --disable-manpages --disable-systemd --enable-experimental
     --disable-mesh --disable-btpclient`; build deps: build-essential pkg-config
     libglib2.0-dev libdbus-1-dev libudev-dev libical-dev libreadline-dev.
  2. `bluetoothd` must run with **`-E`** (ImgHandle is experimental) via a **systemd
     override of bluetooth.service ExecStart** — a manually-started daemon gets
     silently replaced by the distro 5.66 one through D-Bus activation of org.bluez.
     The /usr/local build reads `/usr/local/etc/bluetooth/main.conf` (copy ours there)
     and stores at `/usr/local/var/lib/bluetooth` — **symlink it to
     /var/lib/bluetooth** or pairings "vanish".
  3. `obexd -n --system-bus` (5.80+ flag) + a D-Bus policy file allowing root to own
     `org.bluez.obex` on the system bus (`/etc/dbus-1/system.d/obex.conf`).
  4. **Clean re-pair after changing our SDP record** (the 5.87 controller record
     advertises cover art; 5.66's didn't): delete
     `/var/lib/bluetooth/<adapter>/cache/<phone-mac>` AND forget on the iPhone —
     both sides cache SDP. Symptom of staleness: no ImgHandle ever appears.
  5. iPhone specifics handled in `bt_media_helper._ArtFetcher`: the cover-art OBEX
     PSM exists only inside the AVRCP target record (obexd's own SDP search for an
     Imaging 0x111A record fails with "Unable to find service record" — which is ALSO
     its error for a failed L2CAP connect, beware) so CreateSession gets an explicit
     `PSM` parsed from BlueZ's SDP cache file; and iOS only includes ImgHandle in
     metadata once the BIP session is CONNECTED, so the fetcher "primes" the session
     eagerly on connect (with retry — the cache file is mid-rewrite right at connect).
  6. **obexd destroys a client session the moment its creating D-Bus connection
     drops** — one-shot busctl calls can NEVER hold a session. `_ArtFetcher` keeps a
     persistent dbus-python SystemBus connection (`apt install python3-dbus`; the
     poetry venv reaches it via `/usr/lib/python3/dist-packages` — same cp311 ABI).
  7. Pairing agent: scripted `bluetoothctl` is a trap (it auto-registers a
     KeyboardDisplay agent asynchronously; passkey-confirm prompts then time out
     unanswered → iPhone shows "pairing failed"). Use `bt-agent -c NoInputNoOutput`
     (apt: bluez-tools). Update setup_bluetooth.sh/bt_pair.sh accordingly for the
     permanent deploy.
  8. BlueZ 5.87 nests players at `.../dev_XX/avrcp/player0` (5.66: `.../dev_XX/player0`)
     — anything deriving the device path from the player path must handle both
     (`bt_media_helper._DEV_RE`).
  **Display:** a transient
  bottom-centre toast on track change / phone connect (`qml/MediaToast.qml`; envelope +
  lines from `decisions.MediaToast`, driven via bridge `toast_*` props; hidden while the
  alarm banner is up and on the map layout) plus a persistent top-left now-playing on the
  map (`qml/NowPlaying.qml` — top-left is inside the fog band, always solid background).
  Both show an MDI "disc" placeholder in the art square (`decisions.MEDIA_ART_ICON`)
  when a track has no art. **Track transitions are ATOMIC (owner's call):**
  `bt_media_helper._TrackPresenter` holds the old title/artist/art on screen until the
  new track's metadata has been stable for a full poll AND its cover has downloaded,
  then swaps everything at once — because iOS pushes Track updates staggered (ImgHandle
  first, often under the old title, then the title with a *reissued* handle), and
  reacting per-push flashed placeholders and double-fetched art. Rapid skipping holds
  the display until skipping stops. Fetched JPEGs are validated end-to-end
  (`_jpeg_complete` — aborted OBEX transfers leave truncated files that render as
  visible garbage). Screenshot-verified on the Mac 2026-08-05. **Demo mode also
  plays a fake playlist** (`demo.PLAYLIST`, 45 s/track, device "DEMO") so the bench
  exercises the media UI; ownership rules: a real phone always wins (`state.since_bt()`
  stamped by the helper, which itself writes only on change), and `DemoFeed.reset(state)`
  clears a demo-owned track when real CAN returns — mind those if touching either side.
- A **plymouth VW-logo boot splash** was attempted and **fully reverted** (couldn't get the logo
  to composite without seeing the screen; logo went off-screen). Boot logs are back to normal.
  `vw-logo.avif` is kept in the repo. If retrying, prefer a built-in plymouth image theme over a
  hand-written script theme, and you'll need the owner to confirm placement on the real screen.

## The UI (QML build, 2026-08-04; the only build since 2026-08-07)

A Qt Quick cluster — six layouts (mascot / turbo / street / detail / map / cockpit, in
carousel order — see "The mascot layout" and "The turbo layouts"), tell-tales incl. bulb check,
intro sweeps, demo mode, flash-and-hold gesture. (There is no bottom alarm banner —
removed 2026-08-05, owner's call — the critical alarms blink in the tell-tale row; the
owner's own turbo mockups brought a top alert banner back for those two layouts only. The
map HUD has no coords readout, and shows the top-left NowPlaying.) **DEPLOYED
2026-08-06: it is the car's boot service** (installed by `tools/pi/make_permanent.sh`;
launcher env: eglfs + `tools/pi/eglfs_kms.json` → /dev/dri/card1, `QSG_RENDER_LOOP=basic`,
`CAN_DEBUG=false`; map redraw ~2 ms/frame on the Pi). Notable behaviours: layouts
switch via an infinite vertical carousel slide (600 ms; every switch slides up — a
continuous `carouselPos` only ever advances and slots sit at wrapped offsets), the view
runs 4x MSAA, and night mode is **palette-level** —
`Theme.d()` dims informational colours to ~45% while tell-tales, alarms, the shift
light and EGT status dots stay full-brightness (the custom `ring_item`/`map_item`
take a `dim` property since their colours never pass through QML).

- **Files:** `qml/` (all QML; `Theme.qml` mirrors `theme.py` — checked by
  `tools/check_theme_sync.py`, run it after touching either), `cluster_qml.py`
  (SensorBridge QObject; QML is presentation only), `map_item.py` / `ring_item.py`
  (custom scene-graph items), `start_cluster_qml.py` (production entry point).
  Backend: `model`, `demo`, `gesture`, `can/gpio/gps/bt_media_helper`.
- **Decision/geometry modules (UI-free — edit these, not the QML, for
  behaviour/threshold changes):** `decisions.py` (all thresholds,
  the PILLS spec incl. icons/colour names, `compute_pills`/`compute_alarms`,
  `BulbCheck`, `wifi_connected`, intro-sweep timing, layout names/startup),
  `dial_spec.py` (big-dial geometry + comet-trail hue; BigDial.qml reads it via
  the bridge's constant `dial`/`intro` maps), `map_geometry.py` (map projection
  constants, road styles, `RoadMap` culling/clipping, `SmoothedPose`, ribbon
  extrusion — map_item.py is a thin adapter), `demo.DemoFeed` (no-CAN feed).
  This split predates the Kivy build's removal (both frontends consumed them)
  and stays — it keeps logic testable and out of the view layer.
- **SensorBridge emits per-property change signals** (generated in the class
  body from `_SENSOR_FLOATS`), not one global tick signal: `tick()` compares
  each mirrored value and fires only what moved, so steady sensors cost no QML
  binding re-evaluations. CenterInfo's micro-grid is static `MicroCell`
  instances with per-sensor bindings — don't turn it back into a per-tick JS
  array model (that recreated all 8 delegates every 33 ms).
- **PySide6 version is load-bearing** (split by platform in `pyproject.toml`):
  Pi/linux = `6.7.3`, the last release whose manylinux aarch64 wheel (2_31) installs
  on bookworm's glibc 2.36 (needs python <3.13; Pi runs 3.11). Mac/darwin = `6.11.x`,
  verified with the custom scene-graph items on 3.13 and 3.14. Avoid 6.10.x — it
  crashed in Python scene-graph overrides. The Mac poetry env runs **3.13**
  (`poetry env use python3.13`); the `python <3.14` pin dates from the Kivy era
  (no cp314 wheels) and is kept simply because 3.13 is what's verified.
- **Python scene-graph rules (violating these = blank/segfaulting items):**
  keep `QSGGeometry.defaultAttributes_*()` in a module-level global (the binding hands
  you a temporary; QSGGeometry stores a pointer into it); keep Python refs to
  node/geometry/material on the item; write vertices by `struct.pack`-ing into a
  bytearray and `ctypes.memmove` into `int(geom.vertexData())` (address is stable and
  writes verified); set `QSG_RENDER_LOOP=basic` (done in `cluster_qml.py` — the
  threaded loop crashes into the GIL).
- **Verifying on the Mac:** run `scratchpad/qml_capture.py`-style harness — a real
  window at `DEV=true` half-scale (960×360); the Retina grab is exactly 1920×720.
  The offscreen platform **cannot** render the map/ring (it forces the software
  backend, which skips custom geometry nodes) — a real window is required for those.
  Mac-only gotcha: grabs can flakily lose custom-node regions when other windows
  occlude the test window (compositor artifact — looked like truncated geometry, cost
  a long debug session; re-run with the window unobstructed before believing a bad
  grab). Irrelevant on the Pi (eglfs fullscreen, no compositor).
- **Pi bring-up REHEARSED 2026-08-05, made PERMANENT 2026-08-06** (via
  `tools/pi/make_permanent.sh`). The verified recipe (redo all of this in `--rw` to
  make it stick):
  1. `pip install PySide6-Essentials==6.7.3` into root's poetry venv
     (`/root/.cache/pypoetry/virtualenvs/can-cluster-jqod14ML-py3.11`; the
     manylinux_2_31 wheel installs fine on bookworm glibc 2.36).
  2. `apt-get install libfontconfig1 libxkbcommon0 libinput10` — Qt needs these and
     the original Kivy/SDL stack never pulled them in (first failure mode: libfontconfig).
  3. **The PySide6 wheel omits `libQt6EglFsKmsGbmSupport.so.6`** (manylinux forbids
     linking libgbm), which breaks the whole eglfs_kms integration ("Failed to load
     EGL device integration eglfs_kms"). Fix: copy `tools/pi/
     libQt6EglFsKmsGbmSupport.so.6.7.3` (kept in-repo; extracted from official Qt
     6.7.3 linux_arm64 qtbase via `aqt install-qt linux_arm64 desktop 6.7.3
     --archives qtbase`) into the wheel's `PySide6/Qt/lib/` + symlink `.so.6` — the
     plugin's rpath then finds it. Same-version official Qt, so the private ABI matches.
  4. **KMS device must be `/dev/dri/card1`** (card0 is the v3d render node with no
     KMS — default gives "drmModeGetResources failed"). Launcher env:
     `QT_QPA_PLATFORM=eglfs QT_QPA_EGLFS_KMS_CONFIG=<json>` with
     `{ "device": "/dev/dri/card1" }`, plus `QSG_RENDER_LOOP=basic`, `DEV=false`.
     The panel's preferred 1920×720 mode is picked automatically — no mode config
     needed.
  5. Stop `can-cluster.service` first (it holds the DRM master) before any manual
     run — the service and a manual instance can't share the display.
- Fonts: the cluster's "bold" is Compagnon-**Medium** + synthetic bold — use
  `font.bold: true` over Medium. `Compagnon-Bold.otf` is a decorative outline face
  that looks nothing like the cluster's digits; don't use it. **Qt trap (found
  2026-08-06): every Compagnon file reports the same family name ("Compagnon") and
  Light mislabels its weight as 400/Normal, so `Theme.fontMain` and `Theme.fontLight`
  are the identical string and a plain `fontMain` request silently renders LIGHT.**
  Any non-bold `fontMain` text must pair with `font.weight: Theme.weightMain`
  (600 = exact match on Medium); bold texts already land on Medium via weight 700.

## Conventions

- `DEV` (env, default `true`): halves the window + density 1 for desktop preview. **Production
  launcher sets `DEV=false`** (full window, no demo-loop interference). Don't rely on `DEV` for
  the no-CAN demo — that's keyed off `since_can()`, independent of `DEV`.
- Match existing style: `theme.py` holds all colours/sizes (mirrored by `qml/Theme.qml` —
  keep them in sync via `tools/check_theme_sync.py`). Fonts are loaded by path
  (`fonts/ShareTechMono-Regular.ttf`, etc.) so the working dir must be the repo root
  (the systemd launcher `cd`s there).
- Changes are typically left **uncommitted** unless the owner asks to commit.
