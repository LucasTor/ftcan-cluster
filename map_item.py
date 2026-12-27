"""Perspective street-map scene-graph item.

Everything that decides what the map shows comes from ``map_geometry``; this
item only turns it into scene-graph nodes:

  * the **ground** (forest, green, water, buildings): static triangles per
    500 m cell, uploaded once when a cell comes near and drawn by the GPU
    through one perspective matrix — Python touches no ground vertex per
    frame;
  * the **roads**: every visible ribbon restitched each frame into one
    triangle strip per colour (2 glow layers x 3 glowing classes + 5 core
    classes = 11 nodes), because their width is in screen pixels;
  * the **labels**: a pool of QML ``MapLabel`` children that this item moves
    every frame and re-chooses a few times a second.

The pose comes from the bridge's ``Navigator`` and is advanced once per
display frame by ``frame()`` (called from a QML FrameAnimation), so the map
moves at the display rate between GPS fixes; a frame in which nothing moved
repaints nothing. Fog, the car marker and the HUD are MapLayout.qml's.

Coordinates: the shared pipeline works in a y-up design space (y up from the
bottom of the 1920x720 window); this item flips to QML's y-down at the last
step.
"""

import array
import ctypes
import math
import time

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtGui import QColor, QMatrix4x4
from PySide6.QtQuick import (QQuickItem, QSGFlatColorMaterial, QSGGeometry,
                             QSGGeometryNode, QSGNode, QSGTransformNode)

from map_geometry import (GLOW_CLASSES, GLOW_LAYERS, GLOW_STYLE, GROUND_CELL,
                          GROUND_R, GROUND_STYLE, OUTLINE_STYLE,
                          ROAD_PAINT_ORDER,
                          ROAD_STYLE, VIEW_AHEAD, GroundData, Navigator, Pose,
                          RoadMap, ground_matrix, label_scale, place_labels,
                          project, ribbon_frame, strip_extend)

POINT_2D = QSGGeometry.defaultAttributes_Point2D()

LABEL_EVERY_S = 0.35    # how often the label set is chosen again
CELLS_PER_FRAME = 2     # ground cells uploaded per frame at most (no hitch)
GROUND_ANCHOR_M = 4000.0  # re-centre the ground's local frame this often
SLOW_MS = 8.0           # average cost per frame (pose + geometry) above this:
                        # draw every other frame
POSE_EPS = (0.02, 0.02) # metres / degrees of change worth a repaint


class MapItem(QQuickItem):
    """The map. ``source`` is the bridge (its ``nav`` is the pose); ``dim``
    carries the Theme's night-dim factor (these colours never pass through
    QML)."""

    sourceChanged = Signal()
    dimChanged = Signal()
    headingChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.visibleChanged.connect(self._on_visible_changed)
        self.setFlag(QQuickItem.ItemHasContents, True)

        self._source = None
        self._nav = None
        self._roads = None
        self._ground = None         # opened at the first paint: the map is
                                    # not the boot layout, and reading the
                                    # file's table has no place before the
                                    # first frame
        self._pose = Pose()
        self._shown = None          # (e, n, hdg, zoom) last sent to the GPU
        self._frames = [[], [], [], [], []]   # ribbon spines per class
        self._vis = []
        self._dim = 0.0
        self._heading = 0.0
        self._perf_acc, self._perf_n = 0.0, 0
        self._slow = False
        self._odd = False

        # (class, colour, half-width) per road node, paint order: wide glow
        # minor->major, tight glow minor->major, cores minor->major
        self._passes = []
        for lw_k, la_k in GLOW_LAYERS:
            for cls in GLOW_CLASSES:
                color, wk = GLOW_STYLE[cls]
                self._passes.append(
                    (cls, (color[0], color[1], color[2], color[3] * la_k),
                     ROAD_STYLE[cls][1] * wk * lw_k))
        for cls in ROAD_PAINT_ORDER:
            self._passes.append((cls, ROAD_STYLE[cls][0], ROAD_STYLE[cls][1]))

        # scene-graph refs — shiboken must not free any of these
        self._nodes = None          # road [(node, geom, mat)]
        self._ground_root = None    # QSGTransformNode: world -> screen
        self._cells = {}            # (cx, cy) -> (transform node, [refs])
        self._cells_at = None       # where the cell set was last worked out
        self._wanted = []
        self._anchor = (0.0, 0.0)
        self._ground_mats = {}      # layer name -> material (shared)

        self._labels = []           # place_labels() result
        self._label_at = -1e9
        self._slots = None          # [[item, key or None]]

    # --- QML-facing properties ---

    def _get_source(self):
        return self._source

    def _set_source(self, obj):
        self._source = obj
        nav = getattr(obj, "nav", None)
        if nav is None:             # standalone use: an empty navigator
            nav = Navigator(RoadMap())
        self._nav = nav
        self._roads = nav.roads
        self.sourceChanged.emit()

    source = Property(QObject, _get_source, _set_source, notify=sourceChanged)

    def _get_dim(self):
        return self._dim

    def _set_dim(self, v):
        if v != self._dim:
            self._dim = float(v)
            self.dimChanged.emit()
            if self.isVisible():
                self.update()

    dim = Property(float, _get_dim, _set_dim, notify=dimChanged)

    # the heading the map is drawn at (smoothed), for the compass
    heading = Property(float, lambda s: s._heading, notify=headingChanged)

    # The item must not dirty itself while hidden: the carousel slot's
    # visible:false does NOT stop updatePaintNode on a dirtied item (found
    # 2026-08-11). frame() only runs while shown (the FrameAnimation is
    # gated on visibility); what accumulated while hidden is painted the
    # moment the item comes back.
    def _on_visible_changed(self):
        # visibleChanged reports EFFECTIVE visibility (ancestor-aware).
        # (An itemChange() override would be the C++ way, but PySide6
        # never dispatches it to Python — verified on 6.7.3 and 6.11.)
        if self.isVisible():
            self._shown = None
            self.frame()

    # --- per display frame ---

    @Slot()
    def frame(self):
        """Advance the pose to now; repaint if it moved."""
        nav = self._nav
        if nav is None or not self.isVisible():
            return
        if self._slow:              # the Pi can't keep up: every other frame
            self._odd = not self._odd
            if self._odd:
                return
        t0 = time.perf_counter()
        now = time.monotonic()
        p = nav.advance(now)
        cur = (p.e, p.n, p.hdg, p.zoom)
        last = self._shown
        if last is not None and abs(cur[0] - last[0]) < POSE_EPS[0] \
                and abs(cur[1] - last[1]) < POSE_EPS[0] \
                and abs(cur[2] - last[2]) < POSE_EPS[1] \
                and abs(cur[3] - last[3]) < 0.0005:
            if self._wanted or now - self._label_at >= LABEL_EVERY_S * 3:
                self._place_labels(now)     # fades / uploads still pending
                if self._wanted:
                    self.update()
            return
        self._shown = cur
        pose = self._pose
        pose.e, pose.n, pose.hdg, pose.zoom = cur
        by_class, self._vis = self._roads.visible(*cur)
        self._frames = [[f for f in map(ribbon_frame, chunks) if f]
                        for chunks in by_class]
        if abs(cur[2] - self._heading) >= 0.5:
            self._heading = cur[2]
            self.headingChanged.emit()
        if now - self._label_at >= LABEL_EVERY_S:
            self._place_labels(now)
        self._move_labels()
        self._perf_acc += time.perf_counter() - t0
        self.update()

    # --- labels ---

    def _pool(self):
        if self._slots is None:
            items = [c for c in self.childItems()
                     if c.objectName() == "mapLabel"]
            if not items:
                return []
            self._slots = [[item, None] for item in items]
        return self._slots

    def _place_labels(self, now):
        self._label_at = now
        slots = self._pool()
        if not slots:
            return
        street = self._nav.street
        self._labels = place_labels(self._roads, self._vis, self._pose,
                                    self._labels, skip_name=street)
        want = {lab["key"]: lab for lab in self._labels}
        for slot in slots:
            if slot[1] is not None and slot[1] not in want:
                slot[0].setProperty("shown", False)
                slot[1] = None
        have = {slot[1] for slot in slots}
        for key, lab in want.items():
            if key in have:
                continue
            for slot in slots:      # a free slot that has finished fading
                if slot[1] is None and slot[0].opacity() < 0.02:
                    slot[1] = key
                    slot[0].setProperty("text", lab["text"])
                    slot[0].setProperty("kind", lab["kind"])
                    slot[0].setProperty("shown", True)
                    break
        self._move_labels()

    def _move_labels(self):
        slots = self._slots
        if not slots:
            return
        pose = self._pose
        h = math.radians(pose.hdg)
        sin_h, cos_h = math.sin(h), math.cos(h)
        by_key = {lab["key"]: lab for lab in self._labels}
        for item, key in slots:
            lab = by_key.get(key)
            if lab is None:
                continue
            de, dn = lab["e"] - pose.e, lab["n"] - pose.n
            x = (de * cos_h - dn * sin_h) * pose.zoom
            d = (de * sin_h + dn * cos_h) * pose.zoom
            if d < -30.0:
                item.setProperty("shown", False)
                continue
            sx, sy = project(x, d)
            item.setX(sx)
            item.setY(sy)
            item.setScale(label_scale(d))

    # --- scene-graph build ---

    def updatePaintNode(self, root, _data):
        t0 = time.perf_counter()
        if root is None:
            root = QSGNode()
            self._ground_root = QSGTransformNode()
            root.appendChildNode(self._ground_root)
            self._cells = {}
            self._cells_at = None
            self._nodes = []
            for _cls, color, _hw in self._passes:
                node = QSGGeometryNode()
                geom = QSGGeometry(POINT_2D, 0)
                geom.setDrawingMode(QSGGeometry.DrawTriangleStrip)
                node.setGeometry(geom)
                mat = QSGFlatColorMaterial()
                mat.setColor(QColor.fromRgbF(*color))
                node.setMaterial(mat)
                root.appendChildNode(node)
                self._nodes.append((node, geom, mat))
            self._ground_mats = {}
            for name in GROUND_STYLE:
                self._ground_mats[name] = QSGFlatColorMaterial()
            self._outline_mat = QSGFlatColorMaterial()
            self._root = root
            self._dim_done = None

        # palette night dim (see Theme.d): scale material colours in place
        if self._dim_done != self._dim:
            self._dim_done = self._dim
            k = 1.0 - self._dim * 0.55
            for (node, _geom, mat), (_cls, color, _hw) in zip(self._nodes,
                                                              self._passes):
                mat.setColor(QColor.fromRgbF(color[0] * k, color[1] * k,
                                             color[2] * k, color[3]))
                node.markDirty(QSGNode.DirtyMaterial)
            for name, mat in self._ground_mats.items():
                r, g, b = GROUND_STYLE[name]
                mat.setColor(QColor.fromRgbF(r * k, g * k, b * k, 1.0))
            r, g, b, a = OUTLINE_STYLE
            self._outline_mat.setColor(QColor.fromRgbF(r * k, g * k, b * k, a))
            for _tn, refs in self._cells.values():
                for node, _geom in refs:
                    node.markDirty(QSGNode.DirtyMaterial)

        pose = self._pose
        self._update_ground(pose)

        frames = self._frames
        for (node, geom, _mat), (cls, _color, hw) in zip(self._nodes, self._passes):
            verts = []
            for fr in frames[cls]:
                strip_extend(verts, fr, hw)
            count = len(verts) // 2
            geom.allocate(count)
            if count:
                buf = array.array("f", verts)
                ctypes.memmove(int(geom.vertexData()), buf.buffer_info()[0],
                               count * 8)
            node.markDirty(QSGNode.DirtyGeometry)

        # rolling redraw-cost log ([map] in the journal)
        self._perf_acc += time.perf_counter() - t0
        self._perf_n += 1
        if self._perf_n >= 600:
            avg = 1000 * self._perf_acc / self._perf_n
            slow = avg > (SLOW_MS * 0.6 if self._slow else SLOW_MS)
            print(f"[map] redraw avg {avg:.1f}ms over {self._perf_n} frames, "
                  f"{len(self._cells)} ground cells"
                  + (", drawing every other frame" if slow else ""), flush=True)
            self._slow = slow
            self._perf_acc, self._perf_n = 0.0, 0
        return root

    def _update_ground(self, pose):
        """Keep the ground cells around the view loaded, and point the one
        matrix they all hang under at the current pose."""
        ground = self._ground
        if ground is None:
            ground = self._ground = GroundData()
        if ground.layers:
            h = math.radians(pose.hdg)
            ahead = VIEW_AHEAD / pose.zoom
            ce = pose.e + ahead * math.sin(h)
            cn = pose.n + ahead * math.cos(h)
            at = self._cells_at
            if at is None or abs(ce - at[0]) + abs(cn - at[1]) > 60.0 \
                    or abs(pose.zoom - at[2]) > 0.03:
                self._cells_at = (ce, cn, pose.zoom)
                r = GROUND_R / pose.zoom
                want = ground.cells_near(ce, cn, r)
                keep = set(ground.cells_near(ce, cn, r + GROUND_CELL))
                for cell in [c for c in self._cells if c not in keep]:
                    tn, _refs = self._cells.pop(cell)
                    self._ground_root.removeChildNode(tn)
                # nearest first
                self._wanted = sorted(
                    (c for c in want if c not in self._cells),
                    key=lambda c: abs((c[0] + .5) * GROUND_CELL - pose.e)
                    + abs((c[1] + .5) * GROUND_CELL - pose.n))
                ax, ay = self._anchor
                if abs(pose.e - ax) + abs(pose.n - ay) > GROUND_ANCHOR_M:
                    self._anchor = (round(pose.e / GROUND_CELL) * GROUND_CELL,
                                    round(pose.n / GROUND_CELL) * GROUND_CELL)
                    for cell, (tn, _refs) in self._cells.items():
                        tn.setMatrix(self._cell_matrix(cell))
            for cell in self._wanted[:CELLS_PER_FRAME]:
                self._load_cell(cell)
            del self._wanted[:CELLS_PER_FRAME]
        m = ground_matrix(pose.e, pose.n, pose.hdg, pose.zoom, *self._anchor)
        self._ground_root.setMatrix(QMatrix4x4(*m))

    def _cell_matrix(self, cell):
        m = QMatrix4x4()
        m.translate(cell[0] * GROUND_CELL - self._anchor[0],
                    cell[1] * GROUND_CELL - self._anchor[1])
        return m

    def _load_cell(self, cell):
        tn = QSGTransformNode()
        tn.setMatrix(self._cell_matrix(cell))
        refs = []

        def add(mat, vb, ib, mode):
            # (16-bit indices are QSGGeometry's default index type)
            geom = QSGGeometry(POINT_2D, len(vb) // 8, len(ib) // 2)
            geom.setDrawingMode(mode)
            ctypes.memmove(int(geom.vertexData()), vb, len(vb))
            ctypes.memmove(int(geom.indexData()), ib, len(ib))
            node = QSGGeometryNode()
            node.setGeometry(geom)
            node.setMaterial(mat)
            tn.appendChildNode(node)
            refs.append((node, geom))
            return geom

        outlines = []
        for name, vb, ib, lb in self._ground.read(cell):
            mat = self._ground_mats.get(name)
            if mat is None or not vb or not ib:
                continue
            add(mat, vb, ib, QSGGeometry.DrawTriangles)
            if lb:
                outlines.append((vb, lb))
        for vb, lb in outlines:     # over every fill of the cell
            add(self._outline_mat, vb, lb,
                QSGGeometry.DrawLines).setLineWidth(1.0)
        self._cells[cell] = (tn, refs)
        self._ground_root.appendChildNode(tn)
