#!/usr/bin/env python3
"""Bake the map layout's offline data from Overture Maps.

Writes two binary files next to the app (the Pi has no internet; the app reads
them by area as the car moves, so their size costs no start-up time):

  map_roads.bin   roads (class, surface, name, route number), place labels
  map_ground.bin  the ground under them, triangulated: forest, green areas,
                  water, building footprints

Source: Overture Maps (https://overturemaps.org), a public release on S3 —
roads/water/land come from OpenStreetMap (ODbL), buildings from OSM plus the
open Microsoft/Google footprint sets, places from Meta/Microsoft (CDLA).

Needs (bake machine only, never the Pi):  pip install pyarrow shapely mapbox_earcut
Usage:  python3 tools/bake_map.py [--cache DIR] [--radius 50000] [--release R]
The download (about 110 MB for 100x100 km) is kept in the cache folder; a
second run with the same cache needs no network. Behind a proxy pyarrow reads
HTTPS_PROXY itself only when told: set BAKE_S3_PROXY=http://host:port.
"""

import argparse
import array
import json
import math
import os
import struct
import sys
import time
from collections import Counter, defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIGIN = (-28.970008, -51.071114)     # São Marcos - RS; the app's map origin
M_LAT = 111132.95
M_LON = 111319.49 * math.cos(math.radians(ORIGIN[0]))

ROAD_CELL = 1000.0      # must match map_geometry.CELL
GROUND_CELL = 500.0     # must match map_geometry.GROUND_CELL

# road class: 0 highway, 1 main street, 2 street, 3 service/track
ROAD_CLASS = {
    "motorway": 0, "trunk": 0, "primary": 0,
    "secondary": 1, "tertiary": 1,
    "residential": 2, "unclassified": 2, "living_street": 2,
    "service": 3, "track": 3, "unknown": 3,
}
UNPAVED = {"unpaved", "dirt", "gravel", "ground", "sand", "grass", "earth",
           "compacted", "fine_gravel", "mud"}
SIMPLIFY_M = (1.2, 1.2, 1.5, 2.0)     # per class
STUB_M = 30.0           # unnamed dead-end street stubs this short -> service

# ground layers, in paint order
L_FOREST, L_GREEN, L_WATER, L_BUILDING = 0, 1, 2, 3
LAYERS = ["forest", "green", "water", "building"]
GREEN_USE = {"park", "grass", "pitch", "garden", "meadow", "playground",
             "cemetery", "grave_yard", "recreation_ground", "golf_course",
             "village_green", "stadium", "track"}
WATER_HALF_M = {"river": 9.0, "canal": 4.0, "stream": 1.6, "drain": 1.0,
                "ditch": 1.0}


def to_en(lon, lat):
    return (lon - ORIGIN[1]) * M_LON, (lat - ORIGIN[0]) * M_LAT


# ---------------------------------------------------------------- download

THEMES = {
    "segment": ("theme=transportation/type=segment",
                ["geometry", "subtype", "class", "names", "road_surface",
                 "subclass", "routes"]),
    "water": ("theme=base/type=water", ["geometry", "subtype", "class"]),
    "land_use": ("theme=base/type=land_use", ["geometry", "subtype", "class"]),
    "land_cover": ("theme=base/type=land_cover", ["geometry", "subtype"]),
    "land": ("theme=base/type=land", ["geometry", "subtype", "class"]),
    "place": ("theme=places/type=place",
              ["geometry", "names", "basic_category", "confidence"]),
    "division": ("theme=divisions/type=division",
                 ["geometry", "names", "subtype", "population"]),
    "building": ("theme=buildings/type=building", ["geometry"]),
}


def fetch(cache, release, radius):
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.fs as pafs
    import pyarrow.parquet as pq

    os.makedirs(cache, exist_ok=True)
    r = radius + 500
    w, e = ORIGIN[1] - r / M_LON, ORIGIN[1] + r / M_LON
    s, n = ORIGIN[0] - r / M_LAT, ORIGIN[0] + r / M_LAT
    s3 = None
    for key, (prefix, cols) in THEMES.items():
        path = os.path.join(cache, key + ".parquet")
        if os.path.exists(path):
            continue
        if s3 is None:
            kw = {}
            if os.environ.get("BAKE_S3_PROXY"):
                kw["proxy_options"] = os.environ["BAKE_S3_PROXY"]
            s3 = pafs.S3FileSystem(anonymous=True, region="us-west-2", **kw)
        t = time.time()
        d = ds.dataset(f"overturemaps-us-west-2/release/{release}/{prefix}/",
                       filesystem=s3, format="parquet")
        flt = ((pc.field("bbox", "xmin") < e) & (pc.field("bbox", "xmax") > w)
               & (pc.field("bbox", "ymin") < n) & (pc.field("bbox", "ymax") > s))
        tb = d.to_table(filter=flt,
                        columns=[c for c in cols if c in d.schema.names])
        pq.write_table(tb, path)
        print(f"  fetched {key}: {tb.num_rows} rows in {time.time() - t:.0f}s")


def rows(cache, key):
    import pyarrow.parquet as pq
    return pq.read_table(os.path.join(cache, key + ".parquet")).to_pylist()


# ------------------------------------------------------------------- roads

def simplify(pts, tol, keep):
    """Douglas-Peucker; vertices in ``keep`` (junctions) are never dropped."""
    out = [pts[0]]
    start = 0
    for i in range(1, len(pts)):
        if i == len(pts) - 1 or pts[i] in keep:
            out.extend(_dp(pts[start:i + 1], tol)[1:])
            start = i
    return out


def _dp(pts, tol):
    if len(pts) < 3:
        return list(pts)
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        dx, dy = pts[b][0] - ax, pts[b][1] - ay
        seg2 = dx * dx + dy * dy
        dmax, imax = 0.0, -1
        for i in range(a + 1, b):
            px, py = pts[i]
            if seg2 == 0.0:
                d = math.hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
                d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if d > dmax:
                dmax, imax = d, i
        if dmax > tol:
            keep[imax] = True
            stack.append((a, imax))
            stack.append((imax, b))
    return [p for p, k in zip(pts, keep) if k]


def bake_roads(cache, radius):
    import shapely

    box = shapely.box(-radius, -radius, radius, radius)
    segs = []       # (key, pts)   key = (cls, name, ref, unpaved)
    for x in rows(cache, "segment"):
        if x["subtype"] != "road" or x["class"] not in ROAD_CLASS:
            continue
        if x.get("subclass") in ("sidewalk", "crosswalk"):
            continue
        cls = ROAD_CLASS[x["class"]]
        name = ((x["names"] or {}).get("primary") or "").strip()
        ref = ""
        for r in x["routes"] or []:
            if r.get("ref"):
                ref = r["ref"].strip()
                break
        surf = Counter()
        for s in x["road_surface"] or []:
            b = s.get("between") or [0.0, 1.0]
            surf[s["value"] in UNPAVED] += (b[1] - b[0]) if b else 1.0
        unpaved = surf[True] > surf[False]
        g = shapely.from_wkb(x["geometry"])
        g = shapely.transform(g, lambda c: [to_en(a, b) for a, b in c])
        if not box.contains(g):
            g = g.intersection(box)
        for part in getattr(g, "geoms", [g]):
            if part.geom_type != "LineString" or part.is_empty:
                continue
            pts = [(round(a, 1), round(b, 1)) for a, b in part.coords]
            pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
            if len(pts) >= 2:
                segs.append(((cls, name, ref, unpaved), pts))

    # junctions: vertices used by more than one segment, and all segment ends
    use = Counter()
    for _k, pts in segs:
        for p in set(pts):
            use[p] += 1
    junction = {p for p, c in use.items() if c > 1}

    # chain same-key segments end to end (straightest pair first at each
    # node): one long ribbon has clean mitred joints, where separate ribbons
    # would overlap and show a bright blob at every joint
    ends = defaultdict(list)            # (node, key) -> [(seg, at_start)]
    for i, (k, pts) in enumerate(segs):
        ends[(pts[0], k)].append((i, True))
        ends[(pts[-1], k)].append((i, False))
    link = {}                           # (seg, at_start) -> (seg, at_start)

    def out_dir(i, at_start):
        pts = segs[i][1]
        a, b = (pts[0], pts[1]) if at_start else (pts[-1], pts[-2])
        d = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
        return (b[0] - a[0]) / d, (b[1] - a[1]) / d

    for (_node, _k), lst in ends.items():
        if len(lst) < 2:
            continue
        pairs = []
        for a in range(len(lst)):
            for b in range(a + 1, len(lst)):
                if lst[a][0] == lst[b][0]:
                    continue
                da, db = out_dir(*lst[a]), out_dir(*lst[b])
                pairs.append((da[0] * db[0] + da[1] * db[1], lst[a], lst[b]))
        pairs.sort()                    # most opposite = straightest first
        for dot, a, b in pairs:
            if dot > -0.5:              # more than 60° of deflection: no
                break
            if a not in link and b not in link:
                link[a], link[b] = b, a

    roads = []
    done = [False] * len(segs)
    for i in range(len(segs)):
        if done[i]:
            continue
        # walk back to a chain end (or all the way round a loop)
        cur, at_start = i, True
        while (cur, at_start) in link:
            nxt, n_start = link[(cur, at_start)]
            cur, at_start = nxt, not n_start
            if cur == i:
                break
        # cur's `at_start` end is the chain's free end: walk forward
        pts = []
        while not done[cur]:
            done[cur] = True
            p = segs[cur][1] if at_start else segs[cur][1][::-1]
            pts.extend(p if not pts else p[1:])
            far = (cur, not at_start)
            if far not in link:
                break
            cur, n_start = link[far]
            at_start = n_start
        key = segs[i][0]
        roads.append([key, pts])

    # short unnamed dead-end street stubs are half-mapped entrances
    for r in roads:
        (cls, name, ref, unp), pts = r
        if cls == 2 and not name and not ref:
            length = sum(math.hypot(b[0] - a[0], b[1] - a[1])
                         for a, b in zip(pts, pts[1:]))
            if length < STUB_M and (use[pts[0]] == 1 or use[pts[-1]] == 1):
                r[0] = (3, name, ref, unp)
    for r in roads:
        r[1] = simplify(r[1], SIMPLIFY_M[r[0][0]], junction)
    roads.sort(key=lambda r: -r[0][0])          # minor first = paint order
    return roads


# Overture "basic_category" -> the marker kind on the map. The categories are
# loose (a speech therapist is filed under "hospital", a wine shop under
# "food_and_beverage_store"), so two of them also go by the name.
POI_CATEGORY = {
    "gas_station": "fuel", "fueling_station": "fuel",
    "automotive_service": "repair",
    "restaurant": "food", "casual_eatery": "food",
    "fast_food_restaurant": "food",
    "pharmacy_and_drug_store": "pharm",
    "parking": "park",
}
POI_BY_NAME = {
    "hospital": ("hosp", ("hospital", "pronto", "upa ")),
    "emergency_department": ("hosp", ("",)),
    "food_and_beverage_store": ("market", ("mercado", "atacad", "mercearia")),
    "market": ("market", ("",)),
}
POI_MERGE_M = {"fuel": 60, "hosp": 150, "repair": 40, "food": 40,
               "market": 40, "pharm": 40, "park": 40}


def poi_kind(category, name):
    kind = POI_CATEGORY.get(category)
    if kind:
        return kind
    kind, words = POI_BY_NAME.get(category, (None, ()))
    low = name.lower() + " "
    return kind if any(w in low for w in words) else None


def bake_places(cache, radius):
    import shapely

    out = []
    seen = []
    order = {"locality": 0, "neighborhood": 1, "macrohood": 1}
    div = [x for x in rows(cache, "division") if x["subtype"] in order
           and (x["names"] or {}).get("primary")]
    div.sort(key=lambda x: (order[x["subtype"]], -(x.get("population") or 0)))
    for x in div:
        g = shapely.from_wkb(x["geometry"])
        e, n = to_en(g.x, g.y)
        if abs(e) > radius or abs(n) > radius:
            continue
        name = x["names"]["primary"].strip()
        if any(nm == name and math.hypot(e - a, n - b) < 1500
               for nm, a, b in seen):
            continue
        seen.append((name, e, n))
        kind = "town" if x["subtype"] == "locality" else "hood"
        big = (x.get("population") or 0) >= 5000
        out.append({"k": "city" if kind == "town" and big else kind,
                    "n": name, "p": [round(e, 1), round(n, 1)]})
    seen_poi = defaultdict(list)
    for x in rows(cache, "place"):
        if (x.get("confidence") or 0) < 0.75:
            continue
        name = ((x["names"] or {}).get("primary") or "").strip()
        kind = poi_kind(x.get("basic_category"), name)
        if not kind:
            continue
        g = shapely.from_wkb(x["geometry"])
        e, n = to_en(g.x, g.y)
        if abs(e) > radius or abs(n) > radius:
            continue
        # the same place listed twice (and, for the unnamed-on-screen kinds,
        # two of a kind next door: one marker says it)
        if any(math.hypot(e - a, n - b) < POI_MERGE_M[kind]
               for a, b in seen_poi[kind]):
            continue
        seen_poi[kind].append((e, n))
        out.append({"k": kind, "n": name, "p": [round(e, 1), round(n, 1)]})
    return out


def write_roads(path, roads, places, radius, release, route):
    names, name_ix = [], {}

    def nidx(s):
        if not s:
            return -1
        if s not in name_ix:
            name_ix[s] = len(names)
            names.append(s)
        return name_ix[s]

    meta = bytearray()
    bbox = array.array("f")
    pts = array.array("f")
    cells = defaultdict(list)
    for i, ((cls, name, ref, unp), p) in enumerate(roads):
        if len(p) > 65535:
            raise SystemExit("a road chain with more than 65535 points")
        meta += struct.pack("<BBHIii", cls, 1 if unp else 0, len(p),
                            len(pts) // 2, nidx(name), nidx(ref))
        xs = [q[0] for q in p]
        ys = [q[1] for q in p]
        bb = (min(xs), min(ys), max(xs), max(ys))
        bbox.extend(bb)
        for q in p:
            pts.extend(q)
        for cx in range(int(bb[0] // ROAD_CELL), int(bb[2] // ROAD_CELL) + 1):
            for cy in range(int(bb[1] // ROAD_CELL), int(bb[3] // ROAD_CELL) + 1):
                cells[(cx, cy)].append(i)
    cellkeys = array.array("h")
    celloff = array.array("I", [0])
    cellidx = array.array("I")
    for (cx, cy), lst in sorted(cells.items()):
        cellkeys.extend((cx, cy))
        cellidx.extend(lst)
        celloff.append(len(cellidx))
    sections = [("meta", bytes(meta)), ("bbox", bbox.tobytes()),
                ("pts", pts.tobytes()), ("cellkeys", cellkeys.tobytes()),
                ("celloff", celloff.tobytes()), ("cellidx", cellidx.tobytes())]
    _write(path, b"FTROAD01", {
        "origin": list(ORIGIN), "radius": radius, "cell": ROAD_CELL,
        "generated": time.strftime("%Y-%m-%d") + " overture " + release,
        "source": "Overture Maps (OpenStreetMap contributors, ODbL; "
                  "places CDLA-Permissive-2.0)",
        "n_roads": len(roads), "names": names, "places": places,
        "route": route}, sections)
    return len(pts) // 2, len(names)


def _write(path, magic, header, sections):
    off = 0
    header["sections"] = {}
    for name, data in sections:
        header["sections"][name] = [off, len(data)]
        off += len(data)
    hj = json.dumps(header, ensure_ascii=False,
                    separators=(",", ":")).encode("utf-8")
    with open(path, "wb") as f:
        f.write(magic)
        f.write(struct.pack("<I", len(hj)))
        f.write(hj)
        for _name, data in sections:
            f.write(data)


# ------------------------------------------------------------------ ground

def bake_ground(cache, radius):
    """-> {(cx, cy, layer): (verts array('f'), idx array('H'))} chunks."""
    import mapbox_earcut as earcut
    import numpy as np
    import shapely

    box = shapely.box(-radius, -radius, radius, radius)

    def local(wkb):
        g = shapely.from_wkb(wkb)
        return shapely.transform(g, lambda c: np.column_stack(
            ((c[:, 0] - ORIGIN[1]) * M_LON, (c[:, 1] - ORIGIN[0]) * M_LAT)))

    layers = {L_FOREST: [], L_GREEN: [], L_WATER: [], L_BUILDING: []}
    for x in rows(cache, "land_cover"):
        if x["subtype"] == "forest":
            layers[L_FOREST].append(local(x["geometry"]))
    for x in rows(cache, "land"):
        g = local(x["geometry"])
        if g.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        if x["class"] in ("wood", "forest"):
            layers[L_FOREST].append(g)
        elif x["class"] in ("grass", "grassland"):
            layers[L_GREEN].append(g)
    for x in rows(cache, "land_use"):
        g = local(x["geometry"])
        if (x["class"] in GREEN_USE or x["subtype"] == "park") \
                and g.geom_type in ("Polygon", "MultiPolygon"):
            layers[L_GREEN].append(g)
    for x in rows(cache, "water"):
        g = local(x["geometry"])
        if g.geom_type in ("Polygon", "MultiPolygon"):
            if x["class"] != "swimming_pool":
                layers[L_WATER].append(g)
        elif g.geom_type in ("LineString", "MultiLineString"):
            half = WATER_HALF_M.get(x["class"])
            if half:
                layers[L_WATER].append(
                    g.simplify(1.0).buffer(half, quad_segs=2))
    for x in rows(cache, "building"):
        g = local(x["geometry"])
        if g.geom_type == "Polygon" and g.area >= 25.0:
            layers[L_BUILDING].append(g)

    tol = {L_FOREST: 4.0, L_GREEN: 1.5, L_WATER: 1.0, L_BUILDING: 0.6}
    chunks = {}
    for layer, geoms in layers.items():
        t = time.time()
        if layer != L_BUILDING:         # merge overlaps, drop slivers
            merged = shapely.union_all(
                [g if g.is_valid else g.buffer(0) for g in geoms])
            geoms = [g for g in getattr(merged, "geoms", [merged])
                     if g.area >= (400.0 if layer == L_FOREST else 20.0)]
        acc = defaultdict(list)     # cell -> [(verts Nx2, tris, outline)]
        whole = layer == L_BUILDING  # never cut: its outline is drawn
        for g in geoms:
            g = g.simplify(tol[layer])
            if g.is_empty or not g.is_valid:
                g = g.buffer(0)
                if g.is_empty:
                    continue
            if not box.contains(g):
                g = g.intersection(box)
            if g.is_empty:
                continue
            x0, y0, x1, y1 = g.bounds
            if whole:
                c = g.centroid
                cxs = [int(c.x // GROUND_CELL)]
                cys = [int(c.y // GROUND_CELL)]
            else:
                cxs = range(int(x0 // GROUND_CELL), int(x1 // GROUND_CELL) + 1)
                cys = range(int(y0 // GROUND_CELL), int(y1 // GROUND_CELL) + 1)
            single = len(cxs) == 1 and len(cys) == 1
            for cx in cxs:
                for cy in cys:
                    ox, oy = cx * GROUND_CELL, cy * GROUND_CELL
                    part = g if single else shapely.clip_by_rect(
                        g, ox, oy, ox + GROUND_CELL, oy + GROUND_CELL)
                    for poly in _polys(part):
                        ring = [np.asarray(poly.exterior.coords)[:-1]]
                        ring += [np.asarray(h.coords)[:-1]
                                 for h in poly.interiors]
                        if len(ring[0]) < 3:
                            continue
                        v = np.concatenate(ring)
                        ends = np.cumsum([len(r) for r in ring]).astype(np.uint32)
                        tri = earcut.triangulate_float64(v, ends)
                        if len(tri) == 0:
                            continue
                        edges = None
                        if whole:
                            edges, start = [], 0
                            for end in ends.tolist():
                                for k in range(start, end):
                                    edges += [k, k + 1 if k + 1 < end else start]
                                start = end
                        acc[(cx, cy)].append(
                            ((v - (ox, oy)).astype(np.float32), tri, edges))
        for cell, polys in acc.items():
            chunks[(cell[0], cell[1], layer)] = polys
        print(f"  {LAYERS[layer]}: {len(geoms)} shapes, {len(acc)} cells, "
              f"{sum(len(p[1]) for v in acc.values() for p in v) // 3} "
              f"triangles in {time.time() - t:.0f}s")
    return chunks


def _polys(g):
    if g is None or g.is_empty:
        return
    if g.geom_type == "Polygon":
        yield g
    elif hasattr(g, "geoms"):
        for p in g.geoms:
            yield from _polys(p)


def write_ground(path, chunks, radius, release):
    """One table entry per (cell, layer, <=65535-vertex piece): its
    vertices, its triangle indices and (buildings) its outline indices."""
    table = bytearray()
    verts = bytearray()
    idx = bytearray()
    lines = bytearray()
    n = 0

    def flush(cx, cy, layer, pv, pi, pl):
        nonlocal n
        if not pi:
            return
        table.extend(struct.pack(
            "<hhBxxxIIIIII", cx, cy, layer, len(verts) // 8, len(pv) // 2,
            len(idx) // 2, len(pi), len(lines) // 2, len(pl)))
        verts.extend(pv.tobytes())
        idx.extend(pi.tobytes())
        lines.extend(pl.tobytes())
        n += 1

    for (cx, cy, layer), polys in sorted(chunks.items()):
        pv, pi, pl = array.array("f"), array.array("H"), array.array("H")
        for v, tri, edges in polys:
            if len(pv) // 2 + len(v) > 65535:
                flush(cx, cy, layer, pv, pi, pl)
                pv, pi, pl = array.array("f"), array.array("H"), array.array("H")
            base = len(pv) // 2
            pv.extend(v.ravel().tolist())
            pi.extend((tri + base).tolist())
            if edges:
                pl.extend(k + base for k in edges)
        flush(cx, cy, layer, pv, pi, pl)
    _write(path, b"FTGRND01", {
        "origin": list(ORIGIN), "radius": radius, "cell": GROUND_CELL,
        "layers": LAYERS, "entries": n,
        "generated": time.strftime("%Y-%m-%d") + " overture " + release,
        "source": "Overture Maps (OpenStreetMap contributors, ODbL; "
                  "Microsoft and Google open building footprints)"},
        [("table", bytes(table)), ("verts", bytes(verts)),
         ("idx", bytes(idx)), ("lines", bytes(lines))])
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.expanduser("~/.cache/ftcan-map"),
                    help="where the download is kept (outside the repo: "
                         "deploy.sh rsyncs the whole working folder)")
    ap.add_argument("--radius", type=float, default=50000.0,
                    help="half the side of the square, metres")
    ap.add_argument("--release", default="2026-12-16.0")
    ap.add_argument("--out", default=REPO)
    a = ap.parse_args()

    print("download (cached):")
    fetch(a.cache, a.release, a.radius)
    print("roads:")
    roads = bake_roads(a.cache, a.radius)
    places = bake_places(a.cache, a.radius)
    # a demo drive for bench harnesses and videos: kept from the previous file
    route = []
    old = os.path.join(a.out, "map_roads.bin")
    legacy = os.path.join(a.out, "map_data.json")
    try:
        if os.path.exists(old):
            with open(old, "rb") as f:
                f.seek(8)
                (n,) = struct.unpack("<I", f.read(4))
                route = json.loads(f.read(n)).get("route", [])
        elif os.path.exists(legacy):
            with open(legacy) as f:
                route = json.load(f).get("route", [])
    except (OSError, ValueError):
        pass
    npts, nnames = write_roads(os.path.join(a.out, "map_roads.bin"), roads,
                               places, a.radius, a.release, route)
    print(f"  {len(roads)} roads, {npts} points, {nnames} names, "
          f"{len(places)} places -> "
          f"{os.path.getsize(os.path.join(a.out, 'map_roads.bin')) / 1e6:.1f} MB")
    print("ground:")
    chunks = bake_ground(a.cache, a.radius)
    n = write_ground(os.path.join(a.out, "map_ground.bin"), chunks,
                     a.radius, a.release)
    print(f"  {n} pieces -> "
          f"{os.path.getsize(os.path.join(a.out, 'map_ground.bin')) / 1e6:.1f} MB")


if __name__ == "__main__":
    sys.exit(main())
