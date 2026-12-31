"""Curated hall-centric residential archetypes: real Indian & modern house plans
with zero hotel-style common corridors.

Instead of splitting a home down the middle with a 10–15 m central hallway,
every archetype here is built around the spatial logic real residential
architects draw:

* **Open Living–Dining Hall Hub (`hall_hub`)** — Street-facing Foyer & Living
  opening through a wide arch into a central daylit Dining Hall, with Kitchen
  + Utility directly behind it, a compact stacked dog-leg Staircase (7.5–10.5 m²)
  on one side wall, and a tiny 3.5–6.5 m² private Vestibule / Upper Landing
  connecting bedrooms and bathrooms without long corridors.
* **Side-Gallery Villa (`side_gallery`)** — Public wing (Living → Dining →
  Kitchen + Utility) running continuously along one garden-facing flank; quiet
  private wing (Bedrooms, Staircase, compact Vestibule & Wet Core) along the
  other. Gives Schemes B & C genuinely distinct architectural massing.
* **Compact Urban Duplex (`compact_2band`)** — Tight 20×30 to 25×40 ft urban
  sites: compact 7.0 m² stacked stair tucked into a two-band footprint, open
  Living–Dining, compact 3.5–4.5 m² hall knuckle, corner bedrooms upstairs.

Every candidate is constructed in canonical coordinates (frontage along u in
[0, Wh], road at v = Dh, rear garden at v = 0), strictly checked for:
- zero overlaps & 100% full rectangular floor plate alignment across levels,
- 100% identical stacked staircase coordinates across floors,
- compact circulation (<= 8.5% floor share, <= 4.5 m run),
- zero wet rooms over Kitchen, Puja, or Dining,
- Master Bedroom strictly the largest bedroom with en-suite bathroom,
- statutory NBC clear widths & minimum areas honoured by construction,
- real daylight on every habitable room, and Vastu quadrant alignment.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from aip.domain.geometry import BoundingBox, Direction, Vec2, rectangle
from aip.domain.plan import Room, RoomType
from aip.engines.architecture.feasibility import FURNISH_MIN, comfort_cap
from aip.engines.architecture.parti import (
    ASPECT,
    BEDS,
    DRAWN,
    MAX_D,
    MAX_W,
    MIN_AREA,
    MIN_S,
    OUTDOOR,
    SERVICE,
    UNDER,
    VASTU_PEN,
    WET,
    P,
    _fit,
)
from aip.engines.architecture.programme import PRIVATE_HOST, is_through, may_enter

T = RoomType

#: Hard architectural caps to prevent giant staircases, halls, or filler baths.
MAX_STAIR_AREA = 11.75
MAX_CORRIDOR_RUN = 4.6
MAX_CIRC_SHARE = 0.085

#: Hard statutory/furnishing minimum clear widths (never violated even on tight plots).
HARD_MIN_W: dict[RoomType, float] = {
    T.MASTER_BEDROOM: 3.02,
    T.BEDROOM: 2.75,
    T.GUEST_BEDROOM: 2.75,
    T.CHILDREN_BEDROOM: 2.75,
    T.LIVING: 3.05,
    T.DRAWING: 3.0,
    T.FAMILY: 2.75,
    T.DINING: 2.55,
    T.KITCHEN: 2.15,
    T.STUDY: 2.45,
    T.HOME_OFFICE: 2.45,
    T.LIBRARY: 2.45,
    T.GYM: 2.75,
    T.HOME_THEATRE: 3.05,
    T.SERVANT: 2.45,
    T.BATHROOM: 1.52,
    T.TOILET: 1.25,
    T.POWDER: 1.22,
    T.PUJA: 1.25,
    T.UTILITY: 1.25,
    T.LAUNDRY: 1.25,
    T.PANTRY: 1.25,
    T.STORE: 1.25,
    T.FOYER: 1.55,
    T.GARAGE: 2.85,
    T.VERANDAH: 1.45,
    T.BALCONY: 1.25,
    T.TERRACE: 1.55,
    T.COURTYARD: 2.45,
    T.CORRIDOR: 1.20,
    T.LOBBY: 1.30,
    T.STAIRCASE: 2.00,
    T.WARDROBE: 1.25,
}

#: Statutory NBC minimum floor areas for habitable rooms (+ tiny safety margin).
STAT_MIN_AREA: dict[RoomType, float] = {
    T.MASTER_BEDROOM: 11.2,
    T.BEDROOM: 9.55,
    T.GUEST_BEDROOM: 9.55,
    T.CHILDREN_BEDROOM: 9.55,
    T.LIVING: 12.5,
    T.DRAWING: 10.5,
    T.FAMILY: 9.8,
    T.DINING: 7.8,
    T.KITCHEN: 5.8,
    T.STUDY: 7.8,
    T.HOME_OFFICE: 7.8,
    T.BATHROOM: 3.0,
    T.TOILET: 1.9,
    T.PUJA: 2.0,
    T.UTILITY: 2.2,
}


def _min_w_for(p: P, band_d: float, *, compact: bool = False) -> float:
    """Minimum safe width for room `p` inside a band of depth `band_d` so it NEVER
    violates statutory NBC area, clear-width, or aspect-ratio guardrails."""
    base = HARD_MIN_W.get(p.type, max(1.25, p.min_s))
    if compact and p.type in (T.LIVING, T.MASTER_BEDROOM, T.BEDROOM, T.DINING):
        # NBC statutory clear width is 2.4 m; relax comfort floor slightly on 20x30/25x35 plots.
        base = max(2.45, base * 0.86)
    stat_a = STAT_MIN_AREA.get(p.type, 0.0)
    if compact and p.type is T.LIVING:
        stat_a = 10.2
    if stat_a > 0 and band_d > 0.5:
        base = max(base, stat_a / band_d)
    return base


def _nat_w_for(p: P, band_d: float, *, compact: bool = False) -> float:
    """Preferred natural width that hits real furniture clearances (FURNISH_MIN)
    whenever the band can afford it, without making tight bands infeasible."""
    w = max(_min_w_for(p, band_d, compact=compact), p.area / max(band_d, 1.5))
    if not compact:
        need = FURNISH_MIN.get(p.type)
        if need is not None:
            s_min, l_min = need
            if band_d >= l_min - 0.02:
                w = max(w, s_min + 0.03)
            elif band_d >= s_min - 0.02:
                w = max(w, l_min + 0.03)
            else:
                w = max(w, s_min + 0.03)
    return w


@dataclass(slots=True)
class ArchConfig:
    """One parametric variation of a hall-centric residential archetype."""

    kind: str                  # "hall_hub", "side_gallery", "compact_2band"
    flip_u: bool = False       # mirror across frontage (essential for N/S/E/W Vastu)
    master_front: bool = True  # upstairs Master Bedroom on front vs rear band
    bed_down: bool = False     # place 1 non-master bedroom on ground floor (elders / 4BHK+)
    kitchen_outer: bool = True # Kitchen beside Utility vs Utility behind Kitchen
    width_frac: float = 0.88   # share of feasible width range [lo, hi]
    stair_rot: bool = False    # rotate dog-leg stair across band on tight/shallow plots
    bath_in_core: bool = True  # place ground common bath inside Core beside Vestibule
    puja_right: bool = False   # place Foyer+Puja on right flank of Front (NE on North-facing!)
    kitchen_front: bool = False  # place Kitchen in Front-SE corner (real AP/Indian East/South Vastu!)
    rear_puja: bool = False    # place Puja in Rear-NE corner (West/South Vastu!)


def _make_piece(req, scale: float = 1.0) -> P:
    return P(
        req.type,
        float(req.target_area),
        req,
        name=getattr(req, "label", None),
        scale=scale,
    )


def _pair_suites(ps: list[P]) -> dict[int, P]:
    """Attach bathrooms to bedrooms, keeping one common bath when baths < beds."""
    beds = sorted(
        [p for p in ps if p.type in BEDS],
        key=lambda p: (
            not getattr(p.req, "attached_bathroom", False),
            p.type is not T.MASTER_BEDROOM,
            -p.area,
        ),
    )
    baths = sorted([p for p in ps if p.type is T.BATHROOM], key=lambda p: -p.area)
    keep_common = 1 if (0 < len(baths) < len(beds) and len(beds) > 1) else 0
    attach = max(0, len(baths) - keep_common)
    mapping: dict[int, P] = {}
    for bed in beds[:attach]:
        b = baths.pop(0)
        b.host = bed
        mapping[id(bed)] = b
    return mapping


class ArchetypePlanner:
    """Parametric hall-centric residential house planner."""

    def __init__(
        self,
        envelope: BoundingBox,
        road: Direction | None,
        stair_on: bool,
        *,
        cover: float = 0.0,
        side: int = 0,
        north_angle: float = 0.0,
        prefer=None,
        vastu_weight: float = 0.0,
        elders: bool = False,
        seed: int = 0,
        compact_stair: bool = False,
        pool: str = "",
        lawn_share: float = 0.0,
        style: str = "contemporary",
    ) -> None:
        self.env = envelope
        r = (road.cardinal if road is not None else Direction.N).value
        self.road = (
            r
            if r in {"N", "S", "E", "W"}
            else (r[side] if len(r) == 2 and r[side] in "NSEW" else "N")
        )
        across_x = self.road in {"N", "S"}
        self.W = envelope.width if across_x else envelope.height
        self.D = envelope.height if across_x else envelope.width
        self.stair_on = stair_on
        # Respect LayoutGenerator's exact compact_stair decision so stair dimensions
        # ALWAYS match the furnishability check (2.0x3.55 compact vs 2.32x3.82 standard).
        self.compact_stair = bool(compact_stair) or (bool(cover) and cover < 78.0) or self.W < 6.8
        self.min_scale = 0.92 if self.compact_stair else 1.0
        # Realistic dog-leg staircase: 7.6 m² on ultra-tight plots, 8.9 m² standard
        # (always >= 2.0 x 3.82 m real dog-leg flight length, never bloats to 15-24 m²!).
        if self.compact_stair:
            run = 3.82 if (max(self.W, self.D) >= 10.5 and (not cover or cover >= 68.0)) else 3.55
            self.st_w, self.st_run = 2.00, run
            if 7.18 <= self.W < 7.80 and self.D >= 9.50:
                self.st_rot_w, self.st_rot_d = 3.46, 2.00
            else:
                self.st_rot_w, self.st_rot_d = (run if (self.W >= 7.2 and run >= 3.8) else 3.52 if self.W >= 6.8 else 3.25 if self.W >= 6.2 else 3.10), 2.00
        else:
            self.st_w, self.st_run = 2.32, 3.82
            self.st_rot_w, self.st_rot_d = 3.82, 2.32
        self.cover = cover or (self.W * self.D)
        self.north = north_angle
        self.prefer = prefer or (lambda _t: None)
        self.vastu_w = vastu_weight
        self.elders = elders
        self.seed = seed
        self.pool = pool or ""
        self.lawn_share = float(lawn_share or 0.0)
        self.style = style or "contemporary"
        self.beds = 3
        self.notes: list[tuple] = []

    def _anchor_box(self, Wh: float, Dh: float, front_frac: float = 0.18, front_cap: float = 2.4) -> tuple[float, float]:
        """Anchor the house cleanly inside (self.W, self.D).
        - When 0% lawn & no pool: push flush to front/rear setback edges (full house inside setbacks).
        - When a pool is requested: keep the house flush to the front setback so the private
          rear yard is maximised, and bias side margin on wide-shallow plots so a side-yard pool fits."""
        gap = max(0.0, self.D - Dh)
        if self.lawn_share <= 0.01 and not self.pool:
            v_top = self.D - gap * 0.5
        elif self.pool:
            v_top = self.D
        else:
            v_top = self.D - min(gap * front_frac, front_cap)
        v_off = v_top - Dh
        side_gap = max(0.0, self.W - Wh)
        if self.pool and gap < 5.2 and side_gap >= 5.2:
            u_off = side_gap * 0.25
        else:
            u_off = side_gap * 0.5
        return u_off, v_off

    # ------------------------------------------------------------ coordinates --

    def _poly(self, u0: float, v0: float, u1: float, v1: float):
        e, W, D = self.env, self.W, self.D
        if self.road == "N":
            x0, y0, x1, y1 = e.min_x + u0, e.min_y + v0, e.min_x + u1, e.min_y + v1
        elif self.road == "S":
            x0, y0, x1, y1 = e.min_x + (W - u1), e.min_y + (D - v1), e.min_x + (W - u0), e.min_y + (D - v0)
        elif self.road == "E":
            x0, y0, x1, y1 = e.min_x + v0, e.min_y + (W - u1), e.min_x + v1, e.min_y + (W - u0)
        else:
            x0, y0, x1, y1 = e.min_x + (D - v1), e.min_y + u0, e.min_x + (D - v0), e.min_y + u1
        return rectangle(Vec2(x0, y0), x1 - x0, y1 - y0)

    def _bearing(self, du: float, dv: float) -> float:
        dx, dy = {"N": (du, dv), "S": (-du, -dv), "E": (dv, -du), "W": (-dv, du)}[self.road]
        return (math.degrees(math.atan2(dx, dy)) - self.north) % 360

    def _miss(self, rect, want: Direction, cu: float, cv: float) -> float:
        _, u0, v0, u1, v1 = rect
        du, dv = (u0 + u1) / 2 - cu, (v0 + v1) / 2 - cv
        if math.hypot(du, dv) < 0.8:
            return 0.0 if want is Direction.CENTRE else 0.5
        if want is Direction.CENTRE:
            return min(1.0, math.hypot(du, dv) / 4.0)
        b = self._bearing(du, dv)
        diff = abs((b - want.bearing + 180) % 360 - 180)
        return max(0.0, (diff - 22.5) / 157.5)

    # ------------------------------------------------------------ level prep --

    def _prepare_levels(self, levels: list[list], cfg: ArchConfig, scale: float) -> list[list[P]] | None:
        lv: list[list[P]] = []
        for reqs in levels:
            ps = []
            for r in reqs:
                if r.type in DRAWN:
                    continue
                if r.type is T.TERRACE and "fills the footprint" in (r.notes or ""):
                    continue
                if r.type is T.FOYER and (self.W < 7.8 or self.D < 6.5) and "Requested" not in (r.notes or ""):
                    continue
                p = _make_piece(r, self.min_scale)
                if scale < 1.0:
                    p.area = max(p.area * scale, min(p.area, MIN_AREA.get(p.type, p.area * 0.78)))
                ps.append(p)
            lv.append(ps)
        if not lv or not lv[0]:
            return None
        for upper in lv[1:]:
            for p in [x for x in upper if x.type in {T.COURTYARD, T.VERANDAH, T.GARAGE}]:
                upper.remove(p)
                lv[0].append(p)
        if len(lv) > 1 and cfg.bed_down and not any(p.type in BEDS for p in lv[0]):
            up = next((l for l in lv[1:] if sum(1 for p in l if p.type in BEDS) >= 2), None)
            if up is not None:
                bed = min(
                    (p for p in up if p.type in BEDS and p.type is not T.MASTER_BEDROOM),
                    key=lambda p: p.area,
                    default=None,
                )
                if bed is not None:
                    up.remove(bed)
                    lv[0].append(bed)
                    if not any(p.type is T.BATHROOM for p in lv[0]):
                        up_baths = [p for p in up if p.type is T.BATHROOM]
                        up_beds = sum(1 for p in up if p.type in BEDS)
                        if len(up_baths) > up_beds:
                            b = up_baths[-1]
                            up.remove(b)
                            lv[0].append(b)
        # Rebalance crowded 5BHK/6BHK G+1 upper floors: move 1-2 non-master bedrooms
        # (and non-pinned extras ONLY if L0 isn't already packed) so neither floor overflows!
        if len(lv) == 2:
            up1 = lv[1]
            max_g_beds = 1 if len(lv[0]) >= 10 else 2
            while sum(1 for p in up1 if p.type in BEDS) >= 5 and sum(1 for p in lv[0] if p.type in BEDS) < max_g_beds:
                bed = min(
                    (p for p in up1 if p.type in BEDS and p.type is not T.MASTER_BEDROOM),
                    key=lambda p: p.area,
                    default=None,
                )
                if bed is None:
                    break
                up1.remove(bed)
                lv[0].append(bed)
                up_baths = [p for p in up1 if p.type is T.BATHROOM]
                if len(up_baths) > sum(1 for p in up1 if p.type in BEDS):
                    b = up_baths[-1]
                    up1.remove(b)
                    lv[0].append(b)
            if sum(1 for p in up1 if p.type in BEDS) >= 4 and self.W >= 11.0 and len(lv[0]) <= 11:
                move_down = [
                    p for p in up1
                    if p.type in {T.HOME_THEATRE, T.STUDY, T.LIBRARY, T.GYM}
                    and (p.req is None or "Requested" not in (getattr(p.req, "notes", "") or ""))
                ]
                for extra_p in move_down[:max(0, 12 - len(lv[0]))]:
                    up1.remove(extra_p)
                    lv[0].append(extra_p)
        for ps in lv:
            beds = sum(1 for p in ps if p.type in BEDS)
            if beds and not any(p.type in WET for p in ps):
                donor = next(
                    (
                        d for d in lv if d is not ps
                        and sum(1 for p in d if p.type is T.BATHROOM) > max(1, sum(1 for p in d if p.type in BEDS))
                    ),
                    None,
                )
                if donor is not None:
                    b = next(p for p in donor if p.type is T.BATHROOM)
                    donor.remove(b)
                    ps.append(b)
        return lv

    # ------------------------------------------------------------ band tiling --

    @staticmethod
    def _tile_h(
        items: list[tuple[P | list[P], float, float, float]],
        u0: float,
        v0: float,
        u1: float,
        v1: float,
        placed: list,
    ) -> bool:
        """Tile [u0, u1] x [v0, v1] cleanly with items of (spec, nat_w, min_w, max_w)."""
        W = u1 - u0
        D = v1 - v0
        if W < 0.5 or D < 0.5 or not items:
            return not items
        nats = [x[1] for x in items]
        mins = [x[2] for x in items]
        maxs = [x[3] for x in items]
        ws = _fit(W, nats, mins, maxs)
        if ws is None:
            return False
        u = u0
        for (spec, _n, _mn, _mx), w in zip(items, ws):
            if isinstance(spec, list):
                sub_nats = [max(p.area / max(w, 0.8), p.fixed_d or HARD_MIN_W.get(p.type, p.min_s)) for p in spec]
                sub_mins = [p.fixed_d or HARD_MIN_W.get(p.type, p.min_s) for p in spec]
                sub_maxs = [
                    p.fixed_d if p.fixed_d is not None else MAX_D.get(p.type, math.inf)
                    for p in spec
                ]
                ds = _fit(D, sub_nats, sub_mins, sub_maxs)
                if ds is None:
                    return False
                v = v1
                for p, d_ in zip(spec, ds):
                    placed.append((p, u, v - d_, u + w, v))
                    v -= d_
            else:
                placed.append((spec, u, v0, u + w, v1))
            u += w
        return True

    # ------------------------------------------------------------ hall_hub --

    def _build_hall_hub(
        self,
        lv: list[list[P]],
        Wh: float,
        Dh: float,
        cfg: ArchConfig,
    ) -> tuple[list[list], tuple[float, float, float, float]] | None:
        """Classic 3-band Open Living–Dining Hall Hub (works for G, G+1, G+2, 1–5 BHK)."""
        multi = len(lv) > 1 and self.stair_on
        full_plot_house = self.lawn_share <= 0.01 and not self.pool
        if multi:
            st_w = self.st_rot_w if cfg.stair_rot else self.st_w
            st_d = self.st_rot_d if cfg.stair_rot else self.st_run
            if cfg.stair_rot:
                # Dining sits inside Core: dc MUST stay >= 2.72 m (FURNISH_MIN[DINING] = 2.7x3.0 m!).
                # On classic 30x40 plots (7.18 <= Wh < 7.80, Dh >= 9.55), set dc=3.02 so Dining
                # hits >= 2.66 x 3.02 (furnishable!) while leaving df >= 3.62 & db >= 3.02!
                if 7.18 <= Wh < 7.80 and Dh >= 9.55 and self.compact_stair:
                    dc = 3.02
                else:
                    dc_min = 2.72 if Dh >= 8.70 else 2.58
                    dc = max(st_d, dc_min, min(2.78 if Dh < 10.6 else 3.15, Dh * 0.28))
            else:
                dc_hi = 4.95 if (full_plot_house and self.D >= 16.0) else (4.45 if self.cover >= 380.0 else 3.95)
                dc = max(st_d, min(dc_hi, Dh * 0.26))
            dc = min(dc, MAX_STAIR_AREA / max(st_w, 1.8), 4.95 if (full_plot_house and self.D >= 16.0) else (4.45 if self.cover >= 380.0 else 4.00))
        else:
            st_w = 0.0
            dc_floor = 3.15 if Dh >= 10.0 else 2.95
            dc = max(dc_floor, min(4.60 if (full_plot_house and self.D >= 16.0) else (4.10 if self.cover >= 380.0 else 3.85), Dh * 0.30))

        rem_d = Dh - dc
        min_rem = 5.3 if self.compact_stair else (6.05 if (self.W >= 9.0 and Dh < 9.4) else 5.8)
        if rem_d < min_rem:
            return None
        # Keep band depth human-scaled (<= 5.05 m on 10%+ lawn plots so rooms never blow past
        # 1.6x brief_area / 28% plate); only stretch deeper when 0%-lawn needs full-plot fill.
        band_cap = (
            (5.45 if (self.D >= 18.0 and self.cover >= 420.0) else 4.95 if (self.D >= 14.5 and self.cover >= 140.0) else 4.32) if multi
            else 4.75 if (not multi and self.D >= 13.0 and self.cover >= 120.0)
            else 4.65 if self.cover >= 240.0
            else 4.35
        )
        if full_plot_house and self.D >= 14.0:
            band_cap = max(band_cap, min(6.20, (self.D - dc) / 2.0 + 0.05))
        if rem_d > 2.0 * band_cap:
            Dh = dc + 2.0 * band_cap
            rem_d = 2.0 * band_cap
        if rem_d >= 7.00 and self.cover >= 95.0 and Wh >= 6.4:
            # Ensure Front >= 3.65 (Living >= 3.6) and Rear >= 3.35 (Master >= 3.3) whenever depth allows.
            if not cfg.master_front and multi:
                df = max(3.62, min(band_cap, rem_d - 3.36, rem_d * 0.50))
            else:
                df = max(3.65, min(band_cap, rem_d - 3.34, rem_d * 0.51))
        elif rem_d >= 6.64 and Wh >= 6.4:
            # Keep Front >= 3.62 (Living & Front Master >= 3.6!) and Rear >= 3.02 (Bedrooms >= 3.0!)
            df = max(3.62, min(band_cap, rem_d - 3.02))
        elif rem_d >= 6.20 and Wh >= 6.4:
            df = max(3.35, min(band_cap, rem_d - 2.85, rem_d * 0.53))
        else:
            df = max(2.85, min(band_cap, rem_d - 2.65, rem_d * 0.50))
        db = rem_d - df
        if db < 2.65 or df < 2.75:
            return None

        has_garage = any(p.type is T.GARAGE for p in lv[0])
        has_ver = any(p.type in (T.VERANDAH, T.BALCONY) for p in lv[0])
        if has_garage and df < 4.6 and rem_d >= 7.6:
            df = min(4.75 if multi else 5.05, rem_d - 3.0)
            db = rem_d - df
        elif not multi and has_ver and df < 4.3 and rem_d >= 7.3:
            df = min(4.30 if rem_d < 8.4 else 4.70, rem_d - 3.50)
            db = rem_d - df

        v1 = db
        v2 = db + dc
        v3 = Dh

        u_off, v_off = self._anchor_box(Wh, Dh, 0.18, 2.4)

        # Compact vestibule strictly capped at <= 1.78 m wide (NEVER a "room" or hotel hall!)
        vest_w = max(1.30, min(1.75, Wh * 0.145))
        narrow_upper = self.W <= 6.2

        floors_out: list[list] = []
        below_no_wet: list[tuple[float, float, float, float]] = []
        below_courtyards: list[tuple[float, float, float, float]] = []
        below_courtyards: list[tuple[float, float, float, float]] = []
        no_wet_types = set(UNDER) | {T.UTILITY}

        for li, raw_ps in enumerate(lv):
            ps = list(raw_ps)
            suites = _pair_suites(ps)
            placed: list = []

            if li == 0:
                ok = self._build_ground_bands(
                    ps, suites, Wh, df, dc, db, v1, v2, v3,
                    st_w if multi else 0.0, vest_w, cfg, placed,
                )
                if not ok:
                    return None
                below_no_wet = [
                    (a0, b0, a1, b1)
                    for (p, a0, b0, a1, b1) in placed
                    if p.type in no_wet_types
                ]
                below_courtyards = [
                    (a0, b0, a1, b1)
                    for (p, a0, b0, a1, b1) in placed
                    if p.type is T.COURTYARD
                ]
            else:
                ok = self._build_upper_bands(
                    li, ps, suites, Wh, df, dc, db, v1, v2, v3,
                    st_w if multi else 0.0, vest_w, narrow_upper,
                    below_no_wet, cfg, placed,
                    below_courtyards=below_courtyards,
                )
                if not ok:
                    return None

            if cfg.flip_u:
                placed = [(p, Wh - a1, b0, Wh - a0, b1) for (p, a0, b0, a1, b1) in placed]
            placed = [(p, u_off + a0, v_off + b0, u_off + a1, v_off + b1) for (p, a0, b0, a1, b1) in placed]
            floors_out.append(placed)

        return floors_out, (u_off, v_off, u_off + Wh, v_off + Dh)

    def _build_ground_bands(
        self,
        ps: list[P],
        suites: dict[int, P],
        Wh: float,
        df: float,
        dc: float,
        db: float,
        v1: float,
        v2: float,
        v3: float,
        st_w: float,
        vest_w: float,
        cfg: ArchConfig,
        placed: list,
    ) -> bool:
        """Assemble Ground Floor Front / Core Hub / Rear bands with zero hotel corridors."""
        used: set[int] = set(id(b) for b in suites.values())

        def take(pred):
            got = [p for p in ps if id(p) not in used and pred(p)]
            for p in got:
                used.add(id(p))
            return got

        balconies = take(lambda p: p.type is T.BALCONY)
        for b in balconies:
            b.type = T.VERANDAH
        verandahs = take(lambda p: p.type is T.VERANDAH) + balconies
        garages = take(lambda p: p.type is T.GARAGE)
        foyers = take(lambda p: p.type is T.FOYER)
        livings = take(lambda p: p.type in (T.LIVING, T.DRAWING))
        livings.sort(key=lambda p: p.type is not T.LIVING)
        fams = take(lambda p: p.type is T.FAMILY)
        dinings = take(lambda p: p.type is T.DINING)
        kitchens = take(lambda p: p.type is T.KITCHEN)
        utils = take(lambda p: p.type in SERVICE)
        pujas = take(lambda p: p.type is T.PUJA)
        wets = take(lambda p: p.type in WET)
        courts = take(lambda p: p.type is T.COURTYARD)
        terraces = take(lambda p: p.type is T.TERRACE)
        beds = take(lambda p: p.type in BEDS)
        beds.sort(key=lambda p: (p.type is not T.MASTER_BEDROOM, -p.area))
        others = take(lambda p: True)

        if not livings:
            return False

        # --- CORE HUB BAND [v1, v2] ---
        # Left-to-right: [Staircase] | [Compact Vestibule (1.3–1.75 m)] | [Common Bath? / Family?] | [Dining Hall]
        core_items: list[tuple] = []
        if st_w > 0:
            stair_p = P(T.STAIRCASE, st_w * dc, name="Staircase", scale=self.min_scale)
            core_items.append((stair_p, st_w, st_w, st_w))

        common_bath = wets.pop(0) if wets else None
        need_vest = (st_w > 0) or bool(beds) or (common_bath is not None) or bool(others)
        vest_p = P(T.CORRIDOR, vest_w * dc, name="Stair hall", scale=self.min_scale) if need_vest else None

        dining_p = dinings.pop(0) if dinings else None
        din_min_w = _min_w_for(dining_p, dc) if dining_p is not None else 0.0
        if dining_p is not None:
            # Give Dining its furnishable 2.7 x 3.0 m floor whenever Core width allows!
            din_furn_w = 2.66 if dc >= 2.96 else 2.96
            if Wh - st_w - (1.20 if vest_p else 0.0) >= din_furn_w:
                din_min_w = max(din_min_w, din_furn_w)
        min_core_bath = HARD_MIN_W[T.BATHROOM]
        # On wide plots (Wh >= 8.6 m), ALWAYS put Common Bath in Rear directly beneath
        # Stair hall so it opens legally from Stair hall with a real exterior window, while
        # Core stays pure [Staircase | Stair hall | Dining | (Family)?] with zero blockers!
        # Only place Common Bath inside Core on narrow plots (Wh < 8.6 m) right beside Stair hall.
        can_bath_core = (
            common_bath is not None
            and cfg.bath_in_core
            and Wh < 8.6
            and (Wh - st_w - (1.28 if vest_p else 0.0) - din_min_w >= min_core_bath)
        )
        bath_in_rear = (common_bath is not None) and not can_bath_core

        if vest_p is not None:
            if bath_in_rear and Wh >= 11.2:
                vest_p.type = T.LOBBY
                vest_p.name = "Stair lobby"
                v_nat = max(vest_w, 2.24)
                v_max = 2.34
                v_min = 1.25
            elif cfg.stair_rot and 7.18 <= Wh < 7.80 and self.compact_stair:
                v_nat = 1.21
                v_min = 1.20
                v_max = 1.28
            else:
                v_nat = max(vest_w, 1.72) if bath_in_rear else vest_w
                v_min = 1.20
                v_max = 1.86
            core_items.append((vest_p, v_nat, v_min, v_max))

        if can_bath_core and common_bath is not None:
            bw = max(HARD_MIN_W[T.BATHROOM], min(2.05, common_bath.area / max(dc * 0.65, 1.6)))
            if wets:
                w2 = wets.pop(0)
                core_items.append(([common_bath, w2], bw, HARD_MIN_W[T.BATHROOM], 2.25))
            elif dc >= 3.35 and bw * dc > 6.2:
                # Never squeeze stacked bathroom below 2.12 m (FURNISH_MIN[BATHROOM] = 1.5 x 2.1 m!)
                cb_d = min(2.40, max(2.12, common_bath.area / bw))
                common_bath.fixed_d = cb_d
                linen = P(T.STORE, (dc - cb_d) * bw, name="Store", filler=True, scale=self.min_scale)
                linen.fixed_d = dc - cb_d
                if linen.fixed_d >= 1.22:
                    core_items.append(([linen, common_bath], bw, HARD_MIN_W[T.BATHROOM], 2.15))
                else:
                    common_bath.fixed_d = None
                    core_items.append((common_bath, bw, HARD_MIN_W[T.BATHROOM], 2.10))
            else:
                core_items.append((common_bath, bw, HARD_MIN_W[T.BATHROOM], 2.10))

        # Core Dining FIRST right beside Stair hall, THEN outer Common Bath on exterior wall!
        # Helper for a double-height open-to-sky Courtyard + 1.35 m Atrium Verandah Gallery
        # bridge whenever a room (Family lounge) sits to the right of the Courtyard!
        # T.VERANDAH is a through-room (`is_through=True`, `fam_enter=True`, `is_outdoor=True`)
        # and NOT counted as a second passage (zero '2 passages' guardrail!).
        def _make_atrium_entry(ct_w: float, ct_min: float, ct_max: float, *, need_bridge: bool) -> tuple:
            ct = courts.pop(0) if courts else P(T.COURTYARD, ct_w * dc, name="Courtyard", filler=True, scale=self.min_scale)
            if need_bridge and dc >= 3.05:
                gd = 1.25 if dc < 3.45 else 1.35
                gal = P(T.VERANDAH, ct_w * gd, name="Atrium gallery", filler=True, scale=self.min_scale)
                gal.fixed_d = gd
                ct.fixed_d = dc - gd
                return ([gal, ct], ct_w, ct_min, ct_max)
            return (ct, ct_w, ct_min, ct_max)

        # Estimate realistic Front Living area BEFORE capping Dining so Dining NEVER exceeds Living!
        has_front_bed_est = len(beds) >= 2 and not garages and Wh >= 9.0
        front_bed_bath_est = (
            1.80
            if (has_front_bed_est and beds and suites.get(id(beds[-1])) is not None)
            else 0.0
        )
        front_fixed_est = (
            (st_w if (foyers and st_w > 0 and st_w <= 2.55) else (1.85 if foyers else (1.75 if pujas else 0.0)))
            + sum(2.2 for _ in verandahs)
            + sum(3.2 for _ in garages)
            + ((3.0 + front_bed_bath_est) if has_front_bed_est else 0.0)
        )
        liv_cap_est = min(MAX_W[T.LIVING] + (1.2 if self.cover >= 250.0 else 0.0), df * 2.05, 44.0 / max(df, 3.0))
        liv_est_w = max(HARD_MIN_W[T.LIVING], min(liv_cap_est, max(HARD_MIN_W[T.LIVING], Wh - front_fixed_est)))
        liv_ref = min(sum(p.area for p in livings) or 22.0, liv_est_w * df) if livings else 22.0

        g_core_bed = False
        if dining_p is not None:
            dn_cap_ar = dc * 1.85
            dn_asked = getattr(dining_p.req, "asked_area", None) or dining_p.area
            dn_ask_cap = min(19.2, max(11.5, 1.50 * dn_asked))
            if self.cover < 175.0:
                dn_max_area = min(16.8 if self.cover < 125.0 else 17.5, dn_ask_cap, 0.80 * liv_ref, dining_p.area * 1.45)
                dn_max_w = max(din_min_w + 0.1, min(MAX_W[T.DINING] + 0.1, dn_cap_ar, dn_max_area / max(dc, 2.55)))
            else:
                dn_max_area = min(19.5, dn_ask_cap, 0.82 * max(liv_ref, 22.0))
                dn_max_w = max(din_min_w + 0.1, min(MAX_W[T.DINING] + 0.4, dn_cap_ar, dn_max_area / max(dc, 2.55)))
            dn_nat = max(din_min_w, min(dn_max_w, dining_p.area / dc))
            core_items.append((dining_p, dn_nat, din_min_w, dn_max_w))
            core_max_sum = sum(x[3] for x in core_items)
            rem_min_avail = Wh - sum(x[2] for x in core_items)
            extra_w = Wh - core_max_sum
            # Single-storey 3BHK+ on medium/wide plots (e.g. 40x60 G, 50x80 G): place [Bed 3 (left exterior!) | Corridor | Dining]
            # NEVER place a bathroom to the left of Bed 3 (that seals Bed 3 away from exterior daylight!).
            if not self.stair_on and len(beds) >= 3 and vest_p is not None and rem_min_avail >= 2.85:
                cand_bc = next((b for b in reversed(beds) if id(b) not in suites), beds[-1])
                beds.remove(cand_bc)
                bc_core = cand_bc
                sb_core = suites.get(id(bc_core))
                mn_bc = max(_min_w_for(bc_core, dc), 2.85)
                if Wh - mn_bc - 1.95 - din_min_w >= 0.0:
                    g_core_bed = True
                    mx_bc = max(mn_bc + 0.1, min(MAX_W[bc_core.type], dc * 1.65, 3.65))
                    dn_g_cap = min(dn_max_w, dn_cap_ar)
                    if sb_core is not None and dc >= 4.25:
                        sb_core.fixed_d = max(1.55, min(1.75, dc - 2.60))
                        core_items = [
                            ([bc_core, sb_core], min(mx_bc, max(mn_bc, bc_core.area / (dc - sb_core.fixed_d))), mn_bc, mx_bc),
                            (vest_p, 1.80, 1.65, 1.88),
                            (dining_p, max(din_min_w, min(dn_g_cap, dining_p.area / dc)), din_min_w, dn_g_cap),
                        ]
                    else:
                        if sb_core is not None:
                            # Release suite bath back to common/rear wets so Bed 3 stays flush on left exterior wall!
                            suites.pop(id(bc_core), None)
                            sb_core.host = None
                            wets.append(sb_core)
                        core_items = [
                            (bc_core, min(mx_bc, max(mn_bc, bc_core.area / dc)), mn_bc, mx_bc),
                            (vest_p, 1.80, 1.65, 1.88),
                            (dining_p, max(din_min_w, min(dn_g_cap, dining_p.area / dc)), din_min_w, dn_g_cap),
                        ]
                else:
                    beds.append(bc_core)
            core_max_sum = sum(x[3] for x in core_items)
            rem_min_avail = Wh - sum(x[2] for x in core_items)
            extra_w = Wh - core_max_sum
            # Whenever Family lounge joins Dining in Core, ALWAYS reserve a >= 1.85 m open-to-sky
            # Atrium + Courtyard light-well between them whenever Wh can fit [.. | Dining | Courtyard | Family]
            # so Dining NEVER loses NBC 10% daylight!
            rear_min_est = (
                sum(_min_w_for(b, db) + (1.55 if id(b) in suites and db < 4.05 else 0.0) for b in beds[:-1 if (len(beds) >= 2 and not garages and Wh >= 9.0) else len(beds)])
                + (1.55 if bath_in_rear else 0.0)
                + sum(_min_w_for(x, db) for x in fams + others + terraces)
                + (2.75 if utils else 2.25)
            )
            if fams:
                mn_fm0 = _min_w_for(fams[0], dc)
                need_ct_fm = mn_fm0 + (1.85 if dc >= 3.05 else 0.0)
                if extra_w < need_ct_fm and (rear_min_est > Wh - 0.15 or extra_w >= 2.55):
                    dn_i = next((idx for idx, x in enumerate(core_items) if x[0] is dining_p), None)
                    if dn_i is not None:
                        other_max_w = sum(x[3] for idx, x in enumerate(core_items) if idx != dn_i)
                        dp_, dn_, dmn_, dmx_ = core_items[dn_i]
                        avail_dn = Wh - other_max_w - need_ct_fm
                        if avail_dn >= dmn_ + 0.05:
                            new_dn_mx = min(dmx_, avail_dn)
                            core_items[dn_i] = (dp_, min(dn_, new_dn_mx), dmn_, new_dn_mx)
                            core_max_sum = sum(x[3] for x in core_items)
                            extra_w = Wh - core_max_sum
                        elif rear_min_est > Wh - 0.15 and Wh - other_max_w - mn_fm0 >= dmn_ + 0.05:
                            new_dn_mx = min(dmx_, Wh - other_max_w - mn_fm0)
                            core_items[dn_i] = (dp_, min(dn_, new_dn_mx), dmn_, new_dn_mx)
                            core_max_sum = sum(x[3] for x in core_items)
                            extra_w = Wh - core_max_sum
            if extra_w >= 2.55 and rem_min_avail >= 2.50:
                if fams and extra_w >= _min_w_for(fams[0], dc) + 1.80:
                    fm = fams.pop(0)
                    mn_fm = _min_w_for(fm, dc)
                    mx_fm = max(mn_fm + 0.2, min(dc * 2.08, MAX_W[T.FAMILY] + 0.6))
                    fm_w = min(mx_fm, max(mn_fm, fm.area / dc))
                    ct_w = max(1.85, min(2.65, extra_w - fm_w))
                    ct_max_w = min(3.0 if self.lawn_share <= 0.01 else 3.2, dc * 2.05)
                    fm_max_w = max(mx_fm, min(dc * 2.25, extra_w - 1.80 + 0.2))
                    if dc >= 3.05:
                        core_items.append(_make_atrium_entry(ct_w, 1.80, ct_max_w, need_bridge=True))
                        core_items.append((fm, fm_w, mn_fm, fm_max_w))
                    else:
                        core_items.append((fm, fm_w, mn_fm, fm_max_w))
                        core_items.append(_make_atrium_entry(ct_w, 1.80, ct_max_w, need_bridge=False))
                    rem_after_fm = Wh - sum(x[3] for x in core_items)
                    if rem_after_fm > 0.02:
                        if rem_after_fm >= 2.6:
                            gl = P(T.FAMILY, rem_after_fm * dc, name="Garden lounge", filler=True, scale=self.min_scale)
                            if dc >= 3.05:
                                core_items.append((gl, rem_after_fm, 2.2, rem_after_fm + 0.5))
                            else:
                                core_items.insert(len(core_items) - 1, (gl, rem_after_fm, 2.2, rem_after_fm + 0.5))
                        else:
                            idx_f = next((ii for ii in range(len(core_items) - 1, -1, -1) if not isinstance(core_items[ii][0], list) and core_items[ii][0].type is T.FAMILY), len(core_items) - 1)
                            fp_, fn_, fmn_, fmx_ = core_items[idx_f]
                            core_items[idx_f] = (fp_, fn_, fmn_, fmx_ + rem_after_fm + 0.1)
                elif fams and rear_min_est > Wh - 0.15 and extra_w < _min_w_for(fams[0], dc) + 1.80:
                    fm = fams.pop(0)
                    mn_fm = _min_w_for(fm, dc)
                    core_items.append((fm, min(extra_w, MAX_W[T.FAMILY]), mn_fm, max(MAX_W[T.FAMILY], extra_w + 0.2)))
                else:
                    cw = max(2.05, min(2.65, extra_w))
                    rem_ex = extra_w - cw
                    rem_ex_min = rem_min_avail - cw
                    c_max = min(3.2, dc * 2.05)
                    if rem_ex >= 2.45 and rem_ex_min >= 2.45:
                        op = P(T.FAMILY, rem_ex * dc, name="Family lounge", filler=True, scale=self.min_scale)
                        mn_o = min(rem_ex_min - 0.05, 2.2)
                        op_max = min(dc * 2.05, max(rem_ex + 0.6, MAX_W[T.FAMILY]))
                        if dc >= 3.05:
                            core_items.append(_make_atrium_entry(cw, 1.95, c_max, need_bridge=True))
                            core_items.append((op, min(rem_ex, op_max), max(2.1, mn_o), max(2.2, op_max)))
                        else:
                            core_items.append((op, min(rem_ex, op_max), max(2.1, mn_o), max(2.2, op_max)))
                            core_items.append(_make_atrium_entry(cw, 1.95, c_max, need_bridge=False))
                        rem_after_op = Wh - sum(x[3] for x in core_items)
                        if rem_after_op > 0.02:
                            if rem_after_op >= 2.6:
                                gl = P(T.FAMILY, rem_after_op * dc, name="Garden lounge", filler=True, scale=self.min_scale)
                                if dc >= 3.05:
                                    core_items.append((gl, rem_after_op, 2.2, rem_after_op + 0.5))
                                else:
                                    core_items.insert(len(core_items) - 1, (gl, rem_after_op, 2.2, rem_after_op + 0.5))
                            else:
                                idx_f = next((ii for ii in range(len(core_items) - 1, -1, -1) if not isinstance(core_items[ii][0], list) and core_items[ii][0].type is T.FAMILY), len(core_items) - 1)
                                fp_, fn_, fmn_, fmx_ = core_items[idx_f]
                                core_items[idx_f] = (fp_, fn_, fmn_, fmx_ + rem_after_op + 0.1)
                    else:
                        core_items.append(_make_atrium_entry(cw, 1.85, c_max, need_bridge=False))
                        rem_after_c = Wh - sum(x[3] for x in core_items)
                        if rem_after_c > 0.02:
                            dn_i = next((idx for idx, x in enumerate(core_items) if x[0] is dining_p), None)
                            if dn_i is not None and core_items[dn_i][3] + rem_after_c <= dn_max_w + 0.3:
                                dp_, dn_, dmn_, dmx_ = core_items[dn_i]
                                core_items[dn_i] = (dp_, dn_, dmn_, dmx_ + rem_after_c + 0.05)
                            else:
                                cp_, cn_, cmn_, cmx_ = core_items[-1]
                                core_items[-1] = (cp_, cn_, cmn_, cmx_ + rem_after_c + 0.1)
            elif extra_w >= 1.25 and rem_min_avail >= 1.25:
                dn_item = core_items[-1]
                room_left = min(dn_cap_ar, dn_max_w) - dn_item[3]
                if extra_w >= 2.15 and dc < 3.05 and dn_item[0] is dining_p:
                    # Shallow core (dc < 3.05) cannot fit an Atrium bridge; use a through-room Family lounge
                    # so adjacent Rear rooms NEVER get trapped behind a Courtyard!
                    fl_c = fams.pop(0) if fams else P(T.FAMILY, extra_w * dc, name="Family lounge", filler=True, scale=self.min_scale)
                    core_items.append((fl_c, extra_w, 2.05, max(extra_w + 0.3, dc * 2.1)))
                elif extra_w >= 1.85 and dn_item[0] is dining_p:
                    # Open-to-sky Courtyard / Light-well at outer right of Dining (keeps Dining <= Living & daylit!)
                    core_items.append(_make_atrium_entry(extra_w, 1.65, max(3.0, extra_w + 0.3), need_bridge=False))
                elif room_left >= extra_w - 0.05 and dn_item[0] is dining_p:
                    new_mx = max(dn_item[3] + extra_w + 0.05, min(dn_cap_ar, dn_item[3] + extra_w + 0.05))
                    core_items[-1] = (dining_p, min(new_mx, dn_item[1] + extra_w), dn_item[2], new_mx)
                else:
                    core_items.append(_make_atrium_entry(extra_w, 1.22, max(2.8, extra_w + 0.3), need_bridge=False))
            elif extra_w > 0.02:
                dn_item = core_items[-1]
                if dn_item[0] is dining_p:
                    new_mx = min(dn_cap_ar, dn_item[3] + extra_w + 0.05)
                    core_items[-1] = (dining_p, min(new_mx, dn_item[1] + extra_w), dn_item[2], new_mx)
            rem_after_d = Wh - sum(x[3] for x in core_items)
            if rem_after_d > 0.02 and vest_p is not None:
                v_idx = next((idx for idx, x in enumerate(core_items) if x[0] is vest_p), None)
                if v_idx is not None:
                    vp_, vn_, vmn_, vmx_ = core_items[v_idx]
                    core_items[v_idx] = (vp_, vn_, vmn_, min(2.05, vmx_ + rem_after_d))
                rem_after_v = Wh - sum(x[3] for x in core_items)
                if rem_after_v > 0.02:
                    has_court = any(
                        (isinstance(x[0], P) and x[0].type is T.COURTYARD)
                        or (isinstance(x[0], list) and any(p_.type is T.COURTYARD for p_ in x[0]))
                        for x in core_items
                    )
                    if rem_min_avail >= 1.62 and not has_court:
                        core_items.append(_make_atrium_entry(max(1.65, min(rem_min_avail, 3.2)), 1.60, max(2.8, rem_after_v + 1.65), need_bridge=False))
                    elif has_court and rem_after_v >= 2.1:
                        fl = P(T.FAMILY, rem_after_v * dc, name="Family lounge", filler=True, scale=self.min_scale)
                        if dc >= 3.05:
                            core_items.append((fl, rem_after_v, 2.05, max(rem_after_v + 0.5, dc * 2.40)))
                        else:
                            # Never trap Family to the right of a bridge-less Courtyard when dc < 3.05!
                            ct_i = next(
                                (ii for ii, x in enumerate(core_items)
                                 if (isinstance(x[0], P) and x[0].type is T.COURTYARD)
                                 or (isinstance(x[0], list) and any(p_.type is T.COURTYARD for p_ in x[0]))),
                                len(core_items),
                            )
                            core_items.insert(ct_i, (fl, rem_after_v, 2.05, max(rem_after_v + 0.5, dc * 2.40)))
                    elif rem_after_v >= 1.25 and not has_court:
                        # Never stretch Dining past its area cap (prevents 22 m² Dining > Living on 15x12m)!
                        core_items.append(_make_atrium_entry(rem_after_v, 1.22, max(2.8, rem_after_v + 0.3), need_bridge=False))
                    else:
                        dn2 = core_items[-1]
                        core_items[-1] = (dn2[0], dn2[1], dn2[2], dn2[3] + rem_after_v + 0.1)
        else:
            if kitchens:
                kc = kitchens.pop(0)
                mn_k = _min_w_for(kc, dc)
                core_items.append((kc, max(mn_k, kc.area / dc), mn_k, min(MAX_W[T.KITCHEN], dc * 2.15)))
            elif others:
                oc = others.pop(0)
                mn_o = _min_w_for(oc, dc)
                core_items.append((oc, max(mn_o, oc.area / dc), mn_o, MAX_W.get(oc.type, 4.8)))
            elif beds:
                bc = beds.pop(0)
                mn_b = _min_w_for(bc, dc)
                core_items.append((bc, max(mn_b, bc.area / dc), mn_b, MAX_W.get(bc.type, 4.8)))
            else:
                fam_fill = P(T.FAMILY, max(2.8, Wh - st_w - vest_w) * dc, name="Family lounge", filler=True, scale=self.min_scale)
                core_items.append((fam_fill, max(2.8, Wh - st_w - vest_w), 2.5, Wh))
            core_max_sum = sum(x[3] for x in core_items)
            if Wh - core_max_sum >= 2.45:
                extra_w = Wh - core_max_sum
                ct = courts.pop(0) if courts else P(T.COURTYARD, min(3.4, extra_w) * dc, name="Courtyard", filler=True, scale=self.min_scale)
                core_items.insert(max(0, len(core_items) - 1), (ct, min(3.4, extra_w), 2.45, max(3.6, extra_w)))

        core_start = len(placed)
        if not self._tile_h(core_items, 0.0, v1, Wh, v2, placed):
            return False

        vest_u = next(((a0, a1) for (p, a0, _, a1, _) in placed[core_start:] if p is vest_p), (st_w, st_w + vest_w))
        dining_u = next(((a0, a1) for (p, a0, _, a1, _) in placed[core_start:] if p is dining_p), None)
        # Staircase and Atrium Verandah Gallery are NOT valid entry hosts for Rear bedrooms/kitchens!
        core_through = [(a0, a1) for (p, a0, _, a1, _) in placed[core_start:] if is_through(p.type) and p.type not in (T.STAIRCASE, T.VERANDAH)]
        if not core_through:
            core_through = [vest_u]

        # --- FRONT BAND [v2, v3] ---
        front_left: list[tuple] = []
        front_right: list[tuple] = []

        # Place garages & spare Ground front bedrooms AFTER Living (front_right) so Foyer & Living
        # NEVER drift away from Staircase & Corridor directly below them (never route Staircase through Bed)!
        extra_front_bed: tuple[P, P | None] | None = None
        if len(beds) >= 2 and not garages and Wh >= 9.0:
            extra_front_bed = (beds[-1], suites.get(id(beds.pop(-1))))

        # Foyer (+ Puja behind it!) right beside Living — lock its outer structural wall
        # flush with Staircase (== st_w) when front has space so Living meets Corridor cleanly.
        # On West/South Vastu plots (`cfg.rear_puja=True`), hold Puja for the Rear-NE corner!
        hold_rear_puja = cfg.rear_puja and bool(pujas)
        front_pujas = [] if hold_rear_puja else pujas
        align_st = st_w if (st_w > 0 and st_w <= 2.55 and not cfg.puja_right and not (garages and Wh < 12.2)) else 0.0
        if foyers:
            fy = foyers.pop(0)
            if front_pujas and df >= 2.95:
                pj = front_pujas.pop(0)
                w_fp_cap = min(2.15, max(HARD_MIN_W[T.FOYER], 1.85))
                fy.fixed_d = max(1.55, min(2.25, 5.2 / max(w_fp_cap, 1.6), df - HARD_MIN_W[T.PUJA] - 0.05, df * 0.52))
                mn_fp = max(align_st, HARD_MIN_W[T.FOYER], HARD_MIN_W[T.PUJA])
                w_fp = align_st if align_st >= HARD_MIN_W[T.FOYER] else max(mn_fp, 1.85)
                mx_fp = min(2.35, align_st) if align_st >= HARD_MIN_W[T.FOYER] else max(2.20, mn_fp + 0.25)
                if df - fy.fixed_d > 2.55 and (df - fy.fixed_d) * w_fp > 5.4:
                    # Deep villa band: stack [Sit-out | Foyer | Puja (<= 4.8 m²)] so Puja never bloats!
                    pj.fixed_d = min(2.20, max(1.55, 4.6 / max(w_fp, 1.6)))
                    rem_fp_d = df - fy.fixed_d - pj.fixed_d
                    if rem_fp_d >= 1.25:
                        sit_fp = P(T.VERANDAH, w_fp * rem_fp_d, name="Sit-out", filler=True, scale=self.min_scale)
                        sit_fp.fixed_d = rem_fp_d
                        front_left.append(([sit_fp, fy, pj], w_fp, mn_fp, mx_fp))
                    else:
                        front_left.append(([fy, pj], w_fp, mn_fp, mx_fp))
                else:
                    front_left.append(([fy, pj], w_fp, mn_fp, mx_fp))
            elif df >= 3.85:
                # Stack compact Foyer (<= 2.20 m) with Sit-out verandah so Foyer stays ~4-5.5 m²!
                fy.fixed_d = min(2.20, max(1.75, df * 0.44))
                sit_fy = P(T.VERANDAH, 2.0 * (df - fy.fixed_d), name="Sit-out", filler=True, scale=self.min_scale)
                sit_fy.fixed_d = df - fy.fixed_d
                mn_fy = max(align_st, HARD_MIN_W[T.FOYER])
                w_fy = align_st if align_st >= HARD_MIN_W[T.FOYER] else max(mn_fy, 1.90)
                mx_fy = min(2.35, align_st) if align_st >= HARD_MIN_W[T.FOYER] else max(2.25, mn_fy + 0.25)
                front_left.append(([sit_fy, fy], w_fy, mn_fy, mx_fy))
            else:
                mn_fy = max(align_st, HARD_MIN_W[T.FOYER])
                w_fy = align_st if align_st >= HARD_MIN_W[T.FOYER] else max(mn_fy, min(2.25, fy.area / df))
                mx_fy = min(2.35, align_st) if align_st >= HARD_MIN_W[T.FOYER] else max(2.30, mn_fy + 0.25)
                front_left.append((fy, w_fy, mn_fy, mx_fy))
        elif front_pujas and Wh >= 7.8:
            # No foyer: never draw a skinny 3:1 Puja strip the full depth of Front Band!
            # Stack Puja with a compact front Sit-out porch so Puja stays ~1.8 x 2.0 m (~1.1:1).
            pj = front_pujas.pop(0)
            mn_pj = max(align_st, _min_w_for(pj, min(df, 2.1)))
            if df >= 3.2:
                sit_p = P(T.VERANDAH, 2.8, name="Sit-out", filler=True, scale=self.min_scale)
                sit_p.fixed_d = max(1.30, df - max(1.65, min(2.2, pj.area / max(mn_pj, 1.7))))
                w_sp = align_st if align_st >= mn_pj else max(mn_pj, 1.85)
                mx_sp = align_st if align_st >= mn_pj else max(2.55, mn_pj + 0.35)
                front_left.append(([sit_p, pj], w_sp, max(mn_pj, 1.50), mx_sp))
            else:
                w_pj = align_st if align_st >= mn_pj else max(mn_pj, min(2.4, pj.area / df))
                mx_pj = align_st if align_st >= mn_pj else max(2.55, mn_pj + 0.35)
                front_left.append((pj, w_pj, mn_pj, mx_pj))

        # East/South AP Vastu Kitchen-Front option: place Kitchen (+ Utility) in Front-SE corner
        # directly above Core-Right Dining (only when Wh <= 11.2 so wide atrium villas never strand
        # Kitchen on the far right away from Core-Left Dining!).
        front_kit_entry: list[tuple] = []
        if cfg.kitchen_front and kitchens and not g_core_bed and not garages and 8.2 <= Wh <= 11.2 and extra_front_bed is None:
            kit_f = kitchens.pop(0)
            ut_f = utils.pop(0) if utils else None
            if ut_f is not None and df >= 3.55:
                ut_f.fixed_d = max(1.30, min(1.55, 5.2 / max(HARD_MIN_W[T.KITCHEN], 2.5)))
                kd_f = df - ut_f.fixed_d
                mn_kf = max(_min_w_for(kit_f, kd_f), HARD_MIN_W[T.UTILITY])
                mx_kf = max(mn_kf + 0.15, min(MAX_W[T.KITCHEN], kd_f * 2.1, 14.5 / max(kd_f, 2.2), 5.6 / ut_f.fixed_d))
                front_kit_entry.append(([ut_f, kit_f], min(mx_kf, max(mn_kf, kit_f.area / max(kd_f, 2.2))), mn_kf, mx_kf))
            else:
                mn_kf = _min_w_for(kit_f, df)
                mx_kf = max(mn_kf + 0.15, min(MAX_W[T.KITCHEN], df * 2.0, 14.5 / max(df, 2.5)))
                front_kit_entry.append((kit_f, min(mx_kf, max(mn_kf, kit_f.area / df)), mn_kf, mx_kf))
                if ut_f is not None:
                    mn_uf = max(HARD_MIN_W[T.UTILITY], df / 2.65)
                    front_kit_entry.append((ut_f, min(2.0, max(mn_uf, ut_f.area / df)), mn_uf, max(2.1, mn_uf + 0.15)))

        # Main Living Room (full band depth df — aligned directly beside Foyer and above Dining!)
        liv = livings.pop(0)
        liv_stack: P | list[P] = liv
        mn_liv = _min_w_for(liv, df)
        liv_w = _nat_w_for(liv, df, compact=self.compact_stair)

        # Cap Living width dynamically so Living stays proportional (<= 2.05:1, <= 1.54*asked, and <= 27.2% plate!)
        liv_cap_w = MAX_W[T.LIVING] + (1.2 if self.cover >= 250.0 else 0.0)
        plate_est = Wh * (df + dc + db)
        liv_asked = getattr(liv.req, "asked_area", None) or liv.area
        liv_area_cap = min(40.0, max(22.0, 1.54 * liv_asked), 0.272 * plate_est) if plate_est >= 115.0 else min(34.0, 0.272 * plate_est)
        liv_max_w = max(mn_liv + 0.3, min(liv_cap_w, df * 2.05, max(3.65, liv_area_cap / max(df, 2.8))))
        # When single-storey Core placed a bedroom left of middle Corridor (`g_core_bed=True`),
        # stack [Bathroom, Bedroom] so Bedroom is on the bottom edge (v2) meeting Corridor directly,
        # and Living aligns cleanly above Dining!
        if g_core_bed and extra_front_bed is not None:
            fb, fb_bath = extra_front_bed
            fb_left: list[tuple] = []
            if fb_bath is not None and df >= 3.85:
                # Place a crisp 1.80 m-wide outer strip [fb_bath (top exterior), Dressing (bottom)]
                # beside fb instead of stretching a 4.7 m x 1.75 m (8.2+ m²) bowling-alley bath across fb!
                sb_d_f = max(2.10, min(2.55, df - 1.52, fb_bath.area / 1.80))
                dr_d_f = df - sb_d_f
                if dr_d_f >= 1.50:
                    fb_bath.fixed_d = sb_d_f
                    dr_fb = P(T.WARDROBE, 1.80 * dr_d_f, name="Dressing", filler=True, scale=self.min_scale)
                    dr_fb.host = fb
                    dr_fb.fixed_d = dr_d_f
                    fb_left.append(([fb_bath, dr_fb], 1.80, HARD_MIN_W[T.BATHROOM], 2.05))
                    bath_w_pre = 1.80
                else:
                    bath_w_pre = max(HARD_MIN_W[T.BATHROOM], min(2.0, fb_bath.area / df))
                    fb_left.append((fb_bath, bath_w_pre, HARD_MIN_W[T.BATHROOM], 2.0))
                mn_fb = max(_min_w_for(fb, df), max(0.0, vest_u[0] + 1.05 - bath_w_pre))
                mx_fb = max(mn_fb + 0.08, min(3.85, 15.2 / max(df, 3.0)))
                fb_left.append((fb, min(mx_fb, max(mn_fb, fb.area / df)), mn_fb, mx_fb))
            else:
                bath_w_pre = 0.0
                if fb_bath is not None:
                    bath_w_pre = max(HARD_MIN_W[T.BATHROOM], min(2.0, fb_bath.area / df))
                    fb_left.append((fb_bath, bath_w_pre, HARD_MIN_W[T.BATHROOM], 2.0))
                mn_fb = max(_min_w_for(fb, df), max(0.0, vest_u[0] + 1.05 - bath_w_pre))
                mx_fb = max(mn_fb + 0.08, min(3.85, 15.2 / max(df, 3.0)))
                fb_left.append((fb, min(mx_fb, max(mn_fb, fb.area / df)), mn_fb, mx_fb))
            # Put Living DIRECTLY after Front Bedroom (never put [Foyer, Puja] between them, which
            # traps Front Bedroom behind Puja!), and place [Foyer, Puja] to the right of Living.
            front_items = fb_left + [(liv_stack, min(liv_w, liv_max_w), mn_liv, max(liv_max_w, 4.6))] + front_left
        else:
            if cfg.puja_right and front_left and not front_kit_entry:
                # North-facing Vastu mode: place Living on left/center and [Foyer, Puja] on NE right flank!
                front_items = [(liv_stack, min(liv_w, liv_max_w), mn_liv, liv_max_w)] + list(front_left)
            else:
                front_items = list(front_left) + [(liv_stack, min(liv_w, liv_max_w), mn_liv, liv_max_w)]
            if front_kit_entry:
                front_right.extend(front_kit_entry)
            if extra_front_bed is not None:
                fb, fb_bath = extra_front_bed
                mn_fb = _min_w_for(fb, df)
                front_right.append((fb, max(mn_fb, fb.area / df), mn_fb, MAX_W[T.BEDROOM]))
                if fb_bath is not None:
                    if df >= 3.75:
                        fb_bath.fixed_d = max(1.90, min(2.55, df - 1.52, fb_bath.area / 1.80))
                        dr_f = P(T.WARDROBE, 1.80 * (df - fb_bath.fixed_d), name="Dressing", filler=True, scale=self.min_scale)
                        dr_f.host = fb
                        dr_f.fixed_d = df - fb_bath.fixed_d
                        if dr_f.fixed_d >= 1.50:
                            front_right.append(([fb_bath, dr_f], 1.85, HARD_MIN_W[T.BATHROOM], 2.20))
                        else:
                            fb_bath.fixed_d = None
                            front_right.append((fb_bath, max(HARD_MIN_W[T.BATHROOM], fb_bath.area / df), HARD_MIN_W[T.BATHROOM], 2.25))
                    else:
                        front_right.append((fb_bath, max(HARD_MIN_W[T.BATHROOM], fb_bath.area / df), HARD_MIN_W[T.BATHROOM], 2.25))

        for ex in livings + verandahs + ([] if self.stair_on else courts) + garages:
            mn_e = _min_w_for(ex, df)
            mx_e = 2.35 if ex.type is T.VERANDAH else (3.6 if ex.type is T.COURTYARD else MAX_W.get(ex.type, 5.4))
            front_right.append((ex, max(mn_e, min(mx_e, ex.area / df)), mn_e, max(mn_e + 0.2, mx_e)))
        if front_pujas:
            pj = front_pujas.pop(0)
            mn_pj = _min_w_for(pj, min(df, 2.1))
            if df >= 3.2:
                sit_p = P(T.VERANDAH, 2.8, name="Sit-out", filler=True, scale=self.min_scale)
                sit_p.fixed_d = max(1.30, df - max(1.65, min(2.2, pj.area / max(mn_pj, 1.7))))
                w_sp = 1.32 if Wh < 9.5 else max(mn_pj, 1.85)
                mn_sp = 1.25 if Wh < 9.5 else max(mn_pj, 1.50)
                front_right.append(([sit_p, pj], w_sp, mn_sp, 2.3))
            else:
                front_right.append((pj, max(mn_pj, pj.area / df), mn_pj, 2.3))
        front_items.extend(front_right)

        # Keep Living nicely proportioned: fill remaining front width with enclosed
        # Drawing & Front lounge RIGHT BESIDE Living (before any Bedroom/Garage so
        # public rooms NEVER walk through a Bedroom!), then Garage/Sit-out at the far flank!
        liv_end_idx = len(front_left) + 1
        front_max = sum(x[3] for x in front_items)
        if Wh - front_max >= 1.45:
            extra_f = Wh - front_max
            if extra_f >= 3.2 and not any(isinstance(x[0], P) and x[0].type is T.DRAWING for x in front_items):
                dr_w = min(extra_f, 5.8)
                dr = P(T.DRAWING, dr_w * df, name="Drawing", filler=True, scale=self.min_scale)
                front_items.insert(liv_end_idx, (dr, dr_w, 3.0, min(df * 2.05, 6.4)))
                liv_end_idx += 1
                front_max = sum(x[3] for x in front_items)
            if Wh - front_max >= 2.5:
                st_w_f = min(Wh - front_max, 4.4)
                st_f = P(T.FAMILY, st_w_f * df, name="Front lounge", filler=True, scale=self.min_scale)
                front_items.insert(liv_end_idx, (st_f, st_w_f, 2.4, max(4.8, st_w_f + 0.6)))
                liv_end_idx += 1
                front_max = sum(x[3] for x in front_items)
            if Wh - front_max >= 3.0 and not any(isinstance(x[0], P) and x[0].type is T.GARAGE for x in front_items):
                g_w = min(Wh - front_max, 5.2)
                gar = P(T.GARAGE, g_w * df, name="Garage", filler=True, scale=self.min_scale)
                front_items.append((gar, g_w, 2.9, 5.6))
                front_max = sum(x[3] for x in front_items)
            if Wh - front_max >= 1.35:
                sit_w = Wh - front_max
                has_ver = any(isinstance(x[0], P) and x[0].type is T.VERANDAH for x in front_items)
                if has_ver and sit_w >= 1.8:
                    fl2 = P(T.FAMILY, sit_w * df, name="Lounge", filler=True, scale=self.min_scale)
                    front_items.insert(liv_end_idx, (fl2, min(sit_w, 4.5), 1.8, max(4.8, sit_w + 0.5)))
                    liv_end_idx += 1
                else:
                    sit = P(T.VERANDAH, sit_w * df, name="Sit-out", filler=True, scale=self.min_scale)
                    # Place front Sit-out at the left flank (over Staircase) when no Foyer precedes Living,
                    # so Living shifts directly over Stair hall & Dining (100% Living-Dining adjacency!).
                    if not front_left and not g_core_bed and dining_u is not None and dining_u[0] >= 2.2:
                        front_items.insert(0, (sit, min(sit_w, 3.6), 1.30, max(3.8, sit_w + 0.5)))
                    else:
                        front_items.append((sit, min(sit_w, 3.6), 1.30, max(3.8, sit_w + 0.5)))
        elif Wh - front_max > 0.02:
            # Absorb tiny sub-1.45 m leftover in an absorbable front room without forcing _fit to drop maxs!
            gap_f = Wh - front_max
            for idx_fi in range(len(front_items) - 1, -1, -1):
                sp_, nw_, mn_, mx_ = front_items[idx_fi]
                tp_f = sp_[-1].type if isinstance(sp_, list) else sp_.type
                if tp_f in (T.VERANDAH, T.GARAGE, T.DRAWING, T.COURTYARD):
                    front_items[idx_fi] = (sp_, nw_, mn_, mx_ + gap_f + 0.1)
                    break
            else:
                if Wh - sum(x[2] for x in front_items) >= 1.25:
                    sit = P(T.VERANDAH, gap_f * df, name="Sit-out", filler=True, scale=self.min_scale)
                    if not front_left and not g_core_bed and dining_u is not None and dining_u[0] >= 2.2:
                        front_items.insert(0, (sit, max(1.25, gap_f), 1.22, max(2.2, gap_f + 0.3)))
                    else:
                        front_items.append((sit, max(1.25, gap_f), 1.22, max(2.2, gap_f + 0.3)))
                else:
                    lp_, ln_, lmn_, lmx_ = front_items[-1]
                    front_items[-1] = (lp_, ln_, lmn_, lmx_ + gap_f + 0.1)

        if not self._tile_h(front_items, 0.0, v2, Wh, v3, placed):
            return False

        # --- REAR BAND [0, v1] ---
        # Left (under Stair + Vestibule): Ground Bedroom(s) + Suite Bath / Common Bath (touching Vestibule!)
        # Right (under Dining!): Kitchen + Utility (aligned right under Dining!)
        rear_left: list[tuple] = []
        rear_right: list[tuple] = []

        # Vertical-stack [Bed, SuiteBath] in Rear when horizontal beds+baths+extras would overflow Wh!
        rear_horiz_need = (
            sum(_min_w_for(b, db) + (HARD_MIN_W[T.BATHROOM] if id(b) in suites else 0.0) for b in beds)
            + (HARD_MIN_W[T.BATHROOM] if (bath_in_rear and common_bath) else 0.0)
            + (max(1.25, min(st_w, 2.10)) if (bath_in_rear and common_bath and st_w >= 1.30) else 0.0)
            + sum(_min_w_for(x, db) for x in fams + others + terraces + kitchens)
            + 2.2
        )
        stack_rear_suite = db >= 4.35 and (Wh < 9.5 or rear_horiz_need > Wh - 0.1)
        mn_bath_rear = max(HARD_MIN_W[T.BATHROOM], round(db / 2.75 + 0.02, 2)) if db > 4.25 else HARD_MIN_W[T.BATHROOM]
        ut_horiz_min = (1.35 if (utils and (db < 3.80 or (dining_u is not None and dining_u[1] < Wh - 1.45))) else 0.0)
        rear_furn_est = (
            sum((3.32 if b.type is T.MASTER_BEDROOM else 3.02) + (1.52 if id(b) in suites else 0.0) for b in beds)
            + (1.52 if (bath_in_rear and common_bath) else 0.0)
            + sum(_min_w_for(x, db) for x in fams + others + terraces + kitchens)
            + ut_horiz_min
        )
        allow_rear_furn_beds = (not self.compact_stair) and db >= 2.95 and (rear_furn_est <= Wh + 0.12)
        for b in beds:
            sb = suites.get(id(b))
            mn_b = max(_min_w_for(b, db), round(db / 1.66, 2)) if (db > 4.4 and Wh >= 10.0) else _min_w_for(b, db)
            if allow_rear_furn_beds:
                mn_b = max(mn_b, 3.32 if b.type is T.MASTER_BEDROOM else 3.02)
            b_asked = getattr(b.req, "asked_area", None) or b.area
            b_max_w = max(mn_b + 0.20, min(MAX_W[b.type], db * 1.65, max(13.5, 1.54 * b_asked) / max(db, 2.7)))
            b_min_d = HARD_MIN_W.get(b.type, b.min_s)
            if sb is not None:
                if stack_rear_suite and db - 1.55 >= b_min_d:
                    sb.fixed_d = max(1.50, min(1.85, db - b_min_d, sb.area / max(mn_b, 3.0)))
                    mn_b2 = max(_min_w_for(b, db - sb.fixed_d), HARD_MIN_W[T.BATHROOM])
                    if allow_rear_furn_beds and db - sb.fixed_d >= 2.95:
                        mn_b2 = max(mn_b2, 3.32 if b.type is T.MASTER_BEDROOM else 3.02)
                    # When stacked [Bed (top, Corridor edge), Wardrobe+Bath (bottom)], keep Bath <= 6 m²,
                    # while ensuring Bed clears Staircase by >= 1.08 m so it opens directly onto Corridor!
                    w_unit = max(mn_b2, b.area / (db - sb.fixed_d))
                    if len(beds) == 1 and st_w > 0:
                        clear_stair = st_w + 1.08
                        if Wh >= clear_stair + 3.2 and (not (bath_in_rear and common_bath is not None) or vest_u[1] - clear_stair >= 1.02):
                            mn_b2 = max(mn_b2, min(clear_stair, 4.1 if not self.stair_on else MAX_W[b.type]))
                            w_unit = max(w_unit, mn_b2)
                    if bath_in_rear and common_bath is not None and len(beds) == 1 and vest_u[1] - max(3.05, mn_b2) >= 1.02:
                        w_unit = min(w_unit, max(3.08, mn_b2))
                    rear_left.append(([b, sb], min(3.85 if not self.stair_on else b_max_w, w_unit), mn_b2, min(4.1 if not self.stair_on else b_max_w, b_max_w)))
                else:
                    mn_sb = min(2.05, mn_bath_rear) if Wh >= sum(HARD_MIN_W[x.type] for x in beds) + mn_bath_rear + 3.0 else HARD_MIN_W[T.BATHROOM]
                    if db >= 3.75:
                        sb_d = max(2.10, min(2.65, db - 1.52, sb.area / 1.90))
                        dr_d = db - sb_d
                        if dr_d >= 1.50:
                            sb.fixed_d = sb_d
                            dr = P(T.WARDROBE, 2.00 * dr_d, name="Dressing", filler=True, scale=self.min_scale)
                            dr.host = b
                            dr.fixed_d = dr_d
                            rear_left.append(([dr, sb], 2.00, max(HARD_MIN_W[T.BATHROOM], 1.65), 2.25))
                        else:
                            rear_left.append((sb, max(mn_sb, min(2.2, sb.area / db)), mn_sb, 2.3))
                    else:
                        rear_left.append((sb, max(mn_sb, min(2.2, sb.area / db)), mn_sb, 2.3))
                    rear_left.append((b, min(b_max_w, max(_nat_w_for(b, db, compact=self.compact_stair), b.area / db)), mn_b, b_max_w))
            else:
                rear_left.append((b, min(b_max_w, max(_nat_w_for(b, db, compact=self.compact_stair), b.area / db)), mn_b, b_max_w))

        # Common bath in Rear (only when Core was too narrow): place under Vestibule!
        # Keep Common Bath trim (<= 5.95 m²) so it opens directly off Corridor and vents
        # to the rear exterior wall without bloating to 7+ m² or trapping a Store behind it.
        if bath_in_rear and common_bath is not None:
            mn_cb = min(1.85, mn_bath_rear) if Wh >= sum(x[2] for x in rear_left) + mn_bath_rear + 3.0 else HARD_MIN_W[T.BATHROOM]
            mx_cb = min(1.85 if db >= 4.0 else 1.98, max(HARD_MIN_W[T.BATHROOM], 5.95 / max(db, 3.0)))
            bw = max(mn_cb, min(mx_cb, common_bath.area / db))
            rear_left.append((common_bath, bw, min(mn_cb, mx_cb), max(min(mn_cb, mx_cb) + 0.05, mx_cb)))

        for op in fams + others + terraces:
            mn_o = _min_w_for(op, db)
            rear_left.append((op, max(mn_o, op.area / db), mn_o, MAX_W.get(op.type, 5.2)))
        for w_ex in wets:
            rear_left.append((w_ex, max(HARD_MIN_W[w_ex.type], w_ex.area / db), HARD_MIN_W[w_ex.type], 2.2))

        if pujas:
            pj = pujas.pop(0)
            mn_pj = max(HARD_MIN_W[T.PUJA], round(db / 2.45 + 0.02, 2)) if (db > 2.8 and self.cover >= 260.0) else _min_w_for(pj, db)
            rear_right.append((pj, max(mn_pj, pj.area / db), mn_pj, max(2.3, mn_pj + 0.2)))

        # Kitchen + Utility directly under Dining!
        # When Dining sits in left/center Core (not reaching the right edge `Wh`), place Kitchen &
        # Utility SIDE-BY-SIDE on the rear exterior wall `v = 0` so Kitchen gets 100% rear daylight
        # AND sits directly under Dining (never pushed to the far right edge away from Dining!).
        dining_interior = dining_u is not None and dining_u[1] < Wh - 1.45
        kit_stacked_with_ut = False
        if kitchens:
            kit = kitchens.pop(0)
            ut = utils.pop(0) if utils else None
            if ut is not None:
                if db >= 3.80 and not dining_interior:
                    kit_stacked_with_ut = True
                    ut.fixed_d = max(1.42 if self.cover >= 260.0 else 1.32, min(1.62 if self.cover >= 260.0 else 1.48, ut.area / 3.4, 5.8 / max(HARD_MIN_W[T.KITCHEN], 2.5)))
                    kd = db - ut.fixed_d
                    mn_k = max(_min_w_for(kit, kd), HARD_MIN_W[T.UTILITY])
                    mx_k = max(mn_k + 0.15, min(MAX_W[T.KITCHEN], ut.fixed_d * 2.55, kd * 2.15, 6.2 / ut.fixed_d, 16.2 / max(kd, 2.4)))
                    if bath_in_rear and common_bath is not None and Wh >= 13.0 and (st_w + 1.88 - 1.05) <= 3.18:
                        mx_k = max(mn_k + 0.05, min(mx_k, st_w + 1.88 - 1.08))
                    kw = max(mn_k, min(mx_k, kit.area / max(kd, 2.5)))
                    rear_right.append(([kit, ut], kw, mn_k, mx_k))
                else:
                    mn_k = max(_min_w_for(kit, db), db / 2.25)
                    kw_max = max(mn_k + 0.15, min(MAX_W[T.KITCHEN], db * 2.20, 16.5 / max(db, 2.4)))
                    kw = max(mn_k, min(kw_max, kit.area / db))
                    if dining_interior and db >= 3.85:
                        # Deep rear band with interior Dining: stack [Pantry (top), Utility (bottom, rear exterior!)]
                        # beside Kitchen so BOTH Kitchen & Utility stay on rear exterior `v=0` AND Utility <= 6.0 m²!
                        ut_d_s = max(1.90, min(2.45, 5.4 / 1.85))
                        st_d_s = db - ut_d_s
                        if st_d_s >= 1.35:
                            ut.fixed_d = ut_d_s
                            st_u = P(T.STORE, 1.85 * st_d_s, name="Pantry", filler=True, scale=self.min_scale)
                            st_u.fixed_d = st_d_s
                            rear_right.append((kit, kw, mn_k, kw_max))
                            rear_right.append(([st_u, ut], 1.80, max(HARD_MIN_W[T.UTILITY], 1.45), 2.05))
                        else:
                            mn_u = max(_min_w_for(ut, db), 1.35)
                            uw_max = max(mn_u + 0.05, min(1.85, 6.4 / max(db, 2.4)))
                            rear_right.append((kit, kw, mn_k, kw_max))
                            rear_right.append((ut, min(uw_max, max(mn_u, ut.area / db)), mn_u, uw_max))
                    else:
                        mn_u = max(_min_w_for(ut, db), db / 2.65)
                        uw_max = max(mn_u + 0.08, min(2.05, 6.8 / max(db, 2.4)))
                        uw = max(mn_u, min(uw_max, ut.area / db))
                        if dining_interior:
                            rear_right.append((kit, kw, mn_k, kw_max))
                            rear_right.append((ut, uw, mn_u, uw_max))
                        else:
                            rear_right.append((ut, uw, mn_u, max(2.25, mn_u + 0.25)))
                            rear_right.append((kit, kw, mn_k, kw_max))
            else:
                mn_k = max(_min_w_for(kit, db), db / 2.25)
                kw_max = max(mn_k + 0.15, min(MAX_W[T.KITCHEN], db * 2.20, 16.5 / max(db, 2.4)))
                rear_right.append((kit, max(mn_k, min(kw_max, kit.area / db)), mn_k, kw_max))

        for ex in kitchens + utils:
            mn_e = max(_min_w_for(ex, db), db / 2.65)
            rear_right.append((ex, max(mn_e, ex.area / db), mn_e, MAX_W.get(ex.type, 3.6)))

        rear_items = rear_left + rear_right
        if not rear_items:
            return False

        # Anchor Rear fillers AFTER [Kitchen, Utility] when Dining sits in left/center Core
        # (`dining_interior=True`, where Kitchen already sits directly on rear exterior `v=0`),
        # so fillers sit under Core's Courtyard/Family instead of pushing Kitchen away from Dining!
        rear_max = sum(x[3] for x in rear_items)
        excess = Wh - rear_max

        def _add_rear_filler(entry: tuple) -> None:
            if dining_interior and not kit_stacked_with_ut:
                rear_items.append(entry)
            else:
                rear_items.insert(0, entry)

        if excess >= 2.6:
            if excess > 6.0:
                fam_w = min(5.4, excess * 0.50)
                rem_w = excess - fam_w
                fam = P(T.FAMILY, fam_w * db, name="Family lounge", filler=True, scale=self.min_scale)
                _add_rear_filler((fam, fam_w, 2.6, 5.6))
                if rem_w >= 5.2:
                    g1_w = min(4.8, rem_w * 0.5)
                    g2_w = rem_w - g1_w
                    g1 = P(T.FAMILY, g1_w * db, name="Garden lounge", filler=True, scale=self.min_scale)
                    g2 = P(T.VERANDAH, g2_w * db, name="Garden verandah", filler=True, scale=self.min_scale)
                    _add_rear_filler((g1, g1_w, 2.4, 5.2))
                    _add_rear_filler((g2, g2_w, 1.8, max(5.4, g2_w + 0.5)))
                else:
                    if self.lawn_share <= 0.01 and not self.pool and self.cover >= 400.0 and rem_w >= 2.4:
                        g1 = P(T.FAMILY, rem_w * db, name="Garden lounge", filler=True, scale=self.min_scale)
                    else:
                        g1 = P(T.VERANDAH, rem_w * db, name="Garden verandah", filler=True, scale=self.min_scale)
                    _add_rear_filler((g1, rem_w, 1.8, max(5.4, rem_w + 0.6)))
            else:
                fam = P(T.FAMILY, excess * db, name="Family lounge", filler=True, scale=self.min_scale)
                _add_rear_filler((fam, min(excess, 5.4), 2.6, max(5.6, excess + 0.5)))
        elif excess >= 1.25:
            st_cap_w = min(2.1, max(1.25, 7.2 / max(db, 2.8)))
            if excess > st_cap_w + 0.15 and db >= 3.6:
                ver_fill = P(T.VERANDAH, min(excess, 2.4) * db, name="Garden verandah", filler=True, scale=self.min_scale)
                _add_rear_filler((ver_fill, min(excess, 2.4), 1.25, max(2.4, excess + 0.25)))
            else:
                st_fill = P(T.STORE, min(excess, st_cap_w) * db, name="Store", filler=True, scale=self.min_scale)
                _add_rear_filler((st_fill, min(excess, st_cap_w), 1.25, max(st_cap_w + 0.15, excess + 0.15)))
        elif excess > 0.02:
            for idx_ri in range(len(rear_items) - 1, -1, -1):
                sp_, nw_, mn_, mx_ = rear_items[idx_ri]
                tp_r = sp_[0].type if isinstance(sp_, list) else sp_.type
                if tp_r in (T.FAMILY, T.LIBRARY, T.GYM, T.TERRACE, T.STORE):
                    rear_items[idx_ri] = (sp_, nw_, mn_, mx_ + excess + 0.1)
                    break
            else:
                if Wh - sum(x[2] for x in rear_items) >= 1.22:
                    st_fill = P(T.STORE, max(1.22, excess) * db, name="Store", filler=True, scale=self.min_scale)
                    _add_rear_filler((st_fill, max(1.22, excess), 1.22, max(2.1, excess + 0.2)))

        # Legal Rear connectivity & Common Bath alignment check:
        # Group locked pairs ((Bed, Suite Bath), (Kitchen, Utility), (Family, Puja?)) and ensure:
        #  1) Kitchen overlaps Dining (or Core through-room) >= 1.02 m
        #  2) Every Rear through-room (Family) & every Bed & Study/Library overlaps Core through >= 1.02 m
        #  3) Common Bath (if bath_in_rear) overlaps Vestibule / Core through >= 1.02 m!
        def _rear_units(items_list: list[tuple]) -> list[list[tuple]]:
            units: list[list[tuple]] = []
            idx_u = 0
            while idx_u < len(items_list):
                cur = items_list[idx_u]
                cur_p = cur[0][-1] if isinstance(cur[0], list) else cur[0]
                if idx_u + 1 < len(items_list):
                    nxt = items_list[idx_u + 1]
                    nxt_p = nxt[0][-1] if isinstance(nxt[0], list) else nxt[0]
                    pair_same = (
                        {cur_p.type, nxt_p.type} == {T.KITCHEN, T.UTILITY}
                        or getattr(cur_p, "host", None) is nxt_p
                        or getattr(nxt_p, "host", None) is cur_p
                    )
                    if pair_same:
                        units.append([cur, nxt])
                        idx_u += 2
                        continue
                units.append([cur])
                idx_u += 1
            return units

        def _score_rear(tp: list) -> tuple:
            def _ov_spans(a0: float, a1: float, spans: list[tuple[float, float]]) -> float:
                return max((min(a1, s1) - max(a0, s0) for s0, s1 in spans), default=0.0)

            kit_ok = True
            kit_din = True
            kit_ext_ok = True
            kit_no_stair = True
            for (p, a0, _, a1, _) in tp:
                if p.type is T.KITCHEN:
                    # Kitchen MUST open onto Dining / Family / Stair hall (core_through), NEVER sit under Staircase!
                    kit_ok = _ov_spans(a0, a1, core_through) >= 1.02
                    if st_w > 0:
                        st_ov = max(0.0, min(a1, st_w) - max(a0, 0.0))
                        kit_no_stair = st_ov < 0.98
                    if dining_u is not None:
                        kit_din = (min(a1, dining_u[1]) - max(a0, dining_u[0])) >= 1.02
                    if kit_stacked_with_ut:
                        kit_ext_ok = (a0 < 0.05 or a1 > Wh - 0.05)
            fam_ok = all(_ov_spans(a0, a1, core_through) >= 1.02 for (p, a0, _, a1, _) in tp if p.type is T.FAMILY)
            bed_ok = all(_ov_spans(a0, a1, [vest_u] if g_core_bed else core_through) >= 1.02 for (p, a0, _, a1, _) in tp if p.type in BEDS)
            if stack_rear_suite:
                bed_ok = bed_ok and all(
                    (a0 < 0.05 or a1 > Wh - 0.05)
                    for (p, a0, _, a1, _) in tp
                    if p.type in BEDS and id(p) in suites
                )
            cb_ov = 1.5
            cb_ok = True
            if bath_in_rear and common_bath is not None:
                cb_box = next(((a0, a1) for (p, a0, _, a1, _) in tp if p is common_bath), None)
                cb_ov = (min(cb_box[1], vest_u[1]) - max(cb_box[0], vest_u[0])) if cb_box else 0.0
                # Common bath (or its stacked Wash lobby alcove) MUST touch Corridor (vest_u) directly!
                cb_ok = cb_ov >= 1.02
            # Non-through study/library/gym/puja should reach core_through (or an already-legal Family in Rear!)
            legal_rear_fam = [(a0, a1) for (p, a0, _, a1, _) in tp if p.type is T.FAMILY and _ov_spans(a0, a1, core_through) >= 1.02]
            other_ok = all(
                _ov_spans(a0, a1, core_through + legal_rear_fam) >= 1.02
                for (p, a0, _, a1, _) in tp
                if not p.filler and p.type not in (BEDS | WET | {T.KITCHEN, T.UTILITY})
            )
            return (kit_ext_ok, kit_ok and kit_no_stair, fam_ok, bed_ok, cb_ok, other_ok, kit_din, round(cb_ov, 2))

        tp0: list = []
        if self._tile_h(rear_items, 0.0, 0.0, Wh, v1, tp0):
            sc0 = _score_rear(tp0)
            if all(sc0[:7]):
                placed.extend(tp0)
                return True
        else:
            sc0 = None

        # Search unit orderings (anchoring Kitchen+Utility unit at the right end, plus optional Store shift)
        units = _rear_units(rear_items)
        kit_units = [
            u for u in units
            if any(
                any(p.type is T.KITCHEN for p in (x[0] if isinstance(x[0], list) else [x[0]]))
                for x in u
            )
        ]
        non_kit = [u for u in units if u not in kit_units]
        best_tp: list | None = tp0 if tp0 else None
        best_sc = sc0

        non_kit_cands: list[list[list[tuple]]] = []
        if len(non_kit) <= 4:
            non_kit_cands.extend(list(perm) for perm in itertools.permutations(non_kit))
        else:
            non_kit_cands.append(non_kit)
            for idx_swap in range(len(non_kit)):
                for j_swap in range(idx_swap + 1, len(non_kit)):
                    alt = list(non_kit)
                    alt[idx_swap], alt[j_swap] = alt[j_swap], alt[idx_swap]
                    non_kit_cands.append(alt)

        if bath_in_rear and common_bath is not None and st_w >= 1.30 and Wh - sum(x[2] for x in rear_items) >= 1.25:
            st_min_w = max(1.25, round(db / 3.30 + 0.02, 2)) if db >= 4.2 else 1.25
            if Wh - sum(x[2] for x in rear_items) >= st_min_w:
                st_nat = max(st_min_w, min(st_w, 7.2 / max(db, 2.8), 2.10))
                st_shift = P(T.STORE, st_nat * db, name="Store", filler=True, scale=self.min_scale)
                shift_u = [(st_shift, st_nat, st_min_w, max(st_nat + 0.15, min(st_w + 0.1, 7.5 / max(db, 2.8))))]
                base_nk = list(non_kit)
                cb_u = next(
                    (u for u in base_nk if any(
                        (x[0] is common_bath or (isinstance(x[0], list) and common_bath in x[0]))
                        for x in u
                    )),
                    None,
                )
                if cb_u is not None:
                    rest_nk = [u for u in base_nk if u is not cb_u]
                    if len(rest_nk) <= 3:
                        for rp in itertools.permutations(rest_nk):
                            non_kit_cands.insert(0, [shift_u, cb_u] + list(rp))
                    else:
                        non_kit_cands.insert(0, [shift_u, cb_u] + rest_nk)
                        non_kit_cands.insert(0, [shift_u, cb_u] + list(reversed(rest_nk)))
                non_kit_cands.append([shift_u] + base_nk)
                if len(base_nk) >= 2:
                    non_kit_cands.append([shift_u] + list(reversed(base_nk)))

        seen_perm: set[tuple[int, ...]] = set()
        for nk in non_kit_cands:
            cand_items = [x for u in nk for x in u] + [x for u in kit_units for x in u]
            sig_p = tuple(id(x[0]) for x in cand_items)
            if sig_p in seen_perm:
                continue
            seen_perm.add(sig_p)
            tp: list = []
            if self._tile_h(cand_items, 0.0, 0.0, Wh, v1, tp):
                sc = _score_rear(tp)
                if best_sc is None or sc > best_sc:
                    best_sc = sc
                    best_tp = tp
                    if all(sc[:7]):
                        break
        # If anchoring Kitchen at right failed ANY connectivity/common-bath/Kitchen-Dining check,
        # slide ALL units (including Kitchen+Utility, Study, Guest+Bath) across Rear!
        if best_sc is None or not all(best_sc[:7]):
            all_u = non_kit + kit_units
            # Also try swapping (SuiteBath, Bed) inside any 2-item Bed unit so Bed crosses Corridor!
            u_variants = [all_u]
            bed_swap = [list(reversed(u)) if (len(u) == 2 and any((x[0][-1] if isinstance(x[0], list) else x[0]).type in BEDS for x in u)) else u for u in all_u]
            if bed_swap != all_u:
                u_variants.append(bed_swap)
            for u_var in u_variants:
                all_perms: list[list[list[tuple]]] = []
                if len(u_var) <= 5:
                    all_perms.extend(list(perm) for perm in itertools.permutations(u_var))
                else:
                    for ku in kit_units:
                        base_rk = [u for u in u_var if u is not ku]
                        for pos_k in range(len(base_rk) + 1):
                            all_perms.append(base_rk[:pos_k] + [ku] + base_rk[pos_k:])
                for perm in all_perms:
                    cand_items = [x for u in perm for x in u]
                    sig_p = tuple(id(x[0]) for x in cand_items)
                    if sig_p in seen_perm:
                        continue
                    seen_perm.add(sig_p)
                    tp = []
                    if self._tile_h(cand_items, 0.0, 0.0, Wh, v1, tp):
                        sc = _score_rear(tp)
                        if best_sc is None or sc > best_sc:
                            best_sc = sc
                            best_tp = tp
                            if all(sc[:7]):
                                break
                if best_sc is not None and all(best_sc[:7]):
                    break
        if best_tp is not None:
            placed.extend(best_tp)
            return True
        return False

    def _build_upper_bands(
        self,
        li: int,
        ps: list[P],
        suites: dict[int, P],
        Wh: float,
        df: float,
        dc: float,
        db: float,
        v1: float,
        v2: float,
        v3: float,
        st_w: float,
        vest_w: float,
        narrow_upper: bool,
        below_no_wet: list[tuple[float, float, float, float]],
        cfg: ArchConfig,
        placed: list,
        below_courtyards: list[tuple[float, float, float, float]] | None = None,
    ) -> bool:
        """Assemble Upper Floor with ZERO 14 m² corridors and 100% through-room hub!

        Core Hub [v1, v2]:
          [Staircase (exact L0 box)] | [Compact Landing Lobby (1.4–2.1 m)] | [Upper Family Lounge (THROUGH room!)]
        Every bedroom in Front [v2, v3] & Rear [0, v1] touches Lobby or Upper Family Lounge
        directly -> 100% legal reach, ZERO hallway, ZERO windowless rooms!
        """
        used: set[int] = set(id(b) for b in suites.values())

        def take(pred):
            got = [p for p in ps if id(p) not in used and pred(p)]
            for p in got:
                used.add(id(p))
            return got

        balconies = take(lambda p: p.type is T.BALCONY)
        terraces = take(lambda p: p.type is T.TERRACE)
        beds = take(lambda p: p.type in BEDS)
        beds.sort(key=lambda p: (p.type is not T.MASTER_BEDROOM, -p.area))
        wets = take(lambda p: p.type in WET)
        fams = take(lambda p: p.type in (T.FAMILY, T.LIVING, T.DRAWING))
        others = take(lambda p: True)  # Study, Home Office, Gym, etc. -> NEVER dead-end Core!

        def wet_clash(a0: float, b0: float, a1: float, b1: float) -> float:
            area = max((a1 - a0) * (b1 - b0), 0.1)
            ov = sum(
                max(0.0, min(a1, u1_) - max(a0, u0_)) * max(0.0, min(b1, v1_) - max(b0, v0_))
                for (u0_, v0_, u1_, v1_) in below_no_wet
            )
            return ov / area

        # Distribute bedrooms evenly across Front & Rear bands.
        # Whenever Front and Rear band depths differ noticeably (> 0.35 m) AND Vastu doesn't need
        # SW flexibility (or the shallower band < 3.25 m), place Master in the deeper band.
        master_on_front = cfg.master_front
        if beds and beds[0].type is T.MASTER_BEDROOM and abs(df - db) > 0.35:
            if self.vastu_w < 0.45 or min(df, db) < 3.25:
                master_on_front = df >= db
        front_beds: list[P] = []
        rear_beds: list[P] = []
        for idx_b, b in enumerate(beds):
            if idx_b == 0:
                (front_beds if master_on_front else rear_beds).append(b)
            elif len(front_beds) <= len(rear_beds):
                front_beds.append(b)
            else:
                rear_beds.append(b)

        # --- CORE HUB BAND [v1, v2] ---
        # GOLDEN RULE: Every cell to the right of Staircase in Core Hub MUST be a
        # THROUGH-ROOM (Lobby -> Upper Family Lounge) so EVERY bedroom in Front AND Rear
        # bands opens legally & directly off the hub with ZERO corridor and ZERO dead-end blockers!
        core_items: list[tuple] = []
        if st_w > 0:
            stair_p = P(T.STAIRCASE, st_w * dc, name="Staircase", scale=self.min_scale)
            core_items.append((stair_p, st_w, st_w, st_w))

        lob_type = T.CORRIDOR if (narrow_upper or self.W < 7.2) else T.LOBBY
        lob_name = "Landing" if lob_type is T.CORRIDOR else "Lobby"
        many_beds = len(front_beds) >= 2 or len(rear_beds) >= 2
        lob_max = 2.05 if narrow_upper else (2.38 if (wets or many_beds) else 2.15)
        lob_w = max(
            2.36 if (many_beds and not narrow_upper and self.W >= 7.2 and Wh >= 7.8)
            else 1.90 if (wets or many_beds) else 1.45,
            min(lob_max, Wh * 0.26),
        )
        if narrow_upper and Wh - st_w >= 3.65 and Wh - st_w < 4.55:
            # Narrow plots (e.g. 25x40): compact 1.55 m Lobby + 2.27 m Upper Lounge (through-room!)
            lob_w = max(1.45, min(1.70, Wh - st_w - 2.18))
            lob_max = max(lob_w + 0.1, 1.85)
        lob_p = P(lob_type, lob_w * dc, name=lob_name, scale=self.min_scale)
        core_items.append((lob_p, lob_w, 1.30, lob_max))

        rem_core = Wh - st_w - lob_w
        # Mirror any ground-floor Core Courtyard vertically as an open-to-sky double-height
        # Atrium Void (T.COURTYARD), paired with a 1.35 m Upper Gallery bridge (T.LOBBY)
        # whenever a room sits to its right — ZERO roofed courtyards, ZERO blocked rooms,
        # and >15% NBC daylight on Upper Lounge!
        core_below_ct = [
            (cu0, cb0, cu1, cb1) for (cu0, cb0, cu1, cb1) in (below_courtyards or [])
            if cb0 >= v1 - 0.15 and cb1 <= v2 + 0.15 and (cu1 - cu0) >= 1.2
        ]
        if core_below_ct:
            cu0, cb0, cu1, cb1 = sorted(core_below_ct, key=lambda s: s[0])[0]
            ct_w = cu1 - cu0
            ct_d_below = cb1 - cb0
            left_span = max(0.0, cu0 - (st_w + lob_w))
            right_span = max(0.0, Wh - cu1)
            if left_span >= 2.05:
                # Keep left_span as ONE Upper lounge bordering Courtyard void so it ALWAYS has
                # direct courtyard daylight (splitting left_span traps the inner lounge with 0 windows!).
                ul_l = fams.pop(0) if fams else P(T.FAMILY, left_span * dc, name="Upper lounge", filler=True, scale=self.min_scale)
                core_items.append((ul_l, left_span, left_span, left_span))
            elif left_span > 0.05:
                # NEVER blow up Lobby past 2.38 m wide ('Lobby is 4.1 m wide, a room and not a strip')!
                new_lob_w = lob_w + left_span
                if new_lob_w <= 2.38:
                    core_items[-1] = (lob_p, new_lob_w, new_lob_w, new_lob_w)
                else:
                    cap_lob = min(2.34, lob_w)
                    core_items[-1] = (lob_p, cap_lob, cap_lob, cap_lob)
                    ul_gap = (st_w + lob_w + left_span) - (st_w + cap_lob)
                    ul_l = fams.pop(0) if fams else P(T.FAMILY, ul_gap * dc, name="Upper lounge", filler=True, scale=self.min_scale)
                    core_items.append((ul_l, ul_gap, ul_gap, ul_gap))
            gal_d = dc - ct_d_below
            if gal_d >= 1.22 and abs(cb0 - v1) < 0.15:
                gal_u = P(T.VERANDAH, ct_w * gal_d, name="Upper gallery", filler=True, scale=self.min_scale)
                gal_u.fixed_d = gal_d
                ct_up = P(T.COURTYARD, ct_w * ct_d_below, name="Courtyard void", filler=True, scale=self.min_scale)
                ct_up.fixed_d = ct_d_below
                core_items.append(([gal_u, ct_up], ct_w, ct_w, ct_w))
            else:
                ct_up = P(T.COURTYARD, ct_w * dc, name="Courtyard void", filler=True, scale=self.min_scale)
                core_items.append((ct_up, ct_w, ct_w, ct_w))
            if right_span >= 4.45:
                r1_l = round(right_span * 0.50, 2)
                r2_l = right_span - r1_l
                ul_r1 = fams.pop(0) if fams else P(T.FAMILY, r1_l * dc, name="Family lounge", filler=True, scale=self.min_scale)
                ul_r2 = fams.pop(0) if fams else P(T.FAMILY, r2_l * dc, name="Reading lounge", filler=True, scale=self.min_scale)
                core_items.append((ul_r1, r1_l, r1_l, r1_l))
                core_items.append((ul_r2, r2_l, r2_l, r2_l))
            elif right_span >= 2.1:
                ul_r = fams.pop(0) if fams else P(T.FAMILY, right_span * dc, name="Family lounge", filler=True, scale=self.min_scale)
                core_items.append((ul_r, right_span, right_span, right_span))
            elif right_span >= 1.2:
                tr_r = P(T.TERRACE, right_span * dc, name="Terrace", filler=True, scale=self.min_scale)
                core_items.append((tr_r, right_span, right_span, right_span))
            elif right_span > 0.02:
                if isinstance(core_items[-1][0], list):
                    core_items[-1] = (core_items[-1][0], ct_w + right_span, ct_w + right_span, ct_w + right_span)
                else:
                    core_items[-1] = (ct_up, ct_w + right_span, ct_w + right_span, ct_w + right_span)
        elif rem_core >= 2.12:
            # Split wide core into two lounges ONLY when an open-to-sky Atrium void fits between
            # them (rem_core >= 6.55 and dc >= 3.45), so BOTH lounges get real daylight & ventilation
            # (never trapping an indoor Upper lounge with zero exterior or courtyard walls!).
            up_room_cnt = len(front_beds) + len(rear_beds)
            up_load_cnt = up_room_cnt + len(others) + len(wets) + len(balconies)
            if up_load_cnt >= 3 and rem_core >= 6.55 and dc >= 3.45:
                ul_w = min(3.85, max(2.20, (rem_core - 2.0) * 0.48))
                ul = fams.pop(0) if fams else P(T.FAMILY, ul_w * dc, name="Upper lounge", filler=True, scale=self.min_scale)
                core_items.append((ul, ul_w, 2.15, max(4.2, ul_w + 0.3)))
                gal_u = P(T.VERANDAH, 2.0 * 1.35, name="Upper gallery", filler=True, scale=self.min_scale)
                gal_u.fixed_d = 1.35
                ct_u = P(T.COURTYARD, 2.0 * (dc - 1.35), name="Atrium void", filler=True, scale=self.min_scale)
                ct_u.fixed_d = dc - 1.35
                core_items.append(([gal_u, ct_u], 2.0, 1.85, 2.4))
                ul2_w = rem_core - ul_w - 2.0
                ul2 = fams.pop(0) if fams else P(T.FAMILY, ul2_w * dc, name="Family lounge", filler=True, scale=self.min_scale)
                core_items.append((ul2, ul2_w, 2.15, max(5.2, ul2_w + 0.3)))
            else:
                ul_area_w = 21.5 / max(dc, 2.5)
                max_ul = min(5.4 if (up_room_cnt >= 4 or Wh >= 10.5) else 6.4, dc * 1.85, ul_area_w)
                if fams:
                    fm = fams.pop(0)
                    if rem_core > max_ul + 1.25:
                        fm_w = min(max_ul, max(3.0, fm.area / max(dc, 2.8)))
                        ex_rc = rem_core - fm_w
                        core_items.append((fm, fm_w, 2.4, max_ul))
                        if ex_rc >= 4.2 and dc >= 3.45:
                            gal_u = P(T.VERANDAH, 2.0 * 1.35, name="Upper gallery", filler=True, scale=self.min_scale)
                            gal_u.fixed_d = 1.35
                            ct_u = P(T.COURTYARD, 2.0 * (dc - 1.35), name="Atrium void", filler=True, scale=self.min_scale)
                            ct_u.fixed_d = dc - 1.35
                            core_items.append(([gal_u, ct_u], 2.0, 1.85, 2.4))
                            ul2_w = ex_rc - 2.0
                            ul2 = P(T.FAMILY, ul2_w * dc, name="Family lounge", filler=True, scale=self.min_scale)
                            core_items.append((ul2, ul2_w, 2.2, max(2.4, ul2_w + 0.3)))
                        else:
                            tr_u = P(T.TERRACE, ex_rc * dc, name="Terrace", filler=True, scale=self.min_scale)
                            core_items.append((tr_u, ex_rc, 1.25, max(4.8, ex_rc + 0.5)))
                    else:
                        core_items.append((fm, min(max_ul, max(2.8, rem_core)), 2.1, max(max_ul, rem_core)))
                elif rem_core > max_ul + 1.25:
                    ul_w = max_ul
                    ex_rc = rem_core - ul_w
                    ul = P(T.FAMILY, ul_w * dc, name="Upper lounge", filler=True, scale=self.min_scale)
                    core_items.append((ul, ul_w, 2.4, max_ul))
                    if ex_rc >= 4.2 and dc >= 3.45:
                        gal_u = P(T.VERANDAH, 2.0 * 1.35, name="Upper gallery", filler=True, scale=self.min_scale)
                        gal_u.fixed_d = 1.35
                        ct_u = P(T.COURTYARD, 2.0 * (dc - 1.35), name="Atrium void", filler=True, scale=self.min_scale)
                        ct_u.fixed_d = dc - 1.35
                        core_items.append(([gal_u, ct_u], 2.0, 1.85, 2.4))
                        ul2_w = ex_rc - 2.0
                        ul2 = P(T.FAMILY, ul2_w * dc, name="Family lounge", filler=True, scale=self.min_scale)
                        core_items.append((ul2, ul2_w, 2.2, max(2.4, ul2_w + 0.3)))
                    else:
                        tr_u = P(T.TERRACE, ex_rc * dc, name="Terrace", filler=True, scale=self.min_scale)
                        core_items.append((tr_u, ex_rc, 1.25, max(4.8, ex_rc + 0.5)))
                else:
                    ul = P(T.FAMILY, min(max_ul, rem_core) * dc, name="Upper lounge", filler=True, scale=self.min_scale)
                    core_items.append((ul, min(max_ul, rem_core), 2.08, max(max_ul, rem_core)))
        elif rem_core >= 1.25:
            # Ensure Lobby reaches 2-bed seam on narrow plots while still leaving >= 1.22 m for Terrace
            lob_w_eff = max(2.22, min(2.38, Wh - st_w - 1.22)) if many_beds else min(2.25, lob_w)
            core_items[-1] = (lob_p, lob_w_eff, 1.30, max(2.38, lob_w_eff))
            tr_rem = Wh - st_w - lob_w_eff
            tr_c = terraces.pop(0) if terraces else P(T.TERRACE, tr_rem * dc, name="Terrace", filler=True, scale=self.min_scale)
            core_items.append((tr_c, tr_rem, 1.22, max(2.5, tr_rem + 0.4)))
        elif rem_core >= 0.05:
            core_items[-1] = (lob_p, min(2.38, lob_w + rem_core), 1.30, max(2.38, lob_w + rem_core + 0.05))

        core_start = len(placed)
        if not self._tile_h(core_items, 0.0, v1, Wh, v2, placed):
            return False
        lob_u = next(((a0, a1) for (p, a0, _, a1, _) in placed[core_start:] if p is lob_p), (st_w, st_w + lob_w))
        core_through = [(a0, a1) for (p, a0, _, a1, _) in placed[core_start:] if is_through(p.type) and p.type not in (T.STAIRCASE, T.VERANDAH)]
        if not core_through:
            core_through = [lob_u]

        def _ov_spans(a0: float, a1: float, spans: list[tuple[float, float]]) -> float:
            return max((min(a1, s1) - max(a0, s0) for s0, s1 in spans), default=0.0)

        # Helper to lay out Front / Rear bedroom bands with mathematically guaranteed
        # aspect ratios (bedrooms <= 1.65:1, bathrooms <= 2.75:1 -> ZERO slot penalties!).
        def build_bed_band(band_beds: list[P], band_extras: list[P], band_wets: list[P], b_v0: float, b_v1: float, is_front: bool) -> list | None:
            bd = b_v1 - b_v0
            bal_p = balconies.pop(0) if (is_front and balconies) else None
            mn_bath_d = max(HARD_MIN_W[T.BATHROOM], min(2.05, round(bd / 2.75 + 0.02, 2))) if bd > 4.25 else HARD_MIN_W[T.BATHROOM]
            # Stack [Bed, SuiteBath] vertically inside band when horizontal suite widths overflow Wh!
            horiz_band_min = (
                sum(_min_w_for(b, bd) + (HARD_MIN_W[T.BATHROOM] if id(b) in suites else 0.0) for b in band_beds)
                + sum(_min_w_for(ex, bd) for ex in band_extras)
                + sum(HARD_MIN_W[cb.type] for cb in band_wets)
            )
            stack_suite = (bd >= 3.92 and bd - 1.50 >= 2.42) and horiz_band_min > Wh - 0.1

            def _make_entries(order_beds: list[P], flip_first_suite: bool, flip_other_suite: bool, attach_bal_idx: int | None = 0) -> tuple[list[tuple], P | None]:
                bal_rem = bal_p
                res: list[tuple] = []
                for idx_i, b in enumerate(order_beds):
                    sb = suites.get(id(b))
                    b_bal = bal_rem if (attach_bal_idx == idx_i and sb is None and bal_rem is not None and bd >= HARD_MIN_W[b.type] + 1.30) else None
                    if b_bal is not None:
                        b_bal.host = b
                        b_bal.fixed_d = 1.35
                        bal_rem = None
                    bd_eff = bd - (b_bal.fixed_d if b_bal else 0.0)
                    is_mas = b.type is T.MASTER_BEDROOM
                    big_villa = self.cover >= 200.0
                    mega_estate = self.cover >= 400.0
                    b_asked_u = getattr(b.req, "asked_area", None) or b.area
                    cap_a_b = (42.0 if mega_estate else 28.5 if big_villa else (19.5 if self.beds <= 3 else 22.0)) if is_mas else (24.0 if mega_estate else 19.5 if big_villa else (14.2 if self.beds <= 3 else 16.5))
                    if not mega_estate and b_asked_u > 0:
                        cap_a_b = min(cap_a_b, max(13.8 if not is_mas else 18.0, 1.54 * b_asked_u))
                    cap_b = MAX_W[b.type] + (1.2 if (big_villa and is_mas) else (0.4 if big_villa else (0.6 if is_mas else 0.20)))

                    can_stack_here = (idx_i == 0 or idx_i == len(order_beds) - 1) or (horiz_band_min > Wh - 0.2)
                    if sb is not None and stack_suite and b_bal is None and can_stack_here and bd - 1.55 >= HARD_MIN_W[b.type]:
                        sb.fixed_d = max(1.50, min(1.85, bd - HARD_MIN_W[b.type], sb.area / max(3.2, HARD_MIN_W[b.type])))
                        bd_b = bd - sb.fixed_d
                        mn_b = max(_min_w_for(b, bd_b), HARD_MIN_W[T.BATHROOM])
                        if is_mas and big_villa and Wh >= 11.5:
                            mn_b = max(mn_b, 4.35)
                        if idx_i == 0 and st_w > 0:
                            need_over = st_w + 1.02
                            rem_other_min_s = sum(
                                (_min_w_for(ob, bd - 1.55) if (id(ob) in suites and bd >= 3.92) else _min_w_for(ob, bd) + (HARD_MIN_W[T.BATHROOM] if id(ob) in suites else 0.0))
                                for ob in order_beds[1:]
                            )
                            if len(order_beds) < 2 or Wh >= need_over + rem_other_min_s + 0.05:
                                mn_b = max(mn_b, need_over)
                        area_boost = 1.48 if is_mas else 1.0
                        bed_w = max(mn_b, (b.area * area_boost) / max(bd_b, 2.4))
                        max_bw = max(mn_b + 0.25, min(cap_b, bd_b * 1.65, cap_a_b / max(bd_b, 2.6)))
                        res.append(([sb, b] if is_front else [b, sb], min(bed_w, max_bw), mn_b, max_bw))
                        continue

                    mn_b = max(_min_w_for(b, bd_eff), round(bd_eff / 1.66, 2)) if (bd_eff > 4.35 and Wh >= len(order_beds) * 3.45 + (3.2 if suites else 1.5)) else _min_w_for(b, bd_eff)
                    if idx_i == 0 and st_w > 0 and sb is None:
                        # Ensure first bed overlaps Lobby/Through core [st_w..] by > DOOR_WALL (1.0 m)
                        # ONLY when the remaining beds (including stacked suites!) still fit inside Wh!
                        need_over = st_w + 1.02
                        rem_other_min = sum(
                            (_min_w_for(ob, bd - 1.55) if (stack_suite and id(ob) in suites and bd >= 3.92) else _min_w_for(ob, bd) + (HARD_MIN_W[T.BATHROOM] if id(ob) in suites else 0.0))
                            for ob in order_beds[1:]
                        )
                        if len(order_beds) < 2 or Wh >= need_over + rem_other_min + 0.05:
                            mn_b = max(mn_b, need_over)
                    # Give bedrooms furnishable >= 3.02 m floor whenever band width allows all suites!
                    if not self.compact_stair and b.type in (T.BEDROOM, T.GUEST_BEDROOM, T.CHILDREN_BEDROOM) and bd_eff >= 3.0:
                        furn_band_est = sum(
                            (3.32 if ob.type is T.MASTER_BEDROOM else 3.02) + (1.55 if id(ob) in suites else 0.0)
                            for ob in order_beds
                        ) + sum(_min_w_for(ex, bd) for ex in band_extras) + sum(HARD_MIN_W[cb.type] for cb in band_wets) + (1.28 if bal_rem is not None else 0.0)
                        if furn_band_est <= Wh + 0.02:
                            mn_b = max(mn_b, 3.02)
                    area_boost = 1.46 if is_mas else 1.0
                    bed_w = max(_nat_w_for(b, bd_eff, compact=self.compact_stair), (b.area * area_boost) / max(bd_eff, 2.4))
                    max_bw = max(mn_b + 0.25, min(cap_b, bd_eff * 1.64, cap_a_b / max(bd_eff, 2.7)))
                    bed_spec: P | list[P] = [b_bal, b] if b_bal is not None else b
                    bed_entry = (bed_spec, min(bed_w, max_bw), mn_b, max_bw)

                    if sb is not None:
                        mn_sb = mn_bath_d if Wh >= sum(HARD_MIN_W[x.type] for x in order_beds) + mn_bath_d + 1.0 else HARD_MIN_W[T.BATHROOM]
                        if bd >= 3.75:
                            # Deep band (>= 3.75 m): pair attached Bathroom with Dressing/Walk-in Wardrobe
                            # (>= 1.50 m clear width!) so Bathroom stays ~4.5-5.5 m² and NEVER bloats!
                            sb_d = max(2.10, min(2.65, bd - 1.52, sb.area / 1.90))
                            dr_d = bd - sb_d
                            if dr_d >= 1.50:
                                sb.fixed_d = sb_d
                                dr = P(T.WARDROBE, 1.62 * dr_d, name="Dressing", filler=True, scale=self.min_scale)
                                dr.host = b
                                dr.fixed_d = dr_d
                                bath_entry = ([sb, dr] if is_front else [dr, sb], 1.58, max(HARD_MIN_W[T.BATHROOM], 1.52), 2.10)
                            else:
                                bw = max(mn_sb, min(2.15, sb.area / bd))
                                bath_entry = (sb, bw, mn_sb, 2.25)
                        else:
                            sb_cap_w = min(2.15, (5.90 if self.beds <= 3 else 6.80) / max(bd, 2.5))
                            mx_sb = max(mn_sb + 0.05, sb_cap_w)
                            bw = max(mn_sb, min(mx_sb, sb.area / bd))
                            bath_entry = (sb, bw, mn_sb, mx_sb)
                        bath_first = (idx_i == 0 and not flip_first_suite) or (idx_i > 0 and flip_other_suite)
                        if bath_first:
                            res.extend([bath_entry, bed_entry])
                        else:
                            res.extend([bed_entry, bath_entry])
                    else:
                        res.append(bed_entry)
                return res, bal_rem

            def _with_extras_and_wets(base_pair: tuple[list[tuple], P | None]) -> tuple[list[tuple], P | None, object]:
                items = list(base_pair[0])
                bal_left = base_pair[1]
                for ex in band_extras:
                    mn_e = _min_w_for(ex, bd)
                    items.append((ex, max(mn_e, ex.area / bd), mn_e, MAX_W.get(ex.type, 4.6) + (1.0 if self.cover >= 200.0 else 0.0)))
                if bal_left is not None:
                    bal_left.fixed_d = None
                    bal_left.host = None
                for cb in band_wets:
                    if bd >= 3.75 and band_beds:
                        # Deep upper band (>= 3.75 m): pair standalone Bathroom (Core edge, 2.15-2.65 m)
                        # with an exterior Balcony opening off an adjacent Bedroom! Keeps Bath ~5 m²
                        # AND gives the Bathroom real open-air ventilation onto the Balcony!
                        cb_d = max(2.15, min(2.65, cb.area / 1.95))
                        bal_d = bd - cb_d
                        if bal_d >= 1.25:
                            cb.fixed_d = cb_d
                            bal_cb = P(T.BALCONY, 1.95 * bal_d, name="Balcony", filler=True, scale=self.min_scale)
                            bal_cb.fixed_d = bal_d
                            # Leave host=None so bal_cb connects cleanly to whichever adjacent Bedroom
                            # shares a >= 1.02 m wall (never routing through a second room or Dressing!).
                            bal_cb.host = None
                            mn_cb = max(HARD_MIN_W[cb.type], 1.60)
                            mx_cb = 2.25
                            items.append(([bal_cb, cb] if is_front else [cb, bal_cb], max(mn_cb, min(mx_cb, cb.area / cb_d)), mn_cb, mx_cb))
                            continue
                    elif bd >= 3.75 and not band_beds:
                        # No bedroom in this band (e.g. penthouse L3 terrace level): keep standalone
                        # Bath slim (<= 7.2 m²) with exterior exposure and ZERO Terrace-through-Bathroom!
                        mn_cb = HARD_MIN_W[cb.type]
                        mx_cb = max(mn_cb + 0.05, min(2.05, 7.2 / max(bd, 2.8)))
                        items.append((cb, max(mn_cb, min(mx_cb, cb.area / bd)), mn_cb, mx_cb))
                        continue
                    mn_cb = max(mn_bath_d, round(bd / 2.85 + 0.02, 2)) if (bd > 4.4 and Wh >= sum(x[2] for x in items) + bd / 2.85) else (mn_bath_d if Wh >= sum(x[2] for x in items) + mn_bath_d else HARD_MIN_W[cb.type])
                    mx_cb = max(mn_cb + 0.08, min(2.65 if bd >= 5.0 else 2.05, (5.90 if self.beds <= 3 else 6.60) / max(bd, 2.8) if bd < 4.5 else 2.65))
                    items.append((cb, max(mn_cb, min(mx_cb, cb.area / bd)), mn_cb, mx_cb))

                filler_terrace_entry = None
                bal_min_need = 1.35 if bal_left is not None else 0.0
                if not items and bal_left is None:
                    t_p = terraces.pop(0) if terraces else P(T.TERRACE, Wh * bd, name="Terrace", filler=True, scale=self.min_scale)
                    items.append((t_p, Wh, 1.55, Wh))
                else:
                    band_max = sum(x[3] for x in items) + (3.2 if bal_left is not None else 0.0)
                    rem_t = Wh - band_max
                    if rem_t >= 1.6:
                        # On compact 1-bed bands (e.g. 30x40 L1), if the single bedroom already has
                        # a suite bath and rem_t <= 1.85 m, add a walk-in Dressing (T.WARDROBE, exempt
                        # from 3-door penalty!) instead of a tiny fragmented Terrace that adds a 3rd door!
                        if (
                            len(band_beds) == 1
                            and id(band_beds[0]) in suites
                            and not band_wets
                            and bal_left is None
                            and 1.50 <= rem_t <= 1.88
                            and rem_t * bd <= 5.85
                        ):
                            dr_ex = P(T.WARDROBE, rem_t * bd, name="Dressing", filler=True, scale=self.min_scale)
                            dr_ex.host = band_beds[0]
                            items.append((dr_ex, rem_t, 1.50, max(1.90, rem_t + 0.1)))
                        else:
                            t_p = terraces.pop(0) if terraces else P(T.TERRACE, rem_t * bd, name="Terrace", filler=True, scale=self.min_scale)
                            if (band_wets or bal_left is not None) and st_w > 0:
                                t_cap = max(1.55, min(st_w + 0.25, rem_t))
                                filler_terrace_entry = (t_p, t_cap, 1.55, max(4.8, rem_t + 0.5))
                            elif is_front:
                                items.append((t_p, min(rem_t, 4.4), 1.55, max(4.8, rem_t + 0.5)))
                            else:
                                items.insert(0, (t_p, min(rem_t, 4.4), 1.55, max(4.8, rem_t + 0.5)))
                    elif Wh - sum(x[3] for x in items) - bal_min_need > 0.02 and bal_left is None:
                        rem_g = Wh - sum(x[3] for x in items)
                        if (
                            len(band_beds) == 1
                            and id(band_beds[0]) in suites
                            and not band_wets
                            and 1.50 <= rem_g <= 1.88
                            and rem_g * bd <= 5.85
                            and Wh - sum(x[2] for x in items) >= 1.50
                        ):
                            dr_ex = P(T.WARDROBE, rem_g * bd, name="Dressing", filler=True, scale=self.min_scale)
                            dr_ex.host = band_beds[0]
                            items.append((dr_ex, rem_g, 1.50, max(1.90, rem_g + 0.1)))
                        elif rem_g >= 1.55 and Wh - sum(x[2] for x in items) >= 1.55:
                            t_p = terraces.pop(0) if terraces else P(T.TERRACE, rem_g * bd, name="Terrace", filler=True, scale=self.min_scale)
                            if is_front:
                                items.append((t_p, rem_g, 1.55, max(3.6, rem_g + 0.3)))
                            else:
                                items.insert(0, (t_p, rem_g, 1.55, max(3.6, rem_g + 0.3)))
                return items, bal_left, filler_terrace_entry

            def _eval_band(tp: list) -> tuple:
                all_beds_ok = all(_ov_spans(a0, a1, core_through) >= 1.02 for (p, a0, _, a1, _) in tp if p.type in BEDS)
                all_hab_ok = all(
                    _ov_spans(a0, a1, core_through) >= 1.02
                    for (p, a0, _, a1, _) in tp
                    if (not p.filler and p.type not in (BEDS | WET | {T.TERRACE, T.BALCONY}))
                )
                cb_on_lob = all(_ov_spans(a0, a1, [lob_u]) >= 1.02 for (p, a0, _, a1, _) in tp if p.type in WET and p.host is None)
                cb_on_core = all(_ov_spans(a0, a1, core_through) >= 1.02 for (p, a0, _, a1, _) in tp if p.type in WET and p.host is None)
                all_bal_ok = all(
                    (
                        (
                            ((is_front and abs(b0 - b_v0) < 0.05) or (not is_front and abs(b1 - b_v1) < 0.05))
                            and _ov_spans(a0, a1, core_through) >= 1.02
                        )
                        or any(
                            q.type in BEDS and (
                                ((abs(qb1 - b0) < 0.05 or abs(b1 - qb0) < 0.05) and (min(a1, qa1) - max(a0, qa0) >= 1.02))
                                or ((abs(qa1 - a0) < 0.05 or abs(a1 - qa0) < 0.05) and (min(b1, qb1) - max(b0, qb0) >= 1.02))
                            )
                            for (q, qa0, qb0, qa1, qb1) in tp
                        )
                    )
                    and not (
                        st_w > 0
                        and ((is_front and abs(b0 - b_v0) < 0.05) or (not is_front and abs(b1 - b_v1) < 0.05))
                        and a0 < st_w - 0.05
                        and _ov_spans(a0, a1, core_through) < 1.02
                    )
                    for (p, a0, b0, a1, b1) in tp if p.type is T.BALCONY
                )
                beds_on_lob = sum(1 for (p, a0, _, a1, _) in tp if p.type in BEDS and _ov_spans(a0, a1, [lob_u]) >= 1.02)
                all_beds_on_lob = beds_on_lob >= min(2, len(band_beds))
                stacked_beds_n = sum(1 for (p, *_) in tp if p.type in BEDS and id(p) in suites and stack_suite)
                stacked_edge_ok = (stacked_beds_n > 2) or all(
                    (a0 < 0.05 or a1 > Wh - 0.05)
                    for (p, a0, _, a1, _) in tp
                    if p.type in BEDS and id(p) in suites and stack_suite
                )
                w_cl = sum(wet_clash(a0, b_v0, a1, b_v1) for (p, a0, _, a1, _) in tp if p.type in WET)
                cb_ovs = [_ov_spans(a0, a1, [lob_u]) for (p, a0, _, a1, _) in tp if p.type in WET and p.host is None]
                min_cb_ov = min(cb_ovs) if cb_ovs else 1.5
                # Vastu Nairutya (SW) preference for Master Bedroom inside the band:
                # flip_u mirrors u -> Wh - u, so evaluate Master's true final SW bearing!
                mas_sw_pen = 0.0
                if self.vastu_w >= 0.45:
                    for (p, a0, b0_, a1, b1_) in tp:
                        if p.type is T.MASTER_BEDROOM:
                            fa0, fa1 = (Wh - a1, Wh - a0) if cfg.flip_u else (a0, a1)
                            mas_sw_pen = self._miss((p, fa0, b0_, fa1, b1_), Direction.SW, Wh / 2.0, v3 / 2.0)
                            break
                return (all_beds_ok and all_hab_ok and cb_on_core and all_bal_ok and stacked_edge_ok, cb_on_lob, w_cl <= 0.05, all_hab_ok, all_beds_on_lob, min_cb_ov >= 1.05, -round(mas_sw_pen, 2), beds_on_lob, -round(w_cl, 2), round(min_cb_ov, 2))

            bed_orders = [band_beds]
            if len(band_beds) >= 2:
                bed_orders.append(list(reversed(band_beds)))
                if band_wets:
                    bed_orders.insert(0, sorted(band_beds, key=lambda b: id(b) in suites))

            best_tp = None
            best_score = None
            bal_modes: tuple[int | None, ...] = (0, 1, None) if (bal_p is not None and len(band_beds) >= 2) else ((0, None) if bal_p is not None else (None,))
            suite_stack_modes = (
                (True, False) if (not stack_suite and len(band_beds) >= 3 and bd >= 4.05 and bd - 1.55 >= 2.50 and any(id(b) in suites for b in band_beds))
                else (False, True) if (band_wets and not stack_suite and bd >= 4.05 and bd - 1.55 >= 2.50 and any(id(b) in suites for b in band_beds))
                else (stack_suite,)
            )
            for cur_stack in suite_stack_modes:
                stack_suite = cur_stack
                for border in bed_orders:
                    for bal_idx in bal_modes:
                        for fs in (False, True):
                            for os_ in ((False, True) if len(border) >= 2 else (False,)):
                                items, bal_left, filler_t = _with_extras_and_wets(_make_entries(border, fs, os_, bal_idx))
                                cand_lists: list[list[tuple]] = []

                                free_cands: list[list[tuple]] = [items]
                                # Try placing band_extras (Study / Home Theatre / Library) at alternate slots
                                # so they overlap Upper lounge directly AND stacked suites keep the outer corner!
                                if band_extras and len(items) >= 3:
                                    ex_ids = {id(e) for e in band_extras}
                                    ex_entries = [x for x in items if not isinstance(x[0], list) and id(x[0]) in ex_ids]
                                    non_ex = [x for x in items if not (not isinstance(x[0], list) and id(x[0]) in ex_ids)]
                                    if ex_entries and non_ex:
                                        for ins_pos in range(len(non_ex) + 1):
                                            if 0 <= ins_pos <= len(non_ex):
                                                # Never split a suite [Bed, SuiteBath] pair
                                                if 0 < ins_pos < len(non_ex):
                                                    lp_ = non_ex[ins_pos - 1][0]
                                                    rp_ = non_ex[ins_pos][0]
                                                    lpi = lp_[-1] if isinstance(lp_, list) else lp_
                                                    rpi = rp_[-1] if isinstance(rp_, list) else rp_
                                                    if (getattr(lpi, "host", None) is rpi) or (getattr(rpi, "host", None) is lpi):
                                                        continue
                                                cand_ex = non_ex[:ins_pos] + ex_entries + non_ex[ins_pos:]
                                                free_cands.append(cand_ex)
                                if band_wets:
                                    cb = band_wets[0]
                                    cb_entry = next((x for x in items if (x[0] is cb or (isinstance(x[0], list) and cb in x[0]))), None)
                                    if cb_entry is not None:
                                        base_rest = [x for x in items if x is not cb_entry]
                                        variants_rest = [base_rest]
                                        if len(base_rest) >= 2:
                                            # Also test moving a Terrace/Balcony to the Staircase end so
                                            # the common Bathroom aligns directly onto Lobby [st_w..lob_u1]!
                                            terr_idxs = [
                                                ti for ti, xi in enumerate(base_rest)
                                                if not isinstance(xi[0], list) and xi[0].type in (T.TERRACE, T.BALCONY)
                                            ]
                                            if terr_idxs and terr_idxs[0] > 0:
                                                ti0 = terr_idxs[0]
                                                variants_rest.append([base_rest[ti0]] + base_rest[:ti0] + base_rest[ti0 + 1:])
                                        if filler_t is not None:
                                            t_p_f, t_nat, t_min, t_max = filler_t
                                            t_left = (t_p_f, t_nat, t_min, max(t_nat + 0.15, st_w + 0.20))
                                            left_rest = [t_left] + base_rest
                                            rem_after = Wh - (sum(x[3] for x in left_rest) + cb_entry[3] + (3.2 if bal_left else 0.0))
                                            if rem_after >= 1.5:
                                                t_p_r = terraces.pop(0) if terraces else P(T.TERRACE, rem_after * bd, name="Terrace", filler=True, scale=self.min_scale)
                                                left_rest = left_rest + [(t_p_r, rem_after, 1.50, max(4.4, rem_after + 1.0))]
                                            variants_rest = [left_rest, base_rest + [(t_p_f, min(t_max, 4.4), t_min, max(4.4, t_max + 0.5))]]

                                        cb_expanded = []
                                        for rest_it in variants_rest:
                                            def _is_suite_split(pos: int, _r=rest_it) -> bool:
                                                if pos <= 0 or pos >= len(_r):
                                                    return False
                                                lp = _r[pos - 1][0]
                                                rp = _r[pos][0]
                                                lp_i = lp[-1] if isinstance(lp, list) else lp
                                                rp_i = rp[-1] if isinstance(rp, list) else rp
                                                return (getattr(lp_i, "host", None) is rp_i) or (getattr(rp_i, "host", None) is lp_i)

                                            for pos in range(len(rest_it) + 1):
                                                if not _is_suite_split(pos):
                                                    cb_expanded.append(rest_it[:pos] + [cb_entry] + rest_it[pos:])
                                        if cb_expanded:
                                            free_cands = cb_expanded

                                if bal_left is not None:
                                    bal_entry = (bal_left, max(1.6, min(3.4, bal_left.area / bd)), 1.35, 3.6)
                                    for base_it in free_cands:
                                        base_with_ft = list(base_it)
                                        if filler_t is not None and not band_wets:
                                            t_p_f, t_nat, t_min, t_max = filler_t
                                            rem_b = Wh - (sum(x[3] for x in base_it) + 3.6)
                                            if rem_b >= 1.55:
                                                base_with_ft.append((t_p_f, min(rem_b, 4.8), 1.55, max(4.8, rem_b + 0.5)))
                                        for cand_base in ([base_with_ft, base_it] if base_with_ft is not base_it else [base_it]):
                                            for pos in range(len(cand_base) + 1):
                                                if pos > 0 and pos < len(cand_base):
                                                    lp = cand_base[pos - 1][0]
                                                    rp = cand_base[pos][0]
                                                    lp_i = lp[-1] if isinstance(lp, list) else lp
                                                    rp_i = rp[-1] if isinstance(rp, list) else rp
                                                    if (getattr(lp_i, "host", None) is rp_i) or (getattr(rp_i, "host", None) is lp_i):
                                                        continue
                                                cand_lists.append(cand_base[:pos] + [bal_entry] + cand_base[pos:])
                                else:
                                    cand_lists = free_cands

                                for cand in cand_lists:
                                    cand_use = list(cand)
                                    shortfall = Wh - sum(x[3] for x in cand_use)
                                    if shortfall > 0.05:
                                        if (
                                            len(band_beds) == 1
                                            and id(band_beds[0]) in suites
                                            and not band_wets
                                            and bal_left is None
                                            and 1.22 <= shortfall <= 1.85
                                            and shortfall * bd <= 5.85
                                        ):
                                            # Walk-in Dressing (exempt from 3-door penalty!) instead of
                                            # a fragmented strip Terrace that forces a 3rd door on the suite!
                                            dr_sf = P(T.WARDROBE, shortfall * bd, name="Dressing", filler=True, scale=self.min_scale)
                                            dr_sf.host = band_beds[0]
                                            cand_use.append((dr_sf, shortfall, min(1.22, shortfall), max(shortfall + 0.15, 1.85)))
                                        else:
                                            # Wide estate upper floor: step back cleanly with an open roof Terrace
                                            tr_f = P(T.TERRACE, max(1.5, shortfall) * bd, name="Terrace", filler=True, scale=self.min_scale)
                                            cand_use.append((tr_f, max(1.5, shortfall), min(1.25, shortfall), max(shortfall + 0.5, 2.0)))
                                    tp: list = []
                                    if self._tile_h(cand_use, 0.0, b_v0, Wh, b_v1, tp):
                                        sc = _eval_band(tp)
                                        if best_score is None or sc > best_score:
                                            best_score = sc
                                            best_tp = tp
            return best_tp if (best_tp is not None and best_score is not None and best_score[0]) else None

        f_extras: list[P] = []
        r_extras: list[P] = []
        for ex in fams + others:
            if len(front_beds) + len(f_extras) + len(balconies) <= len(rear_beds) + len(r_extras):
                f_extras.append(ex)
            else:
                r_extras.append(ex)
        # Filler roof terraces from _prepare_requirements (often 3 separate 35-120 m² slabs
        # on G+2 estates) are already synthesized cleanly by the upper bands & core hub.
        terraces = [t for t in terraces if not t.filler and t.req is not None and "Requested" in (getattr(t.req, "notes", "") or "")]
        if terraces:
            f_extras.extend(terraces)
            terraces.clear()

        # Put any upstairs common bath in the band with more remaining minimum width,
        # falling back to the alternate band if sliding/placing fails!
        f_wets: list[P] = []
        r_wets: list[P] = []
        f_min = sum(HARD_MIN_W[b.type] + (HARD_MIN_W[T.BATHROOM] if id(b) in suites else 0.0) for b in front_beds) + sum(1.8 for e in f_extras if e.type is not T.TERRACE)
        r_min = sum(HARD_MIN_W[b.type] + (HARD_MIN_W[T.BATHROOM] if id(b) in suites else 0.0) for b in rear_beds) + sum(1.8 for e in r_extras if e.type is not T.TERRACE)
        for w_p in wets:
            if f_min <= r_min:
                f_wets.append(w_p)
                f_min += HARD_MIN_W[w_p.type]
            else:
                r_wets.append(w_p)
                r_min += HARD_MIN_W[w_p.type]

        f_tp = build_bed_band(front_beds, f_extras, f_wets, v2, v3, is_front=True)
        r_tp = build_bed_band(rear_beds, r_extras, r_wets, 0.0, v1, is_front=False) if f_tp is not None else None
        if (f_tp is None or r_tp is None) and len(wets) == 1:
            # Swap the single common bath between Front and Rear bands!
            f_tp = build_bed_band(front_beds, f_extras, r_wets, v2, v3, is_front=True)
            r_tp = build_bed_band(rear_beds, r_extras, f_wets, 0.0, v1, is_front=False) if f_tp is not None else None
        if f_tp is None or r_tp is None:
            return False
        # Avoid touching filler Terrace chains on large upper floors (`Terrace passes through Terrace`):
        # keep Core's single continuous roof terrace and drop redundant filler Terrace wings from Front/Rear
        # so the upper floor steps cleanly as a real villa deck over the ground-floor roof!
        core_terraces = [(a0, a1) for (p, a0, _, a1, _) in placed[core_start:] if p.type is T.TERRACE]
        def _drop_touching_filler_terrace(tp_band: list) -> list:
            kept: list = []
            for entry in tp_band:
                p, a0, b0, a1, b1 = entry
                if p.filler and p.type is T.TERRACE and core_terraces:
                    if any(min(a1, t1) - max(a0, t0) > 0.05 for (t0, t1) in core_terraces):
                        continue
                kept.append(entry)
            return kept

        if self.cover >= 190.0:
            f_tp = _drop_touching_filler_terrace(f_tp)
            r_tp = _drop_touching_filler_terrace(r_tp)
        def _bind_balcony_hosts(tp_band: list) -> None:
            for (p, a0, b0, a1, b1) in tp_band:
                if p.type is T.BALCONY and p.filler and p.host is None:
                    best_q = None
                    best_ov = 0.0
                    for (q, qa0, qb0, qa1, qb1) in tp_band:
                        if q.type not in BEDS:
                            continue
                        ov = 0.0
                        if abs(qa1 - a0) < 0.05 or abs(a1 - qa0) < 0.05:
                            ov = max(0.0, min(b1, qb1) - max(b0, qb0))
                        elif abs(qb1 - b0) < 0.05 or abs(b1 - qb0) < 0.05:
                            ov = max(0.0, min(a1, qa1) - max(a0, qa0))
                        if ov >= 1.02 and ov > best_ov:
                            best_ov = ov
                            best_q = q
                    if best_q is not None:
                        p.host = best_q

        _bind_balcony_hosts(f_tp)
        _bind_balcony_hosts(r_tp)
        placed.extend(f_tp)
        placed.extend(r_tp)
        return True

    # ------------------------------------------------------------ side_gallery --

    def _build_side_gallery(
        self,
        lv: list[list[P]],
        Wh: float,
        Dh: float,
        cfg: ArchConfig,
    ) -> tuple[list[list], tuple[float, float, float, float]] | None:
        """Side-Gallery Villa: continuous Public Wing (Living → Dining → Kitchen+Utility)
        on one garden-facing flank, Private Wing + Stair + Compact Vestibule on the other."""
        if Wh < 7.8 or Dh < 8.8:
            return None
        multi = len(lv) > 1 and self.stair_on
        st_w = (self.st_rot_w if cfg.stair_rot else self.st_w) if multi else 0.0
        st_d = (self.st_rot_d if cfg.stair_rot else self.st_run) if multi else 3.1

        pub_w = max(3.6, min(6.8 if self.cover >= 350.0 else 5.4, Wh * 0.46))
        priv_w = Wh - pub_w
        if priv_w < max(3.6, st_w + 1.35):
            priv_w = max(3.6, st_w + 1.35)
            pub_w = Wh - priv_w
            if pub_w < 3.4:
                return None

        dc = min(max(st_d, 3.2), 4.1)
        rem_d = Dh - dc
        if rem_d < 5.4:
            return None
        # Cap front/rear band depths at <= 6.80 m so bathrooms & lounges stay well-proportioned!
        if rem_d > 13.6:
            rem_d = 13.6
            Dh = dc + rem_d
        u_off, v_off = self._anchor_box(Wh, Dh, 0.18, 2.4)
        if rem_d >= 6.95:
            df = max(3.62, min(rem_d - 3.32, rem_d * 0.51))
        elif rem_d >= 6.64:
            df = 3.62
        else:
            df = rem_d * 0.50
        db = rem_d - df
        v1, v2, v3 = db, db + dc, Dh
        narrow_upper = self.W <= 6.2

        floors_out: list[list] = []
        below_no_wet: list[tuple[float, float, float, float]] = []
        below_courtyards: list[tuple[float, float, float, float]] = []

        for li, raw_ps in enumerate(lv):
            ps = list(raw_ps)
            suites = _pair_suites(ps)
            used: set[int] = set(id(b) for b in suites.values())

            def take(pred):
                got = [p for p in ps if id(p) not in used and pred(p)]
                for p in got:
                    used.add(id(p))
                return got

            placed: list = []
            if li == 0:
                balconies = take(lambda p: p.type is T.BALCONY)
                for b in balconies:
                    b.type = T.VERANDAH
                verandahs = take(lambda p: p.type is T.VERANDAH) + balconies
                garages = take(lambda p: p.type is T.GARAGE)
                foyers = take(lambda p: p.type is T.FOYER)
                livings = take(lambda p: p.type in (T.LIVING, T.DRAWING))
                dinings = take(lambda p: p.type is T.DINING)
                kitchens = take(lambda p: p.type is T.KITCHEN)
                utils = take(lambda p: p.type in SERVICE)
                pujas = take(lambda p: p.type is T.PUJA)
                wets = take(lambda p: p.type in WET)
                courts = take(lambda p: p.type is T.COURTYARD)
                beds = take(lambda p: p.type in BEDS)
                others = take(lambda p: True)

                if not livings or not kitchens:
                    return None
                liv = livings.pop(0)
                din = dinings.pop(0) if dinings else None
                kit = kitchens.pop(0)
                ut = utils.pop(0) if utils else None

                # --- PUBLIC WING [priv_w, Wh] ---
                pub_stack: list[tuple] = []
                if verandahs:
                    vr = verandahs.pop(0)
                    pub_stack.append((vr, 1.7, 1.45, 2.2))
                liv_d = max(3.5, min(5.4, liv.area / pub_w))
                pub_stack.append((liv, liv_d, max(3.3, STAT_MIN_AREA[T.LIVING] / pub_w), 5.8))
                if din is not None:
                    din_d = max(2.8, min(4.3, din.area / pub_w))
                    pub_stack.append((din, din_d, max(2.6, STAT_MIN_AREA[T.DINING] / pub_w), 4.5))
                kit_d = max(2.6, min(4.2, kit.area / pub_w))
                pub_stack.append((kit, kit_d, max(2.2, STAT_MIN_AREA[T.KITCHEN] / pub_w), 4.2))
                if ut is not None:
                    # Keep Utility <= 2.7:1 aspect by ensuring min depth >= pub_w / 2.85!
                    ut_min_d = max(1.30, pub_w / 2.85)
                    pub_stack.append((ut, max(ut_min_d, ut.area / pub_w), ut_min_d, 2.4))

                ds = _fit(Dh, [x[1] for x in pub_stack], [x[2] for x in pub_stack], [x[3] for x in pub_stack])
                if ds is None:
                    return None
                vc = Dh
                for (sp, _, _, _), d_ in zip(pub_stack, ds):
                    if sp is ut and pub_w >= 4.2 and d_ * pub_w > 7.2:
                        # Split wide rear utility band into [Pantry (T.STORE) | Utility (T.UTILITY)]
                        # so Utility stays ~5.0-6.2 m² (never bloats to 11.5 m²!) and both open off Kitchen.
                        ut_w = max(2.2, min(3.3, 5.8 / max(d_, 1.2)))
                        st_u = pub_w - ut_w
                        if st_u >= 1.35:
                            pan = P(T.STORE, st_u * d_, name="Pantry", filler=True, scale=self.min_scale)
                            placed.append((pan, priv_w, vc - d_, priv_w + st_u, vc))
                            placed.append((sp, priv_w + st_u, vc - d_, Wh, vc))
                            vc -= d_
                            continue
                    placed.append((sp, priv_w, vc - d_, Wh, vc))
                    vc -= d_

                # --- PRIVATE & CORE WING [0, priv_w] ---
                # Keep Staircase -> full-depth Corridor (<= 1.88 m wide!) -> optional Through lounge!
                # NEVER stack Bathroom on top/bottom of Corridor (which blocks Guest Bedroom from Corridor!).
                mid_items: list[tuple] = []
                if st_w > 0:
                    mid_items.append((P(T.STAIRCASE, st_w * dc, name="Staircase", scale=self.min_scale), st_w, st_w, st_w))
                rem_mid = priv_w - st_w
                cb = wets.pop(0) if wets else None
                if rem_mid < 1.25:
                    return None
                vw_m = min(1.88, max(1.30, rem_mid)) if rem_mid > 3.5 else min(1.88, rem_mid)
                if rem_mid - vw_m >= 1.65:
                    mid_items.append((P(T.CORRIDOR, vw_m * dc, name="Stair hall", scale=self.min_scale), vw_m, 1.25, 1.88))
                    # Fill remaining mid span with well-proportioned Family/Courtyard/Lounge rooms
                    # (split whenever span > 2.4*dc so no single room ever stretches into a >3.5:1 slot!)
                    ex_mw = rem_mid - vw_m
                    n_mid = max(1, math.ceil(ex_mw / max(2.4 * dc, 4.5)))
                    chunk_w = ex_mw / n_mid
                    mid_cycle = [
                        (T.FAMILY, "Family lounge"),
                        (T.COURTYARD if (not multi or dc >= 3.45) else T.FAMILY, "Courtyard" if (not multi or dc >= 3.45) else "Garden lounge"),
                        (T.STUDY, "Study"),
                        (T.FAMILY, "Garden lounge"),
                    ]
                    for ci in range(n_mid):
                        if courts and (not multi or dc >= 3.45):
                            ct_req = courts.pop(0)
                            if multi:
                                gal_m = P(T.VERANDAH, chunk_w * 1.35, name="Atrium gallery", filler=True, scale=self.min_scale)
                                gal_m.fixed_d = 1.35
                                ct_req.fixed_d = dc - 1.35
                                mid_items.append(([gal_m, ct_req], chunk_w, min(1.30, chunk_w), max(chunk_w + 0.4, 4.6)))
                            else:
                                mid_items.append((ct_req, chunk_w, min(1.30, chunk_w), max(chunk_w + 0.4, 4.6)))
                            continue
                        if n_mid == 1 and ex_mw < 2.1:
                            mt, mn = (T.COURTYARD, "Courtyard") if (not multi or dc >= 3.45) else (T.FAMILY, "Lounge")
                        else:
                            mt, mn = mid_cycle[ci % len(mid_cycle)]
                        if mt is T.COURTYARD and multi and dc >= 3.45:
                            gal_m = P(T.VERANDAH, chunk_w * 1.35, name="Atrium gallery", filler=True, scale=self.min_scale)
                            gal_m.fixed_d = 1.35
                            ct_m = P(T.COURTYARD, chunk_w * (dc - 1.35), name="Courtyard", filler=True, scale=self.min_scale)
                            ct_m.fixed_d = dc - 1.35
                            mid_items.append(([gal_m, ct_m], chunk_w, min(1.30, chunk_w), max(chunk_w + 0.4, 4.6)))
                        else:
                            fm_m = P(mt, chunk_w * dc, name=mn, filler=True, scale=self.min_scale)
                            mid_items.append((fm_m, chunk_w, min(1.30, chunk_w), max(chunk_w + 0.4, 4.6)))
                else:
                    if multi and courts:
                        # Never roof an un-mirrored Courtyard under Level 1 rooms in side_gallery!
                        return None
                    if rem_mid > 1.88:
                        # NEVER draw a 2.8–3.2 m wide 'Stair hall' corridor strip!
                        # Split into compact 1.48 m Stair hall + Puja / Store / Family alcove.
                        sh_w = 1.48 if rem_mid >= 2.75 else max(1.25, rem_mid - 1.25)
                        al_w = rem_mid - sh_w
                        mid_items.append((P(T.CORRIDOR, sh_w * dc, name="Stair hall", scale=self.min_scale), sh_w, 1.25, 1.85))
                        if pujas and al_w >= 1.25:
                            pj_m = pujas.pop(0)
                            mid_items.append((pj_m, al_w, 1.22, max(2.2, al_w + 0.1)))
                        elif al_w >= 1.95:
                            fm_m = P(T.FAMILY, al_w * dc, name="Family lounge", filler=True, scale=self.min_scale)
                            mid_items.append((fm_m, al_w, 1.85, max(2.6, al_w + 0.2)))
                        elif al_w >= 1.22:
                            st_m = P(T.STORE, al_w * dc, name="Store", filler=True, scale=self.min_scale)
                            mid_items.append((st_m, al_w, 1.20, max(1.9, al_w + 0.1)))
                        else:
                            mid_items[-1] = (P(T.CORRIDOR, rem_mid * dc, name="Stair hall", scale=self.min_scale), rem_mid, 1.25, 1.88)
                    else:
                        mid_items.append((P(T.CORRIDOR, rem_mid * dc, name="Stair hall", scale=self.min_scale), rem_mid, 1.25, 1.88))
                if multi and courts:
                    return None
                if not self._tile_h(mid_items, 0.0, v1, priv_w, v2, placed):
                    return None

                # Front Private [0, priv_w] x [v2, v3]
                fp_items: list[tuple] = []
                if garages:
                    gp = garages.pop(0)
                    mn_g = _min_w_for(gp, df)
                    fp_items.append((gp, max(mn_g, gp.area / df), mn_g, MAX_W[T.GARAGE]))
                if foyers:
                    fy = foyers.pop(0)
                    if pujas and df >= 2.95:
                        pj = pujas.pop(0)
                        fy.fixed_d = max(1.55, df * 0.55)
                        fp_items.append(([fy, pj], max(1.85, fy.min_s), max(HARD_MIN_W[T.FOYER], HARD_MIN_W[T.PUJA]), 2.6))
                    else:
                        fp_items.append((fy, max(HARD_MIN_W[T.FOYER], 1.8), HARD_MIN_W[T.FOYER], 2.5))
                if not fp_items and beds and len(beds) >= 2:
                    fb = beds.pop(-1)
                    mn_fb = _min_w_for(fb, df)
                    fp_items.append((fb, max(mn_fb, fb.area / df), mn_fb, MAX_W[T.BEDROOM]))
                elif not fp_items and others:
                    op = others.pop(0)
                    mn_o = _min_w_for(op, df)
                    fp_items.append((op, max(mn_o, op.area / df), mn_o, MAX_W.get(op.type, 4.6)))
                if not fp_items:
                    fp_items.append((P(T.VERANDAH, priv_w * df, name="Sit-out", filler=True, scale=self.min_scale), priv_w, 1.5, priv_w))
                else:
                    rem_fp = priv_w - sum(x[3] for x in fp_items)
                    if rem_fp >= 1.5:
                        if others and rem_fp >= _min_w_for(others[0], df):
                            op = others.pop(0)
                            mn_o = _min_w_for(op, df)
                            fp_items.insert(0, (op, rem_fp, mn_o, max(MAX_W.get(op.type, 4.4), rem_fp + 0.5)))
                        else:
                            fp_items.insert(0, (P(T.VERANDAH, rem_fp * df, name="Sit-out", filler=True, scale=self.min_scale), rem_fp, 1.45, rem_fp + 0.5))
                if not self._tile_h(fp_items, 0.0, v2, priv_w, v3, placed):
                    return None

                # Rear Private [0, priv_w] x [0, v1]
                rp_items: list[tuple] = []
                for b in beds:
                    sb = suites.get(id(b))
                    if sb is not None:
                        if db >= 3.75:
                            sb_d = max(2.15, min(2.65, db - 1.52, sb.area / 1.95))
                            dr_d = db - sb_d
                            if dr_d >= 1.50:
                                sb.fixed_d = sb_d
                                dr_s = P(T.WARDROBE, 1.95 * dr_d, name="Dressing", filler=True, scale=self.min_scale)
                                dr_s.host = b
                                dr_s.fixed_d = dr_d
                                rp_items.append(([dr_s, sb], 1.95, max(HARD_MIN_W[T.BATHROOM], 1.65), 2.20))
                            else:
                                rp_items.append((sb, max(HARD_MIN_W[T.BATHROOM], min(2.1, sb.area / db)), HARD_MIN_W[T.BATHROOM], 2.20))
                        else:
                            rp_items.append((sb, max(HARD_MIN_W[T.BATHROOM], min(2.1, sb.area / db)), HARD_MIN_W[T.BATHROOM], 2.20))
                    mn_b = _min_w_for(b, db)
                    mx_b_sg = MAX_W[b.type] if b.type is T.MASTER_BEDROOM else max(mn_b + 0.2, min(MAX_W[b.type], (23.5 if self.cover >= 220.0 else 17.5) / max(db, 3.0)))
                    rp_items.append((b, min(mx_b_sg, max(mn_b, b.area / db)), mn_b, mx_b_sg))
                if cb is not None:
                    if db >= 3.75:
                        cb_d = max(2.15, min(2.60, cb.area / 1.90))
                        st_d_cb = db - cb_d
                        if st_d_cb >= 1.25:
                            cb.fixed_d = cb_d
                            st_cb = P(T.STORE, 1.85 * st_d_cb, name="Store", filler=True, scale=self.min_scale)
                            st_cb.fixed_d = st_d_cb
                            rp_items.append(([cb, st_cb], 1.85, HARD_MIN_W[T.BATHROOM], 2.15))
                        else:
                            rp_items.append((cb, max(HARD_MIN_W[T.BATHROOM], cb.area / db), HARD_MIN_W[T.BATHROOM], 2.15))
                    else:
                        rp_items.append((cb, max(HARD_MIN_W[T.BATHROOM], cb.area / db), HARD_MIN_W[T.BATHROOM], 2.15))
                for ex in others + wets + pujas + livings + dinings + kitchens + utils + courts:
                    mn_e = _min_w_for(ex, db)
                    rp_items.append((ex, max(mn_e, ex.area / db), mn_e, MAX_W.get(ex.type, 4.5)))
                if not rp_items:
                    rp_items.append((P(T.FAMILY, priv_w * db, name="Family lounge", filler=True, scale=self.min_scale), priv_w, 2.2, priv_w))
                else:
                    rem_rp = priv_w - sum(x[3] for x in rp_items)
                    if rem_rp >= 1.25:
                        if (db / rem_rp > 2.75 or rem_rp < 1.5) and not (self.cover >= 400.0 and self.lawn_share <= 0.01 and rem_rp >= 1.8):
                            rp_items.insert(0, (P(T.VERANDAH, rem_rp * db, name="Garden verandah", filler=True, scale=self.min_scale), rem_rp, 1.25, rem_rp + 0.5))
                        else:
                            rp_items.insert(0, (P(T.FAMILY, rem_rp * db, name="Family lounge", filler=True, scale=self.min_scale), rem_rp, 1.5, rem_rp + 0.5))
                if not self._tile_h(rp_items, 0.0, 0.0, priv_w, v1, placed):
                    return None

                below_no_wet = [(a0, b0, a1, b1) for (p, a0, b0, a1, b1) in placed if p.type in (set(UNDER) | {T.UTILITY})]
                below_courtyards = [(a0, b0, a1, b1) for (p, a0, b0, a1, b1) in placed if p.type is T.COURTYARD]
            else:
                vest_w = min(2.0, max(1.4, priv_w - st_w))
                ok = self._build_upper_bands(
                    li, ps, suites, Wh, df, dc, db, v1, v2, v3,
                    st_w, vest_w, narrow_upper, below_no_wet, cfg, placed,
                    below_courtyards=below_courtyards,
                )
                if not ok:
                    return None

            if cfg.flip_u:
                placed = [(p, Wh - a1, b0, Wh - a0, b1) for (p, a0, b0, a1, b1) in placed]
            placed = [(p, u_off + a0, v_off + b0, u_off + a1, v_off + b1) for (p, a0, b0, a1, b1) in placed]
            floors_out.append(placed)

        return floors_out, (u_off, v_off, u_off + Wh, v_off + Dh)

    # ------------------------------------------------------------ compact_2band --

    def _build_compact_2band(
        self,
        lv: list[list[P]],
        Wh: float,
        Dh: float,
        cfg: ArchConfig,
    ) -> tuple[list[list], tuple[float, float, float, float]] | None:
        """2-band Urban Duplex & Wide-Shallow Villa (`D < 10.6` or `W < 8.0`).

        Supports `20x30`, `25x35`, `25x40`, `30x40`, `50x35`, and East/West shallow villas
        (with rotated stair option when `Dh < 6.75`), ZERO hotel corridors, and 100% stacked stair!
        """
        multi = len(lv) > 1 and self.stair_on
        if Wh < 4.4 or Dh < 4.20 or len(lv) > 4:
            return None
        tight = self.compact_stair or Wh < 7.6 or Dh < 7.6
        if multi and cfg.stair_rot:
            if Wh < 5.4:
                return None
            # ALWAYS honour self.compact_stair for staircase clear dimensions so non-compact
            # plots NEVER draw a 2.0x3.5 m stair when 2.3x3.8 m is required, AND never shrink
            # rotated stair length along wide frontages (Wh >= 7.2 m)!
            st_w = (
                (self.st_rot_w if Wh >= 7.2 else 3.52 if Wh >= 6.8 else 3.25 if Wh >= 6.2 else 3.10)
                if self.compact_stair
                else self.st_rot_w
            )
            st_d = (
                (1.85 if Dh < 5.0 else 1.95 if Dh < 5.6 else 2.00)
                if self.compact_stair
                else self.st_rot_d
            )
            if Dh >= 6.95:
                df = max(3.62, min(Dh - 3.32, Dh * 0.51))
                db = Dh - df
            elif Dh >= 6.64:
                df = 3.62
                db = Dh - df
            elif Dh < 5.0:
                db = max(st_d, min(Dh - 2.15, Dh * 0.49))
                df = Dh - db
            elif Dh < 5.6:
                db = max(st_d, min(Dh - 2.42, Dh * 0.49))
                df = Dh - db
            else:
                db = max(st_d, min(Dh - 2.80, Dh * 0.49))
                df = Dh - db
            min_band = 2.05 if Dh < 5.0 else (2.40 if Dh < 5.6 else 2.75)
            if df < min_band or db < min_band:
                return None
            if st_w * db > MAX_STAIR_AREA - 0.05 and Dh >= 6.4:
                return None
        else:
            st_w = (2.00 if self.compact_stair else 2.32) if multi else 0.0
            st_d = (3.52 if (self.compact_stair and Dh < 6.85) else 3.82) if multi else 3.1
            if multi and Dh < st_d + 2.45:
                return None
            if Dh >= 7.45:
                df = max(3.62, min(Dh - st_d, Dh * 0.51))
                db = Dh - df
            else:
                db = max(st_d, min(Dh - (2.50 if Dh < 6.85 else 2.95), Dh * 0.50))
                df = Dh - db
            if df < (2.45 if Dh < 6.85 else 2.85) or db < (2.65 if Dh < 6.85 else 3.0):
                return None

        u_off, v_off = self._anchor_box(Wh, Dh, 0.15, 1.5)
        narrow_upper = self.W <= 6.2

        floors_out: list[list] = []
        below_no_wet: list[tuple[float, float, float, float]] = []
        below_courtyards: list[tuple[float, float, float, float]] = []
        no_wet_types = set(UNDER) | {T.UTILITY}

        for li, raw_ps in enumerate(lv):
            ps = list(raw_ps)
            suites = _pair_suites(ps)
            used: set[int] = set(id(b) for b in suites.values())

            def take(pred):
                got = [p for p in ps if id(p) not in used and pred(p)]
                for p in got:
                    used.add(id(p))
                return got

            placed: list = []
            if li == 0:
                livings = take(lambda p: p.type in (T.LIVING, T.DRAWING))
                dinings = take(lambda p: p.type is T.DINING)
                kitchens = take(lambda p: p.type is T.KITCHEN)
                wets = take(lambda p: p.type in WET)
                utils = take(lambda p: p.type in SERVICE)
                pujas = take(lambda p: p.type is T.PUJA)
                foyers = take(lambda p: p.type is T.FOYER)
                beds = take(lambda p: p.type in BEDS)
                others = take(lambda p: True)
                if not livings or not kitchens:
                    return None
                # Front Band [db, Dh]:
                # On single-storey wide shallow plots with 3+ bedrooms (e.g. 40x60 W G+0 3BHK),
                # place 1 bedroom (+ suite bath on outer left flank) on the left of Living,
                # then Living | Dining | Puja so Dining sits directly above Rear Kitchen+Utility!
                f_items: list[tuple] = []
                g0_3b_split = (not multi and len(beds) >= 3 and Wh >= 13.5)
                if g0_3b_split:
                    fb0 = beds.pop(-1)
                    mn_fb = _min_w_for(fb0, df, compact=tight)
                    fb0_bath = suites.get(id(fb0))
                    if fb0_bath is not None:
                        f_items.append((fb0_bath, max(HARD_MIN_W[T.BATHROOM], fb0_bath.area / df), HARD_MIN_W[T.BATHROOM], 2.1))
                    f_items.append((fb0, max(mn_fb, fb0.area / df), mn_fb, MAX_W[fb0.type]))
                # East/South Vastu option on compact_2band: place Kitchen (+ Utility) in Front-SE corner
                # directly beside Dining, with Foyer+Puja+Living in Front-NE and Master in Rear-SW!
                front_kit_2b = False
                if cfg.kitchen_front and kitchens and not g0_3b_split and Wh >= 8.2:
                    front_kit_2b = True
                if foyers and Wh >= 7.8 and not g0_3b_split:
                    fy = foyers.pop(0)
                    if pujas and df >= 2.95:
                        pj = pujas.pop(0)
                        fy.fixed_d = max(1.55, df * 0.54)
                        fy_item = ([fy, pj], max(HARD_MIN_W[T.FOYER], 1.75), HARD_MIN_W[T.FOYER], 2.3)
                    else:
                        fy_item = (fy, max(HARD_MIN_W[T.FOYER], 1.7), HARD_MIN_W[T.FOYER], 2.3)
                    if not cfg.puja_right or front_kit_2b:
                        f_items.append(fy_item)
                elif pujas and not g0_3b_split and not cfg.puja_right:
                    pj = pujas.pop(0)
                    mn_p = max(HARD_MIN_W[T.PUJA], df / 2.6)
                    f_items.append((pj, max(mn_p, pj.area / df), mn_p, 2.2))
                liv = livings.pop(0)
                mn_l = _min_w_for(liv, df, compact=tight)
                mx_l = max(mn_l + 0.2, min(MAX_W[T.LIVING] + 0.8, df * 2.05))
                f_items.append((liv, min(mx_l, _nat_w_for(liv, df, compact=tight)), mn_l, mx_l))
                if cfg.puja_right and not front_kit_2b and 'fy_item' in locals():
                    # Place Foyer IMMEDIATELY after Living (BEFORE Dining!) so Foyer always opens into Living!
                    f_items.append(fy_item)
                if dinings:
                    dn = dinings.pop(0)
                    mn_d = _min_w_for(dn, df, compact=tight)
                    mx_d = max(mn_d + 0.12, min(MAX_W[T.DINING] + 0.4, df * 1.85, 18.0 / max(df, 2.7), (liv.area * 0.82) / max(df, 2.7)))
                    f_items.append((dn, min(mx_d, _nat_w_for(dn, df, compact=tight)), mn_d, mx_d))
                if front_kit_2b:
                    kit_f2 = kitchens.pop(0)
                    mn_kf2 = _min_w_for(kit_f2, df, compact=tight)
                    mx_kf2 = max(mn_kf2 + 0.12, min(MAX_W[T.KITCHEN], df * 2.0, 12.8 / max(df, 2.4)))
                    f_items.append((kit_f2, min(mx_kf2, max(mn_kf2, kit_f2.area / df)), mn_kf2, mx_kf2))
                    if utils:
                        ut_f2 = utils.pop(0)
                        mn_uf2 = max(HARD_MIN_W[T.UTILITY], df / 2.65)
                        f_items.append((ut_f2, min(1.95, max(mn_uf2, ut_f2.area / df)), mn_uf2, max(2.0, mn_uf2 + 0.12)))
                if pujas:
                    pj = pujas.pop(0)
                    mn_p = max(HARD_MIN_W[T.PUJA], df / 2.6)
                    f_items.append((pj, max(mn_p, pj.area / df), mn_p, 2.2))
                for ex_f in livings:
                    mn_ex = _min_w_for(ex_f, df, compact=tight)
                    f_items.append((ex_f, max(mn_ex, ex_f.area / df), mn_ex, MAX_W.get(ex_f.type, 5.4)))
                rem_f = Wh - sum(x[3] for x in f_items)
                if rem_f >= 2.8:
                    if others and rem_f >= _min_w_for(others[0], df, compact=tight):
                        op = others.pop(0)
                        mn_o = _min_w_for(op, df, compact=tight)
                        f_items.append((op, rem_f, mn_o, max(rem_f + 0.4, MAX_W.get(op.type, 5.0))))
                    else:
                        dr_f = P(T.DRAWING, min(rem_f, 5.4) * df, name="Drawing", filler=True, scale=self.min_scale)
                        f_items.append((dr_f, min(rem_f, 5.4), 2.8, max(5.6, rem_f + 0.4)))
                elif rem_f >= 1.25:
                    sit_f = P(T.VERANDAH, rem_f * df, name="Sit-out", filler=True, scale=self.min_scale)
                    f_items.insert(0, (sit_f, rem_f, 1.22, max(2.2, rem_f + 0.4)))
                elif rem_f > 0.05 and Wh - sum(x[2] for x in f_items) >= 1.22:
                    # Add a compact Sit-out so Living NEVER stretches past 2.05:1 on wide-shallow plots!
                    sit_f = P(T.VERANDAH, max(1.25, rem_f) * df, name="Sit-out", filler=True, scale=self.min_scale)
                    f_items.insert(0, (sit_f, max(1.25, rem_f), 1.22, max(2.2, rem_f + 0.5)))
                if not self._tile_h(f_items, 0.0, db, Wh, Dh, placed):
                    return None

                # Rear Band [0, db]: [Stair] | [Corridor (+Bath)] | [Ground Bed?] | [Kitchen (+Utility)]
                r_items: list[tuple] = []
                if st_w > 0:
                    r_items.append((P(T.STAIRCASE, st_w * db, name="Staircase", scale=self.min_scale), st_w, st_w, st_w))
                cb = wets.pop(0) if wets else None
                kit = kitchens.pop(0) if kitchens else None
                mn_k = _min_w_for(kit, db, compact=tight) if kit is not None else 0.0
                beds_min = sum(_min_w_for(b, db, compact=tight) for b in beds)
                if cb is not None:
                    # Vertically stacking [Corridor (1.22m), Bath (>=2.12m)] needs db >= 3.35 m so
                    # Bathroom ALWAYS hits its 1.5 x 2.1 m furnishable minimum!
                    # On shallow plots (e.g. 25x35 E, 30x50 W where db ~ 2.55-3.15 m and Wh >= 9 m),
                    # lay [Stair | Corridor | Common Bath | Kitchen] cleanly side-by-side!
                    if db < 2.82 and Wh - st_w - mn_k - beds_min >= 1.25 + HARD_MIN_W[T.BATHROOM]:
                        r_items.append((P(T.CORRIDOR, 1.35 * db, name="Stair hall", scale=self.min_scale), 1.35, 1.22, 1.85))
                        r_items.append((cb, max(HARD_MIN_W[T.BATHROOM], cb.area / db), HARD_MIN_W[T.BATHROOM], 2.20))
                    elif not beds and db >= 2.82 and (db >= 3.25 or Wh - st_w - mn_k < 1.25 + HARD_MIN_W[T.BATHROOM]):
                        # Stack Corridor (top, meeting Living & Dining & Kitchen & Stair) over Common Bath
                        # so Bath NEVER sits between Corridor and Kitchen, while keeping Corridor ~1.9 m²!
                        vw = 1.56
                        vp = P(T.CORRIDOR, vw * 1.25, name="Stair hall", scale=self.min_scale)
                        vp.fixed_d = max(1.22, db - max(1.65, min(2.25, cb.area / vw)))
                        r_items.append(([vp, cb], vw, HARD_MIN_W[T.BATHROOM], 1.85))
                    elif beds and Wh - st_w - mn_k - beds_min >= 1.25 + HARD_MIN_W[T.BATHROOM]:
                        # Put Corridor right after Stair, then Bath (capped <= 5.95 m² so never 9 m²!), Bed, Kitchen!
                        r_items.append((P(T.CORRIDOR, 1.35 * db, name="Stair hall", scale=self.min_scale), 1.35, 1.22, 1.75))
                        mx_cb2 = max(HARD_MIN_W[T.BATHROOM] + 0.05, min(2.15, 5.95 / max(db, 2.8)))
                        r_items.append((cb, min(mx_cb2, max(HARD_MIN_W[T.BATHROOM], cb.area / db)), HARD_MIN_W[T.BATHROOM], mx_cb2))
                    elif db >= 2.82:
                        vw = max(HARD_MIN_W[T.BATHROOM], 1.55)
                        vp = P(T.CORRIDOR, vw * 1.25, name="Stair hall", scale=self.min_scale)
                        vp.fixed_d = max(1.22, db - max(1.65, min(2.1, cb.area / vw)))
                        r_items.append(([vp, cb], vw, HARD_MIN_W[T.BATHROOM], 1.85))
                    else:
                        r_items.append((P(T.CORRIDOR, 1.30 * db, name="Stair hall", scale=self.min_scale), 1.30, 1.20, 1.75))
                        r_items.append((cb, max(HARD_MIN_W[T.BATHROOM], cb.area / db), HARD_MIN_W[T.BATHROOM], 2.15))
                elif multi or beds or utils:
                    if not beds and db >= 2.85:
                        vw = 1.50
                        vp = P(T.CORRIDOR, vw * 1.22, name="Stair hall", scale=self.min_scale)
                        vp.fixed_d = 1.22
                        st_c = P(T.STORE, vw * (db - 1.22), name="Store", filler=True, scale=self.min_scale)
                        r_items.append(([vp, st_c], vw, 1.25, 1.75))
                    else:
                        r_items.append((P(T.CORRIDOR, 1.35 * db, name="Stair hall", scale=self.min_scale), 1.35, 1.20, 1.70))

                for idx_b0, b in enumerate(beds):
                    mn_b = _min_w_for(b, db, compact=tight)
                    sb = suites.get(id(b))
                    if g0_3b_split and idx_b0 == 0:
                        # Put first Rear bedroom (Master + outer Suite Bath) BEFORE Corridor so
                        # Corridor sits directly behind Living (never behind the front Bed/Bath)!
                        ins = []
                        if sb is not None:
                            ins.append((sb, max(HARD_MIN_W[T.BATHROOM], sb.area / db), HARD_MIN_W[T.BATHROOM], 2.1))
                        ins.append((b, max(mn_b, b.area / db), mn_b, MAX_W[b.type]))
                        r_items = ins + r_items
                    else:
                        r_items.append((b, max(mn_b, b.area / db), mn_b, MAX_W[b.type]))
                        if sb is not None:
                            if db >= 3.85:
                                sb_d2 = max(2.15, min(2.55, db - 1.52, sb.area / 1.80))
                                dr_d2 = db - sb_d2
                                if dr_d2 >= 1.50:
                                    sb.fixed_d = sb_d2
                                    dr_b2 = P(T.WARDROBE, 1.80 * dr_d2, name="Dressing", filler=True, scale=self.min_scale)
                                    dr_b2.host = b
                                    dr_b2.fixed_d = dr_d2
                                    r_items.append(([dr_b2, sb], 1.80, HARD_MIN_W[T.BATHROOM], 2.10))
                                else:
                                    r_items.append((sb, max(HARD_MIN_W[T.BATHROOM], sb.area / db), HARD_MIN_W[T.BATHROOM], 2.1))
                            else:
                                r_items.append((sb, max(HARD_MIN_W[T.BATHROOM], sb.area / db), HARD_MIN_W[T.BATHROOM], 2.1))
                for ex in others + wets:
                    # Never trap an open-to-sky Courtyard underneath Level 1 enclosed bedrooms in compact_2band!
                    if multi and ex.type is T.COURTYARD:
                        ex.type = T.VERANDAH
                        if "Courtyard" in (ex.name or ""):
                            ex.name = "Garden Verandah"
                    mn_e = _min_w_for(ex, db, compact=tight)
                    r_items.append((ex, max(mn_e, ex.area / db), mn_e, MAX_W.get(ex.type, 4.2)))

                kit_area_cap = 12.6 if self.beds <= 3 else 14.8
                ut_area_cap = 4.65 if self.beds <= 3 else 6.4
                if kit is not None and utils:
                    ut = utils.pop(0)
                    if db >= 3.45:
                        ut.fixed_d = max(1.24, min(1.38, ut_area_cap / max(mn_k, 2.8)))
                        kd = db - ut.fixed_d
                        mn_ku = max(_min_w_for(kit, kd), HARD_MIN_W[T.UTILITY])
                        mx_ku = max(mn_ku + 0.12, min(MAX_W[T.KITCHEN], ut.fixed_d * 2.55, kd * 2.10, ut_area_cap / ut.fixed_d, kit_area_cap / max(kd, 2.0)))
                        r_items.append(([kit, ut], min(mx_ku, max(mn_ku, kit.area / max(kd, 2.0))), mn_ku, mx_ku))
                    else:
                        mn_u = max(HARD_MIN_W[T.UTILITY], db / 2.65)
                        mx_u = max(mn_u + 0.08, min(2.05, ut_area_cap / max(db, 2.2)))
                        mx_k_u = max(mn_k + 0.12, min(MAX_W[T.KITCHEN], db * 2.10, kit_area_cap / max(db, 2.3)))
                        r_items.append((ut, min(mx_u, max(mn_u, ut.area / db)), mn_u, mx_u))
                        r_items.append((kit, min(mx_k_u, max(mn_k, kit.area / db)), mn_k, mx_k_u))
                elif kit is not None:
                    # Cap Kitchen at ~12.6 m² in compact_2band so it never dwarfs bedrooms or triggers over_cap!
                    mx_k = max(mn_k + 0.12, min(MAX_W[T.KITCHEN], db * 2.10, kit_area_cap / max(db, 2.3)))
                    r_items.append((kit, min(mx_k, max(mn_k, kit.area / db)), mn_k, mx_k))
                for ex in utils + dinings + kitchens:
                    mn_e = _min_w_for(ex, db, compact=tight)
                    r_items.append((ex, max(mn_e, ex.area / db), mn_e, MAX_W.get(ex.type, 3.6)))
                rem_r0 = Wh - sum(x[3] for x in r_items)
                if rem_r0 >= 2.4:
                    fm0 = P(T.FAMILY, rem_r0 * db, name="Family lounge", filler=True, scale=self.min_scale)
                    # Insert after Stair+Corridor (index <= 2) so Kitchen stays on Right exterior!
                    r_items.insert(min(2, len(r_items) - 1), (fm0, rem_r0, 2.2, max(5.2, rem_r0 + 0.4)))
                elif rem_r0 >= 1.30:
                    # Put a tidy Utility/Store directly beside Kitchen (capped <= 5 m² so never over_cap!).
                    has_ut_r = any(
                        (isinstance(x[0], P) and x[0].type is T.UTILITY)
                        or (isinstance(x[0], list) and any(p_.type is T.UTILITY for p_ in x[0]))
                        for x in r_items
                    )
                    if not has_ut_r and rem_r0 * db <= ut_area_cap + 0.3:
                        ut_f = P(T.UTILITY, rem_r0 * db, name="Utility", filler=True, scale=self.min_scale)
                        r_items.append((ut_f, rem_r0, 1.25, max(2.1, rem_r0 + 0.25)))
                    else:
                        st_f = P(T.STORE, rem_r0 * db, name="Store", filler=True, scale=self.min_scale)
                        r_items.insert(min(2, len(r_items) - 1), (st_f, rem_r0, 1.22, max(2.2, rem_r0 + 0.25)))
                elif rem_r0 > 0.02 and r_items:
                    # NEVER stretch Kitchen, Bath, Staircase, or Stair hall/Lobby past their cap!
                    stretch_idx = next(
                        (ii for ii in range(len(r_items) - 1, -1, -1)
                         if (r_items[ii][0][0].type if isinstance(r_items[ii][0], list) else r_items[ii][0].type)
                         not in (T.KITCHEN, T.UTILITY, T.STAIRCASE, T.BATHROOM, T.CORRIDOR, T.LOBBY)),
                        None,
                    )
                    if stretch_idx is not None:
                        rp0_, rn0_, rmn0_, rmx0_ = r_items[stretch_idx]
                        r_items[stretch_idx] = (rp0_, rn0_, rmn0_, rmx0_ + rem_r0 + 0.05)
                    elif Wh - sum(x[2] for x in r_items) >= 1.22:
                        st_r0 = P(T.STORE, max(1.22, rem_r0) * db, name="Store", filler=True, scale=self.min_scale)
                        r_items.insert(min(2, len(r_items) - 1), (st_r0, max(1.22, rem_r0), 1.20, max(2.1, rem_r0 + 0.2)))
                    else:
                        rp0_, rn0_, rmn0_, rmx0_ = r_items[-1]
                        r_items[-1] = (rp0_, rn0_, rmn0_, rmx0_ + rem_r0 + 0.05)
                if r_items and not self._tile_h(r_items, 0.0, 0.0, Wh, db, placed):
                    return None
                below_no_wet = [
                    (a0, b0, a1, b1)
                    for (p, a0, b0, a1, b1) in placed
                    if p.type in no_wet_types
                ]
            else:
                beds = take(lambda p: p.type in BEDS)
                beds.sort(key=lambda p: (p.type is not T.MASTER_BEDROOM, -p.area))
                wets = take(lambda p: p.type in WET)
                others = take(lambda p: True)
                if not beds:
                    return None

                def wet_clash(a0: float, b0: float, a1: float, b1: float) -> float:
                    area = max((a1 - a0) * (b1 - b0), 0.1)
                    ov = sum(
                        max(0.0, min(a1, u1_) - max(a0, u0_)) * max(0.0, min(b1, v1_) - max(b0, v0_))
                        for (u0_, v0_, u1_, v1_) in below_no_wet
                    )
                    return ov / area

                front_b = [beds.pop(0)]
                if len(beds) >= 2 and Wh >= 5.8:
                    front_b.append(beds.pop(0))
                rear_b = list(beds)
                if len(front_b) == 1 and len(rear_b) == 1 and not cfg.master_front and db >= df - 0.15:
                    # Only place Master on Rear when Rear is at least as deep as Front (keeps Master >= 3.3m)!
                    front_b, rear_b = [rear_b[0]], [front_b[0]]

                lob_u1_est = st_w + (2.30 if len(beds) + len(front_b) >= 3 else 1.85)
                if len(front_b) == 2 and suites.get(id(front_b[0])) is not None:
                    # Put unattached Bed 2 first on Left (overlapping Lobby [st_w..lob_u1]), and
                    # Master + Master Bath on Right (Master overlaps Lobby!) so ZERO Bedroom passes through Bedroom!
                    front_b = [front_b[1], front_b[0]]

                # Front Band [db, Dh]: try both suite-bath orientations so Bathrooms never sit over L0 Dining/Puja!
                best_ftp = None
                best_fwc = None
                # When 2 bedrooms share Front and one is Master with an attached bath, compute a fair
                # width cap for the non-master sibling so Master Bedroom is ALWAYS strictly larger!
                front_bath_est = sum(1.62 for fb in front_b if suites.get(id(fb)) is not None)
                sib_cap_w = max(2.60, (Wh - front_bath_est - 0.50) * 0.45) if len(front_b) == 2 else Wh
                for flip_f_sb in ((False, True) if any(suites.get(id(fb)) is not None for fb in front_b) else (False,)):
                    f_items = []
                    for idx_f, fb in enumerate(front_b):
                        fb_bath = suites.get(id(fb))
                        mn_f = _min_w_for(fb, df, compact=tight)
                        # Ensure the left front bedroom always reaches >= 1.02 m past st_w
                        # so it meets Lobby cleanly and NEVER enters from Staircase!
                        if idx_f == 0 and st_w > 0 and fb_bath is None and Wh >= st_w + 2.5:
                            mn_f = max(mn_f, min(st_w + 1.02, Wh * (0.45 if len(front_b) >= 2 else 0.70)))
                        is_mas = fb.type is T.MASTER_BEDROOM
                        boost = 1.42 if is_mas else 1.0
                        cap_a_f = (23.0 if is_mas else 17.5) if self.cover >= 115.0 else (18.5 if is_mas else 13.5)
                        mx_f = max(mn_f + 0.20, min(MAX_W[fb.type] + (0.6 if is_mas else 0.0), df * (1.72 if is_mas else 1.62), cap_a_f / max(df, 2.7)))
                        if len(front_b) == 2 and not is_mas:
                            mx_f = max(mn_f + 0.04, min(mx_f, sib_cap_w))
                        if len(front_b) == 1 and fb_bath is None and (Wh / df > 1.64 or (not is_mas and Wh - mx_f >= 1.25)):
                            mx_f = min(mx_f, max(mn_f + 0.1, Wh - 1.32))
                        if len(front_b) == 1 and fb_bath is None and st_w > 0 and Wh >= 8.0 and df < 3.0:
                            mx_f = min(mx_f, max(mn_f + 0.05, st_w + (1.12 if Wh < 11.2 else 1.35)))
                        if len(front_b) >= 2 and idx_f == 0 and fb_bath is None and st_w > 0:
                            mx_f = min(mx_f, max(mn_f + 0.12, st_w + 1.30))
                        f_entry = (fb, min(mx_f, max(mn_f, fb.area * boost / df)), mn_f, mx_f)
                        if fb_bath is not None:
                            if df >= 3.65:
                                sb_d = max(2.10, min(2.60, df - 1.52, fb_bath.area / 1.85))
                                dr_d = df - sb_d
                                if dr_d >= 1.50:
                                    fb_bath.fixed_d = sb_d
                                    dr_c = P(T.WARDROBE, 1.85 * dr_d, name="Dressing", filler=True, scale=self.min_scale)
                                    dr_c.host = fb
                                    dr_c.fixed_d = dr_d
                                    b_entry = ([fb_bath, dr_c], 1.85, HARD_MIN_W[T.BATHROOM], 2.10)
                                else:
                                    b_entry = (fb_bath, max(HARD_MIN_W[T.BATHROOM], fb_bath.area / df), HARD_MIN_W[T.BATHROOM], 2.00)
                            else:
                                b_entry = (fb_bath, max(HARD_MIN_W[T.BATHROOM], fb_bath.area / df), HARD_MIN_W[T.BATHROOM], 2.05)
                            # Keep attached baths on the outer edges on tight plots; on wide-shallow
                            # plates (Wh >= 10.5, e.g. 50x35 N wide) allow flip_f_sb so MasterBath
                            # avoids sitting over L0 Dining!
                            bath_left_f = ((idx_f == 0) ^ flip_f_sb) if (len(front_b) < 2 or Wh >= 10.5) else (idx_f == 0)
                            if bath_left_f:
                                f_items.extend([b_entry, f_entry])
                            else:
                                f_items.extend([f_entry, b_entry])
                        else:
                            f_items.append(f_entry)
                    # Place any client-requested upstairs Balcony directly beside a Front bedroom!
                    for bal_ex in [ex for ex in others if ex.type is T.BALCONY]:
                        if Wh - sum(x[2] for x in f_items) >= 1.25:
                            f_items.append((bal_ex, max(1.30, min(2.4, bal_ex.area / df)), 1.22, 2.8))
                    rem_f1 = Wh - sum(x[3] for x in f_items)
                    if rem_f1 >= 1.22:
                        # Fill remaining Front width cleanly — NEVER stretch Upper lounge past 1.85:1 or 21.5 m²,
                        # AND ensure Upper lounge always clears `st_w + 1.15` so it meets Lobby cleanly!
                        ul_cap_f = min(5.2, df * 1.85, 21.5 / max(df, 2.5))
                        if rem_f1 >= 2.4 and len(front_b) == 1 and st_w > 0 and rem_f1 >= st_w + 1.15:
                            ul_min_reach = st_w + 1.15
                            ul_hi = max(ul_cap_f, ul_min_reach + 0.15)
                            if rem_f1 > ul_hi + 1.25:
                                ul_w0 = max(ul_min_reach, min(ul_hi, rem_f1 * 0.58))
                                rem_f1_b = rem_f1 - ul_w0
                                ul_f = P(T.FAMILY, ul_w0 * df, name="Upper lounge", filler=True, scale=self.min_scale)
                                if rem_f1_b >= 2.6:
                                    fl_f2 = P(T.FAMILY, rem_f1_b * df, name="Family lounge", filler=True, scale=self.min_scale)
                                    f_items.insert(0, (fl_f2, rem_f1_b, 2.2, max(ul_hi, rem_f1_b + 0.3)))
                                else:
                                    tr_f2 = P(T.TERRACE, rem_f1_b * df, name="Terrace", filler=True, scale=self.min_scale)
                                    f_items.append((tr_f2, rem_f1_b, 1.22, max(3.2, rem_f1_b + 0.3)))
                                f_items.insert(0, (ul_f, ul_w0, ul_min_reach, max(ul_hi, ul_w0 + 0.2)))
                            else:
                                ul_w0 = max(ul_min_reach, min(rem_f1, ul_hi))
                                ul_f = P(T.FAMILY, ul_w0 * df, name="Upper lounge", filler=True, scale=self.min_scale)
                                f_items.insert(0, (ul_f, ul_w0, ul_min_reach, max(ul_hi, rem_f1 + 0.2)))
                                if rem_f1 - ul_w0 >= 1.22:
                                    tr_f2 = P(T.TERRACE, (rem_f1 - ul_w0) * df, name="Terrace", filler=True, scale=self.min_scale)
                                    f_items.append((tr_f2, rem_f1 - ul_w0, 1.22, max(3.6, rem_f1 - ul_w0 + 0.3)))
                        elif rem_f1 >= 2.4:
                            ul_w0 = min(rem_f1, ul_cap_f)
                            ul_f = P(T.FAMILY, ul_w0 * df, name="Upper lounge", filler=True, scale=self.min_scale)
                            f_items.append((ul_f, ul_w0, 2.1, max(ul_cap_f, ul_w0 + 0.2)))
                            if rem_f1 - ul_w0 >= 1.22:
                                tr_f2 = P(T.TERRACE, (rem_f1 - ul_w0) * df, name="Terrace", filler=True, scale=self.min_scale)
                                f_items.append((tr_f2, rem_f1 - ul_w0, 1.22, max(4.2, rem_f1 - ul_w0 + 0.3)))
                        else:
                            bal_f = P(T.TERRACE, min(rem_f1, 2.8) * df, name="Terrace", filler=True, scale=self.min_scale)
                            f_items.append((bal_f, min(rem_f1, 2.8), 1.20, max(3.2, rem_f1 + 0.3)))
                    elif rem_f1 > 0.02:
                        # Never wedge Terrace between a Bedroom and its Suite Bath; stretch the Bedroom or append!
                        if f_items and not isinstance(f_items[-1][0], list) and f_items[-1][0].type in WET:
                            if len(f_items) >= 2 and not isinstance(f_items[-2][0], list) and f_items[-2][0].type in BEDS:
                                fp_, fn_, fmn_, fmx_ = f_items[-2]
                                f_items[-2] = (fp_, fn_, fmn_, fmx_ + rem_f1 + 0.05)
                            else:
                                fp_, fn_, fmn_, fmx_ = f_items[-1]
                                f_items[-1] = (fp_, fn_, fmn_, fmx_ + rem_f1 + 0.05)
                        else:
                            fp_, fn_, fmn_, fmx_ = f_items[-1]
                            f_items[-1] = (fp_, fn_, fmn_, fmx_ + rem_f1 + 0.05)
                    ftp: list = []
                    if self._tile_h(f_items, 0.0, db, Wh, Dh, ftp):
                        wcf = sum(wet_clash(a0, b0, a1, b1) for (p, a0, b0, a1, b1) in ftp if p.type in WET)
                        if best_fwc is None or wcf < best_fwc:
                            best_fwc = wcf
                            best_ftp = ftp
                if best_ftp is None:
                    return None
                placed.extend(best_ftp)

                # Rear Band [0, db]: Exact SAME Stair [0, st_w] | Lobby | ...
                r_items = []
                if st_w > 0:
                    r_items.append((P(T.STAIRCASE, st_w * db, name="Staircase", scale=self.min_scale), st_w, st_w, st_w))
                lob_t = T.CORRIDOR if narrow_upper else T.LOBBY
                lob_n = "Corridor" if narrow_upper else "Lobby"
                cb = wets.pop(0) if wets else None

                if rear_b:
                    b2 = rear_b[0]
                    b2_bath = suites.get(id(b2))
                    use_bath = b2_bath or cb
                    mn_b2 = _min_w_for(b2, db, compact=tight)
                    is_m2 = b2.type is T.MASTER_BEDROOM
                    # Ensure Rear non-master Bedroom NEVER exceeds Front Master Bedroom area!
                    front_mas_a = next(
                        ((a1 - a0) * (b1 - b0) for (fp, a0, b0, a1, b1) in best_ftp if fp.type is T.MASTER_BEDROOM),
                        0.0,
                    )
                    cap_a2 = 22.0 if is_m2 else (min(13.8, front_mas_a - 0.55) if front_mas_a >= 10.5 else 13.8)
                    mx_b2 = max(mn_b2 + 0.15, min(MAX_W[b2.type] + (0.8 if is_m2 else 0.0), db * 1.62, cap_a2 / max(db, 2.7)))
                    need_others = sum(_min_w_for(x, db, compact=tight) for x in rear_b[1:])
                    fb0_end_all = next((a1 for (fp, a0, b0, a1, b1) in best_ftp if fp is front_b[0]), st_w + 1.1) if front_b else st_w + 1.1
                    has_front_right = len(best_ftp) >= 2 and best_ftp[-1][0].type is T.FAMILY
                    need_hub_end = (fb0_end_all + 1.04) if (len(front_b) >= 2 or has_front_right) else (st_w + 1.38)
                    need_vw_stack = max(HARD_MIN_W[T.BATHROOM], need_hub_end - st_w)
                    max_vw_stack = Wh - st_w - mn_b2 - need_others
                    can_stack_lob = (
                        use_bath is not None
                        and db >= 2.82
                        and max_vw_stack >= HARD_MIN_W[T.BATHROOM] - 0.02
                        and (
                            (not (len(front_b) >= 2 or has_front_right))
                            or max_vw_stack >= min(need_vw_stack, 2.65) - 0.02
                        )
                        and (need_vw_stack <= 2.65 or Wh - st_w - mn_b2 - need_others < 1.22 + HARD_MIN_W[T.BATHROOM])
                        and (
                            (cb is use_bath and db >= 3.22 and Wh - st_w - need_others >= mn_b2 + HARD_MIN_W[T.BATHROOM])
                            or (Wh - st_w - mn_b2 - need_others < 1.22 + HARD_MIN_W[T.BATHROOM])
                        )
                    )
                    if can_stack_lob:
                        # Lock min_w = vw when 2 front beds need Lobby reach, else allow down to 1.55 m!
                        # Keep max_w tight (<= vw + 0.08) so stacked Common Bath stays over L0 Bath
                        # without cutting Lobby short of the second front bedroom!
                        vw = max(HARD_MIN_W[T.BATHROOM], min(need_vw_stack, max_vw_stack, 2.65))
                        lock_min = vw if (len(front_b) >= 2 or has_front_right) else HARD_MIN_W[T.BATHROOM]
                        lp = P(lob_t, vw * 1.25, name=lob_n, scale=self.min_scale)
                        lp.fixed_d = max(1.22, db - max(1.65, min(2.25, use_bath.area / vw)))
                        r_items.append(([lp, use_bath], vw, lock_min, max(2.25, vw + 0.06)))
                        r_items.append((b2, min(mx_b2, max(mn_b2, b2.area / db)), mn_b2, mx_b2))
                        for bx in rear_b[1:]:
                            bx_bath = suites.get(id(bx))
                            mn_bx = _min_w_for(bx, db, compact=tight)
                            mx_bx = max(mn_bx + 0.15, min(MAX_W[bx.type], db * 1.62, 13.8 / max(db, 2.7)))
                            r_items.append((bx, min(mx_bx, max(mn_bx, bx.area / db)), mn_bx, mx_bx))
                            if bx_bath is not None:
                                r_items.append((bx_bath, max(HARD_MIN_W[T.BATHROOM], bx_bath.area / db), HARD_MIN_W[T.BATHROOM], 2.1))
                    else:
                        # If Front has [Bed0, Master] or [Bed0, Upper lounge] on a wide shallow plot
                        # (25x35 E / 30x50 E), ensure Lobby (+ Upper lounge when span > 2.45 m!) extends
                        # >= 1.06 m past Bed0's seam so EVERY front bedroom opens off the through hub!
                        fb0_end = fb0_end_all
                        need_span = max(1.38, need_hub_end - st_w)
                        baths_w_rem = HARD_MIN_W[T.BATHROOM] if (cb is not None or use_bath is not None) else 0.0
                        avail_hub = Wh - st_w - mn_b2 - need_others - baths_w_rem
                        if (has_front_right or len(front_b) >= 2) and need_span > 2.45 and avail_hub >= 3.45:
                            # Split wide hub into compact [Lobby (1.45 m) | Upper lounge (through-room!)]
                            lob_w = 1.45
                            ul_hub_w = max(2.05, min(need_span - lob_w, avail_hub - lob_w, 4.2))
                            r_items.append((P(lob_t, lob_w * db, name=lob_n, scale=self.min_scale), lob_w, lob_w, 1.85))
                            r_items.append((P(T.FAMILY, ul_hub_w * db, name="Upper lounge", filler=True, scale=self.min_scale), ul_hub_w, ul_hub_w, max(4.4, ul_hub_w + 0.3)))
                            if cb is not None and cb is not use_bath:
                                r_items.append((cb, max(HARD_MIN_W[T.BATHROOM], cb.area / db), HARD_MIN_W[T.BATHROOM], 2.1))
                        else:
                            if (has_front_right or len(front_b) >= 2) and fb0_end > st_w + 0.2:
                                max_lob_ok = min(2.35, avail_hub)
                                lob_w = max(1.38, min(need_span, max_lob_ok)) if max_lob_ok >= 1.30 else 1.38
                                lob_min = lob_w
                            else:
                                lob_w = 1.38 if (Wh < 11.2 or db < 2.8) else max(2.10, min(2.35, lob_u1_est - st_w + 0.35))
                                lob_min = 1.20
                            r_items.append((P(lob_t, lob_w * db, name=lob_n, scale=self.min_scale), lob_w, lob_min, min(2.38, max(2.35, lob_w + 0.08))))
                            if cb is not None and cb is not use_bath:
                                r_items.append((cb, max(HARD_MIN_W[T.BATHROOM], cb.area / db), HARD_MIN_W[T.BATHROOM], 2.1))
                            rem_r = Wh - st_w - lob_w - mn_b2 - need_others - (HARD_MIN_W[T.BATHROOM] if use_bath else 0.0)
                            if rem_r >= 2.8 and len(front_b) >= 2:
                                ul_w = min(4.2, rem_r)
                                r_items.append((P(T.FAMILY, ul_w * db, name="Upper lounge", filler=True, scale=self.min_scale), ul_w, 2.4, 4.6))
                        if cb is use_bath and use_bath is not None and has_front_right:
                            ub_max_w = max(HARD_MIN_W[T.BATHROOM] + 0.05, min(2.05, 6.4 / max(db, 2.5)))
                            r_items.append((use_bath, min(ub_max_w, max(HARD_MIN_W[T.BATHROOM], use_bath.area / db)), HARD_MIN_W[T.BATHROOM], ub_max_w))
                            r_items.append((b2, min(mx_b2, max(mn_b2, b2.area / db)), mn_b2, mx_b2))
                        else:
                            b2_w_est = min(mx_b2, max(_nat_w_for(b2, db, compact=tight), b2.area / db))
                            ub_max_w = max(HARD_MIN_W[T.BATHROOM] + 0.05, min(2.05, 6.4 / max(db, 2.5)))
                            ub_w_est = min(ub_max_w, max(HARD_MIN_W[T.BATHROOM], use_bath.area / db)) if use_bath else 0.0
                            r_items.append((b2, b2_w_est, mn_b2, mx_b2))
                            if use_bath is not None:
                                r_items.append((use_bath, ub_w_est, HARD_MIN_W[T.BATHROOM], ub_max_w))
                        for bx in rear_b[1:]:
                            bx_bath = suites.get(id(bx))
                            mn_bx = _min_w_for(bx, db, compact=tight)
                            mx_bx = max(mn_bx + 0.15, min(MAX_W[bx.type], db * 1.62, 13.8 / max(db, 2.7)))
                            r_items.append((bx, min(mx_bx, max(mn_bx, bx.area / db)), mn_bx, mx_bx))
                            if bx_bath is not None:
                                r_items.append((bx_bath, max(HARD_MIN_W[T.BATHROOM], bx_bath.area / db), HARD_MIN_W[T.BATHROOM], 2.1))
                    # Place any client-requested upstairs Study / Home Office / Family in Rear right after hub!
                    rear_req_others = [ex for ex in others if ex.type not in (T.BALCONY, T.TERRACE)]
                    for ex_o in rear_req_others:
                        mn_eo = _min_w_for(ex_o, db, compact=tight)
                        mx_eo = max(mn_eo + 0.2, min(MAX_W.get(ex_o.type, 4.4), db * 1.75))
                        if Wh - sum(x[2] for x in r_items) >= mn_eo:
                            r_items.insert(min(2, len(r_items)), (ex_o, min(mx_eo, max(mn_eo, ex_o.area / db)), mn_eo, mx_eo))
                    rem_r_end = Wh - sum(x[3] for x in r_items)
                    # Find insertion slot right AFTER the continuous through-hub (Stair + Lobby + Upper lounge)
                    # so we NEVER wedge a Terrace between Lobby and Upper lounge (which caused 30x60 E ga fallback)!
                    hub_end_idx = 0
                    for idx_h, item_h in enumerate(r_items):
                        tp_h = item_h[0][0].type if isinstance(item_h[0], list) else item_h[0].type
                        if tp_h in (T.STAIRCASE, T.LOBBY, T.CORRIDOR, T.FAMILY):
                            hub_end_idx = idx_h + 1
                        else:
                            break
                    ul_cap_r = min(5.4, db * 1.75)
                    if rem_r_end >= 2.4:
                        if rem_r_end > ul_cap_r + 2.2:
                            u1_w = ul_cap_r
                            u2_w = rem_r_end - u1_w
                            ul_r1 = P(T.FAMILY, u1_w * db, name="Upper lounge", filler=True, scale=self.min_scale)
                            ul_r2 = P(T.FAMILY, u2_w * db, name="Family lounge", filler=True, scale=self.min_scale)
                            r_items.insert(hub_end_idx, (ul_r2, u2_w, 2.2, max(ul_cap_r, u2_w + 0.3)))
                            r_items.insert(hub_end_idx, (ul_r1, u1_w, 2.2, max(ul_cap_r, u1_w + 0.3)))
                        else:
                            ul_r = P(T.FAMILY, rem_r_end * db, name="Upper lounge", filler=True, scale=self.min_scale)
                            r_items.insert(hub_end_idx, (ul_r, rem_r_end, 2.2, max(ul_cap_r, rem_r_end + 0.3)))
                    elif rem_r_end >= 1.25:
                        tr_r = P(T.TERRACE, rem_r_end * db, name="Terrace", filler=True, scale=self.min_scale)
                        r_items.insert(hub_end_idx, (tr_r, rem_r_end, 1.22, max(3.6, rem_r_end + 0.3)))
                    elif rem_r_end > 0.02:
                        # NEVER stretch a Bathroom past its cap (caused 10.7 m² baths on 50x35)!
                        last_p = r_items[-1][0]
                        last_is_wet = (not isinstance(last_p, list)) and (last_p.type in WET)
                        last_is_nonmas_bed = (not isinstance(last_p, list)) and (last_p.type in BEDS) and (last_p.type is not T.MASTER_BEDROOM)
                        if last_is_wet and len(r_items) >= 2 and not isinstance(r_items[-2][0], list) and r_items[-2][0].type in BEDS:
                            rp_, rn_, rmn_, rmx_ = r_items[-2]
                            r_items[-2] = (rp_, rn_, rmn_, rmx_ + rem_r_end + 0.05)
                        elif (not can_stack_lob) and last_is_nonmas_bed and front_mas_a >= 10.5 and (r_items[-1][3] + rem_r_end) * db > front_mas_a - 0.15:
                            if Wh - sum(x[2] for x in r_items) >= 1.22:
                                tr_r = P(T.TERRACE, max(1.22, rem_r_end) * db, name="Terrace", filler=True, scale=self.min_scale)
                                r_items.insert(hub_end_idx, (tr_r, max(1.22, rem_r_end), 1.22, max(2.6, rem_r_end + 0.4)))
                            else:
                                rp_, rn_, rmn_, rmx_ = r_items[-1]
                                r_items[-1] = (rp_, rn_, rmn_, rmx_ + rem_r_end + 0.05)
                        else:
                            rp_, rn_, rmn_, rmx_ = r_items[-1]
                            r_items[-1] = (rp_, rn_, rmn_, rmx_ + rem_r_end + 0.05)
                    # If the rear Bath ended up over L0 Kitchen and swapping (b2, use_bath) stacks
                    # cleanly over L0 Bath with zero wet-over-kitchen while b2 still meets Front
                    # Upper lounge / hub, prefer the wet-stacked ordering!
                    rtp_best = None
                    rtp_cands = [r_items]
                    if (
                        rear_b
                        and len(r_items) >= 3
                        and not isinstance(r_items[-1][0], list)
                        and r_items[-1][0].type in WET
                        and not isinstance(r_items[-2][0], list)
                        and r_items[-2][0].type in BEDS
                        and any(fp.type is T.FAMILY for (fp, *_) in best_ftp)
                    ):
                        alt_r = list(r_items[:-2]) + [r_items[-1], r_items[-2]]
                        rtp_cands.append(alt_r)
                    best_rwc = None
                    for rc in rtp_cands:
                        rtp_try: list = []
                        if self._tile_h(rc, 0.0, 0.0, Wh, db, rtp_try):
                            rwc = sum(wet_clash(a0, b0, a1, b1) for (p, a0, b0, a1, b1) in rtp_try if p.type in WET)
                            # Verify every rear bedroom still shares >= 1.02 m with a Front through room or Rear Lobby!
                            hub_spans = [
                                (a0, a1) for (p, a0, b0, a1, b1) in best_ftp if is_through(p.type)
                            ] + [
                                (a0, a1) for (p, a0, b0, a1, b1) in rtp_try if p.type in (T.LOBBY, T.CORRIDOR, T.FAMILY)
                            ]
                            beds_reach_ok = all(
                                any(
                                    (min(a1, s1) - max(a0, s0) >= 1.02)
                                    for (s0, s1) in hub_spans
                                )
                                for (p, a0, b0, a1, b1) in rtp_try if p.type in BEDS
                            )
                            if not beds_reach_ok:
                                rwc += 5.0
                            if best_rwc is None or rwc < best_rwc:
                                best_rwc = rwc
                                rtp_best = rtp_try
                    if rtp_best is None:
                        return None
                    placed.extend(rtp_best)
                    r_items = []
                else:
                    if cb is not None and db >= 2.85:
                        lp = P(lob_t, 1.56 * 1.22, name=lob_n, scale=self.min_scale)
                        lp.fixed_d = max(1.22, db - max(1.65, min(2.25, cb.area / 1.56)))
                        r_items.append(([lp, cb], 1.56, HARD_MIN_W[T.BATHROOM], 1.85))
                    else:
                        if db >= 2.85:
                            lp = P(lob_t, 1.50 * 1.22, name=lob_n, scale=self.min_scale)
                            lp.fixed_d = 1.22
                            wr = P(T.WARDROBE, 1.50 * (db - 1.22), name="Wardrobe", filler=True, scale=self.min_scale)
                            r_items.append(([lp, wr], 1.50, 1.25, 1.75))
                        else:
                            r_items.append((P(lob_t, 1.45 * db, name=lob_n, scale=self.min_scale), 1.45, 1.22, 1.65))
                        if cb is not None:
                            r_items.append((cb, max(HARD_MIN_W[T.BATHROOM], cb.area / db), HARD_MIN_W[T.BATHROOM], 2.05))
                    for ex in others:
                        mn_e = _min_w_for(ex, db, compact=tight)
                        r_items.append((ex, max(mn_e, ex.area / db), mn_e, MAX_W.get(ex.type, 4.5)))
                    rem_r1 = Wh - sum(x[3] for x in r_items)
                    if rem_r1 >= 1.25:
                        r_items.append((P(T.TERRACE, rem_r1 * db, name="Terrace", filler=True, scale=self.min_scale), rem_r1, 1.25, max(4.8, rem_r1 + 0.5)))
                    elif rem_r1 > 0.02 and r_items:
                        rp1_, rn1_, rmn1_, rmx1_ = r_items[-1]
                        r_items[-1] = (rp1_, rn1_, rmn1_, rmx1_ + rem_r1 + 0.05)
                if r_items and not self._tile_h(r_items, 0.0, 0.0, Wh, db, placed):
                    return None

            if cfg.flip_u:
                placed = [(p, Wh - a1, b0, Wh - a0, b1) for (p, a0, b0, a1, b1) in placed]
            placed = [(p, u_off + a0, v_off + b0, u_off + a1, v_off + b1) for (p, a0, b0, a1, b1) in placed]
            floors_out.append(placed)

        return floors_out, (u_off, v_off, u_off + Wh, v_off + Dh)

    # ------------------------------------------------------------ linear_1band --

    def _build_linear_1band(
        self,
        lv: list[list[P]],
        Wh: float,
        Dh: float,
        cfg: ArchConfig,
    ) -> tuple[list[list], tuple[float, float, float, float]] | None:
        """Ultra-shallow 1-band Linear Row-House (`3.35 <= Dh < 4.35`, `Wh >= 8.5`, e.g. 20x40 E).

        Keeps a 100% stacked vertical Staircase at [0, st_w], clean Living > Dining > Kitchen on L0,
        and zero-pass-through Bedrooms with Master strictly largest on upper floors.
        """
        multi = len(lv) > 1 and self.stair_on
        if Wh < 8.4 or Dh < 3.35 or Dh >= 4.35 or len(lv) > 4:
            return None
        st_w = 2.02 if multi else 0.0
        u_off, v_off = self._anchor_box(Wh, Dh, 0.12, 1.2)
        floors_out: list[list] = []

        for li, raw_ps in enumerate(lv):
            ps = list(raw_ps)
            suites = _pair_suites(ps)
            used: set[int] = set(id(b) for b in suites.values())

            def take(pred):
                got = [p for p in ps if id(p) not in used and pred(p)]
                for p in got:
                    used.add(id(p))
                return got

            placed: list = []
            if li == 0:
                livings = take(lambda p: p.type in (T.LIVING, T.DRAWING))
                dinings = take(lambda p: p.type is T.DINING)
                kitchens = take(lambda p: p.type is T.KITCHEN)
                wets = take(lambda p: p.type in WET)
                utils = take(lambda p: p.type in SERVICE)
                pujas = take(lambda p: p.type is T.PUJA)
                foyers = take(lambda p: p.type is T.FOYER)
                beds = take(lambda p: p.type in BEDS)
                others = take(lambda p: True)
                if not livings or not kitchens:
                    return None
                items: list[tuple] = []
                if st_w > 0:
                    items.append((P(T.STAIRCASE, st_w * Dh, name="Staircase", scale=self.min_scale), st_w, st_w, st_w))
                cb = wets.pop(0) if wets else None
                if cb is not None:
                    vw = 1.62
                    sh = P(T.CORRIDOR, vw * 1.35, name="Stair hall", scale=self.min_scale)
                    sh.fixed_d = max(1.22, Dh - max(2.10, min(2.35, cb.area / vw)))
                    items.append(([sh, cb], vw, HARD_MIN_W[T.BATHROOM], 1.85))
                elif multi:
                    vw = 1.45
                    sh = P(T.CORRIDOR, vw * 1.35, name="Stair hall", scale=self.min_scale)
                    sh.fixed_d = 1.35
                    st_c = P(T.STORE, vw * (Dh - 1.35), name="Store", filler=True, scale=self.min_scale)
                    items.append(([sh, st_c], vw, 1.30, 1.75))
                liv = livings.pop(0)
                mn_l = max(2.85, 10.5 / Dh)
                items.append((liv, max(mn_l, min(4.8, liv.area / Dh)), mn_l, 5.2))
                if dinings:
                    dn = dinings.pop(0)
                    mn_d = max(2.45, 7.8 / Dh)
                    mx_d = max(mn_d + 0.1, min(3.2, (liv.area * 0.82) / Dh))
                    items.append((dn, min(mx_d, max(mn_d, dn.area / Dh)), mn_d, mx_d))
                for b in beds:
                    mn_b = _min_w_for(b, Dh, compact=True)
                    items.append((b, max(mn_b, b.area / Dh), mn_b, MAX_W[b.type]))
                kit = kitchens.pop(0)
                mn_k = max(2.15, 5.8 / Dh)
                items.append((kit, max(mn_k, min(3.2, kit.area / Dh)), mn_k, 3.4))
                if utils:
                    ut = utils.pop(0)
                    items.append((ut, max(1.30, ut.area / Dh), 1.25, 1.85))
                if not self._tile_h(items, 0.0, 0.0, Wh, Dh, placed):
                    return None
            else:
                beds = take(lambda p: p.type in BEDS)
                beds.sort(key=lambda p: (p.type is not T.MASTER_BEDROOM, -p.area))
                wets = take(lambda p: p.type in WET)
                others = take(lambda p: True)
                if not beds:
                    return None
                if st_w > 0:
                    placed.append((P(T.STAIRCASE, st_w * Dh, name="Staircase", scale=self.min_scale), 0.0, 0.0, st_w, Dh))
                rem_w = Wh - st_w
                if len(beds) == 2:
                    b_big, b_small = beds[0], beds[1]
                    sb_big = suites.get(id(b_big))
                    sb_small = suites.get(id(b_small))
                    cb = wets.pop(0) if wets else None
                    # Corridor (top 1.20 m, <= 4.55 m) over b_small (bottom Dh - 1.20 >= 2.40 m),
                    # then b_big (Master, full Dh depth) + Bath/Dressing on outer right wall!
                    cor_d = 1.20
                    bed_d = Dh - cor_d
                    if bed_d < 2.40:
                        return None
                    use_b = sb_big or sb_small or cb
                    bath_w = 1.62 if use_b is not None else 0.0
                    c_w = max(9.6 / bed_d, min(4.45, (rem_w - bath_w) * 0.48))
                    big_w = rem_w - bath_w - c_w
                    if c_w > 4.55 or big_w < max(2.85, 11.2 / Dh):
                        return None
                    # Ensure Master is strictly larger than b_small!
                    if b_big.type is T.MASTER_BEDROOM and big_w * Dh < c_w * bed_d + 1.0:
                        return None
                    placed.append((P(T.CORRIDOR, c_w * cor_d, name="Corridor", scale=self.min_scale), st_w, bed_d, st_w + c_w, Dh))
                    placed.append((b_small, st_w, 0.0, st_w + c_w, bed_d))
                    placed.append((b_big, st_w + c_w, 0.0, st_w + c_w + big_w, Dh))
                    if use_b is not None:
                        use_b.host = b_big
                        bd_u = max(2.10, min(2.35, Dh - 1.52, use_b.area / bath_w))
                        if Dh - bd_u >= 1.50:
                            dr_l = P(T.WARDROBE, bath_w * (Dh - bd_u), name="Dressing", filler=True, scale=self.min_scale)
                            dr_l.host = b_big
                            placed.append((dr_l, Wh - bath_w, bd_u, Wh, Dh))
                            placed.append((use_b, Wh - bath_w, 0.0, Wh, bd_u))
                        else:
                            placed.append((use_b, Wh - bath_w, 0.0, Wh, Dh))
                elif len(beds) == 1:
                    b0 = beds[0]
                    use_b = suites.get(id(b0)) or (wets.pop(0) if wets else None)
                    vw = 1.62 if use_b is not None else 1.40
                    if use_b is not None:
                        lob_d = max(1.22, Dh - max(2.10, min(2.35, use_b.area / vw)))
                        placed.append((P(T.LOBBY, vw * lob_d, name="Lobby", scale=self.min_scale), st_w, Dh - lob_d, st_w + vw, Dh))
                        placed.append((use_b, st_w, 0.0, st_w + vw, Dh - lob_d))
                    else:
                        placed.append((P(T.LOBBY, vw * Dh, name="Lobby", scale=self.min_scale), st_w, 0.0, st_w + vw, Dh))
                    bw0 = min(rem_w - vw, max(3.2, min(4.1, b0.area / Dh)))
                    placed.append((b0, st_w + vw, 0.0, st_w + vw + bw0, Dh))
                    tr_w = Wh - (st_w + vw + bw0)
                    if tr_w >= 1.25:
                        placed.append((P(T.TERRACE, tr_w * Dh, name="Terrace", filler=True, scale=self.min_scale), st_w + vw + bw0, 0.0, Wh, Dh))
                    elif tr_w > 0.02:
                        placed[-1] = (b0, st_w + vw, 0.0, Wh, Dh)
                else:
                    return None

            if cfg.flip_u:
                placed = [(p, Wh - a1, b0, Wh - a0, b1) for (p, a0, b0, a1, b1) in placed]
            placed = [(p, u_off + a0, v_off + b0, u_off + a1, v_off + b1) for (p, a0, b0, a1, b1) in placed]
            floors_out.append(placed)

        return floors_out, (u_off, v_off, u_off + Wh, v_off + Dh)

    # ------------------------------------------------------------ scoring --

    def _reach(self, placed, types, adj, start):
        n = len(placed)
        reached = set(start)
        parent: dict[int, int] = {}
        prefer = {T.CORRIDOR: 0, T.LOBBY: 0, T.FOYER: 1, T.DINING: 1, T.FAMILY: 1, T.LIVING: 2, T.DRAWING: 2}
        changed = True
        while changed:
            changed = False
            for i in range(n):
                if i in reached:
                    continue
                ti = types[i]
                host = placed[i][0].host
                best = None
                for j in reached:
                    if adj[i][j] < 0.98:
                        continue
                    tj = types[j]
                    if host is not None and placed[j][0] is host:
                        rank = -1
                    elif ti is T.GARAGE or (ti is T.STAIRCASE and is_through(tj)):
                        rank = prefer.get(tj, 5)
                    elif may_enter(ti, tj) and (
                        is_through(tj) or tj in PRIVATE_HOST.get(ti, ()) or (ti in WET and tj in BEDS)
                    ):
                        rank = prefer.get(tj, 4 if is_through(tj) else 6)
                    else:
                        continue
                    if best is None or rank < best[0]:
                        best = (rank, j)
                if best is not None:
                    reached.add(i)
                    parent[i] = best[1]
                    changed = True
        return reached, parent

    def _score(self, floors: list[list], box: tuple[float, float, float, float]) -> tuple[float, list[str]]:
        from aip.engines.architecture.layout import aspect_limit

        hu0, hv0, hu1, hv1 = box
        cu, cv = (hu0 + hu1) / 2.0, (hv0 + hv1) / 2.0
        eps = 0.02
        pen = 0.0
        notes: list[str] = []

        def shared(a, b) -> float:
            _, a0, b0, a1, b1 = a
            _, c0, d0, c1, d1 = b
            if abs(a1 - c0) < eps or abs(c1 - a0) < eps:
                return max(0.0, min(b1, d1) - max(b0, d0))
            if abs(b1 - d0) < eps or abs(d1 - b0) < eps:
                return max(0.0, min(a1, c1) - max(a0, c0))
            return 0.0

        def exterior(a) -> float:
            _, u0, v0, u1, v1 = a
            e = 0.0
            if abs(u0 - hu0) < eps or abs(u1 - hu1) < eps:
                e += v1 - v0
            if abs(v0 - hv0) < eps or abs(v1 - hv1) < eps:
                e += u1 - u0
            return e

        below: list[tuple[float, tuple]] = []
        wet_below: list[tuple] = []
        for li, placed in enumerate(floors):
            n = len(placed)
            adj = [[0.0] * n for _ in range(n)]
            for i in range(n):
                for j in range(i + 1, n):
                    s = shared(placed[i], placed[j])
                    adj[i][j] = adj[j][i] = s
            types = [x[0].type for x in placed]
            if li == 0:
                start = (
                    {i for i, t in enumerate(types) if t in (T.VERANDAH, T.FOYER) and abs(placed[i][4] - hv1) < eps}
                    or {i for i, t in enumerate(types) if t in (T.LIVING, T.DRAWING)}
                )
                if not any(abs(placed[i][4] - hv1) < eps for i in start):
                    pen += 80
                    notes.append("entrance off road")
            else:
                start = {i for i, t in enumerate(types) if t is T.STAIRCASE} or {i for i, t in enumerate(types) if t is T.LOBBY}
            reached, _ = self._reach(placed, types, adj, start)
            for i in range(n):
                if i not in reached and types[i] is not T.GARAGE and not placed[i][0].filler:
                    pen += 5000
                    notes.append(f"L{li} {types[i].value} unreachable")

            tot = sum((x[3] - x[1]) * (x[4] - x[2]) for x in placed if x[0].type not in OUTDOOR) or 1.0
            circ = 0.0
            for i, (p, u0, v0, u1, v1) in enumerate(placed):
                w, d = u1 - u0, v1 - v0
                s, l = min(w, d), max(w, d)
                a = w * d
                lit = exterior(placed[i]) + sum(adj[i][j] for j in range(n) if types[j] in OUTDOOR or types[j] is T.COURTYARD)
                if p.type.is_habitable and lit < 0.9:
                    pen += 260
                    notes.append(f"L{li} {p.type.value} dark")
                if p.type in (T.KITCHEN, T.UTILITY) and exterior(placed[i]) < 0.5:
                    pen += 75
                if p.type in WET and exterior(placed[i]) < 0.45:
                    pen += 125
                    notes.append(f"L{li} wet no exterior wall")
                wet_cap = 11.0 if self.cover >= 400.0 else (7.5 if self.cover >= 300.0 else 7.0)
                if p.type in WET and a > wet_cap:
                    pen += 110 + 25 * (a - wet_cap)
                svc_cap = 12.0 if self.cover >= 400.0 else 7.5
                if p.type in SERVICE and a > svc_cap:
                    pen += 75 + 18 * (a - svc_cap)
                kit_cap = 26.0 if self.cover >= 400.0 else (17.5 if self.cover >= 220.0 else 14.2)
                if p.type is T.KITCHEN and a > kit_cap:
                    pen += 55 + 14 * (a - kit_cap)
                hard_min = HARD_MIN_W.get(p.type, p.min_s)
                if s < hard_min - 0.04:
                    pen += 80 * (hard_min - s) + 25
                stat_a = STAT_MIN_AREA.get(p.type, 0.0)
                if stat_a > 0 and a < stat_a - 0.15:
                    pen += 60 * (stat_a - a) + 20
                ar = l / max(s, 0.1)
                cap = ASPECT.get(p.type)
                hard = aspect_limit(p.type)
                if hard is not None:
                    cap = min(cap or hard, hard)
                if cap and ar > cap:
                    pen += 140 + 210 * (ar - cap)
                need = (2.0, 3.5) if (p.type is T.STAIRCASE and self.compact_stair) else FURNISH_MIN.get(p.type)
                if need and (s < need[0] - 0.05 or l < need[1] - 0.05):
                    pen += 165
                if p.type is T.STAIRCASE and a > MAX_STAIR_AREA:
                    pen += 45 * (a - MAX_STAIR_AREA)
                if p.type in (T.CORRIDOR, T.LOBBY):
                    circ += a
                    if l > MAX_CORRIDOR_RUN:
                        pen += 30 * (l - MAX_CORRIDOR_RUN)
                    if p.type is T.CORRIDOR and s > 1.85:
                        pen += 60 * (s - 1.85) + 40
                    elif p.type is T.LOBBY and s > 2.38:
                        pen += 60 * (s - 2.38) + 40
                cap_a = comfort_cap(p.type, self.beds)
                if cap_a is not None and a > 1.08 * cap_a:
                    pen += 30 + 12.0 * (a - 1.08 * cap_a)
                if p.type not in OUTDOOR and p.type is not T.STAIRCASE and a > 0.275 * tot:
                    pen += 40 + 120 * (a / tot - 0.275)
                if p.area > 0 and not p.filler:
                    asked = getattr(p.req, "asked_area", None) or p.area
                    dev = (a - p.area) / p.area
                    pen += 10 * max(0.0, -dev) + 6 * max(0.0, dev - 0.18)
                    if a > 1.55 * asked and p.type not in OUTDOOR:
                        pen += 55 + 30 * (a / max(asked, 1.0) - 1.55)
                if self.vastu_w and (p.req is not None or p.type in (T.STAIRCASE, T.PUJA, T.KITCHEN, T.MASTER_BEDROOM)):
                    ideal = self.prefer(p.type)
                    if ideal is not None:
                        anchor_mult = 2.4 if p.type in (T.PUJA, T.KITCHEN, T.MASTER_BEDROOM) else (1.7 if p.type is T.STAIRCASE else 1.0)
                        vp = VASTU_PEN * anchor_mult * (3.4 if self.vastu_w >= 0.8 else 1.2)
                        pen += vp * self.vastu_w * self._miss(placed[i], ideal, cu, cv)
                    # Exact central 1/3 x 1/3 Brahmasthan zone check (matches VS.BRAHMASTHAN.OPEN/NO_TOILET/NO_STAIR!)
                    if li == 0:
                        bw = (hu1 - hu0) / 3.0
                        bd_b = (hv1 - hv0) / 3.0
                        bx0, bx1 = hu0 + bw, hu1 - bw
                        by0, by1 = hv0 + bd_b, hv1 - bd_b
                        b_area = max(bw * bd_b, 0.1)
                        b_ov = max(0.0, min(u1, bx1) - max(u0, bx0)) * max(0.0, min(v1, by1) - max(v0, by0))
                        in_brahma = (u0 <= cu <= u1 and v0 <= cv <= v1) or (b_ov > 0.08 * b_area)
                        if in_brahma:
                            if p.type in (WET | {T.STAIRCASE, T.STORE}):
                                pen += 520 * self.vastu_w
                            elif p.type in (T.COURTYARD, T.LIVING, T.CORRIDOR, T.LOBBY, T.FOYER):
                                pen -= 75 * self.vastu_w
                            else:
                                pen += 95 * self.vastu_w

            # Door-count discipline in _score(): penalize non-circulation rooms in the
            # spanning tree that end up serving > 3 doors (e.g. Upper lounge with 5 doors!).
            _, parent_map = self._reach(placed, types, adj, start)
            deg: dict[int, int] = {}
            for ch, pr in parent_map.items():
                deg[ch] = deg.get(ch, 0) + 1
                deg[pr] = deg.get(pr, 0) + 1
            for idx_d, cnt_d in deg.items():
                tp_d = types[idx_d]
                if not tp_d.is_circulation and tp_d not in BEDS and tp_d is not T.TERRACE and cnt_d > 3:
                    pen += 95 * (cnt_d - 3)

            if circ / tot > MAX_CIRC_SHARE:
                pen += 260 * (circ / tot - MAX_CIRC_SHARE)

            def by_t(t):
                return [i for i, x in enumerate(types) if x is t]

            K, Dn, L, Fy = by_t(T.KITCHEN), by_t(T.DINING), by_t(T.LIVING), by_t(T.FOYER)
            if K and Dn and max(adj[k][d] for k in K for d in Dn) < 1.0:
                pen += 260
            if L and Dn:
                if max(adj[a][d] for a in L for d in Dn) < 1.6:
                    pen += 160
                la = (placed[L[0]][3] - placed[L[0]][1]) * (placed[L[0]][4] - placed[L[0]][2])
                da = (placed[Dn[0]][3] - placed[Dn[0]][1]) * (placed[Dn[0]][4] - placed[Dn[0]][2])
                if da > 0.85 * la:
                    pen += 220 + 25 * (da - 0.85 * la)
            if Fy and L and max(adj[f_i][l_i] for f_i in Fy for l_i in L) < 1.0:
                pen += 140
            for pj in by_t(T.PUJA):
                if any(adj[pj][w] > 0.05 for w in range(n) if types[w] in WET):
                    pen += 180
            masters = by_t(T.MASTER_BEDROOM)
            other_beds = [i for i, t in enumerate(types) if t in BEDS - {T.MASTER_BEDROOM}]
            if masters and other_beds:
                ma = (placed[masters[0]][3] - placed[masters[0]][1]) * (placed[masters[0]][4] - placed[masters[0]][2])
                ob = max((placed[j][3] - placed[j][1]) * (placed[j][4] - placed[j][2]) for j in other_beds)
                if ma < 1.10 * ob:
                    pen += 240
            if li > 0:
                for p, u0, v0, u1, v1 in placed:
                    if p.type in WET:
                        a = max((u1 - u0) * (v1 - v0), 0.1)
                        bad = sum(
                            wt * max(0.0, min(u1, b[2]) - max(u0, b[0])) * max(0.0, min(v1, b[3]) - max(v0, b[1]))
                            for wt, b in below
                        )
                        good = sum(
                            max(0.0, min(u1, b[2]) - max(u0, b[0])) * max(0.0, min(v1, b[3]) - max(v0, b[1]))
                            for b in wet_below
                        )
                        if bad > 0.2 * a:
                            pen += 900
                            notes.append(f"L{li} wet over kitchen/puja/dining")
                        pen -= 28 * min(1.0, good / a)
            if li == 0:
                below = [(UNDER[p.type], (u0, v0, u1, v1)) for p, u0, v0, u1, v1 in placed if p.type in UNDER]
            wet_below = [(u0, v0, u1, v1) for p, u0, v0, u1, v1 in placed if p.type in WET]

        # Whole-house room-size distribution checks across ALL floors:
        # 1) Master Bedroom must be strictly the largest bedroom across the entire house.
        # 2) Balanced bedroom sizing (no 2.2x spread between Master and smallest bedroom).
        # 3) Kitchen never exceeds Master Bedroom.
        all_masters: list[float] = []
        all_other_beds: list[float] = []
        all_kitchens: list[float] = []
        for placed in floors:
            for p, u0, v0, u1, v1 in placed:
                a = (u1 - u0) * (v1 - v0)
                if p.type is T.MASTER_BEDROOM:
                    all_masters.append(a)
                elif p.type in BEDS:
                    all_other_beds.append(a)
                elif p.type is T.KITCHEN:
                    all_kitchens.append(a)
        if all_masters and all_other_beds:
            ma = max(all_masters)
            ob_max = max(all_other_beds)
            ob_min = min(all_other_beds)
            if ma < ob_max + 0.5:
                pen += 180 + 40 * (ob_max + 0.5 - ma)
                notes.append("master smaller than bedroom")
            if ob_min > 0.5:
                if ma / ob_min > 1.85:
                    pen += 55 * (ma / ob_min - 1.85)
                if ob_max / ob_min > 1.55:
                    pen += 45 * (ob_max / ob_min - 1.55)
        if all_masters and all_kitchens and max(all_kitchens) > max(all_masters) - 0.5:
            pen += 75 + 15 * (max(all_kitchens) - max(all_masters) + 0.5)
        return pen, notes

    def _to_rooms(self, floors: list[list], arch_name: str) -> list[list[Room]]:
        out: list[list[Room]] = []
        for li, placed in enumerate(floors):
            rooms: list[Room] = []
            by_p: dict[int, Room] = {}
            for p, u0, v0, u1, v1 in placed:
                area = round((u1 - u0) * (v1 - v0), 2)
                r = Room(
                    name=p.name or p.type.label,
                    type=p.type,
                    polygon=self._poly(u0, v0, u1, v1),
                    level=li,
                    ceiling_height=3.0,
                    metadata={
                        "_c": (u0, v0, u1, v1),
                        "notes": getattr(p.req, "notes", "") or "",
                        "target_area": getattr(p.req, "target_area", None) or area,
                        "brief_area": getattr(p.req, "asked_area", None) or getattr(p.req, "target_area", None) or area,
                        "planner": "archetype",
                        "archetype": arch_name,
                    },
                )
                rooms.append(r)
                by_p[id(p)] = r
            for p, *_ in placed:
                r = by_p[id(p)]
                if p.host is not None and id(p.host) in by_p:
                    r.metadata["suite_of"] = by_p[id(p.host)].id
                    r.metadata["enter_from"] = by_p[id(p.host)].id
                elif p.type in WET:
                    r.metadata["common"] = True
            out.append(rooms)
        return out

    # ------------------------------------------------------------ entry point --

    def plans(self, levels: list[list], count: int = 14) -> list[list[list[Room]]]:
        """Generate and rank distinct hall-centric residential archetype plans."""
        levels = [list(l) for l in levels]
        self.beds = sum(1 for l in levels for r in l if r.type in BEDS)
        area_need = max(
            sum(
                r.target_area
                for r in l
                if r.type not in DRAWN and "fills the footprint" not in (r.notes or "")
            )
            for l in levels
        )
        multi = len(levels) > 1 and self.stair_on
        circ_allowance = 13.0 if multi else 5.5

        configs: list[ArchConfig] = []
        bed_downs = (True, False) if (multi and (self.elders or self.beds >= 4)) else (False, True) if multi else (False,)
        # Try 3-band Hall Hub + Side-Gallery + Compact 2-band (for tight/shallow plots),
        # plus AP / Indian orientation-aware Vastu variants (puja_right for N-facing NE,
        # kitchen_front for E/S-facing SE, rear_puja for W/S-facing NE)!
        wf_grid = (0.0, 0.20, 0.40, 0.65, 0.80, 0.92, 1.0) if self.cover >= 650.0 else (0.65, 0.80, 0.92, 1.0)
        vastu_on = self.vastu_w >= 0.45
        for kind in ("hall_hub", "side_gallery"):
            for flip_u in (False, True):
                for mf in ((True, False) if multi else (True,)):
                    for bd in bed_downs:
                        for bic in ((True, False) if kind == "hall_hub" else (True,)):
                            for wf in wf_grid:
                                configs.append(ArchConfig(
                                    kind=kind, flip_u=flip_u, master_front=mf,
                                    bed_down=bd, width_frac=wf, bath_in_core=bic,
                                ))
                        if kind == "hall_hub" and vastu_on:
                            # Vastu-dedicated AP/South-Indian room zoning configs:
                            for wf_v in (0.80, 0.92, 1.0):
                                if self.road in ("N", "NE", "NW"):
                                    configs.append(ArchConfig(
                                        kind="hall_hub", flip_u=flip_u, master_front=mf,
                                        bed_down=bd, width_frac=wf_v, puja_right=True,
                                    ))
                                if self.road in ("E", "SE", "S"):
                                    configs.append(ArchConfig(
                                        kind="hall_hub", flip_u=flip_u, master_front=mf,
                                        bed_down=bd, width_frac=wf_v, kitchen_front=True,
                                    ))
                                    if self.compact_stair or self.D < 11.8:
                                        configs.append(ArchConfig(
                                            kind="hall_hub", flip_u=flip_u, master_front=mf,
                                            bed_down=bd, width_frac=wf_v, stair_rot=True, kitchen_front=True,
                                        ))
                                if self.road in ("W", "SW", "S"):
                                    configs.append(ArchConfig(
                                        kind="hall_hub", flip_u=flip_u, master_front=mf,
                                        bed_down=bd, width_frac=wf_v, rear_puja=True,
                                    ))
                                    if self.compact_stair or self.D < 11.8:
                                        configs.append(ArchConfig(
                                            kind="hall_hub", flip_u=flip_u, master_front=mf,
                                            bed_down=bd, width_frac=wf_v, stair_rot=True, rear_puja=True,
                                        ))
                        if kind == "hall_hub" and (self.compact_stair or self.D < 11.8):
                            for wf_rot in (0.65, 0.80, 0.92, 1.0):
                                configs.append(ArchConfig(
                                    kind=kind, flip_u=flip_u, master_front=mf,
                                    bed_down=bd, width_frac=wf_rot, stair_rot=True,
                                ))
        if self.D < 10.6 or self.W < 8.0 or self.cover < 75.0 or (not multi and self.D < 13.5):
            for flip_u in (False, True):
                for mf in ((True, False) if multi else (True,)):
                    for bd in bed_downs:
                        for sr in ((False, True) if (multi and self.W >= 5.5) else (False,)):
                            for wf in (0.85, 0.94, 1.0):
                                configs.append(ArchConfig(kind="compact_2band", flip_u=flip_u, master_front=mf, bed_down=bd, width_frac=wf, stair_rot=sr))
                            if vastu_on:
                                if self.road in ("N", "NE", "NW"):
                                    configs.append(ArchConfig(kind="compact_2band", flip_u=flip_u, master_front=mf, bed_down=bd, width_frac=1.0, stair_rot=sr, puja_right=True))
                                if self.road in ("E", "SE", "S"):
                                    configs.append(ArchConfig(kind="compact_2band", flip_u=flip_u, master_front=mf, bed_down=bd, width_frac=1.0, stair_rot=sr, kitchen_front=True))
        if 3.35 <= self.D < 4.35 and self.W >= 8.4:
            for flip_u in (False, True):
                for wf in (0.94, 1.0):
                    configs.append(ArchConfig(kind="linear_1band", flip_u=flip_u, width_frac=wf))

        found: dict[tuple, tuple[float, list[list], str, list[str]]] = {}
        for scale in (1.0, 0.92, 0.84):
            # When the envelope is already sized for a full-plot house (0% lawn, no pool),
            # fill 96-99.5% of the legal setback envelope instead of leaving wasted concrete!
            full_house = self.lawn_share <= 0.01 and not self.pool
            natural_plate = area_need * scale + circ_allowance
            env_cap = min(self.cover * (0.99 if full_house else 0.97), self.W * self.D * (0.995 if full_house else 0.96))
            fill_floor = (
                env_cap * (0.965 if self.cover <= 110.0 else 0.91 if self.cover <= 150.0 else 0.96) if full_house
                else min(env_cap, self.cover * (0.91 if self.cover <= 160.0 else 0.96)) if self.cover >= 90.0
                else natural_plate
            )
            target_plate = min(env_cap, max(natural_plate * 1.05, fill_floor))
            for cfg in configs:
                lv = self._prepare_levels(levels, cfg, scale)
                if lv is None:
                    continue
                if cfg.kind == "linear_1band":
                    Wh = min(self.W, max(8.4, self.W * cfg.width_frac))
                    Dh = min(self.D, self.cover / max(Wh, 1.0))
                elif cfg.kind == "compact_2band":
                    Wh = min(self.W, max(4.5, self.W * cfg.width_frac))
                    Dh_full = min(self.D, self.cover / max(Wh, 1.0))
                    # Keep Dh >= 7.00 (rotated) / 7.46 (standard) whenever the plot allows so
                    # Living (df >= 3.62) & Master/Bedrooms (db >= 3.32) are 100% furnishable,
                    # and cap at <= 8.55 on narrow-deep plots (30x40 N/S) so Staircase <= 10 m²!
                    dh_floor_2b = (7.00 if cfg.stair_rot else 7.46) if Dh_full >= 6.95 else (5.6 if cfg.stair_rot else 6.8)
                    dh_cap_2b = min(Dh_full, 8.55) if (self.W < 8.5 and Dh_full > 8.6 and multi) else Dh_full
                    Dh = dh_cap_2b if (self.cover < 75.0 or self.D < 6.4 or (self.W >= 11.0 and self.D <= 9.35)) else min(dh_cap_2b, max(dh_floor_2b, target_plate / max(Wh, 1.0)))
                else:
                    min_dh_3 = (8.4 if cfg.stair_rot else 9.5) if multi else 8.8
                    # Allow wide plots (like 100x50 or 100x100) to span the full buildable width!
                    max_human_w = min(
                        self.W,
                        34.0 if self.cover >= 420.0
                        else 24.8 if (self.beds >= 5 or self.cover >= 240.0)
                        else 21.0 if self.cover >= 190.0
                        else 14.5,
                    )
                    max_wh_for_dh = min(self.W, max_human_w, target_plate / min_dh_3) if self.D >= min_dh_3 else min(self.W, max_human_w)
                    lo_w = min(self.W, 20.5 if self.cover >= 650.0 else max(5.5 if self.compact_stair else 6.2, math.sqrt(target_plate * 0.65)))
                    hi_w = min(self.W, max(lo_w, max_wh_for_dh, min(max_human_w, target_plate / 8.8)))
                    Wh = min(self.W, lo_w + (hi_w - lo_w) * cfg.width_frac)
                    Dh_max = min(self.D, self.cover / max(Wh, 1.0))
                    Dh_want = max(min_dh_3 if Dh_max >= min_dh_3 else 7.4, target_plate / max(Wh, 1.0))
                    if self.pool and self.D >= 13.0:
                        # Leave a contiguous rear band for the requested pool + deck.
                        pool_need = 6.2 if self.pool == "family" else 5.2
                        Dh_pool_cap = max(min_dh_3, self.D - pool_need)
                        Dh_want = min(Dh_want, Dh_pool_cap)
                    elif self.D >= 11.4 and target_plate >= 95.0 and Dh_max >= 11.35:
                        Dh_want = max(Dh_want, 11.35)
                    elif (self.compact_stair or self.W < 6.8) and self.D >= 9.4 and Dh_max >= self.D - 0.1:
                        Dh_want = max(Dh_want, self.D)
                    Dh = min(Dh_max, max(7.2, Dh_want))

                if Wh * Dh > self.cover * 1.015 + 1e-6 or Dh > self.D + 1e-6 or Wh > self.W + 1e-6:
                    continue

                if cfg.kind == "linear_1band":
                    built = self._build_linear_1band(lv, Wh, Dh, cfg)
                elif cfg.kind == "compact_2band":
                    built = self._build_compact_2band(lv, Wh, Dh, cfg)
                elif cfg.kind == "side_gallery":
                    built = self._build_side_gallery(lv, Wh, Dh, cfg)
                    if built is None and Dh < Dh_max - 0.12:
                        Dh_try = min(Dh_max, self.cover * 0.99 / max(Wh, 1.0))
                        if Dh_try * Wh <= self.cover * 1.015 + 1e-6:
                            built = self._build_side_gallery(lv, Wh, Dh_try, cfg)
                else:
                    built = self._build_hall_hub(lv, Wh, Dh, cfg)
                    if built is None and Dh < Dh_max - 0.12:
                        Dh_try = min(Dh_max, self.cover * 0.99 / max(Wh, 1.0))
                        if Dh_try * Wh <= self.cover * 1.015 + 1e-6:
                            built = self._build_hall_hub(lv, Wh, Dh_try, cfg)
                if built is None:
                    continue
                floors, box = built
                pen, notes = self._score(floors, box)
                # Style-authentic spatial archetype preference: Tropical Modern favours the
                # breezy continuous garden-flank side-gallery; Classical/Contemporary/Heritage
                # favour the formal symmetrical hall-hub.
                if self.style == "tropical_modern" and cfg.kind == "side_gallery":
                    pen -= 22.0
                elif self.style in {"contemporary", "luxury_classical", "kerala_vernacular", "chettinad"} and cfg.kind == "hall_hub":
                    pen -= 14.0
                sig = (
                    cfg.kind,
                    cfg.flip_u,
                    cfg.master_front,
                    cfg.bed_down,
                    cfg.puja_right,
                    cfg.kitchen_front,
                    cfg.rear_puja,
                    tuple(tuple(p.type.value for p, *_ in fl) for fl in floors),
                )
                if sig not in found or pen < found[sig][0]:
                    found[sig] = (pen, floors, cfg.kind, notes)
            if found and min(v[0] for v in found.values()) < 85.0:
                break

        ranked = sorted(found.values(), key=lambda x: x[0])
        out: list[list[list[Room]]] = []
        self.notes = []
        picked: list[tuple] = []
        seen_archetypes: dict[tuple, int] = {}
        for item in ranked:
            pen, floors, kind, notes = item
            key = (kind, tuple(p.type.value for p, *_ in floors[0]))
            if seen_archetypes.get(key, 0) >= 3:
                continue
            seen_archetypes[key] = seen_archetypes.get(key, 0) + 1
            picked.append(item)
            if len(picked) >= count:
                break
        for pen, floors, kind, notes in picked:
            out.append(self._to_rooms(floors, kind))
            self.notes.append((round(pen, 1), kind, notes))
        return out
