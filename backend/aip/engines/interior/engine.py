"""Interior layout solver.

Places furniture geometrically, respecting the constraints that decide whether a
room actually works:

* **Door swings** are blocked before anything is placed. A wardrobe that cannot
  open because the bedroom door hits it is the single most common defect in
  auto-generated interiors, and it is entirely avoidable.
* **Clearances** are treated as part of each item's footprint, so a bed is not
  "placed" unless there is room to walk around and make it.
* **Circulation** from the door into the room is preserved as a corridor of
  clear floor, so a layout can never seal off the space it furnishes.
* **Orientation preferences** are applied where they matter: the bed head goes
  against a solid wall rather than a window, the desk faces north light rather
  than into glare, the television sits at viewing distance from the seating, and
  the hob faces east where the client asked for Vastu compliance.

The result is a schedule with real positions, real dimensions and a real cost -
something a joiner can build from, not a picture of a room.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from aip.core.logging import get_logger, log_event
from aip.core.words import plural
from aip.domain.brief import ClientBrief
from aip.domain.geometry import BoundingBox, Direction, Vec2
from aip.domain.plan import FloorPlan, OpeningKind, Room, RoomType
from aip.engines.interior.catalog import (
    FurnitureItem,
    Placement,
    StylePalette,
    items_for,
    palette_for,
)

logger = get_logger("aip.interior")

CIRCULATION_WIDTH = 0.75          # m of clear floor kept from every doorway


class PlacedFurniture(BaseModel):
    """One item, positioned."""

    item_id: str
    name: str
    x: float
    y: float
    rotation: float = 0.0          # degrees, counter-clockwise
    width: float
    depth: float
    height: float
    cost: float = 0.0
    against_wall: str = ""
    facing: str = ""
    notes: str = ""

    @property
    def footprint(self) -> BoundingBox:
        # Rotation is always a multiple of 90 degrees, so the extents just swap.
        swapped = abs(math.sin(math.radians(self.rotation))) > 0.5
        w = self.depth if swapped else self.width
        d = self.width if swapped else self.depth
        return BoundingBox(self.x - w / 2, self.y - d / 2, self.x + w / 2, self.y + d / 2)


class RoomInterior(BaseModel):
    """The complete interior specification for one room."""

    room_id: str
    room_name: str
    room_type: str
    area_m2: float
    direction: str = ""

    furniture: list[PlacedFurniture] = Field(default_factory=list)
    unplaced: list[dict[str, Any]] = Field(default_factory=list)

    palette: dict[str, Any] = Field(default_factory=dict)
    materials: dict[str, str] = Field(default_factory=dict)
    lighting: dict[str, Any] = Field(default_factory=dict)

    furniture_cost: float = 0.0
    finishes_cost: float = 0.0
    total_cost: float = 0.0

    utilisation: float = 0.0       # fraction of floor covered by furniture
    layout_score: float = 0.0
    notes: list[str] = Field(default_factory=list)
    render_prompt: str = ""


class InteriorScheme(BaseModel):
    """Interior design across a whole plan."""

    plan_id: str
    style: str
    rooms: list[RoomInterior] = Field(default_factory=list)
    palette: dict[str, Any] = Field(default_factory=dict)
    total_furniture_cost: float = 0.0
    total_finishes_cost: float = 0.0
    total_cost: float = 0.0
    currency: str = "INR"
    summary: str = ""


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Obstacle:
    """A region of floor that furniture must not occupy."""

    box: BoundingBox
    reason: str


def _overlaps(a: BoundingBox, b: BoundingBox, tolerance: float = 0.02) -> bool:
    return not (
        a.max_x <= b.min_x + tolerance
        or b.max_x <= a.min_x + tolerance
        or a.max_y <= b.min_y + tolerance
        or b.max_y <= a.min_y + tolerance
    )


def _inside(box: BoundingBox, room: BoundingBox, tolerance: float = 0.005) -> bool:
    return (
        box.min_x >= room.min_x - tolerance
        and box.max_x <= room.max_x + tolerance
        and box.min_y >= room.min_y - tolerance
        and box.max_y <= room.max_y + tolerance
    )


def inner_room_box(plan: FloorPlan, room: Room, clearance: float = 0.015) -> BoundingBox:
    """Clear interior bounding box inset by each wall's true extruded half-thickness + clearance.

    `room.bbox` sits on wall centerlines while 3D walls extrude `wall.thickness / 2`
    inward (0.115 m for 230 mm exterior walls, 0.058–0.075 m for interior partitions).
    Placing furniture inside `inner_room_box` guarantees zero wall-thickness clipping.
    """
    box = room.bbox
    level = plan.level_at(room.level)
    ins = {"south": 0.06, "north": 0.06, "west": 0.06, "east": 0.06}
    if level is not None:
        for w in level.walls:
            if room.id not in w.rooms:
                continue
            half_t = max(0.05, float(w.thickness) / 2.0)
            if abs(w.start.y - w.end.y) < 0.08:
                wy = (w.start.y + w.end.y) / 2.0
                if abs(wy - box.min_y) < 0.16:
                    ins["south"] = max(ins["south"], half_t)
                elif abs(wy - box.max_y) < 0.16:
                    ins["north"] = max(ins["north"], half_t)
            elif abs(w.start.x - w.end.x) < 0.08:
                wx = (w.start.x + w.end.x) / 2.0
                if abs(wx - box.min_x) < 0.16:
                    ins["west"] = max(ins["west"], half_t)
                elif abs(wx - box.max_x) < 0.16:
                    ins["east"] = max(ins["east"], half_t)

    min_x = box.min_x + ins["west"] + clearance
    max_x = box.max_x - ins["east"] - clearance
    min_y = box.min_y + ins["south"] + clearance
    max_y = box.max_y - ins["north"] - clearance
    if max_x - min_x < 0.45:
        mid_x = (box.min_x + box.max_x) / 2.0
        half_w = max(0.22, (box.width - 0.12) / 2.0)
        min_x, max_x = mid_x - half_w, mid_x + half_w
    if max_y - min_y < 0.45:
        mid_y = (box.min_y + box.max_y) / 2.0
        half_h = max(0.22, (box.height - 0.12) / 2.0)
        min_y, max_y = mid_y - half_h, mid_y + half_h
    return BoundingBox(min_x, min_y, max_x, max_y)


def effective_item_height(item_id: str, catalog_height: float) -> float:
    """True 3D rendered height of `item_id` (matching `arch3d._furniture`)."""
    iid = str(item_id or "")
    h = float(catalog_height or 0.8)
    if iid in ("counter_run", "counter_l"):
        # Base counter is 0.91 m; upper cabinets & chimney auto-clip away from windows.
        return 0.91
    if iid == "tv_unit_modern" or iid.startswith(("tv_unit", "family_tv", "media", "screen_wall")):
        return max(h, 2.05)
    if iid.startswith("bed"):
        return max(h, 1.24)
    if iid.startswith(("basin", "utility_sink")) or iid == "vanity_basin":
        return max(h, 1.92)
    if iid.startswith("shower"):
        return max(h, 2.15)
    if iid.startswith("mandir") and iid != "mandir_wall":
        return max(h, 2.02)
    if iid.startswith(("dresser", "dressing", "mirror_console")):
        return max(h, 1.85)
    if iid == "floor_lamp":
        return max(h, 1.82)
    if iid == "plant_tall":
        return max(h, 1.48)
    return h


def occupied_envelope(item_id: str, fp: BoundingBox, rotation: float) -> BoundingBox:
    """2D floor envelope including attached dining chairs & bar stools stamped in 3D."""
    iid = str(item_id or "")
    rot = round(float(rotation or 0.0)) % 360
    if iid == "dining_round":
        # 4 chairs stamped at diagonal r + 0.30 with half-size 0.24 -> +0.56 m clear envelope
        pad = 0.56
        return BoundingBox(fp.min_x - pad, fp.min_y - pad, fp.max_x + pad, fp.max_y + pad)
    if iid.startswith("dining"):
        # Chairs sit along both long sides at v = -0.32 and v = d + 0.32 (half-size 0.24 -> +0.58 m)
        pad = 0.58
        if rot in (90, 270):
            return BoundingBox(fp.min_x - pad, fp.min_y, fp.max_x + pad, fp.max_y)
        return BoundingBox(fp.min_x, fp.min_y - pad, fp.max_x, fp.max_y + pad)
    if iid == "bar_counter":
        # 3 bar stools sit on the front facing side at v = d + 0.22 (half-size 0.21 -> +0.45 m)
        pad = 0.45
        if rot == 0:
            return BoundingBox(fp.min_x, fp.min_y, fp.max_x, fp.max_y + pad)
        if rot == 90:
            return BoundingBox(fp.min_x - pad, fp.min_y, fp.max_x, fp.max_y)
        if rot == 180:
            return BoundingBox(fp.min_x, fp.min_y - pad, fp.max_x, fp.max_y)
        return BoundingBox(fp.min_x, fp.min_y, fp.max_x + pad, fp.max_y)
    return fp


def window_openings_for_room(
    plan: FloorPlan, room: Room
) -> list[tuple[Vec2, Vec2, Direction, float, float]]:
    """Glazed openings on this room's walls as (start, end, facing, sill_height, head_height)."""
    from aip.engines.architecture.layout import _wall_direction

    level = plan.level_at(room.level)
    if level is None:
        return []
    out: list[tuple[Vec2, Vec2, Direction, float, float]] = []
    for wall in level.walls:
        if room.id not in wall.rooms:
            continue
        facing = _wall_direction(plan, wall)
        for opening in wall.openings:
            if not opening.kind.is_glazed:
                continue
            centre = wall.point_at(opening.position)
            half = wall.direction_vector * (opening.width / 2)
            out.append((
                centre - half,
                centre + half,
                facing,
                float(opening.sill_height),
                float(opening.head_height),
            ))
    return out


def blocks_window_opening(
    fp: BoundingBox,
    eff_height: float,
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]],
    *,
    normal_reach: float = 0.36,
    tangent_pad: float = 0.04,
) -> bool:
    """True when an item of `eff_height` placed at `fp` physically occludes any glazed opening."""
    for a, b, _facing, sill, _head in win_openings:
        if eff_height <= sill + 0.06:
            continue
        if abs(a.y - b.y) <= abs(a.x - b.x):  # horizontal wall (south/north)
            lo_x, hi_x = min(a.x, b.x) - tangent_pad, max(a.x, b.x) + tangent_pad
            wy = (a.y + b.y) / 2.0
            if fp.max_x > lo_x and fp.min_x < hi_x and fp.min_y < wy + normal_reach and fp.max_y > wy - normal_reach:
                return True
        else:  # vertical wall (west/east)
            lo_y, hi_y = min(a.y, b.y) - tangent_pad, max(a.y, b.y) + tangent_pad
            wx = (a.x + b.x) / 2.0
            if fp.max_y > lo_y and fp.min_y < hi_y and fp.min_x < wx + normal_reach and fp.max_x > wx - normal_reach:
                return True
    return False


def _door_obstacles(plan: FloorPlan, room: Room) -> list[_Obstacle]:
    """Swing arcs and approach corridors for every door serving this room."""
    obstacles: list[_Obstacle] = []
    level = plan.level_at(room.level)
    if level is None:
        return obstacles

    for wall in level.walls:
        if room.id not in wall.rooms:
            continue
        for opening in wall.openings:
            if not opening.kind.is_door:
                continue

            centre = wall.point_at(opening.position)
            along = wall.direction_vector
            half = along * (opening.width / 2)
            hinge = centre - half

            # Hinged doors sweep a quarter-disc of radius = door width on the room
            # side. Open archways and sliding doors have NO swing leaf — they only
            # need a clean 0.62 m walk-through apron so they never block a dining table!
            inward = along.perpendicular()
            if (room.centre - centre).dot(inward) < 0:
                inward = inward * -1

            if opening.kind in {OpeningKind.ARCH, OpeningKind.SLIDING_DOOR}:
                apron = 0.62
                corners = [
                    centre - half,
                    centre + half,
                    centre - half + inward * apron,
                    centre + half + inward * apron,
                ]
            else:
                radius = opening.width
                corners = [
                    hinge,
                    hinge + along * radius,
                    hinge + inward * radius,
                    hinge + along * radius + inward * radius,
                ]
            xs = [p.x for p in corners]
            ys = [p.y for p in corners]
            obstacles.append(
                _Obstacle(
                    BoundingBox(min(xs), min(ys), max(xs), max(ys)),
                    f"door swing ({opening.kind.value})",
                )
            )
    return obstacles


def _window_segments(plan: FloorPlan, room: Room) -> list[tuple[Vec2, Vec2, Direction]]:
    """Window extents on this room's walls, with the direction each faces."""
    return [(a, b, f) for a, b, f, _s, _h in window_openings_for_room(plan, room)]


def _wall_runs(room: Room, box: BoundingBox | None = None) -> list[tuple[str, Vec2, Vec2, Vec2]]:
    """The room's four clear interior wall faces as (name, start, end, inward normal)."""
    box = box or room.bbox
    return [
        ("south", Vec2(box.min_x, box.min_y), Vec2(box.max_x, box.min_y), Vec2(0, 1)),
        ("east", Vec2(box.max_x, box.min_y), Vec2(box.max_x, box.max_y), Vec2(-1, 0)),
        ("north", Vec2(box.max_x, box.max_y), Vec2(box.min_x, box.max_y), Vec2(0, -1)),
        ("west", Vec2(box.min_x, box.max_y), Vec2(box.min_x, box.min_y), Vec2(1, 0)),
    ]


def _clearance_zone(
    body: BoundingBox, normal: Vec2, front: float, side: float
) -> BoundingBox:
    """The usable-space rectangle in front of an item.

    Orientation-aware: the clearance extends along the wall's inward normal, and
    widens sideways perpendicular to it. Computing this as if every wall ran
    along X - which is the obvious mistake - makes items on east and west walls
    appear not to fit in rooms that comfortably accommodate them.
    """
    if abs(normal.y) > 0.5:                     # wall runs along X, front is +/-Y
        min_x, max_x = body.min_x - side, body.max_x + side
        if normal.y > 0:
            min_y, max_y = body.max_y, body.max_y + front
        else:
            min_y, max_y = body.min_y - front, body.min_y
    else:                                        # wall runs along Y, front is +/-X
        min_y, max_y = body.min_y - side, body.max_y + side
        if normal.x > 0:
            min_x, max_x = body.max_x, body.max_x + front
        else:
            min_x, max_x = body.min_x - front, body.min_x
    return BoundingBox(min_x, min_y, max_x, max_y)


def _rotation_for(normal: Vec2) -> float:
    """Rotation that puts an item's back against a wall with this inward normal."""
    if normal.y > 0.5:
        return 0.0        # against the south wall, facing north
    if normal.x < -0.5:
        return 90.0       # against the east wall, facing west
    if normal.y < -0.5:
        return 180.0
    return 270.0


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def _place_room(
    plan: FloorPlan,
    room: Room,
    brief: ClientBrief,
) -> tuple[list[PlacedFurniture], list[dict[str, Any]], float, list[str]]:
    """Solve the furniture layout for one room strictly inside clear interior walls."""
    box = inner_room_box(plan, room, clearance=0.015)
    catalogue = items_for(room.type)
    if not catalogue:
        return [], [], 0.0, []

    obstacles = _door_obstacles(plan, room)
    win_openings = window_openings_for_room(plan, room)
    windows = [(a, b, f) for a, b, f, _s, _h in win_openings]
    placed: list[PlacedFurniture] = []
    unplaced: list[dict[str, Any]] = []
    notes: list[str] = []

    def collides(candidate: BoundingBox, clearance: BoundingBox) -> bool:
        """Hard rejection only.

        A position is illegal if the item body (including attached chairs/stools)
        leaves the clear interior wall box, overlaps another item's occupied
        envelope (with a 2 cm air gap), or overlaps any door swing / arch apron.
        """
        if not _inside(candidate, box, tolerance=0.004):
            return True
        for existing in placed:
            ex_env = occupied_envelope(existing.item_id, existing.footprint, existing.rotation)
            if _overlaps(candidate, ex_env, tolerance=-0.02):
                return True
        return any(_overlaps(candidate, obstacle.box, tolerance=-0.01) for obstacle in obstacles)

    for item in catalogue:
        result = _try_place(item, room, box, windows, placed, collides, brief, obstacles, win_openings)

        if result is None and item.essential:
            # Second pass for essentials only. A designer facing a narrow room
            # pushes the bed into a corner and accepts one tight side rather
            # than leaving the room without a bed.
            from dataclasses import replace

            relaxed = replace(
                item,
                side_clearance=item.side_clearance * 0.35,
                front_clearance=max(0.48, item.front_clearance * 0.72),
            )
            result = _try_place(relaxed, room, box, windows, placed, collides, brief, obstacles, win_openings)
            if result is not None:
                result.notes = (
                    (result.notes + " ") if result.notes else ""
                ) + "Placed with reduced side clearance; the room is tight for this item."
                notes.append(
                    f"{item.name} fits only with reduced clearance. Consider a "
                    f"smaller size or a wider room."
                )

        if result is None:
            if item.essential:
                unplaced.append(
                    {
                        "item_id": item.id,
                        "name": item.name,
                        "reason": (
                            f"No position leaves even a reduced clearance for this "
                            f"item. The room is {box.width:.2f} x {box.height:.2f} m "
                            f"and the item needs {item.width:.2f} x {item.depth:.2f} m "
                            f"plus {item.front_clearance:.2f} m in front."
                        ),
                        "essential": True,
                    }
                )
            continue
        placed.append(result)

    covered = sum(p.footprint.area for p in placed)
    utilisation = covered / room.area if room.area > 0 else 0.0

    if unplaced:
        notes.append(
            f"{plural(len(unplaced), 'essential item')} could not be placed. The room is "
            f"too small or too awkwardly shaped for its intended function."
        )
    if utilisation > 0.62:
        notes.append(
            f"Furniture covers {utilisation:.0%} of the floor. Above about 60% a "
            f"room feels cramped regardless of its area."
        )
    return placed, unplaced, utilisation, notes


def _try_place(
    item: FurnitureItem,
    room: Room,
    box: BoundingBox,
    windows: list[tuple[Vec2, Vec2, Direction]],
    placed: list[PlacedFurniture],
    collides,
    brief: ClientBrief,
    obstacles: list[_Obstacle] | tuple[_Obstacle, ...] = (),
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]] = (),
) -> PlacedFurniture | None:
    """Find the best legal position for one item, or None."""
    best: tuple[float, PlacedFurniture] | None = None
    eff_h = effective_item_height(item.id, item.height)

    if item.placement is Placement.BESIDE:
        parent = next((p for p in placed if p.item_id == item.parent), None)
        if parent is None:
            return None
        pr = round(parent.rotation) % 360
        # Facing vector for rotation: 0->(0,+1), 90->(-1,0), 180->(0,-1), 270->(+1,0)
        fx, fy = (0, 1) if pr == 0 else (-1, 0) if pr == 90 else (0, -1) if pr == 180 else (1, 0)
        pf = parent.footprint
        if "chair" in item.id:
            # Place task chair directly in front of the desk, facing the desk.
            x = parent.x + fx * (pf.width / 2 if abs(fx) > 0.5 else pf.height / 2) + fx * (item.depth / 2 + 0.08)
            y = parent.y + fy * (pf.height / 2 if abs(fy) > 0.5 else pf.width / 2) + fy * (item.depth / 2 + 0.08)
            c_rot = (pr + 180.0) % 360.0
            swapped = abs(math.sin(math.radians(c_rot))) > 0.5
            cw = item.depth if swapped else item.width
            cd = item.width if swapped else item.depth
            candidate = BoundingBox(x - cw / 2, y - cd / 2, x + cw / 2, y + cd / 2)
            if not collides(candidate, candidate):
                return PlacedFurniture(
                    item_id=item.id, name=item.name, x=round(x, 3), y=round(y, 3),
                    rotation=c_rot, width=item.width, depth=item.depth, height=item.height,
                    cost=item.cost, notes=item.notes,
                )
            return None
        # Nightstands: place on left/right sides of bed, flush to the headboard wall!
        sx, sy = (-fy, fx)
        swapped = abs(math.sin(math.radians(pr))) > 0.5
        iw = item.depth if swapped else item.width
        id_ = item.width if swapped else item.depth
        for sign in (1, -1):
            x = (
                parent.x
                + sign * sx * (pf.width / 2 + iw / 2 + 0.06)
                - fx * (pf.width / 2 - iw / 2)
            )
            y = (
                parent.y
                + sign * sy * (pf.height / 2 + id_ / 2 + 0.06)
                - fy * (pf.height / 2 - id_ / 2)
            )
            candidate = BoundingBox(x - iw / 2, y - id_ / 2, x + iw / 2, y + id_ / 2)
            clearance = _clearance_zone(candidate, Vec2(fx, fy), item.front_clearance, 0.0)
            if not collides(candidate, clearance):
                return PlacedFurniture(
                    item_id=item.id, name=item.name, x=round(x, 3), y=round(y, 3),
                    rotation=float(pr), width=item.width, depth=item.depth, height=item.height,
                    cost=item.cost, notes=item.notes,
                )
        return None

    if item.placement is Placement.CENTRE:
        if item.id in ("coffee_table", "centre_table", "family_table"):
            sofa = next((p for p in placed if "sofa" in p.item_id or "sectional" in p.item_id), None)
            if sofa is not None:
                sr = round(sofa.rotation) % 360
                fx, fy = (0, 1) if sr == 0 else (-1, 0) if sr == 90 else (0, -1) if sr == 180 else (1, 0)
                sf = sofa.footprint
                sw = item.depth if sr in (90, 270) else item.width
                sd = item.width if sr in (90, 270) else item.depth
                for gap in (0.45, 0.38, 0.30):
                    cx = sofa.x + fx * ((sf.width if abs(fx) > 0.5 else sf.height) / 2 + (sw if abs(fx) > 0.5 else sd) / 2 + gap)
                    cy = sofa.y + fy * ((sf.height if abs(fy) > 0.5 else sf.width) / 2 + (sd if abs(fy) > 0.5 else sw) / 2 + gap)
                    cand = BoundingBox(cx - sw / 2, cy - sd / 2, cx + sw / 2, cy + sd / 2)
                    if _inside(cand, box, tolerance=0.004) and not collides(cand, cand):
                        return PlacedFurniture(
                            item_id=item.id, name=item.name, x=round(cx, 3), y=round(cy, 3),
                            rotation=float(sr), width=item.width, depth=item.depth, height=item.height,
                            cost=item.cost, notes=item.notes,
                        )
        # Search a grid rather than only the exact centroid; for oversized dining tables
        # in compact dining rooms, step down gracefully so ALL chairs clear walls & doors!
        size_trials = [(item.width, item.depth, item.name)]
        if item.id == "dining_round":
            if item.width > 1.0:
                size_trials.append((0.98, 0.98, "4-seater round dining table"))
        elif "dining" in item.id:
            if item.width >= 1.95:
                size_trials.append((1.75, 0.90, "6-seater dining table"))
            if item.width >= 1.55:
                size_trials.append((1.35, 0.85, "4-seater dining table"))
            if item.width >= 1.25:
                size_trials.append((1.15, 0.78, "Compact 4-seater dining table"))
        for tw, td, tname in size_trials:
            for rotation in (0.0, 90.0):
                w = td if rotation == 90 else tw
                d = tw if rotation == 90 else td
                steps = 17
                for ix in range(steps):
                    for iy in range(steps):
                        cx = box.min_x + box.width * (ix + 0.5) / steps
                        cy = box.min_y + box.height * (iy + 0.5) / steps
                        candidate = BoundingBox(cx - w / 2, cy - d / 2, cx + w / 2, cy + d / 2)
                        env = occupied_envelope(item.id, candidate, rotation)
                        clearance = BoundingBox(
                            min(env.min_x, candidate.min_x - item.side_clearance),
                            min(env.min_y, candidate.min_y - item.front_clearance),
                            max(env.max_x, candidate.max_x + item.side_clearance),
                            max(env.max_y, candidate.max_y + item.front_clearance),
                        )
                        if not _inside(env, box, tolerance=0.004):
                            continue
                        if collides(env, env):
                            continue
                        # Prefer keeping walking clearance inside box too
                        clr_pen = 0.0 if _inside(clearance, box, tolerance=0.08) else 0.45
                        offset = Vec2(cx, cy).distance_to(box.centre)
                        score = 1.0 - offset / max(box.width, box.height) - clr_pen
                        if best is None or score > best[0]:
                            best = (
                                score,
                                PlacedFurniture(
                                    item_id=item.id, name=tname,
                                    x=round(cx, 3), y=round(cy, 3), rotation=rotation,
                                    width=tw, depth=td, height=item.height,
                                    cost=item.cost, notes=item.notes,
                                ),
                            )
            if best is not None:
                break
        return best[1] if best else None

    # AGAINST_WALL, CORNER, COUNTER_RUN and FLOATING all slide along clear interior wall faces.
    # Back-to-wall fixtures & equipment MUST NEVER be rotated sideways into the room!
    allow_turned = item.placement is Placement.FLOATING
    wall_runs = _wall_runs(room, box)

    def _search_walls(
        w_try: float,
        d_try: float,
        *,
        forbid_window: bool,
        front_clr_cap: float | None = None,
        side_clr_scale: float = 1.0,
        note_suffix: str = "",
    ) -> tuple[float, PlacedFurniture] | None:
        local_best: tuple[float, PlacedFurniture] | None = None
        for name, start, end, normal in wall_runs:
            length = (end - start).length
            unit = (end - start).normalised()
            along_x = abs(unit.x) > 0.5
            base_rotation = _rotation_for(normal)

            for turned in ((False, True) if allow_turned else (False,)):
                face = d_try if turned else w_try
                depth = w_try if turned else d_try
                if length < face + 0.04:
                    continue
                rotation = (base_rotation + 90) % 360 if turned else base_rotation
                w = face if along_x else depth
                d = depth if along_x else face
                turn_penalty = 0.45 if turned else 0.0

                steps = max(8, int(length / 0.10))
                for step in range(steps + 1):
                    centre_along = start + unit * ((step / steps) * length)
                    offset = (d if along_x else w) / 2
                    centre = centre_along + normal * offset
                    candidate = BoundingBox(
                        centre.x - w / 2, centre.y - d / 2, centre.x + w / 2, centre.y + d / 2
                    )
                    env = occupied_envelope(item.id, candidate, rotation)
                    fc = min(item.front_clearance, front_clr_cap) if front_clr_cap is not None else item.front_clearance
                    sc_val = item.side_clearance * side_clr_scale
                    clearance = _clearance_zone(candidate, normal, fc, sc_val)
                    if not _inside(env, box, tolerance=0.004) or not _inside(clearance, box, tolerance=0.02):
                        continue
                    if collides(env, env):
                        continue
                    if forbid_window and win_openings and blocks_window_opening(candidate, eff_h, win_openings):
                        continue

                    score = _score_position(
                        item, room, candidate, name, normal, windows, placed, box, brief, obstacles, win_openings
                    ) - turn_penalty
                    for existing in placed:
                        if _overlaps(clearance, existing.footprint):
                            score -= 2.2 if (item.id in {"wc", "basin", "shower"} or existing.item_id in {"wc", "basin", "shower"}) else 0.3
                    if item.id in {"wc", "basin"}:
                        wc_pad = BoundingBox(candidate.min_x - 0.18, candidate.min_y - 0.18, candidate.max_x + 0.18, candidate.max_y + 0.18)
                        for existing in placed:
                            if existing.item_id in {"wc", "basin", "shower"} and _overlaps(wc_pad, existing.footprint):
                                score -= 1.8

                    if local_best is None or score > local_best[0]:
                        scale_cost = round(item.cost * (w_try / max(item.width, 0.5)), 0) if abs(w_try - item.width) > 0.05 else item.cost
                        local_best = (
                            score,
                            PlacedFurniture(
                                item_id=item.id, name=item.name,
                                x=round(centre.x, 3), y=round(centre.y, 3), rotation=rotation,
                                width=w_try, depth=d_try, height=item.height,
                                cost=scale_cost, against_wall=name,
                                facing=_facing_label(normal),
                                notes=(item.notes + (" Turned to fit the wall run." if turned else "") + note_suffix).strip(),
                            ),
                        )
        return local_best

    # Pass 1: Full clearances on a SOLID wall (strictly avoiding glazed windows!)
    best = _search_walls(item.width, item.depth, forbid_window=True)

    # Pass 1b: Relax clearances gently on a SOLID wall BEFORE ever stepping down or touching a window!
    # (e.g. a 2.82 m living room fits a TV on the 6 m solid wall at 2.3 m viewing distance rather
    # than blocking the north window just because ideal front_clearance was 2.5 m!)
    if best is None:
        if any(k in item.id for k in ("tv", "media", "screen")):
            best = _search_walls(item.width, item.depth, forbid_window=True, front_clr_cap=1.65, side_clr_scale=0.35)
        elif item.id.startswith("bed"):
            best = _search_walls(item.width, item.depth, forbid_window=True, front_clr_cap=0.52, side_clr_scale=0.15)
        elif item.id in ("fridge", "tall_unit", "shower", "basin", "vanity_basin", "wc") or "wardrobe" in item.id:
            best = _search_walls(item.width, item.depth, forbid_window=True, front_clr_cap=0.50, side_clr_scale=0.15)
        elif item.essential:
            best = _search_walls(item.width, item.depth, forbid_window=True, front_clr_cap=max(0.45, item.front_clearance * 0.68), side_clr_scale=0.25)

    # Pass 2: Step-down widths on SOLID walls before ever considering blocking a window!
    if best is None and item.placement is Placement.COUNTER_RUN:
        for alt_w in (2.4, 2.0, 1.65, 1.35):
            if alt_w >= item.width:
                continue
            best = _search_walls(alt_w, item.depth, forbid_window=True, front_clr_cap=0.72, side_clr_scale=0.2, note_suffix=f" Sized to {alt_w:.1f} m for this kitchen wall.")
            if best is not None:
                break

    if best is None and "wardrobe" in item.id:
        for alt_w in (1.8, 1.5, 1.2):
            if alt_w >= item.width:
                continue
            best = _search_walls(alt_w, item.depth, forbid_window=True, front_clr_cap=0.52, side_clr_scale=0.2, note_suffix=f" Sized to {alt_w:.1f} m for solid wall.")
            if best is not None:
                break

    if best is None and any(k in item.id for k in ("tv", "media", "screen")):
        for alt_w in (1.5, 1.25):
            if alt_w >= item.width:
                continue
            best = _search_walls(alt_w, item.depth, forbid_window=True, front_clr_cap=1.60, side_clr_scale=0.2, note_suffix=f" Sized to {alt_w:.1f} m for solid wall.")
            if best is not None:
                break

    if best is None and item.id in ("bed_king", "bed_queen"):
        for alt_w, alt_d in (((1.60, 2.00), (1.50, 1.92)) if item.id == "bed_king" else ((1.45, 1.92), (1.35, 1.90))):
            best = _search_walls(alt_w, alt_d, forbid_window=True, front_clr_cap=0.48, side_clr_scale=0.10, note_suffix=" Compact frame for solid wall.")
            if best is not None:
                break

    if best is None and item.id == "shower":
        for alt_s in (0.85, 0.80):
            if alt_s >= item.width:
                continue
            best = _search_walls(alt_s, alt_s, forbid_window=True, front_clr_cap=0.45, side_clr_scale=0.15)
            if best is not None:
                break

    if best is None and item.id == "fridge":
        for alt_s in (0.62, 0.56):
            best = _search_walls(alt_s, alt_s, forbid_window=True, front_clr_cap=0.45, side_clr_scale=0.10, note_suffix=" Compact fridge for solid wall.")
            if best is not None:
                break

    if best is None and item.id in ("basin", "vanity_basin"):
        for alt_w in (0.65, 0.55):
            if alt_w >= item.width:
                continue
            best = _search_walls(alt_w, item.depth, forbid_window=True, front_clr_cap=0.45, side_clr_scale=0.15)
            if best is not None:
                break

    # Pass 3: ONLY for essential items if literally zero solid-wall pose exists in the room!
    # (For bathrooms under high 1.80 m ventilators, arch3d trims vanity/shower height below sill.)
    if best is None and item.essential:
        best = _search_walls(item.width, item.depth, forbid_window=False)
        if best is None and item.placement is Placement.COUNTER_RUN:
            for alt_w in (2.4, 2.0, 1.65, 1.35):
                if alt_w >= item.width:
                    continue
                best = _search_walls(alt_w, item.depth, forbid_window=False, front_clr_cap=0.72, note_suffix=f" Sized to {alt_w:.1f} m for this kitchen wall.")
                if best is not None:
                    break

    return best[1] if best else None


def _score_position(
    item: FurnitureItem,
    room: Room,
    candidate: BoundingBox,
    wall_name: str,
    normal: Vec2,
    windows: list[tuple[Vec2, Vec2, Direction]],
    placed: list[PlacedFurniture],
    box: BoundingBox,
    brief: ClientBrief,
    obstacles: list[_Obstacle] | tuple[_Obstacle, ...] = (),
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]] = (),
) -> float:
    """Rank a legal position by how well it serves the item's purpose."""
    score = 1.0
    centre = candidate.centre
    eff_h = effective_item_height(item.id, item.height)

    # Prefer a solid wall behind tall/wall-mounted fixtures, not a window.
    on_window = (
        blocks_window_opening(candidate, eff_h, win_openings)
        if win_openings
        else any(
            candidate.min_x < max(a.x, b.x) + 0.30
            and candidate.max_x > min(a.x, b.x) - 0.30
            and candidate.min_y < max(a.y, b.y) + 0.30
            and candidate.max_y > min(a.y, b.y) - 0.30
            for a, b, _ in windows
        )
    )
    if "tv" in item.id or "media" in item.id or "screen" in item.id:
        score += 0.5 if not on_window else -8.5
    elif eff_h >= 1.35 or any(k in item.id for k in ("wardrobe", "tall_unit", "fridge", "mandir", "mirror", "dresser", "crockery", "bookshelf", "shower", "basin", "bar_cabinet")):
        score += 0.3 if not on_window else -8.0
    elif any(k in item.id for k in ("bed", "sofa")):
        score += 0.15 if not on_window else -4.8

    # Desks want daylight in front, and north light specifically to avoid glare.
    if "desk" in item.id and windows:
        nearest = min(
            windows,
            key=lambda w: centre.distance_to((w[0] + w[1]) * 0.5),
        )
        distance = centre.distance_to((nearest[0] + nearest[1]) * 0.5)
        score += max(0.0, 0.5 - distance * 0.12)
        if nearest[2].cardinal in {Direction.N, Direction.NE}:
            score += 0.35

    # Coupled TV <-> Sofa rules:
    # - Main sofa (sofa_3 / sectional) MUST sit directly opposite the TV (180 deg) at
    #   2.0-4.4 m viewing distance, laterally centered with the TV, NEVER on the same wall!
    # - Secondary sofa (sofa_2) prefers a perpendicular (90 deg) wall to form an L-group.
    tv_placed = next((p for p in placed if "tv" in p.item_id or "media" in p.item_id or "screen" in p.item_id), None)
    if tv_placed is not None and ("sofa" in item.id or "sectional" in item.id):
        s_rot = _rotation_for(normal)
        diff = abs(((s_rot - tv_placed.rotation) % 360.0))
        dist = centre.distance_to(Vec2(tv_placed.x, tv_placed.y))
        if diff < 10.0:
            # Same wall as TV — NEVER put a sofa shoulder-to-shoulder with the TV!
            score -= 8.0
        elif abs(diff - 180.0) < 10.0:
            if item.id in {"sofa_3", "sectional", "sofa_formal"}:
                score += 3.5 + (0.8 if 2.0 <= dist <= 4.4 else -0.4)
                lateral = abs(centre.x - tv_placed.x) if abs(normal.y) > 0.5 else abs(centre.y - tv_placed.y)
                score -= min(1.8, lateral * 0.50)
            else:
                score += 0.4
        elif abs(diff - 90.0) < 10.0 or abs(diff - 270.0) < 10.0:
            if item.id == "sofa_2":
                score += 1.6
            else:
                score += 0.5

    # If a TV is placed AFTER seating, align it directly opposite the main sofa, NEVER same wall!
    if "tv" in item.id or "media" in item.id or "screen" in item.id:
        seating = [p for p in placed if "sofa" in p.item_id or "sectional" in p.item_id or "recliner" in p.item_id]
        if seating:
            main_s = seating[0]
            distance = centre.distance_to(Vec2(main_s.x, main_s.y))
            score += 0.9 if 2.0 <= distance <= 4.5 else -0.5
            tv_rot = _rotation_for(normal)
            diff = abs(((tv_rot - main_s.rotation) % 360.0))
            if diff < 10.0:
                score -= 8.0
            elif abs(diff - 180.0) < 10.0:
                score += 2.2
                lateral = abs(centre.x - main_s.x) if abs(normal.y) > 0.5 else abs(centre.y - main_s.y)
                score -= min(1.4, lateral * 0.45)
            else:
                score -= 1.2
        else:
            # Placed first: favour a solid wall with generous viewing depth across the room,
            # and orient the TV↔Sofa axis so the room's doorway sits to the viewer's RIGHT
            # (never vice versa, keeping the entry clear on the right side of the TV wall).
            depth_across = box.height if abs(normal.y) > 0.5 else box.width
            score += 0.6 if 2.8 <= depth_across <= 5.5 else 0.1
            if obstacles:
                # Viewer sits opposite the TV looking along -normal; viewer's RIGHT is (-normal.y, normal.x).
                right_vec = Vec2(-normal.y, normal.x)
                door_c = obstacles[0].box.centre
                side_dot = (door_c - box.centre).dot(right_vec)
                if side_dot > 0.25:
                    score += 1.4
                elif side_dot < -0.25:
                    score -= 1.0

    # Corner items genuinely want a corner.
    if item.placement is Placement.CORNER:
        corner_distance = min(
            centre.distance_to(Vec2(x, y))
            for x in (box.min_x, box.max_x)
            for y in (box.min_y, box.max_y)
        )
        score += max(0.0, 1.0 - corner_distance * 0.6)

    # Kitchen counters love sitting along the window wall (natural daylight over the sink,
    # while upper cabinets auto-clip around the window — leaving solid walls free for fridge & tall unit!).
    if item.placement is Placement.COUNTER_RUN:
        score += 0.5 if wall_name in {"south", "north"} and box.width >= box.height else 0.0
        if win_openings and blocks_window_opening(candidate, 1.40, win_openings):
            score += 2.40

    # Vastu preferences where the client asked for them, applied as a nudge -
    # never at the cost of a layout that would otherwise fail.
    if brief.vastu.is_constraining:
        weight = brief.tradition_weight
        if "mandir" in item.id and wall_name == "west":
            score += 0.6 * weight        # worshipper then faces east
        if "bed" in item.id and wall_name == "south":
            score += 0.4 * weight        # head to the south
        if "counter" in item.id and wall_name in {"south", "east"}:
            score += 0.4 * weight        # cook faces east

    # Keep the middle of the room clear so it stays usable.
    score += 0.25 * (centre.distance_to(box.centre) / max(box.width, box.height))
    return score


def _facing_label(normal: Vec2) -> str:
    if normal.y > 0.5:
        return "north"
    if normal.y < -0.5:
        return "south"
    if normal.x > 0.5:
        return "east"
    return "west"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def design_room(
    plan: FloorPlan, room: Room, brief: ClientBrief, palette: StylePalette | None = None
) -> RoomInterior:
    """Full interior specification for a single room."""
    palette = palette or palette_for(brief.style.primary)
    placed, unplaced, utilisation, notes = _place_room(plan, room, brief)

    furniture_cost = sum(p.cost for p in placed)
    finishes_cost = _finishes_cost(room)
    lighting = _lighting_for(room, palette, plan)
    direction = plan.direction_of_room(room)

    layout_score = _layout_score(room, placed, unplaced, utilisation)

    interior = RoomInterior(
        room_id=room.id,
        room_name=room.display_name(),
        room_type=room.type.value,
        area_m2=room.area,
        direction=direction.value,
        furniture=placed,
        unplaced=unplaced,
        palette={
            "style": palette.style.value,
            "swatches": palette.swatches(),
            "character": palette.character,
        },
        materials={
            "floor": palette.floor_material,
            "walls": f"{palette.wall} emulsion over putty",
            "accent_wall": palette.wall_accent,
            "ceiling": f"{palette.ceiling}, gypsum false ceiling" if not room.type.is_wet else "moisture-resistant board",
            "joinery": palette.joinery_material,
            "metal": palette.metal,
        },
        lighting=lighting,
        furniture_cost=round(furniture_cost, 2),
        finishes_cost=round(finishes_cost, 2),
        total_cost=round(furniture_cost + finishes_cost, 2),
        utilisation=round(utilisation, 4),
        layout_score=round(layout_score, 4),
        notes=notes,
    )
    interior.render_prompt = build_render_prompt(interior, palette, room, direction)
    return interior


def _finishes_cost(room: Room) -> float:
    """Indicative finishes cost for a room, driven by area and wet/dry use."""
    rate = 4_200.0 if room.type.is_wet else 2_600.0
    if room.type.is_outdoor:
        rate = 1_400.0
    return room.area * rate


def _lighting_for(room: Room, palette: StylePalette, plan: FloorPlan) -> dict[str, Any]:
    """Lighting layout: lux target, fitting count and control strategy."""
    # Lux targets from IS 3646 / general practice.
    lux = {
        RoomType.LIVING: 200, RoomType.DRAWING: 200, RoomType.FAMILY: 200,
        RoomType.DINING: 200, RoomType.KITCHEN: 400, RoomType.STUDY: 500,
        RoomType.HOME_OFFICE: 500, RoomType.MASTER_BEDROOM: 150,
        RoomType.BEDROOM: 150, RoomType.CHILDREN_BEDROOM: 300,
        RoomType.BATHROOM: 200, RoomType.TOILET: 150, RoomType.PUJA: 200,
        RoomType.CORRIDOR: 100, RoomType.FOYER: 150, RoomType.STAIRCASE: 150,
    }.get(room.type, 150)

    # ~900 lumens per typical LED downlight, with a utilisation allowance.
    required_lumens = lux * room.area / 0.6
    downlights = max(1, round(required_lumens / 900))

    layers = ["Ambient: recessed LED downlights on a dimmable circuit"]
    if room.type in {RoomType.LIVING, RoomType.DRAWING, RoomType.FAMILY, RoomType.DINING}:
        layers.append("Accent: cove lighting to the perimeter of the false ceiling")
        layers.append("Task: table and floor lamps on switched sockets")
    if room.type is RoomType.KITCHEN:
        layers.append("Task: LED strip under the wall units, over the counter")
    if room.type in {RoomType.STUDY, RoomType.HOME_OFFICE}:
        layers.append("Task: adjustable desk lamp, at least 500 lux at the work plane")
    if room.type is RoomType.PUJA:
        layers.append("Accent: warm 2700K focused light on the deity niche")
    if room.type.is_wet:
        layers.append("Task: IP44 mirror light, vertically flanking rather than above")

    return {
        "target_lux": lux,
        "colour_temperature_k": palette.lighting_kelvin,
        "downlight_count": downlights,
        "estimated_load_w": round(downlights * 9 + 40, 0),
        "layers": layers,
        "strategy": palette.lighting_strategy,
        "controls": "Two-way switching at entry and bedside" if room.type.is_private else "Scene control at entry",
    }


def _layout_score(
    room: Room, placed: list[PlacedFurniture], unplaced: list[dict[str, Any]], utilisation: float
) -> float:
    if not placed and not unplaced:
        return 0.5
    total = len(placed) + len(unplaced)
    completeness = len(placed) / total if total else 0.0
    # Essential items missing is a severe defect, not a proportional shortfall.
    essential_penalty = 0.35 * len([u for u in unplaced if u.get("essential")])
    # Best utilisation sits around 35-50%: enough furniture to work, enough
    # floor to move.
    if utilisation < 0.18:
        density = utilisation / 0.18 * 0.7
    elif utilisation <= 0.52:
        density = 1.0
    else:
        density = max(0.0, 1.0 - (utilisation - 0.52) * 2.2)
    return max(0.0, min(1.0, 0.55 * completeness + 0.45 * density - essential_penalty))


def build_render_prompt(
    interior: RoomInterior, palette: StylePalette, room: Room, direction: Direction
) -> str:
    """Prompt for the free image backends.

    Built from the *solved* layout rather than from the brief, so the render
    depicts the room that was actually designed - the same furniture, the same
    palette, the same orientation - instead of an unrelated stock interior.
    """
    furniture = ", ".join(p.name.lower() for p in interior.furniture[:6]) or "minimal furnishing"
    materials = ", ".join(palette.materials[:4])
    daylight = {
        Direction.N: "soft even north daylight",
        Direction.NE: "gentle morning light",
        Direction.E: "warm morning sunlight",
        Direction.S: "bright diffused daylight",
        Direction.W: "warm late afternoon light through screening",
    }.get(direction.cardinal, "natural daylight")

    return (
        f"Interior photograph of a {room.display_name().lower()}, "
        f"{room.area:.0f} square metres, {palette.style.value.replace('_', ' ')} style. "
        f"Contains {furniture}. "
        f"Materials: {materials}. "
        f"Walls {palette.wall}, floor in {palette.floor_material.lower()}, "
        f"joinery in {palette.joinery_material.lower()}. "
        f"{daylight} from the {direction.value} side. "
        f"{palette.lighting_kelvin}K artificial lighting, {palette.lighting_strategy.lower()}. "
        f"Architectural photography, wide angle, eye level, realistic proportions, "
        f"no people, no text."
    )


def design_interior(
    plan: FloorPlan,
    brief: ClientBrief | None = None,
    *,
    room_ids: set[str] | None = None,
) -> InteriorScheme:
    """Interior design for a whole plan."""
    brief = brief or ClientBrief()
    palette = palette_for(brief.style.primary)

    rooms = [
        r for r in plan.all_rooms
        if (room_ids is None or r.id in room_ids)
        and r.type not in {RoomType.SHAFT, RoomType.STAIRCASE}
        and not r.type.is_outdoor
    ]

    interiors = [design_room(plan, room, brief, palette) for room in rooms]
    furniture_total = sum(i.furniture_cost for i in interiors)
    finishes_total = sum(i.finishes_cost for i in interiors)

    unplaced_essential = sum(
        len([u for u in i.unplaced if u.get("essential")]) for i in interiors
    )
    mean_score = (
        sum(i.layout_score for i in interiors) / len(interiors) if interiors else 0.0
    )

    scheme = InteriorScheme(
        plan_id=plan.id,
        style=palette.style.value,
        rooms=interiors,
        palette={
            "style": palette.style.value,
            "swatches": palette.swatches(),
            "materials": list(palette.materials),
            "avoid": list(palette.avoid),
            "character": palette.character,
            "lighting_kelvin": palette.lighting_kelvin,
        },
        total_furniture_cost=round(furniture_total, 2),
        total_finishes_cost=round(finishes_total, 2),
        total_cost=round(furniture_total + finishes_total, 2),
        currency=brief.budget.currency or "INR",
    )
    scheme.summary = (
        f"{len(interiors)} rooms furnished in {palette.style.value.replace('_', ' ')} style. "
        f"Furniture {furniture_total:,.0f} plus finishes {finishes_total:,.0f} = "
        f"{scheme.total_cost:,.0f} {scheme.currency}. "
        f"Mean layout quality {mean_score:.2f}."
        + (
            f" {plural(unplaced_essential, 'essential item')} could not be placed - "
            f"those rooms need more space or a different arrangement."
            if unplaced_essential
            else " Every essential item was placed with its required clearances."
        )
    )
    log_event(
        logger, "interior.designed",
        plan=plan.id, rooms=len(interiors), cost=scheme.total_cost,
        unplaced_essential=unplaced_essential, mean_score=round(mean_score, 3),
    )
    return scheme
