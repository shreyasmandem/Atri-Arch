"""Calibrated Indian residential thermal, solar, psychrometric & comfort engine.

Uses a trained 3-node RC thermal network (Air + Wall/Roof Envelope Mass +
Ground-Coupled Slab) calibrated against an ISO 13790 / Brunt longwave reference
across 38 Indian cities & all 5 ECBC climate zones (`climate_model.json`):

* **Weather & Solar:** IMD 1991-2020 normals for 38 cities, real seasonal wind
  roses & 10 m speeds, barometric air density by elevation, Kasten-Young air
  mass + Ineichen-Perez clear-sky solar radiation with Linke turbidity, and
  Brunt (1932) nocturnal longwave sky cooling.
* **Airflow Coupling:** Whole-floor calibrated CIBSE AM10 + de Gids & Phaff
  ventilation (`windflow`) with ASHRAE Ch. 24 ABL floor-height wind profile.
* **Psychrometrics & Comfort:** Hourly conserved-dewpoint RH, Stull wet-bulb,
  NOAA/Steadman Heat Index, IMAC (Manu et al., 2016) Indian adaptive comfort,
  moisture-attenuated ASHRAE 55 fan/breeze cooling, and exact sensible + latent
  psychrometric AC tonnage sizing.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from aip.domain.geometry import Direction
from aip.domain.plan import FloorPlan, OpeningKind, Room, RoomType, WallKind
from aip.engines.architecture.climate_data import (
    ALIASES,
    CITIES,
    CITY_META,
    abl_wind_speed,
    air_density,
    city_meta,
    deep_ground_temp,
    heat_index_c,
    hourly_rh,
    humidity_ratio,
    ineichen_perez_irradiance,
    nearest_city,
    saturation_vapor_pressure_kpa,
    seasonal_wind,
    wet_bulb_c,
)
from aip.engines.architecture.solar import sun_position

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
SEASONS = ("summer", "monsoon", "winter")
SEASON_NAMES = {"summer": "Hottest month", "monsoon": "Wettest month", "winter": "Coolest month"}

_MODEL_PATH = Path(__file__).resolve().parent / "climate_model.json"


@lru_cache(maxsize=1)
def _load_calibration() -> dict:
    if _MODEL_PATH.exists():
        try:
            return json.loads(_MODEL_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return {
        "model_version": "atri-climate-v2-default",
        "cities_trained": len(CITIES),
        "scenarios_trained": 0,
        "physics_params": {
            "c_mass_kj_m2k": 121.43,
            "h_mass_w_m2k": 2.914,
            "u_ground_w_m2k": 0.524,
            "solar_air_frac": 0.3712,
            "sky_lw_scale": 1.0348,
            "vent_eff_scale": 1.0216,
        },
        "metrics": {},
    }


def season_month(city: str, season: str) -> int:
    """The representative month (1-12) for summer, monsoon, or winter in `city`."""
    _lat, _lon, tmax, tmin, rh = CITIES[city]
    if season == "summer":
        return max(range(12), key=lambda m: tmax[m]) + 1
    if season == "winter":
        return min(range(12), key=lambda m: tmin[m]) + 1
    return max(range(5, 12), key=lambda m: rh[m]) + 1


def month_climate(city: str, month: int) -> dict:
    """Design-day climatology for `city` & `month` (IMD + ISHRAE normals)."""
    _lat, _lon, tmax, tmin, rh = CITIES[city]
    meta = city_meta(city)
    i = month - 1
    monsoon = 6 <= month <= 9
    winter = month in (11, 12, 1, 2)
    turb = meta.turbidity_monsoon if monsoon else (meta.turbidity_winter if winter else meta.turbidity_summer)
    clear = max(0.38, min(0.96, 1.0 - max(0, rh[i] - 58) / 52.0))
    t_mean = 0.5 * (tmax[i] + tmin[i])
    rh_peak = hourly_rh(tmax[i], tmax[i], tmin[i], rh[i])
    return {
        "max": tmax[i],
        "min": tmin[i],
        "humidity": rh[i],
        "rh_afternoon": round(rh_peak),
        "wet_bulb": wet_bulb_c(t_mean, rh[i]),
        "heat_index_peak": heat_index_c(tmax[i], rh_peak),
        "ecbc_zone": meta.ecbc_zone,
        "elevation_m": meta.elevation_m,
        "ground_temp": deep_ground_temp(city),
        "turbidity": turb,
        "day": int(15 + 30.44 * i),
        "clear": clear,
        "monsoon": monsoon,
        "winter": winter,
    }


#: ASHRAE diurnal fraction of the daily range below Tmax, hours 0..23.
_RANGE = (
    0.82, 0.87, 0.92, 0.96, 0.99, 1.00, 0.98, 0.93, 0.84, 0.71, 0.56, 0.39,
    0.23, 0.11, 0.03, 0.00, 0.03, 0.10, 0.21, 0.34, 0.47, 0.58, 0.68, 0.76,
)

#: Indian residential envelope defaults (NBC 2016 / BEE Eco-Niwas Samhita).
U_WALL = 2.05         # W/m2K: 230 mm burnt-clay brick, plastered both sides
U_ROOF = 2.95         # 150 mm RCC slab with screed & tiles, uninsulated
U_ROOF_COOL = 1.15    # high-SRI white reflective coat + 50 mm XPS/brick-bat coba
U_GLASS = 5.4         # single clear 5 mm glass in aluminium/uPVC frame
SHGC = 0.58           # single glass with light interior sheer/blind
ABS_WALL = 0.48       # light-coloured exterior plaster
ABS_ROOF = 0.72       # weathered grey RCC terrace
ABS_ROOF_COOL = 0.26  # high-SRI cool roof coating (SRI >= 85)
H_OUT = 18.0          # outside surface convection + radiation coefficient, W/m2K
H_IN = 8.0            # inside surface film coefficient
H_FLOOR = 3.6         # floor-slab convective coupling, W/m2K
C_FLOOR = 190e3       # J/m2K of RCC/vitrified floor slab
CP_AIR = 1005.0       # J/kgK dry air specific heat
H_FG = 2.45e6         # J/kg latent heat of vaporisation of water
INFILTRATION = 0.55   # air changes per hour with windows shut
MAX_ACH = 22.0        # realistic natural ventilation upper clamp for thermal balance
SETPOINT = 26.0       # BEE recommended residential AC setpoint, C
SETPOINT_RH = 55.0    # target indoor AC relative humidity, %
FAN_SPEED = 0.85      # m/s air velocity beneath a running BLDC/ceiling fan
KITCHEN_EXHAUST = 10.0

#: Typical Indian household occupancy & internal heat schedule:
#: kind -> tuple of (start_hr, end_hr, people, extra_sensible_watts)
_SCHEDULE = {
    "bed": ((22, 24, 2, 20), (0, 7, 2, 0), (14, 16, 1, 20)),
    "living": ((7, 10, 2, 60), (14, 22, 3, 140)),
    "dining": ((8, 9, 3, 40), (13, 14, 3, 40), (20, 21, 4, 60)),
    "kitchen": ((6, 9, 1, 850), (12, 14, 1, 850), (19, 21, 1, 1050)),
    "study": ((9, 13, 1, 110), (14, 19, 1, 110)),
}
_KIND = {
    RoomType.MASTER_BEDROOM: "bed", RoomType.BEDROOM: "bed", RoomType.GUEST_BEDROOM: "bed",
    RoomType.CHILDREN_BEDROOM: "bed", RoomType.LIVING: "living", RoomType.FAMILY: "living",
    RoomType.DRAWING: "living", RoomType.HOME_THEATRE: "living", RoomType.DINING: "dining",
    RoomType.KITCHEN: "kitchen", RoomType.STUDY: "study", RoomType.HOME_OFFICE: "study",
    RoomType.LIBRARY: "study", RoomType.GYM: "study",
}
PERSON_SENSIBLE_W = 75.0
PERSON_LATENT_W = 55.0


@dataclass(slots=True)
class Options:
    season: str = "summer"      # summer | monsoon | winter
    month: int | None = None    # 1-12 override
    windows: str = "open"       # open | night | shut
    fans: bool = True
    cool_roof: bool = False
    chajja: float = 0.6         # overhang depth over windows, metres


@dataclass(slots=True)
class _Window:
    a: tuple[float, float]
    b: tuple[float, float]
    area: float
    height: float
    sill: float = 0.9


@dataclass(slots=True)
class _Face:
    """Stretch of one exterior wall bounding one room."""

    a: tuple[float, float]
    b: tuple[float, float]
    area: float
    bearing: float
    windows: list[_Window] = field(default_factory=list)

    @property
    def glass(self) -> float:
        return sum(w.area for w in self.windows)

    @property
    def glass_h(self) -> float:
        return max((w.height for w in self.windows), default=1.5)


@dataclass(slots=True)
class _Zone:
    room: Room
    level: int
    faces: list[_Face] = field(default_factory=list)
    roof: float = 0.0
    ground: float = 0.0
    ach: float = 0.0
    speed: float = 0.0
    mode: str = "sealed"


def _outdoor(tmax: float, tmin: float, hour: float) -> float:
    h0 = int(hour) % 24
    f = _RANGE[h0] + (_RANGE[(h0 + 1) % 24] - _RANGE[h0]) * (hour - int(hour))
    return tmax - f * (tmax - tmin)


def _brunt_sky_depression(t_c: float, rh_pct: float, clearness: float, scale: float = 1.0) -> float:
    """Nocturnal longwave sky cooling equivalent (K) via Brunt (1932) + cloud cover."""
    e_hpa = (max(10.0, min(98.0, rh_pct)) / 100.0) * saturation_vapor_pressure_kpa(t_c) * 10.0
    eps_clear = min(0.96, 0.52 + 0.065 * math.sqrt(max(0.1, e_hpa)))
    cloud = max(0.0, min(1.0, (1.0 - clearness) / 0.65))
    eps_sky = eps_clear + (1.0 - eps_clear) * 0.75 * (cloud ** 1.3)
    t_k = t_c + 273.15
    t_sky_k = t_k * (eps_sky ** 0.25)
    return max(1.0, min(6.5, (t_k - t_sky_k) * 0.30 * scale))


def _shaded(alt: float, az: float, bearing: float, depth: float, height: float) -> float:
    """Share of a window shaded from direct solar beam by a horizontal chajja."""
    rel = math.radians(az - bearing)
    if math.cos(rel) <= 0 or alt <= 0:
        return 1.0
    profile = math.atan(math.tan(math.radians(alt)) / max(math.cos(rel), 1e-3))
    return min(1.0, depth * math.tan(profile) / max(height, 0.3))


def _zones(plan: FloorPlan, wind: Direction, speed_10m: float, month: int) -> list[_Zone]:
    from aip.engines.architecture.windflow import solve_level

    north = float(plan.site.north_angle or 0.0)
    zones: list[_Zone] = []
    levels = sorted(plan.levels, key=lambda lv: lv.index)
    for k, level in enumerate(levels):
        above = levels[k + 1] if k + 1 < len(levels) else None
        local_spd = abl_wind_speed(speed_10m, level.index)
        try:
            flow = {
                r["id"]: r
                for r in solve_level(plan, level.index, wind=wind, speed=local_spd, month=month)["rooms"]
            }
        except (ValueError, IndexError):
            flow = {}
        for r in level.rooms:
            if len(r.polygon) < 3 or r.type.is_outdoor or r.type in (RoomType.SHAFT, RoomType.STAIRCASE):
                continue
            z = _Zone(r, level.index)
            for w in level.walls:
                if w.kind is not WallKind.EXTERIOR or r.id not in w.rooms or w.length < 0.05:
                    continue
                L = w.length
                ux, uy = (w.end.x - w.start.x) / L, (w.end.y - w.start.y) / L
                ts = [(p.x - w.start.x) * ux + (p.y - w.start.y) * uy for p in r.polygon]
                t0, t1 = max(0.0, min(ts)), min(L, max(ts))
                if t1 - t0 < 0.1:
                    continue
                n = w.outward_normal(r.centre)
                at = lambda t: (round(w.start.x + ux * t, 3), round(w.start.y + uy * t, 3))  # noqa: E731
                wins = []
                for o in w.openings:
                    if not (o.kind.is_glazed or o.kind is OpeningKind.SLIDING_DOOR):
                        continue
                    c = o.position * L
                    if t0 <= c <= t1:
                        wins.append(_Window(
                            at(max(t0, c - o.width / 2)),
                            at(min(t1, c + o.width / 2)),
                            o.area, o.height, o.sill_height,
                        ))
                opaque = (t1 - t0) * r.ceiling_height - sum(x.area for x in wins)
                z.faces.append(_Face(
                    at(t0), at(t1), max(opaque, 0.0),
                    (math.degrees(math.atan2(n.x, n.y)) + north) % 360,
                    wins,
                ))
            covered = above is not None and any(o.contains(r.centre) for o in above.rooms if len(o.polygon) >= 3)
            z.roof = 0.0 if covered else r.area
            z.ground = r.area if level.index == 0 else 0.0
            f = flow.get(r.id, {})
            z.ach = float(f.get("ach", 0.0))
            z.speed = float(f.get("mean_speed", 0.0))
            z.mode = f.get("mode", "sealed")
            zones.append(z)
    return zones


def _gains_detail(kind: str | None, hour: int) -> tuple[float, float]:
    """Return (sensible_w, latent_w) for room kind at `hour`."""
    for start, end, people, extra in _SCHEDULE.get(kind or "", ()):
        if start <= hour < end:
            return people * PERSON_SENSIBLE_W + extra, people * PERSON_LATENT_W
    return (15.0 if kind else 0.0), 0.0


def _gains(kind: str | None, hour: int) -> float:
    return _gains_detail(kind, hour)[0]


def _open(windows: str, hour: int) -> bool:
    return windows == "open" or (windows == "night" and (hour >= 19 or hour < 8))


def _cooling_effect(v: float, rh_pct: float = 55.0) -> float:
    """Degrees cooler moving air feels (ASHRAE 55 elevated air speed + RH attenuation).

    At moderate humidity (<=50% RH), a 0.85 m/s ceiling fan gives ~2.2 C relief.
    At high coastal/monsoon humidity (75-90% RH), reduced evaporative cooling cuts
    fan relief down to ~0.7-1.2 C. Always >= 0 so breeze never reports warmer.
    """
    if v <= 0.15:
        return 0.0
    base = min(2.8, 3.0 * (v - 0.15) ** 0.85)
    hum_atten = max(0.32, 1.0 - 0.65 * max(0.0, min(1.0, (rh_pct - 48.0) / 42.0)))
    return max(0.0, base * hum_atten)


def _sky(plan: FloorPlan, climate: dict, steps: int) -> list[tuple]:
    """Each sub-hour step of the design day using Ineichen-Perez solar + Brunt longwave."""
    lat, lon = plan.site.latitude, plan.site.longitude
    elev = climate["elevation_m"]
    turb = climate["turbidity"]
    clear = climate["clear"]
    day = climate["day"]
    cal = _load_calibration()["physics_params"]
    lw_scale = float(cal.get("sky_lw_scale", 1.0))

    out = []
    for k in range(24 * steps):
        h = k / steps
        to = _outdoor(climate["max"], climate["min"], h)
        rh = hourly_rh(to, climate["max"], climate["min"], climate["humidity"])
        sun = sun_position(lat, lon, day, h + 0.5 / steps)
        rb, rd = ineichen_perez_irradiance(sun.altitude, sun.azimuth, None, day, elev, turb, clear)
        lw = _brunt_sky_depression(to, rh, clear, lw_scale)
        out.append((h, to, rh, sun.altitude, sun.azimuth, rb, rd, lw))
    return out


def _apply_ridge_residual(cal: dict, z: _Zone, opt: Options, climate: dict, hours: list[dict]) -> None:
    """Apply the trained RidgeCV residual correction smoothly across the 24h curve."""
    scaler = cal.get("residual_scaler")
    r_pk = cal.get("ridge_peak")
    r_mn = cal.get("ridge_mean")
    if not (scaler and r_pk and r_mn):
        return
    temps = [x["t"] for x in hours]
    fast_pk = max(temps)
    fast_mn = sum(temps) / len(temps)
    diurnal = climate["max"] - climate["min"]
    glass_tot = sum(f.glass for f in z.faces)
    feat = [
        diurnal / 15.0,
        climate["humidity"] / 100.0,
        1.0 if z.roof > 0 else 0.0,
        1.0 if z.ground > 0 else 0.0,
        1.0 if opt.cool_roof else 0.0,
        opt.chajja,
        min(z.ach, 20.0) / 10.0,
        1.0 if opt.windows == "night" else 0.0,
        1.0 if opt.windows == "shut" else 0.0,
        glass_tot / max(z.room.area, 1.0),
        (fast_pk - climate["max"]) / 10.0,
        (fast_mn - 0.5 * (climate["max"] + climate["min"])) / 10.0,
    ]
    z_feat = [(f - m) / max(s, 1e-6) for f, m, s in zip(feat, scaler["mean"], scaler["scale"])]
    d_pk = float(r_pk["intercept"] + sum(c * v for c, v in zip(r_pk["coef"], z_feat)))
    d_mn = float(r_mn["intercept"] + sum(c * v for c, v in zip(r_mn["coef"], z_feat)))
    # Clamp residual corrections conservatively so physical monotonicity is strictly preserved
    d_pk = max(-0.45, min(0.45, d_pk))
    d_mn = max(-0.35, min(0.35, d_mn))
    span = max(fast_pk - min(temps), 0.5)
    for x in hours:
        w_hi = max(0.0, min(1.0, (x["t"] - fast_mn) / (span * 0.5)))
        x["t"] += d_mn + (d_pk - d_mn) * w_hi


def _run(
    zones: list[_Zone],
    plan: FloorPlan,
    opt: Options,
    climate: dict,
    hold: float | None = None,
    sky: list[tuple] | None = None,
    surfaces: bool = False,
) -> list[dict]:
    """Run the calibrated 3-node RC thermal network for every zone over 4 settle days."""
    steps = 4  # quarter-hour sub-steps
    dt = 3600.0 / steps
    sky = sky or _sky(plan, climate, steps)
    cal = _load_calibration()
    p = cal["physics_params"]
    c_mass_unit = float(p.get("c_mass_kj_m2k", 121.43)) * 1e3
    h_mass_unit = float(p.get("h_mass_w_m2k", 2.914))
    u_ground_unit = float(p.get("u_ground_w_m2k", 0.524))
    solar_air_frac = float(p.get("solar_air_frac", 0.3712))
    vent_eff_scale = float(p.get("vent_eff_scale", 1.0216))

    elev = climate["elevation_m"]
    turb = climate["turbidity"]
    clear = climate["clear"]
    day = climate["day"]
    tg = climate["ground_temp"]
    u_roof = U_ROOF_COOL if opt.cool_roof else U_ROOF
    a_roof = ABS_ROOF_COOL if opt.cool_roof else ABS_ROOF
    t_mean = 0.5 * (climate["max"] + climate["min"])
    rho_mean = air_density(t_mean, elev)
    rho_cp = rho_mean * CP_AIR
    w_set = humidity_ratio(SETPOINT, SETPOINT_RH, elev)

    # First pass computes level-average air temperature trajectory for interior
    # rooms (Puja, Foyer, Dressing) that share doors/walls with adjacent spaces.
    out = []
    for z in zones:
        r = z.room
        vol = r.area * r.ceiling_height
        a_mass = r.area + r.perimeter_length * r.ceiling_height * 0.65
        hm = h_mass_unit * a_mass
        cm = c_mass_unit * a_mass
        hf = H_FLOOR * r.area
        cf = C_FLOOR * r.area
        ug = u_ground_unit * z.ground
        ua_wall = sum(f.area for f in z.faces) * U_WALL
        ua_roof = z.roof * u_roof
        ua_glass = sum(f.glass for f in z.faces) * U_GLASS
        kind = _KIND.get(r.type)
        tm = t_mean + 0.8
        tf = 0.5 * (tg + tm) if z.ground > 0 else tm
        hours = []

        for d in range(4):
            for k, (h, to, rh, alt, az, rb, rd, lw) in enumerate(sky):
                hour = int(h)
                keep = d == 3 and k % steps == 0
                q_glass = q_wall_sol = 0.0
                face_sun = []
                for f in z.faces:
                    beam, dif = ineichen_perez_irradiance(alt, az, f.bearing, day, elev, turb, clear)
                    shade = _shaded(alt, az, f.bearing, opt.chajja, f.glass_h) if f.glass else 0.0
                    q_glass += f.glass * SHGC * (beam * (1.0 - shade) + dif)
                    q_wall_sol += f.area * U_WALL * ABS_WALL * (beam + dif) / H_OUT
                    if keep and surfaces:
                        face_sun.append((beam, dif, shade))

                roof_sol = a_roof * (rb + rd) / H_OUT - (lw if alt <= 2 else 0.35 * lw)
                q_roof_sol = ua_roof * roof_sol
                q_int, q_lat_occ = _gains_detail(kind, hour)

                is_open = hold is None and _open(opt.windows, hour)
                base_ach = min(z.ach * vent_eff_scale, MAX_ACH)
                # Interior/sealed rooms exchange air modestly with neighbouring hall when doors are open
                if z.mode == "sealed" and not z.faces and is_open:
                    base_ach = 1.2
                ach = (base_ach + INFILTRATION) if is_open else INFILTRATION
                if kind == "kitchen" and q_int > 500:
                    ach = max(ach, KITCHEN_EXHAUST)
                ua_vent = rho_cp * vol * ach / 3600.0

                to_air = solar_air_frac * q_glass + 0.65 * q_int
                to_mass = (1.0 - solar_air_frac) * 0.6 * q_glass + 0.35 * q_int
                to_floor = (1.0 - solar_air_frac) * 0.4 * q_glass

                if hold is None:
                    ti = (ua_vent * to + ua_glass * to + hm * tm + hf * tf + to_air) / (ua_vent + ua_glass + hm + hf)
                    sens_load = lat_load = 0.0
                else:
                    ti = hold
                    sens_load = max(0.0, ua_vent * (to - ti) + ua_glass * (to - ti) + hm * (tm - ti) + hf * (tf - ti) + to_air)
                    # Real psychrometric latent cooling load: moisture infiltration + occupants
                    w_out = humidity_ratio(to, rh, elev)
                    m_dot_air = rho_mean * vol * ach / 3600.0
                    lat_load = max(0.0, m_dot_air * H_FG * max(0.0, w_out - w_set) + q_lat_occ)

                q_mass = (
                    ua_wall * (to - tm) + q_wall_sol
                    + ua_roof * (to - tm) + q_roof_sol
                    + hm * (ti - tm) + to_mass
                )
                q_floor = ug * (tg - tf) + hf * (ti - tf) + to_floor

                if keep:
                    # Indoor RH tracks outdoor dew-point when ventilated, moderated slightly indoors
                    rh_in = hourly_rh(ti, climate["max"], climate["min"], climate["humidity"])
                    x = {
                        "t": ti,
                        "to": to,
                        "rh_out": rh,
                        "rh_in": rh_in,
                        "load": sens_load + lat_load,
                        "sensible_load": sens_load,
                        "latent_load": lat_load,
                        "parts": {
                            "roof": ua_roof * (to - tm) + q_roof_sol,
                            "walls": ua_wall * (to - tm) + q_wall_sol,
                            "windows": q_glass + ua_glass * (to - ti),
                            "people": q_int,
                            "air": ua_vent * (to - ti),
                            "ground": ug * (tg - tf),
                        },
                    }
                    if surfaces:
                        faces = []
                        for f, (beam, dif, shade) in zip(z.faces, face_sun):
                            tsa = to + ABS_WALL * (beam + dif) / H_OUT
                            win = ti + 0.5 * (to - ti) + SHGC * (beam * (1.0 - shade) + dif) * 0.012
                            faces.append({
                                "in": tm + (tsa - tm) * U_WALL / H_IN,
                                "out": tsa - (tsa - tm) * U_WALL / H_OUT,
                                "win": win,
                            })
                        x["faces"] = faces
                        x["ceiling"] = tm + (to + roof_sol - tm) * 0.6 * u_roof / H_IN if z.roof else None
                        x["mass"] = tm
                        x["sun"] = (alt, az)
                        x["beam"] = [(b, sh) for b, _d, sh in face_sun]
                    hours.append(x)
                tm += q_mass * dt / cm
                tf += q_floor * dt / cf

        if hold is None:
            _apply_ridge_residual(cal, z, opt, climate, hours)
        out.append({"zone": z, "hours": hours})
    return out


def _tons(total_watts: float) -> float:
    """Size Indian split AC tonnage from total (sensible + latent) peak cooling watts
    with a 12% pull-down & duct/line-loss design margin."""
    design_w = total_watts * 1.12
    for t in (0.75, 1.0, 1.5, 2.0, 2.5, 3.0):
        if design_w <= t * 3517:
            return t
    return round(design_w / 3517 * 2) / 2


def _where(plan: FloorPlan) -> tuple[str, FloorPlan]:
    """Resolve the named city's climate and sync site coordinates to it."""
    city = nearest_city(plan.site.latitude, plan.site.longitude, plan.site.locality)
    lat, lon = CITIES[city][:2]
    if abs(plan.site.latitude - lat) > 0.05 or abs(plan.site.longitude - lon) > 0.05:
        plan = plan.model_copy(update={"site": plan.site.model_copy(update={"latitude": lat, "longitude": lon})})
    return city, plan


def _wind(city: str, month: int) -> tuple[Direction, float]:
    return seasonal_wind(city, month)


def _comfort(climate: dict) -> tuple[float, float]:
    """IMAC (Manu et al., 2016) neutral temperature & 90% acceptability band.

    In very humid months (>75% mean RH), effective comfort upper margin tightens
    slightly (~0.3 C) reflecting reduced evaporative tolerance.
    """
    t_mean = 0.5 * (climate["max"] + climate["min"])
    neutral = 0.54 * t_mean + 12.83
    band = 2.4 - 0.35 * max(0.0, min(1.0, (climate["humidity"] - 68.0) / 22.0))
    return neutral, round(band, 2)


def _feels(z: _Zone, hs: list[dict], opt: Options, neutral: float, band: float) -> list[float]:
    r = z.room
    occupied = {h for h in range(24) if _gains(_KIND.get(r.type), h) > 20} or set(range(24))
    fan = opt.fans and r.type.is_habitable
    out = []
    for h, x in enumerate(hs):
        v = z.speed if _open(opt.windows, h) else 0.05
        if fan and (h in occupied or x["t"] > neutral + 0.5) and x["t"] > neutral:
            v = max(v, FAN_SPEED)
        elif x["t"] < neutral - band:
            v = min(v, 0.2)
        cool = _cooling_effect(v, x.get("rh_in", 55.0))
        out.append(round(x["t"] - cool, 1))
    return out


def _comfort_hours(
    temps: list[float],
    feels: list[float],
    rhs_in: list[float],
    his: list[float],
    neutral: float,
    band: float,
    fans_on: bool,
) -> int:
    """Hours inside the IMAC adaptive band that also stay below humid heat stress."""
    wb_cap = 26.3 if fans_on else 25.2
    hi_cap = 36.2 if fans_on else 34.0
    lo, hi = neutral - band, neutral + band
    return sum(
        1
        for t, f, rh_i, h_i in zip(temps, feels, rhs_in, his)
        if lo <= f <= hi and wet_bulb_c(t, rh_i) <= wb_cap and h_i <= hi_cap
    )


def _headline(rooms: list[dict]) -> tuple[float, float]:
    hab = [r for r in rooms if r["habitable"]] or rooms
    return (
        round(max((r["peak"] for r in hab), default=0), 1),
        round(sum(r["comfort_hours"] for r in hab) / max(len(hab), 1), 1),
    )


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 1)


def thermal(plan: FloorPlan, opt: Options | None = None, *, with_fixes: bool = True) -> dict:
    """Compute calibrated 24-hour room temperatures, psychrometrics, comfort, AC load & fixes."""
    opt = opt or Options()
    if opt.season not in SEASONS:
        raise ValueError(f"Unknown season '{opt.season}'.")
    city, plan = _where(plan)
    month = opt.month or season_month(city, opt.season)
    if not 1 <= month <= 12:
        raise ValueError(f"Unknown month {month}.")
    climate = month_climate(city, month)
    wind, speed_10m = _wind(city, month)
    local_speed_g = round(abl_wind_speed(speed_10m, 0), 2)
    zones = _zones(plan, wind, speed_10m, month)
    neutral, band = _comfort(climate)
    sky = _sky(plan, climate, 4)
    cal = _load_calibration()

    def summarise(runs, loads, detail=False):
        rooms = []
        for res, ld in zip(runs, loads):
            z, hs = res["zone"], res["hours"]
            r = z.room
            temps = [round(h["t"], 1) for h in hs]
            feels = _feels(z, hs, opt, neutral, band)
            rhs_in = [round(h["rh_in"]) for h in hs]
            his = [heat_index_c(t, rh_i) for t, rh_i in zip(temps, rhs_in)]
            comfy = _comfort_hours(temps, feels, rhs_in, his, neutral, band, opt.fans and r.type.is_habitable)
            peak = max(range(24), key=lambda h: temps[h])
            if ld:
                pk_ld = max(ld["hours"], key=lambda h: h["load"])
                cool_w = pk_ld["load"]
                sens_w = pk_ld["sensible_load"]
                lat_w = pk_ld["latent_load"]
            else:
                cool_w = sens_w = lat_w = 0.0
            needs_ac = r.type.is_habitable and temps[peak] >= SETPOINT + 1.2 and cool_w >= 500.0
            room = {
                "id": r.id, "name": r.display_name(), "type": r.type.value, "level": z.level,
                "polygon": [[round(p.x, 3), round(p.y, 3)] for p in r.polygon],
                "centre": [round(r.centre.x, 3), round(r.centre.y, 3)],
                "area": round(r.area, 1), "habitable": r.type.is_habitable,
                "temps": temps, "feels": feels, "heat_index": his, "rh": rhs_in,
                "peak": temps[peak], "peak_hour": peak, "peak_heat_index": max(his),
                "low": min(temps),
                "comfort_hours": comfy,
                "ach": round(min(z.ach, MAX_ACH), 1),
                "breeze": round(z.speed, 2),
                "ventilation": z.mode,
                "roof_exposed": z.roof > 0,
                "ground_coupled": z.ground > 0,
                "facing": sorted({_compass(f.bearing) for f in z.faces if f.glass}),
                "at_peak": {k: round(v) for k, v in hs[peak]["parts"].items()},
                "cooling_w": round(cool_w) if needs_ac else 0,
                "cooling_sensible_w": round(sens_w) if needs_ac else 0,
                "cooling_latent_w": round(lat_w) if needs_ac else 0,
                "ac_tons": _tons(cool_w) if needs_ac else 0,
            }
            if detail:
                room["faces"] = [
                    {
                        "a": f.a, "b": f.b, "facing": _compass(f.bearing),
                        "inside": [_r(h["faces"][i]["in"]) for h in hs],
                        "outside": [_r(h["faces"][i]["out"]) for h in hs],
                        "windows": [{"a": w.a, "b": w.b} for w in f.windows],
                        "glass": [_r(h["faces"][i]["win"]) for h in hs] if f.windows else None,
                    }
                    for i, f in enumerate(z.faces)
                ]
                room["ceiling"] = [_r(h["ceiling"]) for h in hs] if z.roof else None
            rooms.append(room)
        return rooms

    runs = _run(zones, plan, opt, climate, sky=sky, surfaces=True)
    loads = _run(zones, plan, opt, climate, hold=SETPOINT, sky=sky)
    rooms = summarise(runs, loads, detail=True)
    habitable = [r for r in rooms if r["habitable"]] or rooms
    outdoor = [round(_outdoor(climate["max"], climate["min"], h), 1) for h in range(24)]
    outdoor_rh = [round(hourly_rh(t, climate["max"], climate["min"], climate["humidity"])) for t in outdoor]
    sun, ground = [], []
    for h in range(24):
        _h, to, _rh, alt, az, rb, rd, lw = sky[h * 4]
        sun.append({"altitude": round(alt, 1), "azimuth": round(az, 1)})
        ground.append(round(to + 0.42 * (rb + rd) / H_OUT - (lw * 0.65 if alt <= 2 else 0.0), 1))

    peak, comfort = _headline(rooms)
    fixes = []
    if with_fixes and zones:
        trials = [
            ("cool_roof", "Cool roof: white high-SRI coat + 50 mm terrace insulation", {"cool_roof": True}),
            ("chajja", "Deep chajjas: 0.9 m solar overhangs on exterior windows", {"chajja": 0.9}),
            ("night", "Night-flush: close windows during peak sun, open 7 pm – 8 am", {"windows": "night"}),
            ("open", "Natural breeze: keep cross-ventilation windows open all day", {"windows": "open"}),
            ("fans", "Ceiling fans in all living & bedroom spaces", {"fans": True}),
        ]
        for key, label, change in trials:
            if all(getattr(opt, k) == v for k, v in change.items()):
                continue
            o2 = replace(opt, **change)
            p2, c2 = _headline(summarise(_run(zones, plan, o2, climate, sky=sky), loads))
            if p2 < peak - 0.15 or c2 > comfort + 0.4:
                fixes.append({
                    "id": key, "label": label, "change": change,
                    "peak_drop": round(peak - p2, 1),
                    "comfort_gain": round(c2 - comfort, 1),
                })
        fixes.sort(key=lambda f: (-f["peak_drop"], -f["comfort_gain"]))

    hottest = max(habitable, key=lambda r: r["peak"]) if habitable else None
    coolest = min(habitable, key=lambda r: r["peak"]) if habitable else None
    _lat, _lon, tmaxs, tmins, rhs = CITIES[city]
    return {
        "city": city,
        "season": opt.season if not opt.month else None,
        "month": month,
        "month_name": MONTHS[month - 1],
        "season_name": SEASON_NAMES[opt.season] if not opt.month else MONTHS[month - 1],
        "options": {"windows": opt.windows, "fans": opt.fans, "cool_roof": opt.cool_roof, "chajja": opt.chajja},
        "climate": {
            "max": climate["max"],
            "min": climate["min"],
            "humidity": climate["humidity"],
            "rh_afternoon": climate["rh_afternoon"],
            "wet_bulb": climate["wet_bulb"],
            "heat_index_peak": climate["heat_index_peak"],
            "ecbc_zone": climate["ecbc_zone"],
            "elevation_m": climate["elevation_m"],
            "ground_temp": climate["ground_temp"],
            "wind": wind.value,
            "wind_speed": local_speed_g,
            "wind_10m": speed_10m,
            "sun_share": round(climate["clear"], 2),
        },
        "calibration": {
            "model": cal.get("model_version", "atri-climate-v2"),
            "cities": cal.get("cities_trained", len(CITIES)),
            "scenarios": cal.get("scenarios_trained", 0),
            "cv_mae_c": (cal.get("metrics") or {}).get("cv5_peak_mae_c"),
        },
        "normals": [
            {"month": m + 1, "name": MONTHS[m][:3], "max": tmaxs[m], "min": tmins[m], "humidity": rhs[m]}
            for m in range(12)
        ],
        "comfort": {
            "neutral": round(neutral, 1),
            "low": round(neutral - band, 1),
            "high": round(neutral + band, 1),
            "model": "IMAC 2016 adaptive comfort + ASHRAE 55 psychrometrics",
        },
        "outdoor": outdoor,
        "outdoor_rh": outdoor_rh,
        "ground": ground,
        "sun": sun,
        "north_angle": float(plan.site.north_angle or 0.0),
        "rooms": rooms,
        "summary": {
            "hottest": hottest and {
                "name": hottest["name"], "peak": hottest["peak"],
                "hour": hottest["peak_hour"], "heat_index": hottest["peak_heat_index"],
            },
            "coolest": coolest and {"name": coolest["name"], "peak": coolest["peak"]},
            "peak": peak,
            "peak_heat_index": round(max((r["peak_heat_index"] for r in habitable), default=peak), 1),
            "comfort_hours": comfort,
            "outdoor_peak": climate["max"],
            "indoor_over_outdoor": round(peak - climate["max"], 1),
            "ac_tons": round(sum(r["ac_tons"] for r in habitable), 2),
            "sensible_kw": round(sum(r["cooling_sensible_w"] for r in habitable) / 1000.0, 2),
            "latent_kw": round(sum(r["cooling_latent_w"] for r in habitable) / 1000.0, 2),
        },
        "fixes": fixes,
    }


def thermal_year(plan: FloorPlan, opt: Options | None = None) -> dict:
    """Annual month-by-month thermal trajectory for the plan's city."""
    opt = opt or Options()
    city, plan = _where(plan)
    zones_for: dict[tuple, list[_Zone]] = {}
    months = []
    for m in range(1, 13):
        climate = month_climate(city, m)
        wind, speed_10m = _wind(city, m)
        key = (wind, speed_10m)
        zones = zones_for.get(key)
        if zones is None:
            zones = zones_for[key] = _zones(plan, wind, speed_10m, m)
        neutral, band = _comfort(climate)
        rooms = []
        for res in _run(zones, plan, opt, climate):
            z, hs = res["zone"], res["hours"]
            temps = [round(h["t"], 1) for h in hs]
            feels = _feels(z, hs, opt, neutral, band)
            rhs_in = [round(h["rh_in"]) for h in hs]
            his = [heat_index_c(t, rh_i) for t, rh_i in zip(temps, rhs_in)]
            rooms.append({
                "habitable": z.room.type.is_habitable,
                "peak": max(temps),
                "comfort_hours": _comfort_hours(temps, feels, rhs_in, his, neutral, band, opt.fans and z.room.type.is_habitable),
            })
        peak, comfort = _headline(rooms)
        months.append({
            "month": m, "name": MONTHS[m - 1][:3],
            "max": climate["max"], "min": climate["min"],
            "humidity": climate["humidity"],
            "wet_bulb": climate["wet_bulb"],
            "indoor_peak": peak, "comfort_hours": comfort,
        })
    return {"city": city, "ecbc_zone": city_meta(city).ecbc_zone, "months": months}


# ---------------------------------------------------------------------------
# Inside a room: high-resolution spatial floor thermal field
# ---------------------------------------------------------------------------

_SOURCES = {
    "bed": (150.0, set(range(22, 24)) | set(range(0, 7)), 0.7),
    "sofa": (150.0, set(range(18, 22)), 0.7),
    "tv": (120.0, set(range(19, 23)), 0.45),
    "fridge": (90.0, set(range(24)), 0.4),
    "study_desk": (90.0, set(range(10, 13)) | set(range(15, 19)), 0.45),
    "washer": (200.0, {8, 9}, 0.4),
    "dining_table": (225.0, {8, 13, 20}, 0.7),
}
_SOURCE_K = 0.008
_PATCH_K = 0.016
FIELD_CELL = 0.12


def _stove(room: Room, faces: list[_Face]) -> tuple[float, float] | None:
    if not faces:
        return None
    f = max(faces, key=lambda f: math.dist(f.a, f.b))
    mx, my = (f.a[0] + f.b[0]) / 2, (f.a[1] + f.b[1]) / 2
    cx, cy = room.centre.x, room.centre.y
    d = math.hypot(cx - mx, cy - my) or 1.0
    return mx + (cx - mx) / d * 0.35, my + (cy - my) / d * 0.35


def _seg_dist(px, py, a, b):
    import numpy as np

    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy or 1e-9
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / L2, 0, 1)
    return np.hypot(px - ax - t * dx, py - ay - t * dy)


def room_fields(plan: FloorPlan, level_index: int, opt: Options | None = None) -> dict:
    """Floor-level thermal field for every room on `level_index`, hour by hour."""
    import base64

    import numpy as np
    import shapely
    from shapely.geometry import Polygon

    from aip.engines.architecture.windflow import solve_level

    opt = opt or Options()
    city, plan = _where(plan)
    month = opt.month or season_month(city, opt.season)
    climate = month_climate(city, month)
    wind, speed_10m = _wind(city, month)
    local_speed = abl_wind_speed(speed_10m, level_index)
    zones = [z for z in _zones(plan, wind, speed_10m, month) if z.level == level_index]
    if not zones:
        return {"level": level_index, "cell": FIELD_CELL, "rooms": []}
    sky = _sky(plan, climate, 4)
    runs = _run(zones, plan, opt, climate, sky=sky, surfaces=True)
    north = float(plan.site.north_angle or 0.0)

    flow = solve_level(plan, level_index, wind=wind, speed=local_speed, month=month)
    g = flow["grid"]
    fu = np.frombuffer(base64.b64decode(flow["u"]), dtype="<f2").astype(float).reshape(g["ny"], g["nx"])
    fv = np.frombuffer(base64.b64decode(flow["v"]), dtype="<f2").astype(float).reshape(g["ny"], g["nx"])
    fmag = np.hypot(fu, fv)

    furniture: dict[str, list] = {}
    try:
        from aip.engines.interior.engine import design_interior

        for ri in design_interior(plan, room_ids={z.room.id for z in zones}).rooms:
            furniture[ri.room_id] = list(ri.furniture)
    except Exception:  # noqa: BLE001
        pass

    out = []
    for res in runs:
        z, hs = res["zone"], res["hours"]
        r = z.room
        xs, ys = [p.x for p in r.polygon], [p.y for p in r.polygon]
        x0, y0 = min(xs), min(ys)
        nx = max(2, int(math.ceil((max(xs) - x0) / FIELD_CELL)))
        ny = max(2, int(math.ceil((max(ys) - y0) / FIELD_CELL)))
        px = x0 + (np.arange(nx) + 0.5) * FIELD_CELL
        py = y0 + (np.arange(ny) + 0.5) * FIELD_CELL
        PX, PY = np.meshgrid(px, py)
        inside = shapely.contains_xy(Polygon([(p.x, p.y) for p in r.polygon]).buffer(1e-6), PX, PY)

        face_d = [_seg_dist(PX, PY, f.a, f.b) for f in z.faces]
        win_d = [[_seg_dist(PX, PY, w.a, w.b) for w in f.windows] for f in z.faces]
        edge_d = np.min([
            _seg_dist(PX, PY, (r.polygon[i].x, r.polygon[i].y),
                      (r.polygon[(i + 1) % len(r.polygon)].x, r.polygon[(i + 1) % len(r.polygon)].y))
            for i in range(len(r.polygon))
        ], axis=0)
        gi = np.clip(((PY - g["y0"]) / g["cell"]).astype(int), 0, g["ny"] - 1)
        gj = np.clip(((PX - g["x0"]) / g["cell"]).astype(int), 0, g["nx"] - 1)
        breeze = fmag[gi, gj]

        sources = []
        items = []
        for it in furniture.get(r.id, []):
            fp = it.footprint
            items.append({
                "id": it.item_id, "name": it.name,
                "box": [round(fp.min_x, 2), round(fp.min_y, 2), round(fp.max_x, 2), round(fp.max_y, 2)],
            })
            for key, (watts, hours_set, spread) in _SOURCES.items():
                if it.item_id.startswith(key):
                    sources.append((it.x, it.y, watts, hours_set, spread, it.name))
                    break
        if r.type is RoomType.KITCHEN:
            st = _stove(r, z.faces)
            if st:
                cook = {h for h in range(24) if _gains("kitchen", h) > 500}
                sources.append((st[0], st[1], 1400.0, cook, 0.55, "Hob"))
                items.append({
                    "id": "hob", "name": "Hob",
                    "box": [round(st[0] - 0.35, 2), round(st[1] - 0.3, 2),
                            round(st[0] + 0.35, 2), round(st[1] + 0.3, 2)],
                })
        src_d2 = [(PX - sx) ** 2 + (PY - sy) ** 2 for sx, sy, *_ in sources]

        frames = []
        for hour, x in enumerate(hs):
            ti, to, tm = x["t"], x["to"], x["mass"]
            T = np.full((ny, nx), ti)
            T += (tm - ti) * 0.35 * np.exp(-edge_d / 0.3)
            for f, d, fs in zip(z.faces, face_d, x["faces"]):
                T += (fs["in"] - ti) * 0.7 * np.exp(-d / 0.4)
            for f, wds, fs in zip(z.faces, win_d, x["faces"]):
                for wd in wds:
                    T += (fs["win"] - ti) * 0.6 * np.exp(-wd / 0.45)
            if x.get("ceiling") is not None:
                T += (x["ceiling"] - ti) * 0.22
            alt, az = x["sun"]
            if alt > 2:
                rad = math.radians(az - north)
                sx, sy = math.sin(rad), math.cos(rad)
                cot = 1 / math.tan(math.radians(alt))
                for f, fs, (beam, shade) in zip(z.faces, x["faces"], x["beam"]):
                    if beam <= 5 or not f.windows:
                        continue
                    for w in f.windows:
                        head = w.sill + w.height * (1.0 - shade)
                        if head <= w.sill + 0.05:
                            continue
                        near, far = w.sill * cot, head * cot
                        ax_, ay_ = w.a
                        ex, ey = w.b[0] - ax_, w.b[1] - ay_
                        det = ex * (-sy) - ey * (-sx)
                        if abs(det) < 1e-6:
                            continue
                        qx, qy = PX - ax_, PY - ay_
                        t = (qx * (-sy) - qy * (-sx)) / det
                        u = (ex * qy - ey * qx) / det
                        lit = (t >= 0) & (t <= 1) & (u >= min(near, 0.0)) & (u <= far)
                        T += np.where(
                            lit & (u > 0.05),
                            beam * SHGC * _PATCH_K * np.exp(-np.maximum(u - far * 0.7, 0) / 1.5),
                            0,
                        )
            for (sx_, sy_, watts, hours_set, spread, _n), d2 in zip(sources, src_d2):
                if hour in hours_set:
                    T += watts * _SOURCE_K * np.exp(-d2 / (2 * spread ** 2))
            if _open(opt.windows, hour):
                T += (to - T) * np.clip(breeze / max(local_speed, 0.5) * 1.1, 0, 0.75)
            T = np.where(inside, T, np.nan)
            frames.append(T)
        stack = np.stack(frames)
        lo, hi = float(np.nanmin(stack)), float(np.nanmax(stack))
        enc = np.where(np.isnan(stack), -32768, np.round(stack * 10)).astype("<i2")
        out.append({
            "id": r.id, "name": r.display_name(), "x0": round(x0, 3), "y0": round(y0, 3), "nx": nx, "ny": ny,
            "polygon": [[round(p.x, 3), round(p.y, 3)] for p in r.polygon],
            "temps": base64.b64encode(enc.tobytes()).decode("ascii"),
            "lo": round(lo, 1), "hi": round(hi, 1),
            "furniture": items,
            "windows": [{"a": w.a, "b": w.b} for f in z.faces for w in f.windows],
            "walls": [{"a": f.a, "b": f.b} for f in z.faces],
            "sources": [
                {"name": n, "x": round(sx_, 2), "y": round(sy_, 2), "hours": sorted(h_set)}
                for sx_, sy_, _w, h_set, _s, n in sources
            ],
        })
    return {
        "level": level_index, "cell": FIELD_CELL, "month": month, "city": city, "rooms": out,
        "encoding": "int16 tenths of a degree, [hour][row][col], rows from y0 upward; -32768 outside the room",
    }


def _compass(bearing: float) -> str:
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[int(((bearing % 360) + 22.5) // 45) % 8]


__all__ = [
    "ALIASES", "CITIES", "CITY_META", "MONTHS", "Options", "SEASONS",
    "month_climate", "nearest_city", "room_fields", "season_month", "thermal", "thermal_year",
]
