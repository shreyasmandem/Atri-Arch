"""The plot around the house: how much is lawn, and where the pool goes.

A client can ask for a share of the plot to stay green and for a pool. The
lawn share holds the house's footprint down when the plan is generated (see
`SimpleBriefRequest.to_brief`); this module then finds the pool a place: the
largest open stretch of the plot clear of the house and the drive, as far
from the road as it will go, so it sits in the private back garden. The 3D
model and the site plan both ask it, so they always agree.
"""

from __future__ import annotations

import math

from aip.domain.geometry import Vec2
from aip.domain.plan import FloorPlan

#: Pool kinds: (width, length) in metres. A plot too tight for the one asked
#: for gets the next smaller that fits.
POOLS: dict[str, tuple[float, float]] = {"lap": (2.5, 14.0), "family": (4.0, 8.0), "plunge": (3.0, 6.0)}
POOL_NAMES = {"lap": "lap pool", "family": "family pool", "plunge": "plunge pool"}


def pool_area(kind: str) -> float:
    w, l = POOLS.get(kind, (0.0, 0.0))
    return w * l


def road_vector(plan: FloorPlan) -> Vec2 | None:
    dirs = plan.site.road_directions
    if not dirs:
        return None
    bearing = math.radians((dirs[0].bearing + plan.site.north_angle) % 360)
    return Vec2(math.sin(bearing), math.cos(bearing))


def _footprint(plan: FloorPlan):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    ground = plan.level_at(0) if plan.levels else None
    if ground is None:
        return None
    polys = [Polygon([(p.x, p.y) for p in r.polygon]).buffer(0) for r in ground.rooms if len(r.polygon) >= 3]
    return unary_union(polys) if polys else None


#: Where the pool goes, as the client can choose it. "rear" is the default:
#: behind the house, centred on it and parallel to its back wall, a terrace
#: away from the door - the way a garden pool is usually laid out.
POOL_PLACES: dict[str, str] = {
    "rear": "Behind the house, centred",
    "side": "Beside the house",
    "northeast": "In the north-east (Vastu)",
    "corner": "In the far corner",
}


def pool_rect(plan: FloorPlan):
    """Where the pool goes: (shapely box, kind actually used), or None when
    none was asked for or none fits. See `pool_placement`."""
    placed = pool_placement(plan)
    return None if placed is None else placed[:2]


def drive_line(footprint, gate):
    """The drive's centre line: from the gate to the nearest point of the
    house. The 3D model paves it and the garden keeps clear of it."""
    from shapely.geometry import LineString, Point

    g = Point(gate.x, gate.y)
    edge = footprint.exterior if hasattr(footprint, "exterior") else footprint.convex_hull.exterior
    near = edge.interpolate(edge.project(g))
    return LineString([(g.x, g.y), (near.x, near.y)])


#: The drive's half width as paved (see `arch3d._site`).
DRIVE_HALF = 1.6
#: The deck round a pool and the coping inside it.
POOL_DECK = 0.9


def main_door_point(plan: FloorPlan) -> Vec2 | None:
    """Centre of the ground-floor main entrance door, or None if not found."""
    from aip.domain.plan import OpeningKind

    ground = plan.level_at(0) if plan.levels else None
    if ground is None:
        return None
    for wall in ground.walls:
        for op in wall.openings:
            if op.kind is OpeningKind.MAIN_DOOR:
                return wall.point_at(op.position)
    return None


def _gate(plan: FloorPlan, plot):
    """Place the front compound gate on the road edge aligned directly with the
    house's main entrance door (clamped safely inside plot corners), so the
    driveway runs straight from the street gate to the front steps."""
    from shapely.geometry import Point

    road = road_vector(plan)
    if road is None:
        return None
    minx, miny, maxx, maxy = plot.bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    door = main_door_point(plan)
    pad = min(2.2, (maxx - minx) * 0.28, (maxy - miny) * 0.28)
    if abs(road.y) >= abs(road.x):
        gx = max(minx + pad, min(maxx - pad, door.x)) if door is not None else cx
        gy = maxy if road.y > 0 else miny
        return Point(gx, gy)
    gx = maxx if road.x > 0 else minx
    gy = max(miny + pad, min(maxy - pad, door.y)) if door is not None else cy
    return Point(gx, gy)


class _PoolSite:
    """The open ground a pool can take on this plot, and the house's frame
    (its back, across it, the north-east) for scoring where it sits."""

    def __init__(self, plan: FloorPlan):
        from shapely.geometry import Polygon
        from shapely.prepared import prep

        self.ok = False
        if not plan.site.boundary:
            return
        plot = Polygon([(p.x, p.y) for p in plan.site.boundary]).buffer(0)
        # Room for the deck round it and a step to the boundary wall.
        free = plot.buffer(-(POOL_DECK + 0.5))
        foot = _footprint(plan)
        if foot is not None:
            # A path between the house (its plinth and the steps down from its doors) and the deck.
            free = free.difference(foot.buffer(POOL_DECK + 0.9))
        # Keep the gate and the drive to the house clear, deck and all.
        road = road_vector(plan)
        self.gate = _gate(plan, plot)
        if self.gate is not None:
            free = free.difference(self.gate.buffer(3.0))
            if foot is not None:
                free = free.difference(drive_line(foot, self.gate).buffer(DRIVE_HALF + POOL_DECK + 0.2))
        if free.is_empty:
            return
        self.ok = True
        self.fit = prep(free)
        self.bounds = free.bounds
        self.hc = foot.centroid if foot is not None else plot.centroid
        self.back = Vec2(-road.x, -road.y) if road is not None else Vec2(0.0, -1.0)
        self.across = Vec2(-self.back.y, self.back.x)
        pts = list(foot.exterior.coords) if foot is not None and hasattr(foot, "exterior") else \
            [c for g in getattr(foot, "geoms", []) for c in g.exterior.coords] or [(self.hc.x, self.hc.y)]
        hx, hy = self.hc.x, self.hc.y
        self.rear = max((x - hx) * self.back.x + (y - hy) * self.back.y for x, y in pts)
        self.half = max(abs((x - hx) * self.across.x + (y - hy) * self.across.y) for x, y in pts)
        theta = math.radians(45.0 - plan.site.north_angle)
        self.ne = Vec2(math.sin(theta), math.cos(theta))
        self._cands: dict[str, list] = {}

    def candidates(self, kind: str) -> list:
        """Every pool of this kind that fits, on a 25 cm grid, both ways round."""
        if kind not in self._cands:
            from shapely.geometry import box

            w, l = POOLS[kind]
            x0, y0, x1, y1 = self.bounds
            out = []
            for (a, b) in ((w, l), (l, w)):
                for i in range(max(0, int((x1 - x0 - a) / 0.25) + 1)):
                    for j in range(max(0, int((y1 - y0 - b) / 0.25) + 1)):
                        cand = box(x0 + i * 0.25, y0 + j * 0.25, x0 + i * 0.25 + a, y0 + j * 0.25 + b)
                        if self.fit.contains(cand):
                            out.append((cand, a >= b))
            self._cands[kind] = out
        return self._cands[kind]

    def score(self, place: str, cand, wide: bool) -> float | None:
        c = cand.centroid
        vx, vy = c.x - self.hc.x, c.y - self.hc.y
        back, across = self.back, self.across
        along, side = vx * back.x + vy * back.y, vx * across.x + vy * across.y
        long_axis = Vec2(1.0, 0.0) if wide else Vec2(0.0, 1.0)
        short = min(cand.bounds[2] - cand.bounds[0], cand.bounds[3] - cand.bounds[1])
        if place == "rear":
            if along < self.rear * 0.5:
                return None
            # Centred on the house, its long side parallel to the back wall, a terrace's depth out.
            parallel = abs(long_axis.x * across.x + long_axis.y * across.y)
            return -abs(side) - 0.6 * abs(along - (self.rear + 1.2 + 2.0 + short / 2)) + 2.5 * parallel
        if place == "side":
            # Beside the house means level with it, in a side yard, not behind it.
            if abs(side) < self.half * 0.7 or abs(along) > self.rear * 0.75:
                return None
            parallel = abs(long_axis.x * back.x + long_axis.y * back.y)
            return -0.8 * abs(along) - 0.3 * abs(abs(side) - self.half - 1.2 - short / 2) + 2.5 * parallel
        if place == "northeast":
            d = math.hypot(vx, vy) or 1.0
            return 10.0 * (vx * self.ne.x + vy * self.ne.y) / d + 0.05 * d
        # The far corner: as far from the road as it goes.
        return c.distance(self.gate) if self.gate is not None else math.hypot(vx, vy)

    def best(self, kind: str, place: str):
        scored = [(sc, cand) for cand, wide in self.candidates(kind) if (sc := self.score(place, cand, wide)) is not None]
        return max(scored, key=lambda t: t[0])[1] if scored else None


def pool_placement(plan: FloorPlan):
    """Where the pool goes and how it got there: (shapely box, kind used,
    place used), or None. It goes where the site's `pool_place` asks, lined
    up with the house; if that will not take the pool asked for, the next
    place that will, before a smaller pool."""
    kind = plan.site.pool
    if kind not in POOLS:
        return None
    site = _PoolSite(plan)
    if not site.ok:
        return None
    asked = plan.site.pool_place if plan.site.pool_place in POOL_PLACES else "rear"
    places = [asked] + [p for p in POOL_PLACES if p != asked]
    order = list(POOLS)
    for k in order[order.index(kind):]:
        for place in places:
            got = site.best(k, place)
            if got is not None:
                return got, k, place
    return None


def pool_options(plan: FloorPlan) -> dict[str, list[str]]:
    """For each kind of pool, the places on this plot it fits; an empty list
    when the open ground round the house will not take it anywhere."""
    site = _PoolSite(plan)
    if not site.ok:
        return {k: [] for k in POOLS}
    return {k: [p for p in POOL_PLACES if site.best(k, p) is not None] for k in POOLS}


#: Garden features: where each traditionally sits (compass bearing from the
#: plot's centre) and how much clear ground it needs (radius, metres).
#: Tulsi and water to the north-east, the swing to the north-west, the heavy
#: rock garden and the gazebo to the south-west, the sit-out to the north.
YARD_FEATURES: dict[str, tuple[float, float]] = {
    "tulsi": (45.0, 0.9), "waterwall": (45.0, 1.4), "koipond": (20.0, 1.8), "jhoola": (315.0, 1.6),
    "gazebo": (225.0, 2.0), "rockgarden": (240.0, 1.6), "sitout": (0.0, 1.5),
    # Water to the north-east, fire in Agneya (the south-east), flowers where the morning sun is, a deck to the west.
    "fountain": (30.0, 1.5), "firepit": (135.0, 1.7), "flowerbeds": (90.0, 1.5), "lounge": (270.0, 1.9),
}
YARD_NAMES = {"tulsi": "tulsi platform", "waterwall": "water wall", "koipond": "koi pond", "jhoola": "jhoola swing",
              "gazebo": "gazebo", "rockgarden": "rock garden", "sitout": "garden sit-out",
              "fountain": "fountain", "firepit": "fire pit", "flowerbeds": "flower beds", "lounge": "lounge deck"}


def yard_spot(plan: FloorPlan, kind: str):
    """Where the garden feature goes: (centre Vec2, radius) in the open garden,
    as near its traditional quarter as the plot allows, clear of the house,
    the drive, the gate and the pool; None when nothing fits."""
    from shapely.geometry import Point, Polygon
    from shapely.prepared import prep

    if kind not in YARD_FEATURES or not plan.site.boundary:
        return None
    bearing, radius = YARD_FEATURES[kind]
    plot = Polygon([(p.x, p.y) for p in plan.site.boundary]).buffer(0)
    free = plot.buffer(-0.5)
    foot = _footprint(plan)
    if foot is not None:
        free = free.difference(foot.buffer(0.8))
    gate = _gate(plan, plot)
    if gate is not None:
        free = free.difference(gate.buffer(2.6))
        if foot is not None:
            free = free.difference(drive_line(foot, gate).buffer(DRIVE_HALF + 0.2))
    pool = pool_rect(plan)
    if pool is not None:
        free = free.difference(pool[0].buffer(1.3))
    if free.is_empty:
        return None
    centre = plot.centroid
    theta = math.radians(bearing - plan.site.north_angle)
    want = Vec2(math.sin(theta), math.cos(theta))
    x0, y0, x1, y1 = free.bounds
    for r in (radius, radius * 0.75):
        fit = prep(free)
        best, best_score = None, -1e9
        steps_x, steps_y = int((x1 - x0) / 0.3) + 1, int((y1 - y0) / 0.3) + 1
        for i in range(steps_x):
            for j in range(steps_y):
                p = Point(x0 + i * 0.3, y0 + j * 0.3)
                if not fit.contains(p.buffer(r, 8)):
                    continue
                dx, dy = p.x - centre.x, p.y - centre.y
                d = math.hypot(dx, dy) or 1.0
                score = (dx * want.x + dy * want.y) / d + 0.02 * d       # towards its quarter, then outwards
                if score > best_score:
                    best, best_score = Vec2(p.x, p.y), score
        if best is not None:
            return best, r
    return None


def ground_cover(plan: FloorPlan) -> dict:
    """The plot's ground laid out as the client asked: what is house, drive,
    pool, lawn and paving, with each share of the plot.

    Open ground is the plot less the house (its plinth), the drive and the pool
    with its deck.
    - When `garden_share == 0` (no lawn asked for), the open setbacks are laid
      as clean paved terrace and walkways around the house (`lawn` is empty) so
      selecting 0% lawn never floods 40% of the plot with grass.
    - When `garden_share > 0` (e.g. 5%, 10%, 25%), the lawn is placed as a
      single, clean contiguous garden patch of the exact area requested —
      anchored at the rear/garden side away from the road (with a tidy walkway
      apron hugging the house and drive) — and the remaining open ground is
      paved terrace and walks.
    """
    from shapely.geometry import Polygon, box as sbox
    from shapely.ops import unary_union

    empty = Polygon()
    out = {"lawn": empty, "paved": empty, "shares": {}}
    if not plan.site.boundary:
        return out
    plot = Polygon([(p.x, p.y) for p in plan.site.boundary]).buffer(0)
    foot = _footprint(plan)
    house = foot.buffer(0.15, join_style=2) if foot is not None else empty
    gate = _gate(plan, plot)
    drive = (drive_line(foot, gate).buffer(DRIVE_HALF, cap_style=2).intersection(plot).difference(house)
             if foot is not None and gate is not None else empty)
    placed = pool_rect(plan)
    pool = placed[0].buffer(POOL_DECK, join_style=2).intersection(plot) if placed is not None else empty
    open_ = plot.difference(unary_union([house, drive, pool])).buffer(0)
    want = float(plan.site.garden_share or 0.0) * plot.area

    if want <= 0.05:
        # No lawn asked for: clean paved setbacks & courtyard apron, zero grass overflow.
        lawn, paved = empty, open_
    elif open_.area <= want + 0.5:
        lawn, paved = open_, empty
    else:
        # Place the requested lawn as one clean, usable garden zone (rear/garden
        # yard first, away from the street) rather than thin fragmented slivers.
        core = unary_union([house, drive])
        # Keep a tidy paved walkway apron around the house & drive when room allows.
        apron_w = 0.85
        usable = open_.difference(core.buffer(apron_w, join_style=2)).buffer(0)
        if usable.area < want:
            # Shrink the apron smoothly so we still honour the requested lawn share.
            lo_a, hi_a = 0.0, apron_w
            for _ in range(16):
                mid_a = (lo_a + hi_a) / 2
                if open_.difference(core.buffer(mid_a, join_style=2)).area >= want:
                    lo_a = mid_a
                else:
                    hi_a = mid_a
            usable = open_.difference(core.buffer(lo_a, join_style=2)).buffer(0)

        if usable.area <= want + 0.5:
            lawn = usable
        else:
            # Sweep a clean straight cut inward from the garden side (opposite road).
            road = road_vector(plan)
            bx, by = (-road.x, -road.y) if road is not None else (0.0, -1.0)
            bnorm = math.hypot(bx, by) or 1.0
            bx, by = bx / bnorm, by / bnorm
            px, py = -by, bx
            minx, miny, maxx, maxy = plot.bounds
            diag = math.hypot(maxx - minx, maxy - miny) + 2.0
            cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
            verts = list(plot.exterior.coords)
            projs = [x * bx + y * by for x, y in verts]
            p_min, p_max = min(projs), max(projs)

            def _halfplane(cut: float):
                # Half-plane where (x*bx + y*by) >= cut, as a large bounding quad.
                # Origin on cut line closest to plot centre:
                c0 = cx * bx + cy * by
                ox = cx + (cut - c0) * bx
                oy = cy + (cut - c0) * by
                fx = ox + diag * bx
                fy = oy + diag * by
                return Polygon([
                    (ox - diag * px, oy - diag * py),
                    (ox + diag * px, oy + diag * py),
                    (fx + diag * px, fy + diag * py),
                    (fx - diag * px, fy - diag * py),
                ])

            # When a backyard pool is present, anchor the lawn right behind the house
            # around the pool (expanding rearward from the house's rear apron) so the
            # pool sits IN the green lawn instead of stranded in concrete 10 m away!
            if placed is not None:
                h_pts = list(house.exterior.coords) if hasattr(house, "exterior") else [c for g in getattr(house, "geoms", []) for c in g.exterior.coords]
                rear_start = max((x * bx + y * by for x, y in h_pts), default=p_min) + 0.4
                rear_zone = usable.intersection(_halfplane(rear_start)).buffer(0)
                if rear_zone.area >= want:
                    # Sweep rearward from rear_start until the band behind the house equals `want`.
                    lo_r, hi_r = rear_start, p_max
                    for _ in range(28):
                        mid_r = (lo_r + hi_r) / 2.0
                        band = rear_zone.difference(_halfplane(mid_r))
                        if band.area < want:
                            lo_r = mid_r
                        else:
                            hi_r = mid_r
                    lawn = rear_zone.difference(_halfplane(hi_r)).buffer(0)
                else:
                    lo_c, hi_c = p_min, p_max
                    for _ in range(28):
                        mid_c = (lo_c + hi_c) / 2.0
                        cand = usable.intersection(_halfplane(mid_c))
                        if cand.area > want:
                            lo_c = mid_c
                        else:
                            hi_c = mid_c
                    lawn = usable.intersection(_halfplane(lo_c)).buffer(0)
            else:
                # Pick the side (rear first, else largest yard) that yields the cleanest contiguous patch.
                lo_c, hi_c = p_min, p_max
                for _ in range(28):
                    mid_c = (lo_c + hi_c) / 2.0
                    cand = usable.intersection(_halfplane(mid_c))
                    if cand.area > want:
                        lo_c = mid_c
                    else:
                        hi_c = mid_c
                lawn = usable.intersection(_halfplane(lo_c)).buffer(0)
            # If the rear strip ended up split into tiny fragments while a uniform
            # apron cut is cleaner, verify area accuracy.
            if abs(lawn.area - want) > max(1.5, 0.08 * want):
                lo_b, hi_b = 0.0, diag
                for _ in range(28):
                    mid_b = (lo_b + hi_b) / 2.0
                    if open_.difference(core.buffer(mid_b, join_style=2)).area > want:
                        lo_b = mid_b
                    else:
                        hi_b = mid_b
                lawn = open_.difference(core.buffer(lo_b, join_style=2)).buffer(0)
        paved = open_.difference(lawn).buffer(0)

    a = plot.area or 1.0
    out.update(lawn=lawn, paved=paved, drive=drive, pool=pool, house=house, plot=plot)
    out["shares"] = {"house": house.intersection(plot).area / a, "drive": drive.area / a, "pool": pool.area / a,
                     "lawn": lawn.area / a, "paved": paved.area / a, "asked_lawn": want / a}
    return out


def simple_parts(geom) -> list:
    """A shape as polygons without holes (a paved ring round a house has one),
    for builders and drawings that take only an outline: each hole is cut through."""
    from shapely.geometry import LineString
    from shapely.ops import split

    todo = [g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty]
    done = []
    while todo:
        g = todo.pop()
        if g.area < 0.05:
            continue
        if not g.interiors:
            done.append(g)
            continue
        cx = g.interiors[0].centroid.x
        y0, y1 = g.bounds[1] - 1, g.bounds[3] + 1
        parts = split(g, LineString([(cx, y0), (cx, y1)]))
        todo.extend(p for p in parts.geoms if p.geom_type == "Polygon")
    return done
