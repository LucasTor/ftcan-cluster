"""Shared geometry + navigation logic for the perspective street map.

Single source for everything the map renderer (map_item.py) and the bridge
need: the projection, road/ground styling, the baked data readers
(``RoadMap``, ``GroundData`` — binary files written by tools/bake_map.py and
read by area, so their size costs nothing at start-up), the mitred
tapered-ribbon extrusion, label placement, and ``Navigator`` — the motion
model that turns GPS fixes into the pose on screen. Pure Python, no UI
imports.

The projection is a plane homography (a ground plane seen by a tilted
camera): for a point ``x`` metres to the right of the car and ``d`` metres
ahead,

    s  = DEPTH / (d + DEPTH)
    sx = CX + x * PPM * s
    sy = CAR_Y + RISE * d / (d + DEPTH)          (y up from the bottom edge)

Straight streets stay straight, so polylines need no subdivision — and being
a homography it is also one 4x4 matrix (``ground_matrix``), which is how the
GPU draws the static ground layers without Python touching a vertex.

Zoom (the map pulls back with speed) scales the world about the car before
the projection, so every constant below stays in "zoom 1" metres/pixels.
"""

import array
import json
import math
import os
import struct

from theme import WINDOW_HEIGHT, WINDOW_WIDTH

_HERE = os.path.dirname(os.path.abspath(__file__))
MAP_ROADS = os.path.join(_HERE, "map_roads.bin")
MAP_GROUND = os.path.join(_HERE, "map_ground.bin")

# --- projection constants (design space 1920x720, y up) ---
CX = WINDOW_WIDTH / 2   # car screen anchor x
CAR_Y = 200             # car screen anchor y
RISE = 360              # CAR_Y -> horizon (d = infinity) vertical span
DEPTH = 70.0            # perspective depth constant (m): smaller = more tilt
PPM = 7.0               # px per metre at the car's feet
D_NEAR = -35.0          # metres kept behind the car
D_FAR = 480.0           # forward draw distance (fog swallows the cutoff)

VIEW_AHEAD = 200.0      # view-circle centre this far ahead of the car
VIEW_R = 540.0          # view-circle radius for bbox culling
SERVICE_R = 260.0       # service alleys drawn only within this range
BLOCK = 16              # points per culling block of a long road chain
NEAR_SLACK = 60.0       # the view query is reused until the view moved this far
CELL = 1000.0           # road spatial-index cell (m) — tools/bake_map.py
GROUND_CELL = 500.0     # ground-layer cell (m) — tools/bake_map.py

# per render class (colour, half-width at the car in px): 0 highway, 1 main
# street, 2 street, 3 service/track, 4 unpaved street. Roads render as
# triangle-strip ribbons whose width follows the perspective scale
# continuously per vertex — no depth bands, no stepping. NFS-style: a bright
# core over a wide soft glow (below). Minor-road hues stay close together
# (hierarchy comes from width) so a street that changes class mid-block
# doesn't visibly change colour; an unpaved one is the exception on purpose —
# sand-coloured, no glow: on this map "is it dirt" is worth knowing.
ROAD_STYLE = [
    ((0.62, 0.82, 1.0, 1.0), 7.0),
    ((0.80, 0.87, 0.96, 0.72), 5.0),
    ((0.88, 0.91, 0.96, 0.50), 4.0),
    ((1.0, 1.0, 1.0, 0.20), 2.2),
    ((0.93, 0.80, 0.60, 0.42), 3.6),
]
# under-glow per class (colour incl. alpha, half-width multiplier); service
# and unpaved roads get none. Drawn twice per road (wide faint + narrow
# stronger layer, see GLOW_LAYERS) so the halo falls off softly instead of
# reading as a hard outline.
GLOW_STYLE = [
    ((0.353, 0.651, 0.918, 0.26), 2.0),
    ((0.353, 0.651, 0.918, 0.15), 1.9),
    ((0.55, 0.70, 0.90, 0.09), 1.8),
    (None, 0),
    (None, 0),
]
GLOW_LAYERS = ((1.7, 0.40), (1.0, 1.0))   # (extra width x, alpha x), wide first
ROAD_PAINT_ORDER = (3, 4, 2, 1, 0)        # minor first, highways on top
GLOW_CLASSES = (2, 1, 0)
MITER_MAX = 3.0         # cap the miter extension at sharp street corners

# ground layers under the roads (tools/bake_map.py LAYERS), opaque RGB: the
# night-city palette — everything a shade of the dash's blue, dark enough
# that the road glow still reads on top
GROUND_STYLE = {
    "forest": (0.012, 0.060, 0.058),
    "green": (0.020, 0.090, 0.075),
    "water": (0.030, 0.130, 0.270),
    "building": (0.070, 0.115, 0.185),
}
# building outlines: one-pixel lines over the footprints (premultiplied-alpha
# colour comes from QColor) — the wireframe edge that makes a block of
# footprints read as a city at night
OUTLINE_STYLE = (0.353, 0.651, 0.918, 0.42)
GROUND_R = 1150.0       # ground cells are loaded this far around the view


def ground_matrix(e, n, hdg_deg, zoom, ox=0.0, oy=0.0):
    """Row-major 4x4 taking world metres (relative to ``ox, oy``) to item
    pixels (QML y-down) for the pose — the homography above as one matrix.
    Points behind the camera get w <= 0 and are clipped by the GPU."""
    h = math.radians(hdg_deg)
    sin_h, cos_h = math.sin(h), math.cos(h)
    # x = z*((E-e)cos - (N-n)sin),  d = z*((E-e)sin + (N-n)cos)
    xa, xb = zoom * cos_h, -zoom * sin_h
    da, db = zoom * sin_h, zoom * cos_h
    xc = xa * (ox - e) + xb * (oy - n)
    dc = da * (ox - e) + db * (oy - n)
    base = WINDOW_HEIGHT - CAR_Y
    ky = (base - RISE) / DEPTH          # Y*w = base*w - RISE*d/DEPTH
    kx = CX / DEPTH
    return (PPM * xa + kx * da, PPM * xb + kx * db, 0.0, PPM * xc + kx * dc + CX,
            ky * da, ky * db, 0.0, ky * dc + base,
            0.0, 0.0, 1.0, 0.0,
            da / DEPTH, db / DEPTH, 0.0, dc / DEPTH + 1.0)


def project(x, d):
    """Car-frame metres (already zoomed) -> item pixels (QML y-down)."""
    s = DEPTH / (d + DEPTH)
    return CX + x * PPM * s, WINDOW_HEIGHT - (CAR_Y + RISE * d / (d + DEPTH))


def _read_pack(path, magic):
    """-> (header dict, {section: bytes-offset, length}, data start, file)."""
    f = open(path, "rb")
    if f.read(8) != magic:
        f.close()
        raise ValueError(f"{os.path.basename(path)}: not a {magic!r} file")
    (n,) = struct.unpack("<I", f.read(4))
    header = json.loads(f.read(n).decode("utf-8"))
    return header, 12 + n, f


class RoadMap:
    """Baked road network (map_roads.bin): cull and clip per frame, and the
    lookups the navigator needs. Loading is a handful of bulk reads — the
    per-road point lists are built the first time a road comes into view."""

    def __init__(self, path=MAP_ROADS):
        self.names = []
        self.places = []
        self.route = []
        self.origin = (0.0, 0.0)
        self.count = 0
        self._cells = {}
        self._pts_cache = {}
        self._nodes = {}            # vertex -> road indices, built per cell
        self._node_cells = set()
        self._view = None
        self._block_cache = {}
        try:
            header, base, f = _read_pack(path, b"FTROAD01")
        except (OSError, ValueError) as e:
            print(f"[map] no road data ({e}): the map is empty", flush=True)
            self._m_per_deg = (111132.95, 111319.49)
            return
        with f:
            def sect(name, code):
                off, length = header["sections"][name]
                f.seek(base + off)
                a = array.array(code)
                a.frombytes(f.read(length))
                return a
            meta = sect("meta", "B").tobytes()
            self._bbox = sect("bbox", "f")
            self._pts = sect("pts", "f")
            keys = sect("cellkeys", "h")
            offs = sect("celloff", "I")
            self._cellidx = sect("cellidx", "I")
        self.origin = tuple(header["origin"])
        self.names = header["names"]
        self.places = header.get("places", [])
        self._place_cells = None
        self.route = header.get("route", [])
        self.count = header["n_roads"]
        cols = list(zip(*struct.iter_unpack("<BBHIii", meta)))
        (self.cls, self._flags, self._npts,
         self._ptoff, self.name_ix, self.ref_ix) = cols
        # render class: unpaved streets get their own style
        self.rcls = [4 if (fl & 1) and c in (1, 2) else c
                     for c, fl in zip(self.cls, self._flags)]
        for k in range(len(offs) - 1):
            self._cells[(keys[2 * k], keys[2 * k + 1])] = (offs[k], offs[k + 1])
        self._m_per_deg = (111132.95,
                           111319.49 * math.cos(math.radians(self.origin[0])))

    def to_en(self, lat, lon):
        """WGS84 -> local metres east/north of the map origin."""
        m_lat, m_lon = self._m_per_deg
        return (lon - self.origin[1]) * m_lon, (lat - self.origin[0]) * m_lat

    def pts(self, i):
        """Road ``i`` as a list of (e, n) points."""
        p = self._pts_cache.get(i)
        if p is None:
            o, k = 2 * self._ptoff[i], 2 * self._npts[i]
            flat = self._pts[o:o + k]
            p = self._pts_cache[i] = list(zip(flat[0::2], flat[1::2]))
        return p

    def _blocks(self, i):
        """Bounding boxes of road ``i``'s points taken BLOCK segments at a
        time (block k covers points k*BLOCK .. (k+1)*BLOCK)."""
        b = self._block_cache.get(i)
        if b is None:
            pts = self.pts(i)
            b = self._block_cache[i] = [
                _bbox(pts[k:k + BLOCK + 1])
                for k in range(0, len(pts) - 1, BLOCK)]
        return b

    def bbox(self, i):
        return self._bbox[4 * i:4 * i + 4]

    def label(self, i):
        """What to call road ``i``: its name, else its route number."""
        k = self.name_ix[i]
        if k < 0:
            k = self.ref_ix[i]
        return self.names[k] if k >= 0 else ""

    def ref(self, i):
        k = self.ref_ix[i]
        return self.names[k] if k >= 0 else ""

    def near_view(self, e, n, r):
        """``near()`` for the per-frame view query: the answer for a circle
        ``NEAR_SLACK`` wider is kept until the centre has moved that far or
        the radius changed, so most frames do no index work at all."""
        c = self._view
        if c is None or abs(r - c[2]) > 1.0 \
                or (e - c[0]) ** 2 + (n - c[1]) ** 2 > NEAR_SLACK * NEAR_SLACK:
            c = self._view = (e, n, r, self.near(e, n, r + NEAR_SLACK))
        return c[3]

    def near(self, e, n, r):
        """Indices of roads whose bbox is within ``r`` of the point, in
        index (= paint) order."""
        seen = set()
        for cx in range(int((e - r) // CELL), int((e + r) // CELL) + 1):
            for cy in range(int((n - r) // CELL), int((n + r) // CELL) + 1):
                span = self._cells.get((cx, cy))
                if span:
                    seen.update(self._cellidx[span[0]:span[1]])
        r2 = r * r
        bb = self._bbox
        return sorted(i for i in seen
                      if _bbox_dist2(bb[4 * i:4 * i + 4], e, n) <= r2)

    def places_near(self, e, n, r):
        """The places in the cells within ``r`` metres of (e, n) — a
        superset; the caller checks its own distances."""
        cells = self._place_cells
        if cells is None:
            cells = self._place_cells = {}
            for p in self.places:
                cells.setdefault((int(p["p"][0] // PLACE_CELL),
                                  int(p["p"][1] // PLACE_CELL)), []).append(p)
        out = []
        for cx in range(int((e - r) // PLACE_CELL), int((e + r) // PLACE_CELL) + 1):
            for cy in range(int((n - r) // PLACE_CELL),
                            int((n + r) // PLACE_CELL) + 1):
                out.extend(cells.get((cx, cy), ()))
        return out

    def roads_at(self, pt):
        """Indices of the roads that have a vertex exactly at ``pt`` (roads
        share their junction vertices)."""
        cell = (int(pt[0] // CELL), int(pt[1] // CELL))
        if cell not in self._node_cells:
            self._node_cells.add(cell)
            span = self._cells.get(cell)
            if span:
                nodes = self._nodes
                for i in self._cellidx[span[0]:span[1]]:
                    for p in self.pts(i):
                        lst = nodes.get(p)
                        if lst is None:
                            nodes[p] = [i]
                        elif i not in lst:
                            lst.append(i)
        return self._nodes.get(pt, ())

    def visible(self, e, n, hdg_deg, zoom=1.0):
        """Clipped car-frame polylines for this pose.

        Returns ``(by_class, vis)``: ``by_class`` is one list per render
        class of chunks — each a list of ``(lateral, depth)`` points, in
        zoomed metres — culled by the spatial index and the view circle,
        rotated heading-up and clipped to [D_NEAR, D_FAR]; ``vis`` is
        ``[(road index, chunks)]`` for the label placement.
        """
        h = math.radians(hdg_deg)
        sin_h, cos_h = math.sin(h), math.cos(h)
        zs, zc = zoom * sin_h, zoom * cos_h
        ce = e + VIEW_AHEAD / zoom * sin_h  # view-circle centre, ahead
        cn = n + VIEW_AHEAD / zoom * cos_h
        view_r = VIEW_R / zoom
        bb = self._bbox
        rcls = self.rcls if self.count else ()
        by_class = ([], [], [], [], [])
        vis = []
        # the view circle fully covers the service-range circle around the
        # car, so one lookup serves both
        view_r2 = view_r * view_r
        for i in self.near_view(ce, cn, view_r):
            cls = rcls[i]
            b = bb[4 * i:4 * i + 4]
            if cls == 3:
                if _bbox_dist2(b, e, n) > SERVICE_R * SERVICE_R:
                    continue
            elif _bbox_dist2(b, ce, cn) > view_r2:
                continue
            pts = self.pts(i)
            if len(pts) > 2 * BLOCK:
                # a long chain (a highway runs for kilometres): only the
                # stretch whose blocks of points come near the view
                first = last = -1
                for k, blk in enumerate(self._blocks(i)):
                    if _bbox_dist2(blk, ce, cn) <= view_r2:
                        if first < 0:
                            first = k
                        last = k
                if first < 0:
                    continue
                pts = pts[first * BLOCK:(last + 1) * BLOCK + 1]
            local = [((p[0] - e) * zc - (p[1] - n) * zs,
                      (p[0] - e) * zs + (p[1] - n) * zc) for p in pts]
            chunks = clip_depth(local, D_NEAR, D_FAR)
            if chunks:
                by_class[cls].extend(chunks)
                vis.append((i, chunks))
        return by_class, vis


class GroundData:
    """Baked ground layers (map_ground.bin): triangles per 500 m cell and
    layer, read from the file when a cell comes near the view."""

    def __init__(self, path=MAP_GROUND):
        self.layers = []
        self._table = {}            # (cx, cy) -> [(layer, voff, vn, ioff, in)]
        self._f = None
        try:
            header, base, f = _read_pack(path, b"FTGRND01")
        except (OSError, ValueError) as e:
            print(f"[map] no ground data ({e}): roads only", flush=True)
            return
        self.layers = header["layers"]
        sec = header["sections"]
        f.seek(base + sec["table"][0])
        table = f.read(sec["table"][1])
        for cx, cy, layer, voff, vn, ioff, icount, loff, lcount in \
                struct.iter_unpack("<hhBxxxIIIIII", table):
            self._table.setdefault((cx, cy), []).append(
                (layer, voff, vn, ioff, icount, loff, lcount))
        self._vbase = base + sec["verts"][0]
        self._ibase = base + sec["idx"][0]
        self._lbase = base + sec["lines"][0]
        self._f = f

    def cells_near(self, e, n, r):
        """Cells with data whose square is within ``r`` of the point."""
        out = []
        r2 = r * r
        c = GROUND_CELL
        for cx in range(int((e - r) // c), int((e + r) // c) + 1):
            for cy in range(int((n - r) // c), int((n + r) // c) + 1):
                if (cx, cy) in self._table and _bbox_dist2(
                        (cx * c, cy * c, cx * c + c, cy * c + c), e, n) <= r2:
                    out.append((cx, cy))
        return out

    def read(self, cell):
        """-> [(layer name, vertex bytes (float32 x,y relative to the cell's
        corner), triangle index bytes (uint16), outline index bytes (uint16
        pairs; b"" for layers without one))]."""
        out = []
        f = self._f
        for layer, voff, vn, ioff, icount, loff, lcount in \
                self._table.get(cell, ()):
            f.seek(self._vbase + 8 * voff)
            vb = f.read(8 * vn)
            f.seek(self._ibase + 2 * ioff)
            ib = f.read(2 * icount)
            lb = b""
            if lcount:
                f.seek(self._lbase + 2 * loff)
                lb = f.read(2 * lcount)
            out.append((self.layers[layer], vb, ib, lb))
        return out


# --- Navigator: GPS fixes -> the pose on screen -------------------------------
#
# A GPS fix is a point every 0.1-1 s, with noise. What the map shows is:
#   * dead-reckoned between fixes (speed and course of the last fix, along
#     the matched road when there is one), so it moves every frame;
#   * softly pulled onto the road it is driving along (see SNAP_*): fully
#     when the fix is on the road, less the further off it is, and not at
#     all beyond SNAP_OFF_M — leaving the road (a field, a yard, a car park)
#     peels the marker off smoothly instead of holding it on the asphalt;
#   * smoothed in time (not per frame), so a correction is a glide whatever
#     the frame rate;
#   * heading held while (almost) stopped — a GPS course at standstill is
#     noise, and the map must not spin at a traffic light.

MOVING_KMH = 4.0        # below this the GPS course is not trusted
DR_MAX_S = 1.5          # dead-reckon at most this long past the last fix
FIX_LOST_S = 3.0        # no fix for this long: the pose is "stale"
TAU_FIX_S = 0.45        # how fast the estimate follows the fixes (moving;
                        # never faster than 1.2 fix intervals)
TAU_FIX_STOPPED_S = 4.0  # ... and standing still
TAU_POS_S = 0.14        # display smoothing time constants
TAU_HDG_S = 0.30
TAU_ZOOM_S = 2.0
TAU_SNAP_S = 0.45       # how fast the pull engages / lets go
TELEPORT_M = 200.0      # a jump this big is not smoothed (first fix, tunnel)

SNAP_FULL_M = 7.0       # within this of the road: fully on it
SNAP_OFF_M = 20.0       # beyond this: no pull at all (linear in between)
SNAP_ACC_GAIN = 0.4     # both grow by this x the fix's uncertainty (m) ...
SNAP_ACC_MAX_M = 8.0    # ... up to this much
SNAP_MAX_ANGLE = 50.0   # moving across the road by more than this: not on it
SNAP_ANGLE_COST = 0.22  # metres of distance one degree of misalignment costs
SNAP_KEEP_BONUS_M = 5.0  # the road already matched wins near-ties
SNAP_MINOR_COST_M = 3.0  # a service alley must be this much closer to win

ZOOM_NEAR, ZOOM_FAR = 1.0, 0.58     # map scale in town / on the highway
ZOOM_KMH_LO, ZOOM_KMH_HI = 45.0, 110.0

CROSS_AHEAD_M = 600.0   # how far ahead the next cross street is looked for
NAME_HOLD_S = 0.4       # a new street name must persist this long


class Pose:
    __slots__ = ("e", "n", "hdg", "zoom", "have")

    def __init__(self):
        self.e = self.n = self.hdg = 0.0
        self.zoom = 1.0
        self.have = False


class Navigator:
    """Motion model + map matching. Feed ``fix()`` when a GPS fix arrives
    and call ``advance(t)`` every frame; read ``pose``, ``street``,
    ``cross`` (name, metres) and ``snap`` (0..1). All times are seconds on
    one monotonic clock."""

    def __init__(self, roads):
        self.roads = roads
        self.pose = Pose()
        self.street = ""        # the road being driven ("" = off the roads)
        self.cross = ("", 0.0)  # next cross street ahead: (name, metres)
        self.snap = 0.0         # displayed pull strength, 0..1
        self.acc_m = 0.0
        self.speed_kmh = 0.0
        self._fix_t = None
        self._est = [0.0, 0.0]  # position estimate (free of the road) ...
        self._est_t = 0.0       # ... at this time
        self._course = 0.0      # last trusted course
        self._v = 0.0           # m/s
        self._road = -1         # matched road index
        self._seg = 0           # segment of it the estimate was last on
        self._along = 0.0       # metres into that segment
        self._dir = 1           # +1 = towards higher point indices
        self._pull = 0.0        # pull strength the last fix asks for
        self._last_t = None
        self._name_cand = ""
        self._name_t = 0.0
        self._cross_t = -1e9

    # -- input --

    def fix(self, t, lat, lon, speed_kmh, course_deg, acc_m=0.0):
        e, n = self.roads.to_en(lat, lon)
        moving = speed_kmh >= MOVING_KMH
        est = self._est
        if (self._fix_t is None or t - self._fix_t > FIX_LOST_S
                or math.hypot(e - est[0], n - est[1]) > TELEPORT_M):
            est[0], est[1] = e, n           # nothing to blend with
        else:
            # carry the estimate to now on the old speed and course, then
            # move it part of the way to the fix: the fix's own scatter
            # (about a metre, ten times a second) is averaged out, while
            # speed and course — which a receiver measures far better than
            # position — keep it from lagging. Standing still the gain
            # drops further, so a parked car does not wander.
            self._carry(t)
            gap = t - self._fix_t
            tau = (max(TAU_FIX_S, 1.2 * gap) if moving
                   else TAU_FIX_STOPPED_S)
            k = 1.0 - math.exp(-gap / tau)
            est[0] += (e - est[0]) * k
            est[1] += (n - est[1]) * k
        self._est_t = t
        if moving and course_deg is not None:
            self._course = course_deg % 360.0
        self._fix_t = t
        self._v = speed_kmh / 3.6 if moving else 0.0
        self.speed_kmh = speed_kmh
        self.acc_m = acc_m
        self._match(e, n, moving, acc_m)
        name = self.roads.label(self._road) if self._pull > 0.0 else ""
        if name != self._name_cand:
            self._name_cand, self._name_t = name, t
        if name == self.street or t - self._name_t >= NAME_HOLD_S:
            self.street = name
        if t - self._cross_t >= 0.3:
            self._cross_t = t
            self.cross = self._next_cross() if moving else ("", 0.0)

    def _carry(self, t):
        """Dead-reckon the estimate to ``t`` (at most DR_MAX_S past the
        last fix: after that the car is assumed to have stopped being
        where the last speed says)."""
        t = min(t, self._fix_t + DR_MAX_S)
        dt = t - self._est_t
        if dt > 0.0:
            if self._v > 0.0:
                crs = math.radians(self._course)
                self._est[0] += math.sin(crs) * self._v * dt
                self._est[1] += math.cos(crs) * self._v * dt
            self._est_t = t

    def _match(self, e, n, moving, acc_m):
        roads = self.roads
        extra = min(SNAP_ACC_MAX_M, SNAP_ACC_GAIN * max(0.0, acc_m))
        full, off = SNAP_FULL_M + extra, SNAP_OFF_M + extra
        crs = math.radians(self._course)
        cx, cy = math.sin(crs), math.cos(crs)
        best = None
        for i in roads.near(e, n, off):
            pts = roads.pts(i)
            bias = SNAP_MINOR_COST_M if roads.cls[i] == 3 else 0.0
            if i == self._road:
                bias -= SNAP_KEEP_BONUS_M
            for k in range(len(pts) - 1):
                ax, ay = pts[k]
                dx, dy = pts[k + 1][0] - ax, pts[k + 1][1] - ay
                seg2 = dx * dx + dy * dy
                if seg2 == 0.0:
                    continue
                u = ((e - ax) * dx + (n - ay) * dy) / seg2
                u = 0.0 if u < 0.0 else 1.0 if u > 1.0 else u
                px, py = ax + u * dx - e, ay + u * dy - n
                d2 = px * px + py * py
                if d2 > off * off:
                    continue
                d = math.sqrt(d2)
                seg = math.sqrt(seg2)
                dot = (dx * cx + dy * cy) / seg
                cost = d + bias
                if moving:
                    ang = math.degrees(math.acos(min(1.0, abs(dot))))
                    if ang > SNAP_MAX_ANGLE:
                        continue
                    cost += ang * SNAP_ANGLE_COST
                if best is None or cost < best[0]:
                    best = (cost, i, k, u * seg, d,
                            1 if dot >= 0.0 else -1)
        if best is None:
            self._pull = 0.0
            self._road = -1
            return
        _cost, i, k, along, d, direction = best
        if moving or i != self._road:
            self._dir = direction
        self._road, self._seg, self._along = i, k, along
        self._pull = 1.0 if d <= full else max(0.0, (off - d) / (off - full))

    # -- output --

    def advance(self, t):
        """Move the displayed pose to time ``t``; returns it."""
        pose = self.pose
        if self._fix_t is None:
            return pose
        dt = 0.0 if self._last_t is None else max(0.0, min(0.25, t - self._last_t))
        self._last_t = t
        self._carry(t)
        fe, fn = self._est
        fh = self._course
        if self._v > 0.0 and t - self._fix_t < DR_MAX_S:
            # the display smoothing trails a moving target by v*tau: aim
            # that far ahead
            crs = math.radians(fh)
            fe += math.sin(crs) * self._v * TAU_POS_S
            fn += math.cos(crs) * self._v * TAU_POS_S
        k_snap = 1.0 - math.exp(-dt / TAU_SNAP_S) if pose.have else 1.0
        self.snap += (self._pull - self.snap) * k_snap
        if self._road < 0:
            self.snap = 0.0
        w = self.snap
        if w > 0.001:
            re, rn, rh = self._on_road(fe, fn)
            fe += (re - fe) * w
            fn += (rn - fn) * w
            if self._v > 0.0:
                fh = (fh + ((rh - fh + 180.0) % 360.0 - 180.0) * w) % 360.0
        want_zoom = ZOOM_NEAR + (ZOOM_FAR - ZOOM_NEAR) * max(0.0, min(1.0, (
            self.speed_kmh - ZOOM_KMH_LO) / (ZOOM_KMH_HI - ZOOM_KMH_LO)))
        if not pose.have or math.hypot(fe - pose.e, fn - pose.n) > TELEPORT_M:
            pose.e, pose.n, pose.hdg, pose.zoom = fe, fn, fh, want_zoom
            pose.have = True
            return pose
        k = 1.0 - math.exp(-dt / TAU_POS_S)
        pose.e += (fe - pose.e) * k
        pose.n += (fn - pose.n) * k
        if self._v > 0.0:
            k = 1.0 - math.exp(-dt / TAU_HDG_S)
            pose.hdg = (pose.hdg + ((fh - pose.hdg + 180.0) % 360.0 - 180.0)
                        * k) % 360.0
        pose.zoom += (want_zoom - pose.zoom) * (1.0 - math.exp(-dt / TAU_ZOOM_S))
        return pose

    def _on_road(self, e, n):
        """The point of the matched road nearest ``(e, n)``, looked for
        around the segment it was last on (the estimate moves a few metres
        between calls) -> (e, n, bearing in the driving direction)."""
        pts = self.roads.pts(self._road)
        best = None
        last = len(pts) - 2
        for k in range(max(0, self._seg - 2), min(last, self._seg + 2) + 1):
            ax, ay = pts[k]
            dx, dy = pts[k + 1][0] - ax, pts[k + 1][1] - ay
            seg2 = dx * dx + dy * dy
            if seg2 == 0.0:
                continue
            u = ((e - ax) * dx + (n - ay) * dy) / seg2
            u = 0.0 if u < 0.0 else 1.0 if u > 1.0 else u
            px, py = ax + u * dx, ay + u * dy
            d2 = (px - e) ** 2 + (py - n) ** 2
            if best is None or d2 < best[0]:
                best = (d2, k, u, px, py, dx, dy, math.sqrt(seg2))
        if best is None:
            return e, n, self._course
        _d2, k, u, px, py, dx, dy, seg = best
        self._seg, self._along = k, u * seg
        hdg = math.degrees(math.atan2(dx * self._dir, dy * self._dir)) % 360.0
        return px, py, hdg

    def _next_cross(self):
        """Name of and distance to the next differently-named road met when
        driving on along the matched road (following it across the joints
        where one stretch of the same street ends and the next begins)."""
        roads = self.roads
        if self._road < 0 or self._pull <= 0.0:
            return ("", 0.0)
        road, k, direction = self._road, self._seg, self._dir
        mine = roads.label(road)
        pts = roads.pts(road)
        a, b = pts[k], pts[k + 1]
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        total = (seg - self._along) if direction > 0 else self._along
        k = k + 1 if direction > 0 else k
        hops = 0
        visited = {road}
        while total <= CROSS_AHEAD_M:
            node = pts[k]
            others = [j for j in roads.roads_at(node) if j != road]
            if total > 8.0:         # a junction right under the car is behind
                for j in others:
                    name = roads.label(j)
                    if name and name != mine and roads.cls[j] <= 2:
                        return (name, total)
            nk = k + direction
            if 0 <= nk < len(pts):
                total += math.hypot(pts[nk][0] - node[0], pts[nk][1] - node[1])
                k = nk
                continue
            # end of this chain: carry on along the same street, if any
            prev = pts[k - direction]
            hx, hy = node[0] - prev[0], node[1] - prev[1]
            best = None
            for j in others:
                if j in visited or roads.label(j) != mine:
                    continue
                q = roads.pts(j)
                for end, step in ((0, 1), (len(q) - 1, -1)):
                    if q[end] == node:
                        ox, oy = q[end + step][0] - node[0], q[end + step][1] - node[1]
                        dot = (hx * ox + hy * oy) / (
                            (math.hypot(hx, hy) * math.hypot(ox, oy)) or 1.0)
                        if best is None or dot > best[0]:
                            best = (dot, j, end, step)
            hops += 1
            if best is None or best[0] < 0.3 or hops > 8:
                break
            _dot, road, k, direction = best
            visited.add(road)
            pts = roads.pts(road)
        return ("", 0.0)


# --- on-map labels ------------------------------------------------------------
#
# Street names (and place names, fuel stations) as upright tags pinned to a
# point of the ground: the renderer asks for the set a few times a second
# and moves the tags every frame. A tag keeps its anchor for as long as that
# stays in the label area, so names do not hop about as the map turns.

LABEL_MAX = 9
# which kinds of tag are shown. Street names are the phone-map habit, not
# the NFS one (its maps name districts and mark places, never streets): the
# road being driven and the next cross street are in the HUD either way.
LABEL_KINDS = frozenset(os.environ.get(
    "MAP_LABELS",
    "ref,city,town,hood,fuel,hosp,repair,food,market,pharm,park").split(","))
# markers: places shown as a round icon badge without a name (a name for
# every restaurant of a town centre would bury the map). Nearest first, at
# most ICON_MAX, on top of the LABEL_MAX named tags.
ICON_KINDS = frozenset(("repair", "food", "market", "pharm", "park"))
ICON_MAX = 8
ICON_PX = 34.0
LABEL_POOL = LABEL_MAX + ICON_MAX      # MapLayout.qml makes this many
LABEL_AREA = (150.0, 250.0, WINDOW_WIDTH - 150.0, 660.0)    # item px (y down)
LABEL_KEEPOUT = (             # item-px rectangles the HUD owns
    (0.0, 430.0, 470.0, 720.0),                             # speed
    (CX - 95.0, 440.0, CX + 95.0, 600.0),                   # the car
    (CX - 330.0, 630.0, CX + 330.0, 720.0),                 # street name
)
LABEL_CHAR_PX = 10.5    # rough width per character of a tag at scale 1
LABEL_H_PX = 30.0
PLACE_R = {"city": 2500.0, "town": 1500.0, "hood": 700.0, "fuel": 450.0,
           "hosp": 600.0, "repair": 300.0, "food": 300.0, "market": 300.0,
           "pharm": 300.0, "park": 300.0}
PLACE_PRI = {"city": 0, "town": 1, "fuel": 2, "hosp": 2, "hood": 5}
PLACE_CELL = 500.0


def label_scale(d):
    """Tag size factor at depth ``d`` (zoomed metres): a little smaller
    further away."""
    return max(0.72, min(1.0, 1.0 - d / 700.0))


def _label_rect(sx, sy, text, kind, scale):
    if kind in ICON_KINDS:
        w = h = ICON_PX * scale
        return (sx - w / 2, sy - h / 2, sx + w / 2, sy + h / 2)
    w = (len(text) * LABEL_CHAR_PX
         + (56.0 if kind in ("fuel", "hosp") else 26.0)) * scale
    h = LABEL_H_PX * scale
    return (sx - w / 2, sy - h / 2, sx + w / 2, sy + h / 2)


def _overlap(a, b, pad=6.0):
    return (a[0] < b[2] + pad and b[0] < a[2] + pad
            and a[1] < b[3] + pad and b[1] < a[3] + pad)


def _to_screen(pe, pn, e, n, sin_h, cos_h, zoom):
    x = ((pe - e) * cos_h - (pn - n) * sin_h) * zoom
    d = ((pe - e) * sin_h + (pn - n) * cos_h) * zoom
    if d <= D_NEAR or d >= D_FAR:
        return None
    sx, sy = project(x, d)
    return sx, sy, d


def place_labels(roads, vis, pose, prev, skip_name=""):
    """Choose the labels for this pose.

    ``vis`` is ``RoadMap.visible()``'s second result, ``prev`` the previous
    result (anchors are kept while they stay usable). Returns
    ``[{key, text, kind, e, n}]`` — ``kind`` is "road", "ref" (a route
    number), "city"/"town"/"hood", "fuel"/"hosp" or one of ICON_KINDS; ``e, n`` is the anchor in
    world metres."""
    e, n, zoom = pose.e, pose.n, pose.zoom
    h = math.radians(pose.hdg)
    sin_h, cos_h = math.sin(h), math.cos(h)
    x0, y0, x1, y1 = LABEL_AREA
    cands = []          # (priority, key, text, kind, [(score, e, n)])

    for p in roads.places_near(e, n, 2500.0 / zoom):
        kind = p["k"]
        r = PLACE_R.get(kind, 0.0) / zoom
        pe, pn = p["p"]
        if abs(pe - e) >= r or abs(pn - n) >= r or kind not in LABEL_KINDS:
            continue
        if kind in ICON_KINDS:
            # nearest first; the place is its own key (names repeat)
            cands.append((6, "i:%s:%.0f:%.0f" % (kind, pe, pn), "", kind,
                          [(math.hypot(pe - e, pn - n), pe, pn)]))
        elif p["n"]:
            cands.append((PLACE_PRI[kind], "p:" + kind + p["n"], p["n"], kind,
                          [(0.0, pe, pn)]))

    by_name = {}
    for i, chunks in vis:
        cls = roads.cls[i]
        if cls > 2:
            continue
        ref = roads.ref(i)
        text = ref if (ref and cls == 0) else roads.label(i)
        if not text or text == skip_name:
            continue
        if ("ref" if text == ref else "road") not in LABEL_KINDS:
            continue
        slot = by_name.setdefault(text, [cls, "ref" if text == ref else "road", []])
        slot[0] = min(slot[0], cls)
        for chunk in chunks:
            # the best spot on a road is where it comes nearest the line
            # ahead of the car: the crossing itself for a cross street
            for (xa, da), (xb, db) in zip(chunk, chunk[1:]):
                for t in (0.5,) if abs(xb - xa) + abs(db - da) < 60 else (0.25, 0.5, 0.75):
                    x, d = xa + (xb - xa) * t, da + (db - da) * t
                    if d < 12.0 or d > 330.0:
                        continue
                    score = abs(x) + 0.35 * d
                    # back to world metres (undo zoom and rotation)
                    wx, wd = x / zoom, d / zoom
                    slot[2].append((score, e + wx * cos_h + wd * sin_h,
                                    n - wx * sin_h + wd * cos_h))
    for text, (cls, kind, spots) in by_name.items():
        if spots:
            spots.sort()
            cands.append((2 + cls, "r:" + text, text, kind, spots[:6]))

    keep = {lab["key"]: lab for lab in prev}
    # labels already up go first (stability), then by importance
    cands.sort(key=lambda c: (c[1] not in keep, c[0], c[4][0][0]))
    out, rects = [], list(LABEL_KEEPOUT)
    named = icons = 0
    for _pri, key, text, kind, spots in cands:
        is_icon = kind in ICON_KINDS
        if (icons >= ICON_MAX) if is_icon else (named >= LABEL_MAX):
            continue
        old = keep.get(key)
        tries = ([(0.0, old["e"], old["n"])] if old else []) + spots
        for _score, pe, pn in tries:
            s = _to_screen(pe, pn, e, n, sin_h, cos_h, zoom)
            if s is None:
                continue
            sx, sy, d = s
            if not (x0 <= sx <= x1 and y0 <= sy <= y1):
                continue
            rect = _label_rect(sx, sy, text, kind, label_scale(d))
            if rect[0] < 8.0 or rect[2] > WINDOW_WIDTH - 8.0:
                continue                # would hang over the screen edge
            if any(_overlap(rect, r) for r in rects):
                continue
            rects.append(rect)
            out.append({"key": key, "text": text, "kind": kind,
                        "e": pe, "n": pn})
            if is_icon:
                icons += 1
            else:
                named += 1
            break
    return out


def _seg_dist2(px, py, a, b):
    """Squared distance from point (px, py) to segment a-b."""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    seg2 = dx * dx + dy * dy
    t = 0.0 if seg2 == 0.0 else max(
        0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    ex, ey = ax + t * dx - px, ay + t * dy - py
    return ex * ex + ey * ey


def clip_depth(local, d_near, d_far):
    """Split a car-frame polyline into chunks inside d in [d_near, d_far].

    Per-segment 1-D Liang-Barsky on the depth axis, so a single long segment
    spanning the whole visible band (both ends outside) still draws.
    """
    chunks, cur = [], []

    def close():
        if len(cur) >= 2:
            chunks.append(list(cur))
        cur.clear()

    for (x0, d0), (x1, d1) in zip(local, local[1:]):
        dd = d1 - d0
        if dd == 0.0:
            if d_near <= d0 <= d_far:
                if not cur:
                    cur.append((x0, d0))
                cur.append((x1, d1))
            else:
                close()
            continue
        a = max(0.0, ((d_near if dd > 0 else d_far) - d0) / dd)
        b = min(1.0, ((d_far if dd > 0 else d_near) - d0) / dd)
        if a >= b:          # segment entirely outside the band
            close()
            continue
        if a > 0.0:         # enters the band mid-segment: new chunk
            close()
            cur.append((x0 + (x1 - x0) * a, d0 + dd * a))
        elif not cur:
            cur.append((x0, d0))
        cur.append((x0 + (x1 - x0) * b, d0 + dd * b))
        if b < 1.0:         # leaves the band mid-segment
            close()
    close()
    return chunks


def ribbon_frame(chunk):
    """Project a clipped car-frame chunk and work out its ribbon's spine.

    Returns ``[(x, y, nx, ny), ...]`` in item pixels (QML y-down): the
    centre-line point and the mitred normal for a ribbon of half-width 1 px
    at the car (the normal already carries the perspective taper), or
    ``None`` when the chunk collapses to less than two points. A ribbon of
    half-width ``hw`` is then ``(x ± nx*hw, y ± ny*hw)`` — worked out once
    per chunk and reused by every glow/core pass.
    """
    pts = []
    lx = ly = -1e9
    for x, d in chunk:
        s = DEPTH / (d + DEPTH)
        sx = CX + x * PPM * s
        sy = WINDOW_HEIGHT - CAR_Y - RISE * d / (d + DEPTH)
        if abs(sx - lx) + abs(sy - ly) < 0.5:   # sub-pixel step: drop
            continue
        pts.append((sx, sy, s))
        lx, ly = sx, sy
    m = len(pts)
    if m < 2:
        return None
    out = []
    for i in range(m):
        x, y, s = pts[i]
        if i == 0:
            tx, ty = pts[1][0] - x, pts[1][1] - y
            tl = math.hypot(tx, ty) or 1.0
            tx, ty, k = tx / tl, ty / tl, s
        elif i == m - 1:
            tx, ty = x - pts[i - 1][0], y - pts[i - 1][1]
            tl = math.hypot(tx, ty) or 1.0
            tx, ty, k = tx / tl, ty / tl, s
        else:
            ax, ay = x - pts[i - 1][0], y - pts[i - 1][1]
            bx, by = pts[i + 1][0] - x, pts[i + 1][1] - y
            al = math.hypot(ax, ay) or 1.0
            bl = math.hypot(bx, by) or 1.0
            tx, ty = ax / al + bx / bl, ay / al + by / bl
            tl = math.hypot(tx, ty)
            if tl < 1e-6:                 # 180° reversal: fall back
                tx, ty, k = ax / al, ay / al, s
            else:
                # miter length 1/cos(half-angle) = 2/|t1+t2|, capped
                tx, ty, k = tx / tl, ty / tl, s * min(MITER_MAX, 2.0 / tl)
        out.append((x, y, -ty * k, tx * k))
    return out


def strip_extend(out, frame, hw):
    """Append one ribbon (``ribbon_frame`` result) of half-width ``hw`` to a
    flat ``[x0, y0, x1, y1, ...]`` triangle-strip vertex list, stitched to
    the ribbon before it with two degenerate vertices."""
    if out:
        x, y, nx, ny = frame[0]
        out += (out[-2], out[-1], x + nx * hw, y + ny * hw)
    for x, y, nx, ny in frame:
        dx, dy = nx * hw, ny * hw
        out += (x + dx, y + dy, x - dx, y - dy)


def _bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _bbox_dist2(bb, x, y):
    dx = max(bb[0] - x, 0, x - bb[2])
    dy = max(bb[1] - y, 0, y - bb[3])
    return dx * dx + dy * dy
