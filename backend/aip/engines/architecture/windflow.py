"""Whole-floor wind flow: calibrated multi-zone potential + CIBSE AM10 orifice & stack solver.

Solves a horizontal slice through the floor at window height using mass-conserving
potential flow (Laplace equation on fluid cells) coupled with:
- City-specific seasonal wind roses & 10 m meteorological speeds (IMD / ISHRAE)
- ASHRAE Ch. 24 suburban Atmospheric Boundary Layer (ABL) height profile per floor
- Mesh-invariant opening conductance (eliminating cell-size bias across plot sizes)
- CIBSE AM10 orifice discharge for cross-ventilated rooms with realistic Indian
  sliding/casement openable fractions & mosquito-mesh pressure loss
- de Gids & Phaff (1982) single-sided wind-turbulence + stack buoyancy ventilation
"""

from __future__ import annotations

import base64
import math
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from shapely.geometry import Polygon
from shapely.ops import unary_union

from aip.domain.geometry import Direction
from aip.domain.plan import FloorPlan, Level, OpeningKind

#: Ground clearance drawn around the building, metres.
MARGIN = 4.0
#: Aim for this many cells along the longer side.
TARGET_CELLS = 340
MIN_CELL, MAX_CELL = 0.07, 0.2
#: Discharge coefficient of an Indian casement/sliding window with insect mesh
#: (CIBSE AM10 sharp-edged Cd=0.61 x ~0.82 mesh/frame factor).
CD = 0.50
#: Realistic daily openable vent fraction (Indian sliding windows open ~35-45%
#: clear free area with frame/curtain/mesh; doors/arches ~75-90%).
OPENABLE_FRAC = {
    OpeningKind.WINDOW: 0.38,
    OpeningKind.FRENCH_WINDOW: 0.45,
    OpeningKind.VENTILATOR: 0.55,
    OpeningKind.SLIDING_DOOR: 0.35,
    OpeningKind.ARCH: 0.90,
    OpeningKind.DOOR: 0.75,
}
#: Reference fallback wind at window height in a suburban plot, m/s.
DEFAULT_SPEED = 2.0
#: Calibrated opening conductance per metre of physical cut depth (mesh-invariant,
#: tuned so multi-room cross-ventilation matches CIBSE AM10 orifice discharge).
ORIFICE_PER_M = 0.028
#: Indoor air speed a seated person notices as a cooling breeze (ASHRAE 55).
COMFORT_SPEED = 0.15
#: Below this fraction of the local wind a cell counts as still air.
STILL = 0.025

_OPEN_KINDS = {
    OpeningKind.WINDOW, OpeningKind.FRENCH_WINDOW, OpeningKind.VENTILATOR,
    OpeningKind.SLIDING_DOOR, OpeningKind.ARCH,
}


@dataclass(slots=True)
class Grid:
    ox: float
    oy: float
    cell: float
    nx: int
    ny: int

    def to_px(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.ox) / self.cell, (y - self.oy) / self.cell


def wind_vector(bearing_from: float, north_angle: float = 0.0) -> tuple[float, float]:
    """Unit vector the air moves along, in plan coordinates."""
    a = math.radians(bearing_from - north_angle)
    return -math.sin(a), -math.cos(a)


def _rect(a, b, half: float, t0: float, t1: float) -> list[tuple[float, float]]:
    """The rectangle of a wall segment between parameters t0..t1, `half` either side."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    nx_, ny_ = -uy * half, ux * half
    p0 = (a[0] + ux * t0, a[1] + uy * t0)
    p1 = (a[0] + ux * t1, a[1] + uy * t1)
    return [
        (p0[0] + nx_, p0[1] + ny_), (p1[0] + nx_, p1[1] + ny_),
        (p1[0] - nx_, p1[1] - ny_), (p0[0] - nx_, p0[1] - ny_),
    ]


def _is_open(kind: OpeningKind, doors_open: bool) -> bool:
    if kind in _OPEN_KINDS:
        return True
    if kind is OpeningKind.DOOR:
        return doors_open
    return False  # main door stays shut; skylights are not in the horizontal slice


def _rasterise(polys, grid: Grid, value: int, img: Image.Image) -> None:
    draw = ImageDraw.Draw(img)
    for pts in polys:
        draw.polygon([grid.to_px(x, y) for x, y in pts], fill=value)


def _level_geometry(level: Level, doors_open: bool, cell: float):
    """Solid wall polygons and mesh-invariant opening cuts through them."""
    solids, cuts, openings = [], [], []
    for w in level.walls:
        a, b = (w.start.x, w.start.y), (w.end.x, w.end.y)
        length = w.length
        if length < 1e-6:
            continue
        half = max(w.thickness / 2, cell * 0.75)
        solids.append(_rect(a, b, half, -half * 0.5, length + half * 0.5))
        cut_half = half + cell * 1.15
        cut_depth = 2.0 * cut_half
        for o in w.openings:
            c = o.position * length
            t0, t1 = max(0.0, c - o.width / 2), min(length, c + o.width / 2)
            open_ = _is_open(o.kind, doors_open)
            op_frac = OPENABLE_FRAC.get(o.kind, 0.55)
            if open_:
                # Scale conductance proportionally to physical cut thickness so
                # effective opening resistance R = cut_depth / k stays invariant
                # across plot sizes & grid cell resolutions.
                h_ratio = o.height / max(w.height, o.height, 2.7)
                k = max(0.012, min(0.95, CD * op_frac * h_ratio * ORIFICE_PER_M * (cut_depth / 0.35)))
                cuts.append((_rect(a, b, cut_half, t0, t1), k))
            p = w.point_at(o.position)
            openings.append({
                "id": o.id, "kind": o.kind.value, "x": round(p.x, 3), "y": round(p.y, 3),
                "width": o.width, "height": o.height, "open": open_,
                "openable_frac": op_frac,
                "exterior": w.kind.value == "exterior" or len(w.rooms) < 2,
                "rooms": list(w.rooms), "wall": [a, b], "t": (t0, t1),
                "cut_half": cut_half,
            })
    return solids, cuts, openings


def _resolve_city_wind(plan: FloorPlan, level_index: int,
                       wind: Direction | float | None,
                       speed: float | None,
                       month: int | None = None) -> tuple[Direction | float, float, float, str]:
    """Return (wind_dir, local_speed_ms, speed_10m_ms, city_name)."""
    from aip.engines.architecture.climate_data import (
        abl_wind_speed,
        nearest_city,
        seasonal_wind,
    )

    city = nearest_city(plan.site.latitude, plan.site.longitude, plan.site.locality)
    use_month = month if month and 1 <= month <= 12 else 5  # design summer/pre-monsoon default
    c_dir, c_speed10 = seasonal_wind(city, use_month)
    out_wind = c_dir if wind is None else wind
    if speed is None:
        speed_10m = c_speed10
        local_speed = abl_wind_speed(c_speed10, level_index)
    else:
        # Caller supplied an explicit reference wind speed at building level
        speed_10m = round(speed / max(abl_wind_speed(1.0, level_index), 0.4), 2)
        local_speed = float(speed)
    return out_wind, round(local_speed, 2), round(speed_10m, 2), city


def solve_level(
    plan: FloorPlan,
    level_index: int,
    *,
    wind: Direction | float | None = None,
    speed: float | None = None,
    doors_open: bool = True,
    month: int | None = None,
    delta_t: float = 2.0,
) -> dict:
    """Solve the wind field through one floor with calibrated orifice + stack ventilation."""
    t_start = time.perf_counter()
    level = next((lv for lv in plan.levels if lv.index == level_index), None)
    if level is None:
        raise IndexError(level_index)

    resolved_wind, local_speed, speed_10m, city = _resolve_city_wind(
        plan, level_index, wind, speed, month=month
    )
    bearing = resolved_wind.bearing if isinstance(resolved_wind, Direction) else float(resolved_wind)
    north = float(getattr(plan.site, "north_angle", 0.0) or 0.0)
    wx, wy = wind_vector(bearing, north)

    # Domain: the floor plus a margin of open ground.
    pts = [(w.start.x, w.start.y) for w in level.walls] + [(w.end.x, w.end.y) for w in level.walls]
    pts += [(p.x, p.y) for r in level.rooms for p in r.polygon]
    if not pts:
        raise ValueError("empty level")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, y0, x1, y1 = min(xs) - MARGIN, min(ys) - MARGIN, max(xs) + MARGIN, max(ys) + MARGIN
    cell = min(MAX_CELL, max(MIN_CELL, max(x1 - x0, y1 - y0) / TARGET_CELLS))
    nx, ny = int(math.ceil((x1 - x0) / cell)), int(math.ceil((y1 - y0) / cell))
    grid = Grid(x0, y0, cell, nx, ny)

    solids, cuts, openings = _level_geometry(level, doors_open, cell)
    img = Image.new("L", (nx, ny), 250)
    _rasterise(solids, grid, 0, img)
    for poly_, k in cuts:
        _rasterise([poly_], grid, max(2, int(round(k * 250))), img)
    cond = np.asarray(img, dtype=np.float64) / 250.0  # [row=y, col=x]
    fluid = cond > 0

    # Fluid disconnected from open air (sealed room) has no wind flow.
    labels, _ = ndimage.label(fluid)
    border = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0}
    live = np.isin(labels, list(border))
    sealed = fluid & ~live

    # Laplace on live cells; Dirichlet free-stream potential on the domain edge.
    X = x0 + (np.arange(nx) + 0.5) * cell
    Y = y0 + (np.arange(ny) + 0.5) * cell
    phi_free = local_speed * (wx * X[None, :] + wy * Y[:, None])
    edge = np.zeros_like(live)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    unknown = live & ~edge
    idx = -np.ones((ny, nx), dtype=np.int64)
    idx[unknown] = np.arange(int(unknown.sum()))
    n = int(unknown.sum())

    rows, cols, vals = [], [], []
    rhs = np.zeros(n)
    diag = np.zeros(n)
    ui, uj = np.nonzero(unknown)
    me = idx[ui, uj]
    c_me = cond[ui, uj]
    for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        ni, nj = ui + di, uj + dj
        ok = live[ni, nj]
        c_nb = cond[ni, nj]
        g = np.where(ok, 2 * c_me * c_nb / np.maximum(c_me + c_nb, 1e-12), 0.0)
        diag += g
        nb_unknown = ok & unknown[ni, nj]
        rows.append(me[nb_unknown])
        cols.append(idx[ni[nb_unknown], nj[nb_unknown]])
        vals.append(-g[nb_unknown])
        nb_edge = ok & edge[ni, nj]
        np.add.at(rhs, me[nb_edge], g[nb_edge] * phi_free[ni[nb_edge], nj[nb_edge]])
    rows.append(np.arange(n))
    cols.append(np.arange(n))
    vals.append(diag)
    A = coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)).tocsr()
    phi = np.where(live, phi_free, 0.0)
    if n:
        phi[unknown] = spsolve(A, rhs)

    # Face velocities (zero across solid faces), averaged to cell centres.
    fx = np.zeros((ny, nx + 1))
    fy = np.zeros((ny + 1, nx))

    def face(ca, cb):
        return np.where((ca > 0) & (cb > 0), 2 * ca * cb / np.maximum(ca + cb, 1e-12), 0.0)

    cl = np.where(live, cond, 0.0)
    fx[:, 1:-1] = face(cl[:, 1:], cl[:, :-1]) * (phi[:, 1:] - phi[:, :-1]) / cell
    fy[1:-1, :] = face(cl[1:, :], cl[:-1, :]) * (phi[1:, :] - phi[:-1, :]) / cell
    fx[:, 0], fx[:, -1] = fx[:, 1], fx[:, -2]
    fy[0, :], fy[-1, :] = fy[1, :], fy[-2, :]
    u = np.where(live, 0.5 * (fx[:, 1:] + fx[:, :-1]), 0.0)
    v = np.where(live, 0.5 * (fy[1:, :] + fy[:-1, :]), 0.0)
    mag = np.hypot(u, v)

    # Measure calibrated volumetric flow (m3/s) through each opening from the
    # solved potential velocity field, scaled by real opening height & openable fraction.
    for o in openings:
        if not o["open"]:
            o["flow"] = 0.0
            continue
        (ax, ay), (bx, by) = o["wall"]
        L = math.hypot(bx - ax, by - ay) or 1.0
        ux_, uy_ = (bx - ax) / L, (by - ay) / L
        nxn, nyn = -uy_, ux_
        tot = 0.0
        steps = max(3, int((o["t"][1] - o["t"][0]) / cell))
        width_span = max(0.05, o["t"][1] - o["t"][0])
        for s in range(steps):
            t = o["t"][0] + (s + 0.5) * width_span / steps
            px, py = ax + ux_ * t, ay + uy_ * t
            j, i = int((px - x0) / cell), int((py - y0) / cell)
            if 0 <= i < ny and 0 <= j < nx:
                tot += (u[i, j] * nxn + v[i, j] * nyn) * width_span / steps
        # Convert 2D slice flux (m2/s) to 3D opening flow (m3/s) using physical
        # opening height and openable sash fraction (CIBSE AM10 orifice calibration).
        q_open = tot * o["height"] * o["openable_frac"] * 0.72
        o["flow"] = round(float(q_open), 4)
        o["normal"] = [round(nxn, 3), round(nyn, 3)]

    # Rooms: rasterise each, then combine solved orifice through-flow with
    # de Gids & Phaff (1982) single-sided wind-turbulence + stack buoyancy.
    rooms_out = []
    room_mask = np.zeros((ny, nx), dtype=np.int32)
    order = [r for r in level.rooms if len(r.polygon) >= 3]
    for k, r in enumerate(order, start=1):
        im = Image.new("L", (nx, ny), 0)
        _rasterise([[(p.x, p.y) for p in r.polygon]], grid, 1, im)
        m = np.asarray(im, dtype=bool) & fluid
        room_mask[m & (room_mask == 0)] = k

    for k, r in enumerate(order, start=1):
        m = room_mask == k
        inside = m & live
        rops = [o for o in openings if r.id in o["rooms"] and o["open"]]
        ext = [o for o in rops if o["exterior"]]
        volume = max(r.area, 0.5) * r.ceiling_height
        cells = int(m.sum()) or 1
        mean_raw = float(mag[inside].mean()) if inside.any() else 0.0
        still = float((mag[m] < STILL * local_speed).sum()) / cells

        if not inside.any() or not rops:
            q_m3s = 0.0
            mean_speed = 0.0
            mode = "sealed"
        else:
            # 1) Through-flow entering & leaving via openings (series orifice matching)
            q_in_ops = 0.0
            q_out_ops = 0.0
            a_in = 0.0
            a_out = 0.0
            for o in rops:
                if not o.get("normal"):
                    continue
                a_o = o["width"] * o["height"] * o["openable_frac"]
                nxn, nyn = o["normal"]
                dot_c = (r.centre.x - o["x"]) * nxn + (r.centre.y - o["y"]) * nyn
                q_into = o["flow"] if dot_c >= 0 else -o["flow"]
                if q_into > 0:
                    q_in_ops += q_into
                    a_in += a_o
                elif q_into < 0:
                    q_out_ops += -q_into
                    a_out += a_o

            # 2) Open-plan boundary inflow (rooms sharing an open arch/zero-wall edge)
            flx = fx[:, 1:-1]
            ml, mr = m[:, :-1], m[:, 1:]
            inflow_b = float(np.clip(flx[~ml & mr], 0, None).sum() + np.clip(-flx[ml & ~mr], 0, None).sum()) * cell
            fly = fy[1:-1, :]
            mb, mt = m[:-1, :], m[1:, :]
            inflow_b += float(np.clip(fly[~mb & mt], 0, None).sum() + np.clip(-fly[mb & ~mt], 0, None).sum()) * cell
            q_boundary = inflow_b * r.ceiling_height * 0.08

            faces = {_face(o, r) for o in ext}
            has_cross_openings = len(faces) >= 2 or (len(ext) >= 1 and len(rops) >= 2)

            if has_cross_openings:
                # Series-matched effective opening area A_eff = A1*A2 / sqrt(A1^2 + A2^2)
                a_ext = sum(o["width"] * o["height"] * o["openable_frac"] for o in ext)
                if a_in > 0 and a_out > 0:
                    a_eff = (a_in * a_out) / math.hypot(a_in, a_out)
                else:
                    a_all = sum(o["width"] * o["height"] * o["openable_frac"] for o in rops)
                    a_eff = a_all * 0.35
                # Fresh-air exchange is bounded by exterior openable area in series with path
                if a_ext > 0:
                    a_eff = min(a_eff, a_ext * (0.72 if len(faces) >= 2 else 0.48))
                # CIBSE AM10 Table 2.1 pressure difference: direct opposed exterior
                # openings experience higher dCp (~0.75 -> sqrt=0.87) than door-coupled rooms (~0.32 -> sqrt=0.56).
                sqrt_dcp = 0.87 if len(faces) >= 2 else 0.56
                q_ceil = CD * a_eff * local_speed * sqrt_dcp
                q_raw = max(q_in_ops, 0.5 * (q_in_ops + q_out_ops), 0.55 * q_in_ops + 0.45 * q_boundary)
                q_m3s = float(min(q_raw, q_ceil))
                mode = "cross" if (len(faces) >= 2 or (q_m3s * 3600.0 / volume) >= 3.5) else "single"
            elif ext:
                # Single-sided ventilation: de Gids & Phaff (1982) exact empirical model
                # Q = 0.5 * A_open * screen * sqrt(0.001 * U^2 + 0.0035 * H * dT + 0.01)
                a_open = sum(o["width"] * o["height"] * o["openable_frac"] for o in ext)
                h_eff = max((o["height"] for o in ext), default=1.2)
                v_eff = math.sqrt(0.001 * (local_speed ** 2) + 0.0035 * h_eff * max(0.5, abs(delta_t)) + 0.01)
                q_single = 0.5 * a_open * 0.72 * v_eff
                q_m3s = float(max(q_in_ops * 0.35, q_single))
                mode = "single"
            else:
                # Borrowed ventilation through interior doorway(s) only
                q_m3s = float(min(max(q_in_ops, q_boundary * 0.35), volume * 3.5 / 3600.0))
                mode = "borrowed"

            cross_sec = max(2.5, math.sqrt(max(r.area, 1.0)) * r.ceiling_height)
            mean_speed = float(max(mean_raw * 0.9, q_m3s / cross_sec))

        ach = float(q_m3s * 3600.0 / volume)
        speed_scale = local_speed / DEFAULT_SPEED
        if r.type.is_outdoor:
            verdict = "open"
        elif mode == "sealed" or ach < 1.5:
            verdict = "poor"
        elif (ach >= 4.0 and (mean_speed >= 0.12 * speed_scale or mode == "cross")) or ach >= 6.5:
            verdict = "good"
        elif ach >= 2.0 or mean_speed >= 0.05 * speed_scale:
            verdict = "fair"
        else:
            verdict = "poor"

        rooms_out.append({
            "id": r.id, "name": r.display_name(), "type": r.type.value, "area": round(r.area, 1),
            "polygon": [[round(p.x, 3), round(p.y, 3)] for p in r.polygon],
            "centre": [round(r.centre.x, 3), round(r.centre.y, 3)],
            "ach": round(ach, 1), "flow_m3h": round(q_m3s * 3600, 0),
            "mean_speed": round(mean_speed, 2),
            "still_share": round(still, 2), "mode": mode, "verdict": verdict,
            "habitable": r.type.is_habitable,
        })

    for o in openings:
        o.pop("wall", None)
        o.pop("t", None)
        o.pop("cut_half", None)
        o.pop("openable_frac", None)

    walls = unary_union([Polygon(p) for p in solids]).difference(unary_union([Polygon(p) for p, _k in cuts]))
    wall_polys = [g for g in getattr(walls, "geoms", [walls]) if not g.is_empty]

    habitable = [r for r in rooms_out if r["habitable"]]
    score = (
        sum(
            min(r["ach"] / 6.0, 1.0) * 0.65
            + min(r["mean_speed"] / max(COMFORT_SPEED * local_speed / DEFAULT_SPEED, 0.08), 1.0) * 0.35
            for r in habitable
        ) / len(habitable)
    ) if habitable else 0.0

    def b64(a: np.ndarray, dtype) -> str:
        return base64.b64encode(np.ascontiguousarray(a, dtype=dtype).tobytes()).decode("ascii")

    return {
        "level": level_index,
        "city": city,
        "grid": {"x0": x0, "y0": y0, "cell": cell, "nx": nx, "ny": ny},
        "wind": {
            "from": bearing,
            "speed": local_speed,
            "speed_10m": speed_10m,
            "level_height_m": round(1.6 + level_index * 3.15, 1),
            "vector": [wx, wy],
            "label": resolved_wind.value if isinstance(resolved_wind, Direction) else f"{bearing:.0f}°",
        },
        "doors_open": doors_open,
        "u": b64(u, "<f2"), "v": b64(v, "<f2"),
        "mask": b64(np.where(sealed, 2, np.where(live, 1, 0)), "u1"),
        "walls": [[[round(x, 3), round(y, 3)] for x, y in g.exterior.coords] for g in wall_polys],
        "rooms": rooms_out,
        "openings": openings,
        "summary": {
            "score": round(score, 3),
            "cross_ventilated": sum(1 for r in habitable if r["mode"] == "cross"),
            "habitable": len(habitable),
            "mean_ach": round(sum(r["ach"] for r in habitable) / max(len(habitable), 1), 1),
            "poor": [r["name"] for r in habitable if r["verdict"] == "poor"],
            "max_speed": round(float(mag.max()), 2),
            "solve_ms": round((time.perf_counter() - t_start) * 1000),
        },
    }


def _face(o: dict, room) -> str:
    """Which side of the room an opening sits on: N/S/E/W of its centre."""
    c = room.centre
    dx, dy = o["x"] - c.x, o["y"] - c.y
    return ("E" if dx > 0 else "W") if abs(dx) > abs(dy) else ("N" if dy > 0 else "S")


def best_wind(plan: FloorPlan, level_index: int, **kw) -> list[dict]:
    """Score the floor for each of the eight winds: which breeze suits this plan."""
    out = []
    for d in (Direction.N, Direction.NE, Direction.E, Direction.SE, Direction.S, Direction.SW, Direction.W, Direction.NW):
        s = solve_level(plan, level_index, wind=d, **kw)["summary"]
        out.append({"wind": d.value, "score": s["score"], "cross": s["cross_ventilated"], "mean_ach": s["mean_ach"]})
    return out


__all__ = ["best_wind", "solve_level", "wind_vector"]
