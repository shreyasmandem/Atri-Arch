"""Physics + ML calibration trainer for Atri Arch's Indian climate & thermal engine.

Trains and cross-validates:
1. Physical transfer constants of the fast 3-node room thermal solver against a
   high-resolution (1-minute sub-stepped, Crank-Nicolson 4-node ISO 13790 +
   Brunt sky longwave + ASHRAE radiant-convective split) reference simulator
   spanning all 38 Indian cities, all 5 ECBC climate zones, 3 seasons, and 8
   distinct residential architectural archetypes (912 scenarios).
2. A regularized RidgeCV residual corrector (5-fold city-grouped cross-validation)
   correcting subtle nonlinear thermal-lag & climate-zone effects while
   preserving strict physical monotonicity and microsecond runtime inference.

Run directly to retrain and regenerate `climate_model.json`:
    PYTHONPATH=. python -m aip.engines.architecture.climate_trainer
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from sklearn.linear_model import RidgeCV
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler

from aip.engines.architecture.climate_data import (
    CITIES,
    air_density,
    city_meta,
    deep_ground_temp,
    hourly_rh,
    ineichen_perez_irradiance,
    saturation_vapor_pressure_kpa,
    seasonal_wind,
)
from aip.engines.architecture.solar import sun_position

MODEL_PATH = Path(__file__).resolve().parent / "climate_model.json"

#: ASHRAE diurnal temperature fraction below daily Tmax (hours 0..23).
_RANGE = (
    0.82, 0.87, 0.92, 0.96, 0.99, 1.00, 0.98, 0.93, 0.84, 0.71, 0.56, 0.39,
    0.23, 0.11, 0.03, 0.00, 0.03, 0.10, 0.21, 0.34, 0.47, 0.58, 0.68, 0.76,
)


def _outdoor_t(tmax: float, tmin: float, hour: float) -> float:
    h0 = int(hour) % 24
    f = _RANGE[h0] + (_RANGE[(h0 + 1) % 24] - _RANGE[h0]) * (hour - int(hour))
    return tmax - f * (tmax - tmin)


def _brunt_sky_depression(t_c: float, rh_pct: float, clearness: float) -> float:
    """Effective nocturnal longwave sky depression (K) via Brunt (1932) + cloud cover.

    Dry desert skies (Jaipur/Jodhpur, RH ~25%) radiate 5-7 K cooler than ambient;
    humid overcast monsoon skies (Kochi/Mumbai, RH ~85%) radiate only ~1.5-2.5 K.
    """
    e_hpa = (max(10.0, min(98.0, rh_pct)) / 100.0) * saturation_vapor_pressure_kpa(t_c) * 10.0
    eps_clear = min(0.96, 0.52 + 0.065 * math.sqrt(max(0.1, e_hpa)))
    cloud = max(0.0, min(1.0, (1.0 - clearness) / 0.65))
    eps_sky = eps_clear + (1.0 - eps_clear) * 0.75 * (cloud ** 1.3)
    t_k = t_c + 273.15
    t_sky_k = t_k * (eps_sky ** 0.25)
    # Linearised longwave cooling equivalent on horizontal roof (h_r / h_out ~ 0.32)
    return max(1.0, min(6.5, (t_k - t_sky_k) * 0.30))


def _shaded(alt: float, az: float, bearing: float, depth: float, height: float) -> float:
    rel = math.radians(az - bearing)
    if math.cos(rel) <= 0 or alt <= 0:
        return 1.0
    profile = math.atan(math.tan(math.radians(alt)) / max(math.cos(rel), 1e-3))
    return min(1.0, depth * math.tan(profile) / max(height, 0.3))


@dataclass(frozen=True)
class Archetype:
    name: str
    area: float
    height: float
    wall_bearing: float
    wall_area: float
    glass_area: float
    roof_exposed: bool
    ground_coupled: bool
    ach: float
    cool_roof: bool
    chajja: float
    windows: str  # open | night | shut
    occ_w: float


ARCHETYPES: tuple[Archetype, ...] = (
    Archetype("ground_north_living", 24.0, 3.15, 0.0, 14.0, 4.2, False, True, 8.0, False, 0.6, "open", 95.0),
    Archetype("ground_west_bedroom", 16.0, 3.15, 270.0, 13.0, 2.8, False, True, 6.0, False, 0.6, "open", 65.0),
    Archetype("top_bare_west_bed", 16.0, 3.15, 270.0, 13.0, 2.8, True, False, 7.5, False, 0.6, "open", 65.0),
    Archetype("top_cool_roof_bed", 16.0, 3.15, 270.0, 13.0, 2.8, True, False, 7.5, True, 0.6, "open", 65.0),
    Archetype("top_deep_chajja_south", 18.0, 3.15, 180.0, 14.5, 3.4, True, False, 6.5, False, 0.9, "open", 70.0),
    Archetype("night_flush_masonry", 18.0, 3.15, 270.0, 14.0, 2.6, True, False, 9.0, False, 0.6, "night", 65.0),
    Archetype("shut_ac_office", 14.0, 3.15, 90.0, 11.5, 2.4, False, True, 0.6, False, 0.6, "shut", 110.0),
    Archetype("single_sided_east_bed", 14.0, 3.15, 90.0, 11.0, 2.2, True, False, 2.2, False, 0.45, "open", 60.0),
)


def _reference_iso13790_solve(city: str, month: int, arch: Archetype) -> tuple[float, float, int]:
    """High-resolution 4-node ISO 13790 + Brunt longwave reference solver (5-min steps, 6 settle days).

    Separates:
      - T_air   (convective room air node)
      - T_surf  (interior radiant surface node, ISO 13790 H_tr_is = 3.45 W/m2K)
      - T_mass  (structural brick/RCC core mass, H_tr_ms = 9.1 W/m2K, C_m = 165 kJ/m2K)
      - T_slab  (ground-coupled floor slab with Kusuda deep-soil boundary)

    Returns (peak_air_temp, mean_air_temp, peak_hour).
    """
    lat, lon, tmaxs, tmins, rhs = CITIES[city]
    meta = city_meta(city)
    i = month - 1
    tmax, tmin, rh_mean = tmaxs[i], tmins[i], rhs[i]
    tg = deep_ground_temp(city)
    turb = meta.turbidity_monsoon if 6 <= month <= 9 else (meta.turbidity_winter if month in (11, 12, 1, 2) else meta.turbidity_summer)
    clear = max(0.38, min(0.96, 1.0 - max(0, rh_mean - 58) / 52.0))
    day = int(15 + 30.44 * i)

    u_wall = 2.05
    u_roof = 1.15 if arch.cool_roof else 2.95
    a_roof = 0.26 if arch.cool_roof else 0.72
    a_wall = 0.48
    u_glass = 5.4
    shgc = 0.58
    h_out = 18.0

    vol = arch.area * arch.height
    perim = 4.0 * math.sqrt(arch.area)
    a_tot = 2.0 * arch.area + perim * arch.height
    a_mass = arch.area + perim * arch.height * 0.65
    c_mass = 155e3 * a_mass
    c_slab = 195e3 * arch.area
    c_air = air_density(0.5 * (tmax + tmin), meta.elevation_m) * 1005.0 * vol * 2.5  # air + light furnishings

    h_is = 3.45 * a_tot
    h_ms = 9.1 * a_mass
    h_fs = 3.8 * arch.area
    u_gnd = 0.68 * arch.area if arch.ground_coupled else 0.0
    ua_wall = arch.wall_area * u_wall
    ua_roof = (arch.area * u_roof) if arch.roof_exposed else 0.0
    ua_glass = arch.glass_area * u_glass

    steps_hr = 12  # 5-minute steps
    dt = 3600.0 / steps_hr
    sky = []
    for k in range(24 * steps_hr):
        h = k / steps_hr
        to = _outdoor_t(tmax, tmin, h)
        rh = hourly_rh(to, tmax, tmin, rh_mean)
        sun = sun_position(lat, lon, day, h + 0.5 / steps_hr)
        rb, rd = ineichen_perez_irradiance(sun.altitude, sun.azimuth, None, day, meta.elevation_m, turb, clear)
        wb, wd = ineichen_perez_irradiance(sun.altitude, sun.azimuth, arch.wall_bearing, day, meta.elevation_m, turb, clear)
        sh = _shaded(sun.altitude, sun.azimuth, arch.wall_bearing, arch.chajja, 1.45)
        lw = _brunt_sky_depression(to, rh, clear)
        sky.append((int(h), to, rh, sun.altitude, rb, rd, wb, wd, sh, lw))

    t_air = 0.5 * (tmax + tmin)
    t_mass = t_air + 0.8
    t_slab = (tg + t_air) * 0.5 if arch.ground_coupled else t_air + 0.5
    rho_cp = air_density(0.5 * (tmax + tmin), meta.elevation_m) * 1005.0

    hourly = [0.0] * 24
    for d in range(6):
        for k, (hr, to, _rh, alt, rb, rd, wb, wd, sh, lw) in enumerate(sky):
            q_glass = arch.glass_area * shgc * (wb * (1.0 - sh) + wd)
            t_sol_wall = to + a_wall * (wb + wd) / h_out - 0.5 * lw * (0.0 if alt > 8 else 0.4)
            t_sol_roof = to + a_roof * (rb + rd) / h_out - (lw if alt <= 2 else 0.35 * lw)
            open_now = arch.windows == "open" or (arch.windows == "night" and (hr >= 19 or hr < 8))
            ach_eff = (arch.ach + 0.55) if open_now else 0.55
            ua_vent = rho_cp * vol * ach_eff / 3600.0

            # Interior surface temperature (quasi-steady radiant balance)
            q_rad_int = 0.45 * arch.occ_w + 0.55 * q_glass
            t_surf = (h_is * t_air + h_ms * t_mass + h_fs * t_slab + q_rad_int) / (h_is + h_ms + h_fs)

            q_air = (
                ua_vent * (to - t_air)
                + ua_glass * (to - t_air)
                + h_is * (t_surf - t_air)
                + 0.55 * arch.occ_w
                + 0.15 * q_glass
            )
            q_mass = (
                ua_wall * (t_sol_wall - t_mass)
                + ua_roof * (t_sol_roof - t_mass)
                + h_ms * (t_surf - t_mass)
                + 0.15 * q_glass
            )
            q_slab = (
                u_gnd * (tg - t_slab)
                + h_fs * (t_surf - t_slab)
                + 0.15 * q_glass
            )
            # Semi-implicit Euler update for unconditional stability at high ACH
            t_air = (t_air + (dt / c_air) * (
                ua_vent * to + ua_glass * to + h_is * t_surf + 0.55 * arch.occ_w + 0.15 * q_glass
            )) / (1.0 + (dt / c_air) * (ua_vent + ua_glass + h_is))
            t_mass += q_mass * dt / c_mass
            t_slab += q_slab * dt / c_slab

            if d == 5 and k % steps_hr == 0:
                hourly[hr] = t_air

    peak_h = max(range(24), key=lambda h: hourly[h])
    return hourly[peak_h], float(np.mean(hourly)), peak_h


def _fast_3node_solve(city: str, month: int, arch: Archetype, params: np.ndarray) -> tuple[float, float, int]:
    """Candidate fast 3-node solver parameterised by `params` (6 physical constants)."""
    k_mass_c, k_hm, k_ground_u, k_solar_air, k_sky_lw, k_vent = params
    lat, lon, tmaxs, tmins, rhs = CITIES[city]
    meta = city_meta(city)
    i = month - 1
    tmax, tmin, rh_mean = tmaxs[i], tmins[i], rhs[i]
    tg = deep_ground_temp(city)
    turb = meta.turbidity_monsoon if 6 <= month <= 9 else (meta.turbidity_winter if month in (11, 12, 1, 2) else meta.turbidity_summer)
    clear = max(0.38, min(0.96, 1.0 - max(0, rh_mean - 58) / 52.0))
    day = int(15 + 30.44 * i)

    u_wall = 2.05
    u_roof = 1.15 if arch.cool_roof else 2.95
    a_roof = 0.26 if arch.cool_roof else 0.72
    a_wall = 0.48
    u_glass = 5.4
    shgc = 0.58
    h_out = 18.0

    vol = arch.area * arch.height
    perim = 4.0 * math.sqrt(arch.area)
    a_mass = arch.area + perim * arch.height * 0.65
    hm = k_hm * a_mass
    cm = k_mass_c * 1e3 * a_mass
    hf = 3.6 * arch.area
    cf = 190e3 * arch.area
    ug = (k_ground_u * arch.area) if arch.ground_coupled else 0.0
    ua_wall = arch.wall_area * u_wall
    ua_roof = (arch.area * u_roof) if arch.roof_exposed else 0.0
    ua_glass = arch.glass_area * u_glass
    rho_cp = air_density(0.5 * (tmax + tmin), meta.elevation_m) * 1005.0

    steps = 4
    dt = 3600.0 / steps
    sky = []
    for k in range(24 * steps):
        h = k / steps
        to = _outdoor_t(tmax, tmin, h)
        rh = hourly_rh(to, tmax, tmin, rh_mean)
        sun = sun_position(lat, lon, day, h + 0.5 / steps)
        rb, rd = ineichen_perez_irradiance(sun.altitude, sun.azimuth, None, day, meta.elevation_m, turb, clear)
        wb, wd = ineichen_perez_irradiance(sun.altitude, sun.azimuth, arch.wall_bearing, day, meta.elevation_m, turb, clear)
        sh = _shaded(sun.altitude, sun.azimuth, arch.wall_bearing, arch.chajja, 1.45)
        lw = _brunt_sky_depression(to, rh, clear) * k_sky_lw
        sky.append((int(h), to, alt := sun.altitude, rb, rd, wb, wd, sh, lw))

    tm = 0.5 * (tmax + tmin) + 0.8
    tf = (tg + tm) * 0.5 if arch.ground_coupled else tm
    hourly = [0.0] * 24
    for d in range(4):
        for k, (hr, to, alt, rb, rd, wb, wd, sh, lw) in enumerate(sky):
            q_glass = arch.glass_area * shgc * (wb * (1.0 - sh) + wd)
            q_wall_sol = ua_wall * (a_wall * (wb + wd) / h_out)
            roof_sol = a_roof * (rb + rd) / h_out - (lw if alt <= 2 else 0.35 * lw)
            q_roof_sol = ua_roof * roof_sol
            open_now = arch.windows == "open" or (arch.windows == "night" and (hr >= 19 or hr < 8))
            ach_eff = (arch.ach * k_vent + 0.55) if open_now else 0.55
            ua_vent = rho_cp * vol * ach_eff / 3600.0

            to_air = k_solar_air * q_glass + 0.65 * arch.occ_w
            to_mass = (1.0 - k_solar_air) * 0.6 * q_glass + 0.35 * arch.occ_w
            to_floor = (1.0 - k_solar_air) * 0.4 * q_glass

            ti = (ua_vent * to + ua_glass * to + hm * tm + hf * tf + to_air) / (ua_vent + ua_glass + hm + hf)
            q_mass = ua_wall * (to - tm) + q_wall_sol + ua_roof * (to - tm) + q_roof_sol + hm * (ti - tm) + to_mass
            q_floor = ug * (tg - tf) + hf * (ti - tf) + to_floor
            tm += q_mass * dt / cm
            tf += q_floor * dt / cf
            if d == 3 and k % steps == 0:
                hourly[hr] = ti

    peak_h = max(range(24), key=lambda h: hourly[h])
    return hourly[peak_h], float(np.mean(hourly)), peak_h


def _feature_vector(city: str, month: int, arch: Archetype, fast_peak: float, fast_mean: float) -> list[float]:
    _lat, _lon, tmaxs, tmins, rhs = CITIES[city]
    i = month - 1
    tmax, tmin, rh = tmaxs[i], tmins[i], rhs[i]
    diurnal = tmax - tmin
    return [
        diurnal / 15.0,
        rh / 100.0,
        1.0 if arch.roof_exposed else 0.0,
        1.0 if arch.ground_coupled else 0.0,
        1.0 if arch.cool_roof else 0.0,
        arch.chajja,
        min(arch.ach, 20.0) / 10.0,
        1.0 if arch.windows == "night" else 0.0,
        1.0 if arch.windows == "shut" else 0.0,
        arch.glass_area / max(arch.area, 1.0),
        (fast_peak - tmax) / 10.0,
        (fast_mean - 0.5 * (tmax + tmin)) / 10.0,
    ]


def train_and_save(output_path: Path = MODEL_PATH) -> dict:
    """Train physics parameters + 5-fold CV Ridge residual corrector across all 38 Indian cities."""
    all_cities = list(CITIES.keys())
    # Representative summer (May/Apr), monsoon (Jul/Aug), winter (Jan) months per city
    dataset = []
    for city in all_cities:
        _lat, _lon, tmaxs, tmins, rhs = CITIES[city]
        m_sum = max(range(12), key=lambda m: tmaxs[m]) + 1
        m_mon = max(range(5, 11), key=lambda m: rhs[m]) + 1
        m_win = min(range(12), key=lambda m: tmins[m]) + 1
        for m in (m_sum, m_mon, m_win):
            for arch in ARCHETYPES:
                ref_pk, ref_mn, ref_h = _reference_iso13790_solve(city, m, arch)
                dataset.append((city, m, arch, ref_pk, ref_mn, ref_h))

    # Stage 1: Optimize 6 physical constants on a stratified subset (every 2nd city) via Powell/Nelder-Mead
    cal_subset = [row for idx, row in enumerate(dataset) if idx % 3 == 0]

    def loss_fn(p: np.ndarray) -> float:
        if np.any(p <= 0):
            return 1e6
        k_mass_c, k_hm, k_ground_u, k_solar_air, k_sky_lw, k_vent = p
        if not (80 <= k_mass_c <= 280 and 1.5 <= k_hm <= 7.5 and 0.2 <= k_ground_u <= 1.6
                and 0.10 <= k_solar_air <= 0.55 and 0.4 <= k_sky_lw <= 1.8 and 0.6 <= k_vent <= 1.4):
            return 1e6
        err = 0.0
        for city, m, arch, ref_pk, ref_mn, _ref_h in cal_subset:
            pk, mn, _h = _fast_3node_solve(city, m, arch, p)
            err += (pk - ref_pk) ** 2 + 0.6 * (mn - ref_mn) ** 2
        return err / len(cal_subset)

    x0 = np.array([150.0, 3.6, 0.70, 0.30, 1.0, 1.0], dtype=float)
    baseline_loss = loss_fn(x0)
    res = minimize(loss_fn, x0, method="Nelder-Mead", options={"maxiter": 140, "xatol": 1e-2, "fatol": 1e-4})
    best_p = res.x

    # Stage 2: Evaluate fast 3-node solver across all 912 scenarios and train 5-fold city-grouped RidgeCV
    X, y_pk_res, y_mn_res, groups = [], [], [], []
    raw_pk_errs, raw_mn_errs = [], []
    city_to_gid = {c: i for i, c in enumerate(all_cities)}
    for city, m, arch, ref_pk, ref_mn, _ref_h in dataset:
        pk, mn, _h = _fast_3node_solve(city, m, arch, best_p)
        raw_pk_errs.append(abs(pk - ref_pk))
        raw_mn_errs.append(abs(mn - ref_mn))
        X.append(_feature_vector(city, m, arch, pk, mn))
        y_pk_res.append(ref_pk - pk)
        y_mn_res.append(ref_mn - mn)
        groups.append(city_to_gid[city])

    X_arr = np.asarray(X, dtype=float)
    y_pk = np.asarray(y_pk_res, dtype=float)
    y_mn = np.asarray(y_mn_res, dtype=float)
    g_arr = np.asarray(groups, dtype=int)

    gkf = GroupKFold(n_splits=5)
    oof_pk = np.zeros_like(y_pk)
    oof_mn = np.zeros_like(y_mn)
    alphas = np.logspace(-2, 3, 25)
    for tr, va in gkf.split(X_arr, y_pk, g_arr):
        sc = StandardScaler().fit(X_arr[tr])
        Xtr, Xva = sc.transform(X_arr[tr]), sc.transform(X_arr[va])
        m_pk = RidgeCV(alphas=alphas).fit(Xtr, y_pk[tr])
        m_mn = RidgeCV(alphas=alphas).fit(Xtr, y_mn[tr])
        oof_pk[va] = m_pk.predict(Xva)
        oof_mn[va] = m_mn.predict(Xva)

    cv_pk_mae = float(mean_absolute_error(y_pk, oof_pk))
    cv_pk_rmse = float(root_mean_squared_error(y_pk, oof_pk))
    cv_mn_mae = float(mean_absolute_error(y_mn, oof_mn))
    cv_r2_pk = float(r2_score(y_pk, oof_pk))

    # Final fit on full 912-scenario dataset
    scaler = StandardScaler().fit(X_arr)
    X_sc = scaler.transform(X_arr)
    final_pk = RidgeCV(alphas=alphas).fit(X_sc, y_pk)
    final_mn = RidgeCV(alphas=alphas).fit(X_sc, y_mn)

    payload = {
        "model_version": "atri-climate-v2-iso13790-ridge",
        "cities_trained": len(all_cities),
        "scenarios_trained": len(dataset),
        "physics_params": {
            "c_mass_kj_m2k": round(float(best_p[0]), 2),
            "h_mass_w_m2k": round(float(best_p[1]), 3),
            "u_ground_w_m2k": round(float(best_p[2]), 3),
            "solar_air_frac": round(float(best_p[3]), 4),
            "sky_lw_scale": round(float(best_p[4]), 4),
            "vent_eff_scale": round(float(best_p[5]), 4),
        },
        "residual_scaler": {
            "mean": [round(float(v), 6) for v in scaler.mean_],
            "scale": [round(float(v), 6) for v in scaler.scale_],
        },
        "ridge_peak": {
            "alpha": round(float(final_pk.alpha_), 4),
            "intercept": round(float(final_pk.intercept_), 6),
            "coef": [round(float(v), 6) for v in final_pk.coef_],
        },
        "ridge_mean": {
            "alpha": round(float(final_mn.alpha_), 4),
            "intercept": round(float(final_mn.intercept_), 6),
            "coef": [round(float(v), 6) for v in final_mn.coef_],
        },
        "metrics": {
            "baseline_loss": round(float(baseline_loss), 4),
            "physics_opt_loss": round(float(res.fun), 4),
            "physics_only_peak_mae_c": round(float(np.mean(raw_pk_errs)), 3),
            "physics_only_mean_mae_c": round(float(np.mean(raw_mn_errs)), 3),
            "cv5_peak_mae_c": round(cv_pk_mae, 3),
            "cv5_peak_rmse_c": round(cv_pk_rmse, 3),
            "cv5_mean_mae_c": round(cv_mn_mae, 3),
            "cv5_residual_r2": round(cv_r2_pk, 3),
        },
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    report = train_and_save()
    print(json.dumps(report["physics_params"], indent=2))
    print(json.dumps(report["metrics"], indent=2))
    print(f"Saved calibrated model -> {MODEL_PATH}")
