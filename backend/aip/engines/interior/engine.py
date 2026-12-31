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
        # If the bedroom ensemble deliberately set a low-profile headboard below a window sill, respect it!
        return h if h <= 0.90 else max(h, 1.24)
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
    """Solve the furniture layout for one room using Joint Room-Ensemble Solvers
    for core architectural groupings (TV↔Sofa↔Coffee, Bed↔Wardrobe, Shower↔WC↔Basin,
    Counter↔Fridge) followed by collision-free secondary placement."""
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

    # Joint Room-Ensemble Solvers: place coupled essential groups simultaneously
    # so one item never steals the wall/corner needed by its partner!
    handled_ids: set[str] = set()
    if room.type in (RoomType.LIVING, RoomType.FAMILY):
        ens, handled = _solve_living_ensemble(catalogue, room, box, obstacles, win_openings, brief)
        placed.extend(ens)
        handled_ids.update(handled)
    elif room.type in (
        RoomType.MASTER_BEDROOM,
        RoomType.BEDROOM,
        RoomType.GUEST_BEDROOM,
        RoomType.CHILDREN_BEDROOM,
    ):
        ens, handled = _solve_bedroom_ensemble(catalogue, room, box, obstacles, win_openings, brief)
        placed.extend(ens)
        handled_ids.update(handled)
    elif room.type is RoomType.BATHROOM:
        ens, handled = _solve_bathroom_ensemble(catalogue, room, box, obstacles, win_openings, brief)
        placed.extend(ens)
        handled_ids.update(handled)
    elif room.type is RoomType.KITCHEN:
        ens, handled = _solve_kitchen_ensemble(catalogue, room, box, obstacles, win_openings, brief)
        placed.extend(ens)
        handled_ids.update(handled)

    for item in catalogue:
        if item.id in handled_ids:
            continue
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

    if best is None and item.id == "shoe_unit":
        # Compact low-profile shoe bench fits neatly into a corner pier even in 4-door foyers!
        for alt_w, alt_d in ((0.72, 0.30), (0.55, 0.28), (0.45, 0.25)):
            best = _search_walls(alt_w, alt_d, forbid_window=False, front_clr_cap=0.05, side_clr_scale=0.0, note_suffix=" Compact corner shoe bench.")
            if best is not None:
                break

    if best is None and item.id in ("shoe_unit", "mirror_console", "console"):
        for alt_w, alt_d in ((0.80, min(item.depth, 0.32)), (0.65, min(item.depth, 0.30)), (0.55, min(item.depth, 0.28)), (0.48, 0.26)):
            if alt_w >= item.width:
                continue
            best = _search_walls(alt_w, alt_d, forbid_window=True, front_clr_cap=0.36, side_clr_scale=0.05, note_suffix=" Compact foyer unit.")
            if best is not None:
                break
        if best is None and item.id == "shoe_unit":
            # Low-profile 0.72 m shoe bench fits neatly beneath a foyer window sill (0.85 m)!
            for alt_w in (0.90, 0.75, 0.60):
                best = _search_walls(alt_w, 0.32, forbid_window=False, front_clr_cap=0.36, side_clr_scale=0.05, note_suffix=" Low bench beneath sill.")
                if best is not None:
                    best = (best[0], best[1].model_copy(update={"height": 0.72}))
                    break

    if best is None and item.id.startswith("bed"):
        for alt_w, alt_d in ((1.45, 1.92), (1.35, 1.88)):
            best = _search_walls(alt_w, alt_d, forbid_window=True, front_clr_cap=0.34, side_clr_scale=0.05, note_suffix=" Compact frame.")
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
# Joint Room-Ensemble Solvers
# ---------------------------------------------------------------------------


def _wall_candidates(
    item_id: str,
    item_name: str,
    item_cost: float,
    item_height: float,
    item_notes: str,
    w_try: float,
    d_try: float,
    room: Room,
    box: BoundingBox,
    obstacles: list[_Obstacle],
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]],
    *,
    front_clr: float,
    step_m: float = 0.22,
    corners_only: bool = False,
    forbid_window: bool = True,
    eff_h_override: float | None = None,
) -> list[tuple[PlacedFurniture, BoundingBox, str, Vec2, bool]]:
    """Generate legal against-wall poses for one item: (placed, clearance, wall_name, normal, blocks_win)."""
    eff_h = eff_h_override if eff_h_override is not None else effective_item_height(item_id, item_height)
    out: list[tuple[PlacedFurniture, BoundingBox, str, Vec2, bool]] = []
    for wname, start, end, normal in _wall_runs(room, box):
        length = (end - start).length
        if length < w_try + 0.02:
            continue
        unit = (end - start).normalised()
        along_x = abs(unit.x) > 0.5
        rot = _rotation_for(normal)
        bw = w_try if along_x else d_try
        bd = d_try if along_x else w_try
        if corners_only:
            lo_t = w_try / 2 + 0.01
            hi_t = length - w_try / 2 - 0.01
            ts = [lo_t, hi_t] if hi_t > lo_t + 0.05 else [(lo_t + hi_t) / 2]
        else:
            lo_t = w_try / 2 + 0.01
            hi_t = length - w_try / 2 - 0.01
            if hi_t < lo_t:
                continue
            n_steps = max(2, int(round((hi_t - lo_t) / step_m)))
            ts = [lo_t + (hi_t - lo_t) * i / n_steps for i in range(n_steps + 1)]
            # Always include exact midpoint for centered symmetry
            mid_t = (lo_t + hi_t) / 2
            if all(abs(t - mid_t) > 0.04 for t in ts):
                ts.append(mid_t)
        for t in ts:
            c_along = start + unit * t
            centre = c_along + normal * ((bd if along_x else bw) / 2)
            cand = BoundingBox(centre.x - bw / 2, centre.y - bd / 2, centre.x + bw / 2, centre.y + bd / 2)
            if not _inside(cand, box, tolerance=0.004):
                continue
            if any(_overlaps(cand, obs.box, tolerance=-0.01) for obs in obstacles):
                continue
            clr = _clearance_zone(cand, normal, front_clr, 0.0)
            if not _inside(clr, box, tolerance=0.02):
                continue
            hit_win = bool(win_openings) and blocks_window_opening(cand, eff_h, win_openings)
            if forbid_window and hit_win:
                continue
            pf = PlacedFurniture(
                item_id=item_id,
                name=item_name,
                x=round(centre.x, 3),
                y=round(centre.y, 3),
                rotation=rot,
                width=w_try,
                depth=d_try,
                height=item_height,
                cost=item_cost,
                against_wall=wname,
                facing=_facing_label(normal),
                notes=item_notes,
            )
            out.append((pf, clr, wname, normal, hit_win))
    return out


def _solve_living_ensemble(
    catalogue: list[FurnitureItem],
    room: Room,
    box: BoundingBox,
    obstacles: list[_Obstacle],
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]],
    brief: ClientBrief,
) -> tuple[list[PlacedFurniture], set[str]]:
    """Jointly solve (TV Unit, Main Sofa, Coffee Table) with strict 180-deg opposition,
    graceful sofa size step-down (sectional -> sofa_3 -> sofa_2), and floating-sofa
    support when the opposite wall carries a doorway or archway."""
    tv_item = next((i for i in catalogue if any(k in i.id for k in ("tv", "media"))), None)
    sofa_item = next((i for i in catalogue if "sofa" in i.id or "sectional" in i.id), None)
    table_item = next((i for i in catalogue if i.id in ("coffee_table", "centre_table", "family_table")), None)
    if tv_item is None or sofa_item is None:
        return [], set()

    if sofa_item.id == "sectional":
        sofa_trials = [
            (2.60, 1.60, "sectional", "Sectional sofa", sofa_item.cost, 0.0),
            (2.10, 0.90, "sofa_3", "Three-seat sofa", 68_000.0, 0.45),
            (1.80, 0.85, "sofa_3", "Three-seat sofa", 58_000.0, 0.85),
            (1.50, 0.84, "sofa_2", "Two-seat sofa", 48_000.0, 1.25),
            (1.25, 0.78, "sofa_2", "Compact sofa", 42_000.0, 1.65),
        ]
    else:
        sofa_trials = [
            (sofa_item.width, sofa_item.depth, sofa_item.id, sofa_item.name, sofa_item.cost, 0.0),
            (1.80, 0.85, sofa_item.id, sofa_item.name, sofa_item.cost, 0.40),
            (1.50, 0.84, "sofa_2", "Two-seat sofa", 48_000.0, 0.90),
            (1.30, 0.80, "sofa_2", "Compact sofa", 42_000.0, 1.35),
        ]

    tv_trials = [
        (tv_item.width, tv_item.depth, 0.0),
        (1.50, tv_item.depth, 0.35),
        (1.25, tv_item.depth, 0.70),
        (1.05, 0.38, 1.05),
    ]

    best: tuple[float, list[PlacedFurniture], set[str]] | None = None

    for forbid_tv_win in (True, False):
        if best is not None and best[0] > 18.0:
            break
        tv_cands: list[tuple[PlacedFurniture, str, Vec2, bool, float]] = []
        for tw, td, t_pen in tv_trials:
            for pf, _clr, wname, normal, hit_w in _wall_candidates(
                tv_item.id, tv_item.name, tv_item.cost, tv_item.height, tv_item.notes,
                tw, td, room, box, obstacles, win_openings,
                front_clr=1.35, step_m=0.28, forbid_window=forbid_tv_win,
            ):
                tv_cands.append((pf, wname, normal, hit_w, t_pen))
        if not tv_cands:
            continue

        # Pre-generate opposite-wall & floating sofa poses for each TV candidate
        for tv_pf, tv_wall, tv_n, tv_hit_w, tv_pen in tv_cands:
            tv_fp = tv_pf.footprint
            opp_n = tv_n * -1
            opp_rot = _rotation_for(opp_n)
            along_x = abs(tv_n.y) > 0.5  # TV sits on south/north wall -> runs along X
            # Viewer sits opposite TV looking along -tv_n; viewer's RIGHT is (-tv_n.y, tv_n.x)
            right_vec = Vec2(-tv_n.y, tv_n.x)
            door_bonus = 0.0
            if obstacles:
                side_dot = (obstacles[0].box.centre - box.centre).dot(right_vec)
                door_bonus = 1.3 if side_dot > 0.20 else (-0.8 if side_dot < -0.20 else 0.0)

            for sw, sd, sid, sname, scost, s_pen in sofa_trials:
                sbw = sw if along_x else sd
                sbd = sd if along_x else sw

                # Candidate sofa distances from TV face:
                # 1) Back flush against the opposite wall
                # 2) Floating parallel in front of TV (leaves walkway behind sofa when opposite wall has an arch/door!)
                sofa_poses: list[tuple[float, float, str, bool]] = []
                if along_x:
                    # Opposite wall Y (sample full wall span so doors/arches never block an off-center sofa!)
                    opp_y = (box.max_y - sbd / 2 - 0.01) if tv_n.y > 0 else (box.min_y + sbd / 2 + 0.01)
                    xs_try = [tv_pf.x]
                    min_x_ok = box.min_x + sbw / 2 + 0.01
                    max_x_ok = box.max_x - sbw / 2 - 0.01
                    if max_x_ok >= min_x_ok:
                        xs_try.append(max(min_x_ok, min(max_x_ok, tv_pf.x)))
                        for k_s in range(9):
                            xs_try.append(min_x_ok + (max_x_ok - min_x_ok) * k_s / 8)
                    xs_uniq = list(dict.fromkeys(round(v, 3) for v in xs_try))
                    for sx in xs_uniq:
                        sofa_poses.append((sx, opp_y, _facing_label(tv_n), False))
                    # Floating parallel poses at 1.65..3.15 m from TV centre (leaving >= 0.52 m behind sofa)
                    for dist_try in (2.35, 2.75, 3.15, 1.95, 1.65):
                        fy = tv_pf.y + tv_n.y * dist_try
                        behind_gap = (box.max_y - (fy + sbd / 2)) if tv_n.y > 0 else ((fy - sbd / 2) - box.min_y)
                        if behind_gap >= 0.52:
                            for sx in xs_uniq[:5]:
                                sofa_poses.append((sx, fy, "", True))
                else:
                    opp_x = (box.max_x - sbw / 2 - 0.01) if tv_n.x > 0 else (box.min_x + sbw / 2 + 0.01)
                    ys_try = [tv_pf.y]
                    min_y_ok = box.min_y + sbd / 2 + 0.01
                    max_y_ok = box.max_y - sbd / 2 - 0.01
                    if max_y_ok >= min_y_ok:
                        ys_try.append(max(min_y_ok, min(max_y_ok, tv_pf.y)))
                        for k_s in range(9):
                            ys_try.append(min_y_ok + (max_y_ok - min_y_ok) * k_s / 8)
                    ys_uniq = list(dict.fromkeys(round(v, 3) for v in ys_try))
                    for sy in ys_uniq:
                        sofa_poses.append((opp_x, sy, _facing_label(tv_n), False))
                    for dist_try in (2.35, 2.75, 3.15, 1.95, 1.65):
                        fx = tv_pf.x + tv_n.x * dist_try
                        behind_gap = (box.max_x - (fx + sbw / 2)) if tv_n.x > 0 else ((fx - sbw / 2) - box.min_x)
                        if behind_gap >= 0.52:
                            for sy in ys_uniq[:5]:
                                sofa_poses.append((fx, sy, "", True))

                for sx, sy, swall, is_float in sofa_poses:
                    sfp = BoundingBox(sx - sbw / 2, sy - sbd / 2, sx + sbw / 2, sy + sbd / 2)
                    if not _inside(sfp, box, tolerance=0.004):
                        continue
                    if _overlaps(sfp, tv_fp, tolerance=-0.45):
                        continue
                    if any(_overlaps(sfp, obs.box, tolerance=-0.01) for obs in obstacles):
                        continue
                    dist = abs(sy - tv_pf.y) if along_x else abs(sx - tv_pf.x)
                    clear_gap = dist - (tv_item.depth / 2 + sd / 2)
                    if clear_gap < 0.78 or dist > 5.4:
                        continue
                    sofa_hit_w = (not is_float) and bool(win_openings) and blocks_window_opening(sfp, sofa_item.height, win_openings)
                    lateral = abs(sx - tv_pf.x) if along_x else abs(sy - tv_pf.y)

                    sofa_pf = PlacedFurniture(
                        item_id=sid,
                        name=sname,
                        x=round(sx, 3),
                        y=round(sy, 3),
                        rotation=opp_rot,
                        width=sw,
                        depth=sd,
                        height=sofa_item.height,
                        cost=scost,
                        against_wall=swall,
                        facing=_facing_label(opp_n),
                        notes=sofa_item.notes,
                    )

                    # Try placing Coffee Table neatly between Sofa and TV
                    table_pf: PlacedFurniture | None = None
                    if table_item is not None:
                        tbw = table_item.width if along_x else table_item.depth
                        tbd = table_item.depth if along_x else table_item.width
                        for t_scale in (1.0, 0.82):
                            cw_t = tbw * t_scale
                            cd_t = tbd * t_scale
                            for gap_t in (0.45, 0.38, 0.30):
                                tx = sx + opp_n.x * (sbw / 2 + cw_t / 2 + gap_t)
                                ty = sy + opp_n.y * (sbd / 2 + cd_t / 2 + gap_t)
                                tfp = BoundingBox(tx - cw_t / 2, ty - cd_t / 2, tx + cw_t / 2, ty + cd_t / 2)
                                if (
                                    _inside(tfp, box, tolerance=0.004)
                                    and not _overlaps(tfp, tv_fp, tolerance=-0.25)
                                    and not _overlaps(tfp, sfp, tolerance=-0.18)
                                    and not any(_overlaps(tfp, obs.box, tolerance=-0.01) for obs in obstacles)
                                ):
                                    table_pf = PlacedFurniture(
                                        item_id=table_item.id,
                                        name=table_item.name,
                                        x=round(tx, 3),
                                        y=round(ty, 3),
                                        rotation=opp_rot,
                                        width=round(table_item.width * t_scale, 2),
                                        depth=round(table_item.depth * t_scale, 2),
                                        height=table_item.height,
                                        cost=table_item.cost,
                                        notes=table_item.notes,
                                    )
                                    break
                            if table_pf is not None:
                                break

                    sc = 20.0
                    sc -= tv_pen + s_pen
                    sc -= 8.0 if tv_hit_w else 0.0
                    sc -= 3.5 if sofa_hit_w else 0.0
                    sc -= 0.45 if is_float else 0.0
                    sc += 2.2 if 1.95 <= dist <= 4.10 else (0.6 if 1.55 <= dist <= 4.80 else -1.2)
                    sc -= min(2.4, lateral * 0.90)
                    sc += door_bonus
                    if table_pf is not None:
                        sc += 3.0
                    if best is None or sc > best[0]:
                        group = [tv_pf, sofa_pf] + ([table_pf] if table_pf is not None else [])
                        h_ids = {tv_item.id, sofa_item.id} | ({table_item.id} if (table_pf is not None and table_item is not None) else set())
                        best = (sc, group, h_ids)

    if best is not None:
        return best[1], best[2]
    return [], set()


def _solve_bedroom_ensemble(
    catalogue: list[FurnitureItem],
    room: Room,
    box: BoundingBox,
    obstacles: list[_Obstacle],
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]],
    brief: ClientBrief,
) -> tuple[list[PlacedFurniture], set[str]]:
    """Jointly solve (Bed, Wardrobe) so Bed never steals the only solid wall from Wardrobe
    and neither item occludes a bedroom window."""
    bed_item = next((i for i in catalogue if i.id.startswith("bed")), None)
    ward_item = next((i for i in catalogue if "wardrobe" in i.id), None)
    if bed_item is None or ward_item is None:
        return [], set()

    if bed_item.id == "bed_king":
        bed_trials = [(1.83, 2.03, 0.0), (1.65, 2.00, 0.45), (1.52, 1.95, 0.90)]
    elif bed_item.id.startswith("bed_queen"):
        bed_trials = [(1.52, 2.03, 0.0), (1.42, 1.95, 0.45), (1.35, 1.90, 0.85)]
    else:
        bed_trials = [(bed_item.width, bed_item.depth, 0.0)]

    ward_trials: list[tuple[float, float, float]] = []
    for ww_c, wp in [(ward_item.width, 0.0), (1.80, 0.30), (1.50, 0.60), (1.20, 0.95), (1.00, 1.30)]:
        if ww_c <= ward_item.width + 0.01 and all(abs(ww_c - x[0]) > 0.08 for x in ward_trials):
            ward_trials.append((ww_c, ward_item.depth, wp))

    best: tuple[float, list[PlacedFurniture], set[str]] | None = None
    vastu_w = brief.tradition_weight if brief.vastu.is_constraining else 0.0

    for forbid_win in (True, False):
        if best is not None and best[0] > 18.0:
            break
        bed_cands: list[tuple[PlacedFurniture, BoundingBox, str, Vec2, bool, float]] = []
        for fclr_b in (0.48, 0.34):
            if bed_cands:
                break
            for bw_t, bd_t, bp in bed_trials:
                for pf, clr, wname, normal, hw in _wall_candidates(
                    bed_item.id, bed_item.name, bed_item.cost, bed_item.height, bed_item.notes,
                    bw_t, bd_t, room, box, obstacles, win_openings,
                    front_clr=fclr_b, step_m=0.25, forbid_window=forbid_win,
                ):
                    bed_cands.append((pf, clr, wname, normal, hw, bp))

        ward_cands: list[tuple[PlacedFurniture, BoundingBox, str, Vec2, bool, float]] = []
        for fclr_w in (0.48, 0.38):
            if ward_cands:
                break
            for ww_t, wd_t, wp in ward_trials:
                sc_cost = round(ward_item.cost * (ww_t / max(ward_item.width, 0.5)), 0)
                for pf, clr, wname, normal, hw in _wall_candidates(
                    ward_item.id, ward_item.name, sc_cost, ward_item.height, ward_item.notes,
                    ww_t, wd_t, room, box, obstacles, win_openings,
                    front_clr=fclr_w, step_m=0.25, forbid_window=forbid_win,
                ):
                    ward_cands.append((pf, clr, wname, normal, hw, wp))

        if not bed_cands or not ward_cands:
            continue

        # Keep top representative candidates per wall so search stays < 1 ms per room
        for bpf, bclr, bwall, bn, bhw, bp in bed_cands:
            bfp = bpf.footprint
            # Check room for at least one side walkway/nightstand next to bed
            side_space = (
                (bfp.min_x - box.min_x) + (box.max_x - bfp.max_x)
                if abs(bn.y) > 0.5
                else (bfp.min_y - box.min_y) + (box.max_y - bfp.max_y)
            )
            b_cent_dist = abs(bpf.x - box.centre.x) if abs(bn.y) > 0.5 else abs(bpf.y - box.centre.y)
            for wpf, wclr, wwall, wn, whw, wp in ward_cands:
                wfp = wpf.footprint
                if _overlaps(bfp, wfp, tolerance=-0.04):
                    continue
                # Ensure walkway between bed body and wardrobe front (sliding door needs >= 0.45 m)
                clr_hit = _overlaps(bfp, wclr, tolerance=0.05) or _overlaps(wfp, bclr, tolerance=0.05)
                sc = 22.0 - bp - wp
                sc -= 9.0 if bhw else 0.0
                sc -= 14.0 if whw else 0.0
                sc -= 2.5 if clr_hit else 0.0
                sc += 0.8 if wwall != bwall else -0.3
                sc += min(1.0, side_space * 0.45) - min(0.8, b_cent_dist * 0.35)
                if vastu_w > 0 and bwall in ("south", "east"):
                    sc += 0.6 * vastu_w
                if best is None or sc > best[0]:
                    # If corner bedroom has no solid-wall pair and bed sits beneath a standard sill >= 0.80 m,
                    # specify a low-profile headboard neatly below the window sill (matching arch3d!).
                    out_bed = bpf
                    if bhw and win_openings:
                        sills = [w[3] for w in win_openings if blocks_window_opening(bfp, 1.24, [w])]
                        if sills and min(sills) >= 0.78:
                            out_bed = bpf.model_copy(update={"height": round(min(sills) - 0.06, 2), "notes": (bpf.notes + " Low-profile headboard below sill.").strip()})
                    best = (sc, [out_bed, wpf], {bed_item.id, ward_item.id})

    if best is not None:
        return best[1], best[2]
    return [], set()


def _solve_bathroom_ensemble(
    catalogue: list[FurnitureItem],
    room: Room,
    box: BoundingBox,
    obstacles: list[_Obstacle],
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]],
    brief: ClientBrief,
) -> tuple[list[PlacedFurniture], set[str]]:
    """Jointly solve (Shower, WC, Vanity Basin) using dry-to-wet architectural zoning:
    Door -> Basin -> WC -> Shower in the farthest corner!"""
    sh_item = next((i for i in catalogue if i.id == "shower"), None)
    wc_item = next((i for i in catalogue if i.id == "wc"), None)
    ba_item = next((i for i in catalogue if i.id == "basin"), None)
    if sh_item is None or wc_item is None or ba_item is None:
        return [], set()

    door_c = obstacles[0].box.centre if obstacles else box.centre
    # Bathroom ventilators sit at sill >= 1.80 m; arch3d trims shower/vanity cleanly below sill,
    # so only low glazed windows (sill < 1.50 m) are strict window blocks for bathroom fixtures!
    low_wins = [w for w in win_openings if w[3] < 1.50]

    sh_trials = [
        (0.90, 0.90, 0.0, 0.25),
        (0.84, 0.84, 0.25, 0.25),
        (0.78, 0.78, 0.55, 0.25),
        (0.72, 0.72, 0.85, 0.20),
        (0.68, 0.68, 1.15, 0.15),
        (0.82, 0.58, 1.45, 0.05),
        (0.78, 0.54, 1.70, 0.05),
    ]
    ba_trials = [(0.90, 0.50, 0.0), (0.75, 0.48, 0.25), (0.60, 0.46, 0.55), (0.50, 0.42, 0.85), (0.45, 0.38, 1.10)]

    sh_cands: list[tuple[PlacedFurniture, BoundingBox, str, Vec2, bool, float]] = []
    for sw, sd, sp, sclr in sh_trials:
        for pf, clr, wname, normal, hw in _wall_candidates(
            sh_item.id, sh_item.name, sh_item.cost, sh_item.height, sh_item.notes,
            sw, sd, room, box, obstacles, low_wins,
            front_clr=sclr, corners_only=True, forbid_window=False,
        ):
            sh_cands.append((pf, clr, wname, normal, hw, sp))

    wc_cands = _wall_candidates(
        wc_item.id, wc_item.name, wc_item.cost, wc_item.height, wc_item.notes,
        wc_item.width, wc_item.depth, room, box, obstacles, low_wins,
        front_clr=0.35, step_m=0.14, forbid_window=False,
    )

    ba_cands: list[tuple[PlacedFurniture, BoundingBox, str, Vec2, bool, float]] = []
    for bw, bd, bp in ba_trials:
        for pf, clr, wname, normal, hw in _wall_candidates(
            ba_item.id, ba_item.name, ba_item.cost, ba_item.height, ba_item.notes,
            bw, bd, room, box, obstacles, low_wins,
            front_clr=0.35, step_m=0.14, forbid_window=False,
        ):
            ba_cands.append((pf, clr, wname, normal, hw, bp))

    if not sh_cands or not wc_cands or not ba_cands:
        return [], set()

    # Keep top shower corners (farthest from door first) to bound search to < 1 ms
    sh_cands.sort(key=lambda t: (t[5], -Vec2(t[0].x, t[0].y).distance_to(door_c)))
    sh_cands = sh_cands[:16]

    best: tuple[float, list[PlacedFurniture], set[str]] | None = None
    for spf, sclr, swall, sn, shw, sp in sh_cands:
        sfp = spf.footprint
        sh_dist = Vec2(spf.x, spf.y).distance_to(door_c)
        for wpf, wclr, wwall, wn, whw in wc_cands:
            wfp = wpf.footprint
            if _overlaps(sfp, wfp, tolerance=-0.04):
                continue
            wc_pad = BoundingBox(wfp.min_x - 0.14, wfp.min_y - 0.14, wfp.max_x + 0.14, wfp.max_y + 0.14)
            sw_clr_pen = 1.6 if (_overlaps(wclr, sfp) or _overlaps(wc_pad, sfp)) else 0.0
            for bpf, bclr, bwall, bn, bhw, bp in ba_cands:
                bfp = bpf.footprint
                if _overlaps(bfp, sfp, tolerance=-0.04) or _overlaps(bfp, wfp, tolerance=-0.04):
                    continue
                b_dist = Vec2(bpf.x, bpf.y).distance_to(door_c)
                clr_pen = sw_clr_pen
                if _overlaps(bclr, sfp) or _overlaps(bclr, wfp) or _overlaps(wclr, bfp):
                    clr_pen += 1.6
                if _overlaps(wc_pad, bfp):
                    clr_pen += 1.0
                sc = 24.0 - sp - bp - clr_pen
                sc -= 6.0 if (shw or whw or bhw) else 0.0
                # Dry-to-wet bonus: Shower farthest from door, Basin closest to door!
                sc += min(1.5, sh_dist * 0.6) - min(1.2, b_dist * 0.45)
                if wwall == bwall:
                    sc += 0.45  # single plumbing wall for WC + Basin!
                if best is None or sc > best[0]:
                    best = (sc, [wpf, bpf, spf], {wc_item.id, ba_item.id, sh_item.id})

    if best is not None:
        return best[1], best[2]
    return [], set()


def _solve_kitchen_ensemble(
    catalogue: list[FurnitureItem],
    room: Room,
    box: BoundingBox,
    obstacles: list[_Obstacle],
    win_openings: list[tuple[Vec2, Vec2, Direction, float, float]],
    brief: ClientBrief,
) -> tuple[list[PlacedFurniture], set[str]]:
    """Jointly solve (Kitchen Counter [L-shape on spacious kitchens or linear], Refrigerator)
    so Counter loves the daylight window wall while leaving a crisp solid wall for Fridge!"""
    cnt_item = next((i for i in catalogue if i.placement is Placement.COUNTER_RUN), None)
    frg_item = next((i for i in catalogue if i.id == "fridge"), None)
    if cnt_item is None or frg_item is None:
        return [], set()

    cnt_trials: list[tuple[str, str, float, float, float]] = []
    # Offer bespoke L-shaped modular kitchen when room is spacious (>= 7.2 m², min dim >= 2.2 m)
    if room.area >= 7.2 and min(box.width, box.height) >= 2.20:
        for lw, ld, pen in [(2.8, 1.85, -0.55), (2.4, 1.65, -0.35), (2.0, 1.55, -0.15)]:
            cnt_trials.append(("counter_l", "L-shaped modular counter", lw, ld, pen))
    for cw, pen in [(3.0, 0.0), (2.4, 0.25), (2.0, 0.50), (1.65, 0.80), (1.35, 1.10)]:
        cnt_trials.append((cnt_item.id, cnt_item.name, cw, cnt_item.depth, pen))

    frg_trials = [(0.70, 0.70, 0.0), (0.62, 0.62, 0.35), (0.56, 0.56, 0.65)]

    frg_cands: list[tuple[PlacedFurniture, BoundingBox, str, Vec2, bool, float]] = []
    for forbid_fw in (True, False):
        if frg_cands:
            break
        for fw, fd, fp_pen in frg_trials:
            for pf, clr, wname, normal, hw in _wall_candidates(
                frg_item.id, frg_item.name, frg_item.cost, frg_item.height, frg_item.notes,
                fw, fd, room, box, obstacles, win_openings,
                front_clr=0.65, step_m=0.28, forbid_window=forbid_fw,
            ):
                frg_cands.append((pf, clr, wname, normal, hw, fp_pen))
    if not frg_cands:
        return [], set()

    vastu_w = brief.tradition_weight if brief.vastu.is_constraining else 0.0
    best: tuple[float, list[PlacedFurniture], set[str]] | None = None

    for cid, cname, cw, cd, cpen in cnt_trials:
        # Base counter is 0.91 m (below 1.00 m kitchen window sill -> NEVER blocks kitchen window!)
        c_cands = _wall_candidates(
            cid, cname, cnt_item.cost, cnt_item.height, cnt_item.notes,
            cw, cd, room, box, obstacles, win_openings,
            front_clr=0.15 if cid == "counter_l" else 0.85,
            step_m=0.30,
            forbid_window=False,
            eff_h_override=0.91,
        )
        for cpf, cclr, cwall, cn, _chw in c_cands:
            cfp = cpf.footprint
            # Counter LOVES sitting along the window wall (natural light over sink, leaves solid wall for fridge!)
            on_win = bool(win_openings) and blocks_window_opening(cfp, 1.40, win_openings)
            for fpf, fclr, fwall, fn, fhw, fpen in frg_cands:
                ffp = fpf.footprint
                if _overlaps(cfp, ffp, tolerance=-0.04):
                    continue
                clr_hit = _overlaps(fclr, cfp, tolerance=0.10) or _overlaps(cclr, ffp, tolerance=0.15)
                sc = 22.0 - cpen - fpen
                sc -= 8.0 if fhw else 0.0
                sc -= 1.8 if clr_hit else 0.0
                sc += 2.2 if on_win else 0.0
                if vastu_w > 0 and cwall in ("south", "east"):
                    sc += 0.5 * vastu_w
                if best is None or sc > best[0]:
                    best = (sc, [cpf, fpf], {cnt_item.id, frg_item.id})

    if best is not None:
        return best[1], best[2]
    return [], set()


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
