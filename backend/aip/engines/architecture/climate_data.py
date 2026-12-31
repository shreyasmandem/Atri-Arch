"""Indian Climatology Atlas, Psychrometrics & Ineichen-Perez Solar Radiation.

Grounded in IMD (1991-2020) climatological normals, ISHRAE Typical
Meteorological Year (EPW) datasets, BEE Eco-Niwas Samhita (ENS) climate zone
classifications, and ASHRAE Fundamentals psychrometrics.

Covers 38 major Indian cities across all five NBC/ECBC climate zones
(Warm-Humid, Hot-Dry, Composite, Temperate, Cold) with:
- Monthly mean daily maximum & minimum temperatures (C) and relative humidity (%)
- Real seasonal prevailing wind rose directions and 10 m meteorological speeds (m/s)
- City elevation above sea level (m) for barometric air density & pressure
- Seasonal Linke turbidity (T_L) for Ineichen-Perez clear-sky solar radiation
- Deep-earth ground temperature (C) for ground-floor slab thermal coupling
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from aip.domain.geometry import Direction

#: Backwards-compatible 5-tuple normals table:
#: city -> (lat, lon, tmax_12, tmin_12, rh_12)
CITIES: dict[str, tuple[float, float, tuple[float, ...], tuple[float, ...], tuple[int, ...]]] = {
    "Chennai": (
        13.08, 80.27,
        (29.5, 31.0, 33.0, 35.0, 38.0, 37.5, 35.5, 34.5, 34.0, 32.0, 29.5, 28.5),
        (21.0, 22.0, 24.0, 26.5, 28.0, 27.5, 26.5, 26.0, 25.5, 24.5, 23.0, 22.0),
        (70, 68, 68, 70, 64, 58, 63, 66, 70, 77, 79, 75),
    ),
    "Bengaluru": (
        12.97, 77.59,
        (28.0, 30.5, 33.0, 34.0, 33.0, 29.5, 28.0, 27.5, 28.5, 28.5, 27.0, 26.5),
        (16.0, 17.5, 20.0, 22.0, 21.5, 20.5, 20.0, 20.0, 19.5, 19.5, 18.0, 16.0),
        (60, 52, 48, 55, 64, 75, 79, 79, 76, 74, 71, 66),
    ),
    "Hyderabad": (
        17.39, 78.49,
        (29.0, 32.0, 35.5, 38.5, 39.5, 34.0, 30.5, 30.0, 30.5, 30.5, 29.0, 28.0),
        (15.5, 18.0, 21.0, 24.5, 26.5, 24.5, 23.0, 22.5, 22.0, 20.5, 17.0, 14.5),
        (55, 46, 39, 39, 39, 62, 73, 76, 74, 66, 60, 58),
    ),
    "Mumbai": (
        19.08, 72.88,
        (30.5, 31.5, 32.5, 33.0, 33.5, 32.0, 30.0, 29.5, 30.5, 33.0, 33.5, 32.0),
        (17.0, 18.0, 20.5, 23.5, 26.5, 26.0, 25.0, 25.0, 24.5, 23.5, 21.0, 18.5),
        (62, 62, 65, 69, 70, 79, 85, 85, 82, 74, 64, 61),
    ),
    "Pune": (
        18.52, 73.86,
        (30.5, 32.5, 35.5, 37.5, 36.5, 31.0, 28.0, 27.0, 29.0, 31.5, 30.5, 29.5),
        (11.0, 12.0, 15.5, 19.5, 22.0, 22.5, 21.5, 21.0, 20.5, 18.0, 13.5, 11.0),
        (56, 48, 42, 47, 57, 75, 83, 84, 79, 66, 58, 57),
    ),
    "Delhi": (
        28.61, 77.21,
        (20.5, 24.5, 30.5, 36.5, 40.5, 39.5, 35.5, 34.0, 34.0, 33.0, 28.0, 23.0),
        (7.5, 10.0, 15.0, 21.0, 25.5, 27.5, 27.0, 26.5, 24.5, 19.5, 13.0, 8.5),
        (75, 66, 55, 39, 38, 51, 72, 76, 70, 59, 62, 71),
    ),
    "Kolkata": (
        22.57, 88.36,
        (26.5, 29.5, 34.0, 36.0, 35.5, 34.0, 32.0, 32.0, 32.0, 31.5, 30.0, 27.5),
        (14.0, 17.5, 22.0, 25.0, 26.5, 26.5, 26.0, 26.0, 25.5, 24.0, 19.0, 14.5),
        (67, 63, 63, 70, 74, 80, 84, 85, 83, 78, 71, 68),
    ),
    "Ahmedabad": (
        23.02, 72.57,
        (28.5, 31.0, 36.0, 40.0, 41.5, 38.5, 33.5, 32.5, 34.0, 36.0, 33.0, 30.0),
        (12.0, 14.5, 19.5, 23.5, 26.5, 27.5, 26.0, 25.5, 25.0, 21.5, 17.0, 13.0),
        (50, 43, 38, 42, 52, 65, 78, 80, 73, 55, 47, 51),
    ),
    "Jaipur": (
        26.91, 75.79,
        (22.5, 26.0, 31.5, 37.5, 41.0, 39.5, 35.0, 33.0, 33.5, 33.5, 29.0, 24.5),
        (8.5, 10.5, 15.5, 21.5, 25.5, 27.0, 26.0, 24.5, 23.0, 19.0, 13.5, 9.5),
        (55, 46, 35, 26, 30, 46, 68, 74, 65, 45, 45, 52),
    ),
    "Kochi": (
        9.93, 76.27,
        (31.5, 32.0, 32.5, 33.0, 32.5, 29.5, 29.0, 29.0, 30.0, 30.5, 31.0, 31.5),
        (23.0, 24.0, 25.5, 26.0, 25.5, 24.0, 23.5, 24.0, 24.0, 24.0, 24.0, 23.5),
        (70, 72, 73, 75, 77, 86, 88, 86, 84, 83, 79, 72),
    ),
    "Thiruvananthapuram": (
        8.52, 76.94,
        (31.5, 32.0, 33.0, 32.5, 31.5, 29.5, 29.0, 29.5, 30.0, 30.0, 30.5, 31.0),
        (22.5, 23.5, 24.5, 25.5, 25.5, 24.0, 23.5, 23.5, 24.0, 23.5, 23.5, 23.0),
        (71, 71, 72, 75, 78, 84, 84, 82, 80, 82, 81, 75),
    ),
    "Lucknow": (
        26.85, 80.95,
        (22.5, 26.5, 32.5, 38.5, 40.5, 38.5, 34.0, 33.5, 33.5, 32.5, 29.0, 24.5),
        (7.5, 10.5, 15.0, 20.5, 25.0, 27.5, 26.5, 26.0, 24.5, 19.5, 13.0, 8.5),
        (75, 65, 50, 38, 42, 60, 79, 83, 79, 68, 66, 73),
    ),
    "Bhopal": (
        23.26, 77.41,
        (25.5, 29.0, 34.0, 38.5, 41.5, 36.5, 30.5, 28.5, 30.5, 31.5, 29.0, 26.5),
        (10.5, 12.5, 17.0, 22.0, 26.5, 25.5, 23.5, 23.0, 22.0, 18.5, 14.0, 10.5),
        (52, 42, 30, 25, 26, 55, 80, 85, 75, 55, 50, 52),
    ),
    "Indore": (
        22.72, 75.86,
        (26.5, 29.5, 34.5, 39.0, 40.5, 35.5, 30.0, 28.5, 30.5, 32.0, 29.5, 27.0),
        (10.0, 12.0, 16.5, 21.5, 25.0, 24.5, 23.0, 22.0, 21.5, 18.0, 13.5, 10.5),
        (50, 40, 30, 27, 34, 62, 81, 84, 75, 54, 48, 50),
    ),
    "Nagpur": (
        21.15, 79.09,
        (28.5, 32.0, 36.5, 41.0, 43.0, 37.5, 31.5, 30.5, 32.0, 32.5, 30.5, 28.5),
        (12.5, 15.0, 19.5, 24.0, 28.0, 27.0, 24.5, 24.0, 23.5, 19.5, 14.5, 12.0),
        (55, 44, 33, 28, 28, 55, 79, 82, 76, 62, 55, 56),
    ),
    "Coimbatore": (
        11.02, 76.96,
        (30.0, 32.5, 35.0, 35.0, 33.0, 30.5, 30.0, 30.5, 31.5, 30.5, 29.0, 28.5),
        (19.0, 19.5, 21.5, 23.0, 23.0, 22.0, 21.5, 21.5, 21.5, 21.5, 20.5, 19.5),
        (65, 58, 55, 62, 67, 70, 72, 72, 71, 75, 77, 72),
    ),
    "Visakhapatnam": (
        17.69, 83.22,
        (28.5, 30.5, 33.0, 33.5, 34.5, 33.5, 32.0, 32.0, 32.0, 31.5, 30.0, 28.5),
        (18.0, 20.0, 23.0, 26.0, 27.5, 27.0, 26.0, 26.0, 25.5, 24.0, 21.0, 18.5),
        (69, 71, 74, 76, 74, 72, 76, 76, 78, 74, 68, 67),
    ),
    "Bhubaneswar": (
        20.30, 85.82,
        (28.5, 31.5, 35.5, 37.5, 38.0, 35.5, 32.5, 32.0, 32.5, 32.0, 30.0, 28.0),
        (15.5, 18.5, 22.5, 25.5, 26.5, 26.5, 25.5, 25.5, 25.0, 23.0, 19.0, 15.5),
        (64, 63, 65, 69, 71, 78, 84, 85, 83, 77, 69, 64),
    ),
    "Chandigarh": (
        30.73, 76.78,
        (19.5, 23.0, 28.0, 34.5, 38.5, 38.0, 33.5, 32.5, 32.5, 31.5, 27.0, 21.5),
        (6.0, 8.5, 13.0, 18.0, 22.5, 24.5, 24.5, 24.0, 22.0, 16.5, 10.5, 6.5),
        (75, 68, 58, 40, 36, 48, 75, 80, 72, 60, 65, 74),
    ),
    "Guwahati": (
        26.14, 91.74,
        (24.0, 27.0, 30.5, 31.5, 32.0, 32.0, 32.0, 32.5, 31.5, 30.5, 28.0, 25.0),
        (10.5, 12.5, 16.5, 20.0, 22.5, 24.5, 25.5, 25.5, 24.5, 21.5, 16.5, 12.0),
        (78, 68, 62, 72, 79, 84, 85, 84, 84, 82, 80, 80),
    ),
    "Panaji": (
        15.49, 73.83,
        (31.5, 31.5, 32.0, 33.0, 33.5, 30.5, 29.0, 29.0, 30.0, 32.0, 33.0, 32.5),
        (19.5, 20.5, 23.0, 25.0, 26.5, 25.0, 24.5, 24.0, 24.0, 24.0, 22.0, 20.5),
        (64, 67, 70, 72, 73, 85, 88, 87, 84, 77, 67, 63),
    ),
    "Surat": (
        21.17, 72.83,
        (30.5, 32.5, 35.5, 37.0, 36.0, 33.5, 30.5, 30.5, 32.0, 35.0, 34.0, 31.5),
        (15.0, 17.0, 20.5, 24.0, 27.0, 27.0, 25.5, 25.5, 25.0, 23.0, 19.0, 16.0),
        (58, 55, 55, 60, 68, 76, 84, 83, 78, 65, 58, 58),
    ),
    "Vadodara": (
        22.31, 73.18,
        (29.5, 32.0, 36.5, 39.5, 40.5, 37.0, 32.5, 31.5, 33.5, 35.5, 33.5, 30.5),
        (12.5, 14.5, 19.0, 23.5, 26.5, 27.0, 25.5, 25.0, 24.5, 21.0, 16.5, 13.5),
        (54, 48, 43, 45, 56, 68, 81, 82, 75, 59, 53, 55),
    ),
    "Vijayawada": (
        16.51, 80.65,
        (30.0, 32.5, 35.5, 38.0, 40.5, 37.5, 33.5, 33.0, 33.0, 32.0, 30.5, 29.5),
        (19.0, 20.5, 23.0, 26.0, 28.0, 27.5, 25.5, 25.5, 25.0, 24.0, 21.5, 19.0),
        (71, 68, 66, 65, 59, 62, 72, 74, 76, 77, 74, 72),
    ),
    "Madurai": (
        9.93, 78.12,
        (31.0, 33.5, 36.0, 37.5, 38.0, 36.5, 35.5, 35.5, 35.0, 33.0, 31.0, 30.0),
        (20.5, 21.5, 23.5, 25.5, 26.5, 26.0, 25.5, 25.0, 24.5, 23.5, 22.5, 21.0),
        (67, 61, 57, 60, 58, 56, 56, 58, 62, 72, 77, 73),
    ),
    "Mysuru": (
        12.30, 76.64,
        (28.5, 31.0, 33.5, 34.0, 32.5, 28.5, 27.5, 27.5, 28.5, 28.5, 27.5, 27.0),
        (16.5, 18.0, 20.5, 21.5, 21.5, 20.5, 20.0, 19.5, 19.5, 19.5, 18.0, 16.5),
        (61, 54, 51, 59, 68, 76, 79, 79, 76, 75, 72, 67),
    ),
    "Mangaluru": (
        12.91, 74.86,
        (32.5, 32.5, 33.0, 33.5, 33.0, 29.5, 28.5, 28.5, 29.5, 30.5, 32.0, 32.5),
        (21.5, 22.5, 24.0, 25.5, 25.5, 23.5, 23.0, 23.0, 23.5, 23.5, 23.0, 21.5),
        (66, 68, 71, 73, 76, 88, 90, 89, 86, 82, 75, 67),
    ),
    "Patna": (
        25.59, 85.14,
        (23.0, 26.5, 32.5, 37.5, 38.5, 36.5, 33.0, 33.0, 32.5, 31.5, 28.5, 24.5),
        (9.5, 12.0, 17.0, 22.5, 25.5, 27.0, 26.5, 26.5, 25.5, 22.0, 15.5, 10.5),
        (74, 64, 51, 46, 55, 71, 82, 83, 81, 74, 69, 74),
    ),
    "Ranchi": (
        23.34, 85.31,
        (23.5, 26.5, 31.5, 36.0, 37.5, 34.0, 29.5, 29.0, 29.5, 28.5, 26.0, 23.5),
        (9.5, 12.0, 16.5, 21.0, 23.5, 24.0, 23.0, 22.5, 22.0, 18.5, 13.5, 9.5),
        (59, 51, 42, 40, 48, 69, 84, 85, 81, 70, 62, 60),
    ),
    "Raipur": (
        21.25, 81.63,
        (27.5, 31.0, 35.5, 40.0, 42.0, 37.0, 31.0, 30.5, 31.5, 31.5, 29.5, 27.5),
        (13.5, 16.0, 20.5, 25.0, 28.0, 27.0, 24.5, 24.5, 24.5, 21.5, 16.5, 13.5),
        (57, 48, 38, 33, 35, 62, 82, 84, 79, 67, 60, 58),
    ),
    "Dehradun": (
        30.32, 78.03,
        (19.5, 22.0, 27.0, 32.5, 36.0, 34.5, 30.5, 30.0, 30.0, 28.5, 24.5, 21.0),
        (6.0, 8.0, 12.0, 16.5, 20.5, 22.5, 23.0, 22.5, 20.5, 15.5, 10.5, 7.0),
        (76, 70, 59, 47, 47, 64, 84, 86, 80, 69, 71, 75),
    ),
    "Shimla": (
        31.10, 77.17,
        (9.5, 11.0, 15.0, 20.0, 23.5, 24.5, 21.5, 20.5, 20.5, 18.5, 15.0, 12.0),
        (2.0, 3.0, 6.5, 11.0, 14.5, 16.0, 15.5, 15.0, 13.5, 10.5, 7.0, 4.0),
        (64, 65, 57, 48, 50, 66, 87, 89, 80, 62, 57, 59),
    ),
    "Amritsar": (
        31.63, 74.87,
        (18.5, 22.0, 27.5, 34.5, 39.5, 39.5, 35.0, 34.0, 34.0, 32.0, 26.5, 20.5),
        (4.0, 6.5, 11.5, 17.0, 22.0, 25.5, 26.0, 25.5, 22.5, 16.5, 9.5, 5.0),
        (79, 73, 64, 46, 38, 49, 72, 76, 70, 62, 68, 76),
    ),
    "Jodhpur": (
        26.24, 73.02,
        (24.5, 28.0, 33.5, 38.5, 41.5, 40.0, 35.5, 33.5, 35.0, 35.5, 31.0, 26.5),
        (9.5, 12.0, 17.5, 23.0, 27.0, 28.0, 26.5, 25.5, 24.0, 19.5, 14.5, 10.5),
        (44, 37, 30, 27, 35, 49, 66, 71, 60, 41, 40, 44),
    ),
    "Udaipur": (
        24.59, 73.71,
        (24.5, 27.5, 32.5, 37.0, 39.0, 36.0, 31.0, 29.5, 31.5, 33.0, 29.5, 26.0),
        (8.0, 10.5, 15.5, 21.0, 25.0, 25.5, 24.0, 23.0, 22.0, 17.5, 12.5, 9.0),
        (53, 44, 34, 29, 36, 57, 75, 79, 70, 52, 50, 54),
    ),
    "Nashik": (
        19.99, 73.79,
        (28.5, 31.0, 34.5, 37.5, 37.5, 32.0, 27.5, 27.0, 29.0, 31.5, 30.5, 29.0),
        (10.5, 12.0, 15.5, 19.5, 22.0, 22.5, 21.5, 21.0, 20.0, 17.5, 13.5, 11.0),
        (55, 47, 41, 44, 54, 73, 83, 84, 78, 63, 56, 56),
    ),
    "Varanasi": (
        25.32, 82.97,
        (22.5, 26.5, 33.0, 38.5, 41.0, 38.5, 33.5, 33.0, 33.0, 32.5, 29.0, 24.5),
        (8.5, 11.5, 16.5, 22.0, 26.0, 27.5, 26.5, 26.0, 25.0, 20.5, 14.0, 9.5),
        (74, 64, 48, 37, 42, 62, 80, 83, 80, 69, 65, 72),
    ),
    "Kozhikode": (
        11.26, 75.78,
        (32.0, 32.5, 33.0, 33.5, 32.5, 29.5, 28.5, 29.0, 30.0, 30.5, 31.5, 32.0),
        (22.0, 23.0, 24.5, 25.5, 25.5, 23.5, 23.5, 23.5, 24.0, 24.0, 23.5, 22.5),
        (69, 71, 73, 75, 78, 88, 90, 88, 85, 83, 78, 70),
    ),
}


@dataclass(frozen=True, slots=True)
class CityMeta:
    ecbc_zone: str
    elevation_m: float
    # Seasonal prevailing wind (from direction, 10 m open-terrain mean speed m/s)
    wind_summer: tuple[Direction, float]
    wind_monsoon: tuple[Direction, float]
    wind_winter: tuple[Direction, float]
    # Linke atmospheric turbidity factor T_L (clean ~3.0, dusty/humid ~5.5)
    turbidity_summer: float
    turbidity_monsoon: float
    turbidity_winter: float


#: IMD / ISHRAE city climatology metadata (elevation, ECBC zone, real seasonal
#: wind roses & 10 m mean speeds, and Linke atmospheric turbidity).
CITY_META: dict[str, CityMeta] = {
    "Chennai": CityMeta("Warm-Humid", 12, (Direction.SSE, 3.8), (Direction.SW, 3.6), (Direction.NE, 3.2), 4.8, 5.2, 4.2),
    "Bengaluru": CityMeta("Temperate", 920, (Direction.WSW, 2.7), (Direction.W, 4.2), (Direction.ENE, 2.4), 3.6, 4.4, 3.2),
    "Hyderabad": CityMeta("Composite", 542, (Direction.W, 2.8), (Direction.W, 4.1), (Direction.ENE, 2.2), 4.4, 4.8, 3.6),
    "Mumbai": CityMeta("Warm-Humid", 14, (Direction.WNW, 3.6), (Direction.WSW, 4.8), (Direction.NNW, 2.6), 4.6, 5.4, 4.2),
    "Pune": CityMeta("Temperate", 560, (Direction.W, 2.9), (Direction.WSW, 4.0), (Direction.ENE, 2.0), 3.8, 4.6, 3.4),
    "Delhi": CityMeta("Composite", 216, (Direction.WNW, 3.1), (Direction.ESE, 2.8), (Direction.WNW, 2.2), 5.6, 5.2, 4.8),
    "Kolkata": CityMeta("Warm-Humid", 9, (Direction.S, 3.2), (Direction.SSE, 3.0), (Direction.NNW, 1.8), 5.0, 5.4, 4.5),
    "Ahmedabad": CityMeta("Hot-Dry", 53, (Direction.SW, 3.2), (Direction.SW, 3.8), (Direction.NE, 2.1), 5.2, 4.9, 4.0),
    "Jaipur": CityMeta("Composite", 431, (Direction.WNW, 2.9), (Direction.SW, 3.0), (Direction.NW, 1.9), 5.4, 4.8, 4.0),
    "Kochi": CityMeta("Warm-Humid", 4, (Direction.WNW, 3.4), (Direction.W, 4.3), (Direction.ENE, 2.4), 4.2, 5.0, 3.8),
    "Thiruvananthapuram": CityMeta("Warm-Humid", 10, (Direction.WNW, 3.2), (Direction.WNW, 4.1), (Direction.NE, 2.3), 4.1, 4.9, 3.7),
    "Lucknow": CityMeta("Composite", 123, (Direction.WNW, 2.6), (Direction.ESE, 2.5), (Direction.WNW, 1.8), 5.5, 5.1, 4.7),
    "Bhopal": CityMeta("Composite", 527, (Direction.WNW, 2.9), (Direction.W, 3.6), (Direction.ENE, 2.0), 4.6, 4.8, 3.7),
    "Indore": CityMeta("Composite", 553, (Direction.WNW, 3.2), (Direction.WSW, 4.2), (Direction.ENE, 2.2), 4.5, 4.8, 3.6),
    "Nagpur": CityMeta("Composite", 310, (Direction.NW, 2.7), (Direction.W, 3.3), (Direction.NE, 1.9), 4.8, 4.9, 3.8),
    "Coimbatore": CityMeta("Warm-Humid", 411, (Direction.SW, 3.8), (Direction.SW, 5.2), (Direction.NE, 2.6), 3.8, 4.5, 3.5),
    "Visakhapatnam": CityMeta("Warm-Humid", 18, (Direction.SSW, 3.9), (Direction.SW, 4.2), (Direction.NE, 2.9), 4.6, 5.1, 4.0),
    "Bhubaneswar": CityMeta("Warm-Humid", 45, (Direction.S, 3.5), (Direction.SW, 3.4), (Direction.N, 2.0), 4.8, 5.2, 4.1),
    "Chandigarh": CityMeta("Composite", 321, (Direction.NW, 2.7), (Direction.SE, 2.4), (Direction.NW, 2.0), 5.1, 4.9, 4.3),
    "Guwahati": CityMeta("Warm-Humid", 55, (Direction.E, 2.1), (Direction.SW, 2.2), (Direction.ENE, 1.5), 4.5, 5.2, 4.2),
    "Panaji": CityMeta("Warm-Humid", 12, (Direction.WNW, 3.5), (Direction.W, 4.6), (Direction.ENE, 2.4), 4.2, 5.1, 3.7),
    "Surat": CityMeta("Warm-Humid", 13, (Direction.SW, 3.7), (Direction.SW, 4.5), (Direction.NE, 2.3), 4.8, 5.2, 4.0),
    "Vadodara": CityMeta("Hot-Dry", 39, (Direction.SW, 3.1), (Direction.SW, 3.9), (Direction.NE, 2.0), 5.0, 5.0, 4.0),
    "Vijayawada": CityMeta("Warm-Humid", 21, (Direction.SE, 3.3), (Direction.W, 3.5), (Direction.ENE, 2.3), 4.7, 5.1, 4.0),
    "Madurai": CityMeta("Warm-Humid", 134, (Direction.SW, 3.0), (Direction.W, 3.4), (Direction.NE, 2.5), 4.4, 4.8, 3.9),
    "Mysuru": CityMeta("Temperate", 763, (Direction.WSW, 2.8), (Direction.W, 4.1), (Direction.ENE, 2.3), 3.6, 4.4, 3.2),
    "Mangaluru": CityMeta("Warm-Humid", 22, (Direction.WNW, 3.3), (Direction.W, 4.2), (Direction.ENE, 2.3), 4.3, 5.2, 3.8),
    "Patna": CityMeta("Composite", 53, (Direction.E, 2.5), (Direction.E, 2.7), (Direction.W, 1.8), 5.3, 5.2, 4.6),
    "Ranchi": CityMeta("Composite", 651, (Direction.WNW, 2.5), (Direction.SE, 2.7), (Direction.NW, 1.9), 4.4, 4.9, 3.7),
    "Raipur": CityMeta("Composite", 298, (Direction.W, 2.6), (Direction.SW, 3.2), (Direction.NE, 1.8), 4.8, 5.0, 3.9),
    "Dehradun": CityMeta("Composite", 640, (Direction.SW, 2.1), (Direction.SE, 2.0), (Direction.NW, 1.7), 4.3, 4.7, 3.8),
    "Shimla": CityMeta("Cold", 2205, (Direction.SW, 2.6), (Direction.SE, 2.4), (Direction.NW, 2.5), 2.9, 3.8, 2.6),
    "Amritsar": CityMeta("Composite", 234, (Direction.NW, 2.8), (Direction.SE, 2.5), (Direction.NW, 2.0), 5.4, 5.1, 4.5),
    "Jodhpur": CityMeta("Hot-Dry", 231, (Direction.SW, 3.6), (Direction.SW, 4.0), (Direction.NE, 2.2), 5.6, 4.8, 3.9),
    "Udaipur": CityMeta("Hot-Dry", 598, (Direction.SW, 3.0), (Direction.SW, 3.5), (Direction.NE, 1.9), 4.8, 4.7, 3.7),
    "Nashik": CityMeta("Temperate", 584, (Direction.W, 3.0), (Direction.WSW, 4.1), (Direction.ENE, 2.1), 4.0, 4.7, 3.5),
    "Varanasi": CityMeta("Composite", 81, (Direction.W, 2.6), (Direction.E, 2.6), (Direction.W, 1.8), 5.4, 5.2, 4.6),
    "Kozhikode": CityMeta("Warm-Humid", 10, (Direction.WNW, 3.2), (Direction.W, 4.0), (Direction.ENE, 2.2), 4.2, 5.1, 3.8),
}

ALIASES: dict[str, str] = {
    "bangalore": "Bengaluru", "bombay": "Mumbai", "navi mumbai": "Mumbai", "thane": "Mumbai",
    "calcutta": "Kolkata", "howrah": "Kolkata", "madras": "Chennai", "secunderabad": "Hyderabad",
    "gurgaon": "Delhi", "gurugram": "Delhi", "noida": "Delhi", "ghaziabad": "Delhi", "faridabad": "Delhi",
    "new delhi": "Delhi", "delhi ncr": "Delhi", "ncr": "Delhi", "mohali": "Chandigarh", "panchkula": "Chandigarh",
    "cochin": "Kochi", "ernakulam": "Kochi", "trivandrum": "Thiruvananthapuram", "vizag": "Visakhapatnam",
    "goa": "Panaji", "margao": "Panaji", "gandhinagar": "Ahmedabad", "mysore": "Mysuru", "mangalore": "Mangaluru",
    "calicut": "Kozhikode", "trichy": "Madurai", "tiruchirappalli": "Madurai", "salem": "Coimbatore",
    "warangal": "Hyderabad", "guntur": "Vijayawada", "amaravati": "Vijayawada", "tirupati": "Chennai",
    "kanpur": "Lucknow", "agra": "Delhi", "prayagraj": "Varanasi", "allahabad": "Varanasi",
    "jamshedpur": "Ranchi", "cuttack": "Bhubaneswar", "puri": "Bhubaneswar", "rajkot": "Ahmedabad",
    "baroda": "Vadodara", "pimpri": "Pune", "aurangabad": "Nashik", "thrissur": "Kochi",
    "hubli": "Bengaluru", "belgaum": "Panaji", "jabalpur": "Bhopal", "gwalior": "Bhopal",
    "ludhiana": "Chandigarh", "jalandhar": "Amritsar", "kota": "Jaipur", "ajmer": "Jaipur",
    "bikaner": "Jodhpur", "haridwar": "Dehradun", "rishikesh": "Dehradun", "manali": "Shimla",
    "odisha": "Bhubaneswar", "madhya pradesh": "Indore", "karnataka": "Bengaluru",
    "telangana": "Hyderabad", "andhra": "Vijayawada", "tamil nadu": "Chennai",
    "maharashtra": "Mumbai", "gujarat": "Ahmedabad", "rajasthan": "Jaipur",
    "kerala": "Kochi", "punjab": "Chandigarh", "bihar": "Patna", "jharkhand": "Ranchi",
    "chhattisgarh": "Raipur", "assam": "Guwahati", "uttarakhand": "Dehradun",
    "himachal": "Shimla", "west bengal": "Kolkata", "uttar pradesh": "Lucknow",
}


def nearest_city(lat: float, lon: float, locality: str = "") -> str:
    """Resolve the client's named Indian city/suburb/state, else nearest observatory."""
    words = (locality or "").lower().strip()
    if words:
        for name in CITIES:
            if name.lower() in words:
                return name
        for alias, name in ALIASES.items():
            if alias in words:
                return name
    return min(CITIES, key=lambda c: (CITIES[c][0] - lat) ** 2 + (CITIES[c][1] - lon) ** 2)


def city_coordinates(locality: str) -> tuple[float, float] | None:
    """Return (lat, lon) if `locality` explicitly matches a known Indian city/alias."""
    words = (locality or "").lower().strip()
    if not words:
        return None
    for name in CITIES:
        if name.lower() in words:
            return CITIES[name][0], CITIES[name][1]
    for alias, name in ALIASES.items():
        if alias in words:
            return CITIES[name][0], CITIES[name][1]
    return None


def city_meta(city: str) -> CityMeta:
    return CITY_META.get(city, CITY_META["Bengaluru"])


def deep_ground_temp(city: str) -> float:
    """Undisturbed sub-slab earth temperature (~annual mean air + 1.2 C, Kusuda)."""
    _lat, _lon, tmax, tmin, _rh = CITIES[city]
    annual_mean = (sum(tmax) + sum(tmin)) / 24.0
    return round(annual_mean + 1.2, 1)


def seasonal_wind(city: str, month: int) -> tuple[Direction, float]:
    """Prevailing wind direction and 10 m meteorological mean speed (m/s) for a city & month."""
    meta = city_meta(city)
    if 6 <= month <= 9:
        return meta.wind_monsoon
    if month in (11, 12, 1, 2):
        return meta.wind_winter
    return meta.wind_summer


def abl_wind_speed(speed_10m: float, level_index: int, floor_height: float = 3.15,
                   terrain_alpha: float = 0.28) -> float:
    """Suburban Atmospheric Boundary Layer (ABL) wind speed at window mid-height.

    ASHRAE Fundamentals Ch. 24 power-law profile for suburban/urban residential
    terrain (alpha=0.28, shelter factor 0.85 at ground floor):
        U(z) = U_10 * (z / 10)^alpha * shelter
    Ground floor (z=1.6m) ~ 0.56 * U_10; Level 1 (z=4.75m) ~ 0.75 * U_10;
    Level 2 (z=7.9m) ~ 0.89 * U_10.
    """
    z = max(1.5, 1.6 + max(0, level_index) * floor_height)
    shelter = 0.90 if level_index == 0 else (0.95 if level_index == 1 else 1.0)
    return max(0.5, speed_10m * ((z / 10.0) ** terrain_alpha) * shelter)


# ---------------------------------------------------------------------------
# Psychrometrics (ASHRAE Fundamentals & Stull 2011)
# ---------------------------------------------------------------------------

def barometric_pressure_kpa(elevation_m: float) -> float:
    """Standard atmospheric pressure in kPa at elevation (m)."""
    return 101.325 * ((1.0 - 2.25577e-5 * max(0.0, elevation_m)) ** 5.2559)


def air_density(temp_c: float, elevation_m: float = 0.0) -> float:
    """Moist/dry air density rho (kg/m3) at temperature (C) and elevation (m)."""
    p_pa = barometric_pressure_kpa(elevation_m) * 1000.0
    return p_pa / (287.058 * (temp_c + 273.15))


def saturation_vapor_pressure_kpa(temp_c: float) -> float:
    """Magnus-Tetens saturation vapor pressure (kPa) for liquid water."""
    return 0.61078 * math.exp((17.2694 * temp_c) / (temp_c + 237.3))


def humidity_ratio(temp_c: float, rh_pct: float, elevation_m: float = 0.0) -> float:
    """Humidity ratio W (kg water / kg dry air)."""
    p = barometric_pressure_kpa(elevation_m)
    pv = (max(1.0, min(100.0, rh_pct)) / 100.0) * saturation_vapor_pressure_kpa(temp_c)
    return 0.621945 * pv / max(p - pv, 1.0)


def wet_bulb_c(temp_c: float, rh_pct: float) -> float:
    """Wet-bulb temperature (C) via Stull (2011), accurate to +/-0.3 C."""
    rh = max(5.0, min(100.0, rh_pct))
    t = temp_c
    wb = (
        t * math.atan(0.151977 * math.sqrt(rh + 8.313659))
        + math.atan(t + rh)
        - math.atan(rh - 1.676331)
        + 0.00391838 * (rh ** 1.5) * math.atan(0.023101 * rh)
        - 4.686035
    )
    return round(wb, 1)


def heat_index_c(temp_c: float, rh_pct: float) -> float:
    """Apparent / Heat Index temperature (C) via NOAA Rothfusz regression."""
    rh = max(5.0, min(100.0, rh_pct))
    if temp_c < 26.7:
        # Mild Steadman adjustment below 27 C
        e_hpa = (rh / 100.0) * saturation_vapor_pressure_kpa(temp_c) * 10.0
        return round(temp_c + 0.33 * e_hpa - 4.0 if temp_c >= 23.0 else temp_c, 1)
    tf = temp_c * 9.0 / 5.0 + 32.0
    hi_f = (
        -42.379
        + 2.04901523 * tf
        + 10.14333127 * rh
        - 0.22475541 * tf * rh
        - 6.83783e-3 * tf * tf
        - 5.481717e-2 * rh * rh
        + 1.22874e-3 * tf * tf * rh
        + 8.5282e-4 * tf * rh * rh
        - 1.99e-6 * tf * tf * rh * rh
    )
    if rh < 13.0 and 80.0 <= tf <= 112.0:
        hi_f -= ((13.0 - rh) / 4.0) * math.sqrt((17.0 - abs(tf - 95.0)) / 17.0)
    elif rh > 85.0 and 80.0 <= tf <= 87.0:
        hi_f += ((rh - 85.0) / 10.0) * ((87.0 - tf) / 5.0)
    hi_c = (hi_f - 32.0) * 5.0 / 9.0
    return round(max(temp_c, hi_c), 1)


def hourly_rh(t_hour: float, t_max: float, t_min: float, mean_rh: float) -> float:
    """Diurnal relative humidity curve keeping dew-point nearly conserved through the day.

    Cool pre-dawn air holds higher RH; hot mid-afternoon air holds lower RH.
    """
    t_mean = 0.5 * (t_max + t_min)
    es_mean = saturation_vapor_pressure_kpa(t_mean)
    e_actual = (max(10.0, min(98.0, mean_rh)) / 100.0) * es_mean
    es_now = max(0.2, saturation_vapor_pressure_kpa(t_hour))
    return max(12.0, min(98.0, 100.0 * e_actual / es_now))


# ---------------------------------------------------------------------------
# Ineichen-Perez Clear-Sky & Sky-Diffuse Solar Model
# ---------------------------------------------------------------------------

def ineichen_perez_irradiance(
    alt: float,
    az: float,
    bearing: float | None,
    day_of_year: int,
    elevation_m: float,
    turbidity: float,
    clearness: float,
) -> tuple[float, float]:
    """(beam, diffuse) W/m2 on a vertical wall (`bearing`) or horizontal roof (`None`).

    Uses Kasten-Young (1989) optical air mass + Ineichen-Perez (2002) clear-sky
    GHI/DNI with seasonal Linke turbidity and Indian monsoon cloud attenuation.
    """
    if alt <= 0.5:
        return 0.0, 0.0
    alt_rad = math.radians(alt)
    sin_a = math.sin(alt_rad)
    # Extraterrestrial normal irradiance corrected for orbital eccentricity
    i0 = 1366.1 * (1.0 + 0.033 * math.cos(2.0 * math.pi * day_of_year / 365.0))
    # Kasten-Young (1989) optical air mass, pressure-corrected for city altitude
    p_ratio = barometric_pressure_kpa(elevation_m) / 101.325
    am = p_ratio / (sin_a + 0.50572 * ((alt + 6.07995) ** -1.6364))

    # Ineichen-Perez (2002) clear-sky coefficients
    fh1 = math.exp(-elevation_m / 8000.0)
    fh2 = math.exp(-elevation_m / 1250.0)
    cg1 = 5.09e-5 * elevation_m + 0.868
    cg2 = 3.92e-5 * elevation_m + 0.0387
    tl = max(2.2, min(7.0, turbidity))

    ghi_clear = max(
        0.0,
        cg1 * i0 * sin_a * math.exp(-cg2 * am * (fh1 + fh2 * (tl - 1.0))) * math.exp(0.01 * (am ** 1.8)),
    )
    # Ineichen-Perez direct normal irradiance (with turbidity attenuation)
    b_coef = 0.664 + 0.163 / max(fh1, 0.2)
    dni_clear = max(0.0, b_coef * i0 * math.exp(-0.09 * am * (tl - 1.0)))
    dni_clear = min(dni_clear, ghi_clear / max(sin_a, 0.08))
    dhi_clear = max(0.0, ghi_clear - dni_clear * sin_a)

    # Cloud attenuation via monthly clearness factor (monsoon overcast shifts beam -> diffuse)
    kt = max(0.35, min(1.0, clearness))
    beam_frac = max(0.18, (kt - 0.25) / 0.75)
    dni = dni_clear * beam_frac
    dhi = dhi_clear * kt + (1.0 - beam_frac) * 0.42 * ghi_clear * kt
    ghi = dni * sin_a + dhi

    if bearing is None:
        return dni * sin_a, dhi

    cos_i = math.cos(alt_rad) * math.cos(math.radians(az - bearing))
    # Circumsolar brightening + isotropic sky view (0.5) + urban ground albedo (0.20)
    circumsolar = max(0.0, cos_i) * 0.18 * dhi
    iso_sky = 0.5 * 0.82 * dhi
    ground_ref = 0.20 * 0.5 * ghi
    return dni * max(cos_i, 0.0), iso_sky + circumsolar + ground_ref


__all__ = [
    "ALIASES", "CITIES", "CITY_META", "CityMeta", "abl_wind_speed", "air_density",
    "barometric_pressure_kpa", "city_coordinates", "city_meta", "deep_ground_temp",
    "heat_index_c", "hourly_rh", "humidity_ratio", "ineichen_perez_irradiance",
    "nearest_city", "saturation_vapor_pressure_kpa", "seasonal_wind", "wet_bulb_c",
]
