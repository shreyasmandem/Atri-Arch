"""Interior Design Studio engine: lookbook themes, finishes, furniture editing, and BOQ.

Mirrors the Exterior Designer's expressive grammar (`engines/experience/exteriors.py`)
for the inside of the house, supporting BOTH whole-house themes and per-room
customisation:

* **Curated Lookbook Themes** (`THEMES`): 24 Indian and international interior
  design languages with coordinated walls, accent walls, flooring, wall
  treatments, false ceilings, cabinetry/woodwork, upholstery, metalwork, window
  drapery, rugs, wall art, indoor greenery, and lighting mood.
* **Architectural Finishes**: 14 flooring materials, 8 wall treatments (fluted
  wood slats, wainscoting, limewash, brick, stone, wallpaper, micro-cement),
  5 false ceiling profiles, 4 colour temperatures + 4 ambient lighting moods +
  5 fixture styles, 5 window treatments, 5 rug styles, and 5 wall art styles.
* **Room Furniture & Layout Editor**: 75+ Indian-market furniture, kitchen, puja,
  bath, lighting, appliance, and decor items with real dimensions, standard
  Indian size presets (in feet and metres), smart door-swing-aware auto-placement,
  collision & room-bounds checking, one-click layout presets, and per-item
  custom finishes.
* **Live Interior BOQ & Costing**: Real-time furniture + architectural finishes
  + false ceiling + window treatment + lighting cost calculation per room and
  whole house in INR.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import uuid
from dataclasses import replace
from typing import Any

from aip.domain.brief import ClientBrief, DesignStyle, StylePreference
from aip.domain.geometry import BoundingBox, Vec2
from aip.domain.plan import FloorPlan, Room, RoomType
from aip.engines.interior.catalog import CATALOGUE, FurnitureItem, Placement, items_for

T = RoomType
_BEDS = {T.MASTER_BEDROOM, T.BEDROOM, T.GUEST_BEDROOM, T.CHILDREN_BEDROOM}
_SITTING = {T.LIVING, T.DRAWING, T.FAMILY}
_ANY_DRY = _BEDS | _SITTING | {T.DINING, T.STUDY, T.HOME_OFFICE, T.LIBRARY, T.FOYER, T.HOME_THEATRE, T.GYM}
_OUTSIDE = {T.BALCONY, T.TERRACE, T.VERANDAH, T.COURTYARD}
_WET = {T.BATHROOM, T.TOILET, T.POWDER}
_SKIP_ROOMS = {T.SHAFT, T.STAIRCASE, T.CORRIDOR, T.LOBBY}


def _i(*args: Any, **kwargs: Any) -> FurnitureItem:
    return FurnitureItem(*args, **kwargs)


# ---------------------------------------------------------------------------
# Expanded Indian & Global Furniture + Decor Catalogue
# ---------------------------------------------------------------------------

EXTRAS: list[tuple[str, frozenset[RoomType], FurnitureItem]] = [
    # Seating
    ("Seating", frozenset(_SITTING | {T.VERANDAH}),
     _i("sofa_l", "L-shaped sectional sofa", 2.4, 1.65, 0.85, Placement.CORNER, front_clearance=0.9, cost=86_000)),
    ("Seating", frozenset(_SITTING | _BEDS | {T.STUDY}),
     _i("diwan", "Diwan with bolsters", 1.9, 0.8, 0.48, Placement.AGAINST_WALL, front_clearance=0.6, cost=28_000)),
    ("Seating", frozenset(_SITTING),
     _i("sofa_bed", "Sofa-cum-bed", 1.9, 0.9, 0.85, Placement.AGAINST_WALL, front_clearance=1.2, cost=44_000)),
    ("Seating", frozenset(_SITTING | _OUTSIDE),
     _i("jhoola", "Carved teak jhoola swing", 1.5, 0.8, 2.3, Placement.FLOATING, front_clearance=0.9, cost=42_000)),
    ("Seating", frozenset(_SITTING | _BEDS),
     _i("baithak", "Low floor baithak seating", 2.0, 0.8, 0.28, Placement.AGAINST_WALL, front_clearance=0.6, cost=14_000)),
    ("Seating", frozenset(_ANY_DRY | _OUTSIDE),
     _i("accent_chair_x", "Lounge accent chair", 0.78, 0.8, 0.9, Placement.CORNER, front_clearance=0.45, cost=18_500)),
    ("Seating", frozenset(_SITTING | _BEDS),
     _i("recliner_single", "Single recliner chair", 0.9, 0.95, 1.0, Placement.CORNER, front_clearance=0.8, cost=36_000)),
    ("Seating", frozenset(_SITTING | _BEDS | _OUTSIDE),
     _i("egg_swing", "Hanging cane egg chair", 0.95, 0.95, 1.9, Placement.CORNER, front_clearance=0.45, cost=19_500)),
    ("Seating", frozenset(_BEDS | {T.FOYER} | _SITTING),
     _i("bench", "Upholstered bench", 1.25, 0.42, 0.46, Placement.AGAINST_WALL, front_clearance=0.5, cost=11_500)),
    ("Seating", frozenset(_ANY_DRY),
     _i("pouffe", "Woven pouffe / ottoman", 0.5, 0.5, 0.42, Placement.FLOATING, front_clearance=0.2, cost=4_500)),
    ("Seating", frozenset(_SITTING | _BEDS),
     _i("bean_bag", "Lounge bean bag", 0.85, 0.85, 0.7, Placement.FLOATING, front_clearance=0.3, cost=5_500)),
    ("Seating", frozenset({T.DINING, T.KITCHEN}),
     _i("bench_dining", "Solid timber dining bench", 1.5, 0.42, 0.46, Placement.AGAINST_WALL, front_clearance=0.4, cost=14_000)),
    ("Seating", frozenset(_OUTSIDE),
     _i("outdoor_set", "Cane bistro chairs & table", 1.5, 1.1, 0.78, Placement.FLOATING, front_clearance=0.4, cost=24_000)),

    # Beds
    ("Beds", frozenset(_BEDS),
     _i("bed_storage", "Queen bed with hydraulic storage", 1.52, 2.0, 1.12, Placement.AGAINST_WALL,
        front_clearance=0.75, side_clearance=0.6, cost=44_000)),
    ("Beds", frozenset(_BEDS),
     _i("bed_king_x", "Upholstered king bed", 1.83, 2.03, 1.18, Placement.AGAINST_WALL,
        front_clearance=0.75, side_clearance=0.7, cost=54_000)),
    ("Beds", frozenset(_BEDS),
     _i("bed_palang", "Four-poster carved teak bed", 1.83, 2.1, 2.1, Placement.AGAINST_WALL,
        front_clearance=0.75, side_clearance=0.7, cost=98_000)),
    ("Beds", frozenset({T.CHILDREN_BEDROOM, T.BEDROOM, T.GUEST_BEDROOM}),
     _i("bed_bunk", "Twin bunk bed", 1.0, 2.0, 1.75, Placement.AGAINST_WALL, front_clearance=0.7, cost=39_000)),
    ("Beds", frozenset(_BEDS),
     _i("bed_single_x", "Single bed", 0.99, 1.9, 0.98, Placement.AGAINST_WALL, front_clearance=0.7, side_clearance=0.4, cost=23_000)),
    ("Beds", frozenset(_BEDS),
     _i("crib", "Baby cot / crib", 1.25, 0.7, 0.95, Placement.AGAINST_WALL, front_clearance=0.6, cost=18_000)),

    # Tables
    ("Tables", frozenset({T.DINING} | _SITTING),
     _i("dining_4", "Four-seat dining table", 1.25, 0.8, 0.76, Placement.CENTRE, front_clearance=0.85, side_clearance=0.85, cost=34_000)),
    ("Tables", frozenset({T.DINING}),
     _i("dining_8", "Eight-seat dining table", 2.35, 1.0, 0.76, Placement.CENTRE, front_clearance=0.85, side_clearance=0.85, cost=82_000)),
    ("Tables", frozenset({T.DINING} | _SITTING),
     _i("dining_round", "Round marble dining table", 1.25, 1.25, 0.76, Placement.CENTRE, front_clearance=0.85, side_clearance=0.85, cost=42_000)),
    ("Tables", frozenset(_SITTING | _BEDS),
     _i("coffee_table_x", "Marble-top coffee table", 1.15, 0.65, 0.42, Placement.CENTRE, front_clearance=0.45, cost=22_000)),
    ("Tables", frozenset(_ANY_DRY | _OUTSIDE),
     _i("side_table", "Accent side table", 0.48, 0.48, 0.56, Placement.FLOATING, front_clearance=0.2, cost=7_500)),
    ("Tables", frozenset(_BEDS | {T.STUDY, T.HOME_OFFICE, T.LIBRARY, T.FAMILY}),
     _i("wfh_desk", "WFH standing desk & dual monitors", 1.4, 0.7, 0.76, Placement.AGAINST_WALL, front_clearance=0.85, cost=36_000)),
    ("Tables", frozenset(_BEDS | {T.STUDY, T.HOME_OFFICE, T.LIBRARY}),
     _i("study_desk_x", "Timber study desk", 1.2, 0.6, 0.75, Placement.AGAINST_WALL, front_clearance=0.8, cost=18_000)),
    ("Tables", frozenset(_BEDS),
     _i("dressing_table", "Vanity dresser with backlit mirror", 1.05, 0.45, 1.65, Placement.AGAINST_WALL, front_clearance=0.6, cost=24_000)),
    ("Tables", frozenset(_SITTING | _BEDS | {T.PUJA, T.VERANDAH}),
     _i("chowki", "Low carved chowki table", 0.6, 0.6, 0.35, Placement.FLOATING, front_clearance=0.3, cost=7_500)),

    # Storage & Media
    ("Storage", frozenset(_SITTING | {T.FAMILY, T.HOME_THEATRE}),
     _i("tv_unit_modern", "Floating TV console & fluted wall", 2.1, 0.42, 1.85, Placement.AGAINST_WALL, front_clearance=0.8, cost=48_000)),
    ("Storage", frozenset(_BEDS),
     _i("wardrobe_sliding", "Floor-to-ceiling sliding wardrobe", 2.4, 0.62, 2.4, Placement.AGAINST_WALL, front_clearance=0.45, cost=98_000)),
    ("Storage", frozenset(_BEDS),
     _i("wardrobe_glass", "Tinted glass LED wardrobe", 2.4, 0.62, 2.4, Placement.AGAINST_WALL, front_clearance=0.65, cost=118_000)),
    ("Storage", frozenset(_SITTING | _BEDS | {T.STUDY, T.LIBRARY, T.HOME_OFFICE}),
     _i("bookshelf_x", "Architectural open bookshelf", 1.0, 0.34, 2.0, Placement.AGAINST_WALL, front_clearance=0.55, cost=19_000)),
    ("Storage", frozenset({T.DINING} | _SITTING),
     _i("crockery_x", "Glass-front crockery cabinet", 1.2, 0.45, 1.95, Placement.AGAINST_WALL, front_clearance=0.7, cost=42_000)),
    ("Storage", frozenset(_SITTING | {T.DINING, T.FOYER}),
     _i("console_x", "Entryway console table", 1.25, 0.36, 0.82, Placement.AGAINST_WALL, front_clearance=0.5, cost=16_500)),
    ("Storage", frozenset(_SITTING | {T.DINING}),
     _i("bar_cabinet", "Home bar cabinet", 1.05, 0.46, 1.65, Placement.AGAINST_WALL, front_clearance=0.65, cost=38_000)),
    ("Storage", frozenset(_BEDS | {T.STUDY}),
     _i("chest_drawers", "Six-drawer chest", 0.95, 0.46, 1.05, Placement.AGAINST_WALL, front_clearance=0.6, cost=25_000)),
    ("Storage", frozenset({T.FOYER} | _SITTING),
     _i("shoe_bench", "Shoe cabinet with cushioned seat", 1.1, 0.38, 0.52, Placement.AGAINST_WALL, front_clearance=0.6, cost=14_000)),
    ("Storage", frozenset(_SITTING | {T.DINING, T.FOYER}),
     _i("jaali_screen", "CNC timber jaali room divider", 1.4, 0.08, 2.1, Placement.FLOATING, front_clearance=0.3, cost=28_000)),

    # Kitchen & Bar
    ("Kitchen", frozenset({T.KITCHEN}),
     _i("counter_l", "L-shaped modular kitchen", 2.4, 2.0, 0.9, Placement.CORNER, front_clearance=1.0, cost=165_000)),
    ("Kitchen", frozenset({T.KITCHEN, T.DINING} | _SITTING),
     _i("bar_counter", "Breakfast island with 2 bar stools", 1.5, 0.65, 1.02, Placement.CENTRE, front_clearance=0.7, cost=34_000)),
    ("Kitchen", frozenset({T.KITCHEN, T.UTILITY}),
     _i("fridge_x", "Double-door refrigerator", 0.78, 0.72, 1.82, Placement.AGAINST_WALL, front_clearance=0.85, cost=58_000)),
    ("Kitchen", frozenset({T.KITCHEN, T.UTILITY}),
     _i("tall_unit_x", "Built-in oven & larder tall unit", 0.65, 0.62, 2.15, Placement.CORNER, front_clearance=0.85, cost=52_000)),
    ("Kitchen", frozenset({T.KITCHEN}),
     _i("chimney", "Auto-clean kitchen chimney", 0.9, 0.48, 0.6, Placement.AGAINST_WALL, front_clearance=0.0, cost=24_000)),

    # Puja
    ("Puja", frozenset({T.PUJA}),
     _i("mandir_floor", "Carved teak mandir with drawer", 0.95, 0.48, 1.85, Placement.AGAINST_WALL, front_clearance=0.9, cost=48_000)),
    ("Puja", frozenset({T.PUJA, T.FOYER} | _SITTING | {T.DINING}),
     _i("mandir_corian", "Backlit Corian CNC mandir", 1.0, 0.48, 1.85, Placement.AGAINST_WALL, front_clearance=0.9, cost=42_000)),
    ("Puja", frozenset({T.PUJA} | _SITTING | {T.DINING, T.KITCHEN}),
     _i("mandir_wall", "Wall-mounted timber mandir", 0.75, 0.35, 0.95, Placement.AGAINST_WALL, front_clearance=0.8, cost=24_000)),
    ("Puja", frozenset({T.PUJA, T.FOYER} | _SITTING),
     _i("diya_stand", "Standing brass deepam lamp", 0.35, 0.35, 1.25, Placement.CORNER, front_clearance=0.2, cost=7_500)),

    # Bath
    ("Bath", frozenset({T.BATHROOM}),
     _i("bathtub", "Freestanding soaking bathtub", 1.55, 0.78, 0.58, Placement.AGAINST_WALL, front_clearance=0.6, cost=58_000)),
    ("Bath", frozenset(_WET),
     _i("basin_vanity", "Floating marble vanity & LED mirror", 0.95, 0.5, 0.85, Placement.AGAINST_WALL, front_clearance=0.65, cost=32_000)),
    ("Bath", frozenset(_WET),
     _i("shower_cubicle", "Framed glass shower cubicle", 1.0, 1.0, 2.1, Placement.CORNER, front_clearance=0.55, cost=36_000)),
    ("Bath", frozenset(_WET),
     _i("bath_cabinet", "Tall linen & bath tower", 0.45, 0.32, 1.65, Placement.AGAINST_WALL, front_clearance=0.45, cost=14_000)),

    # Lighting & Appliances
    ("Lighting", frozenset(_ANY_DRY),
     _i("floor_lamp", "Sculptural arc floor lamp", 0.45, 0.45, 1.72, Placement.CORNER, front_clearance=0.1, cost=11_500)),
    ("Lighting", frozenset(_SITTING | {T.DINING, T.FOYER}),
     _i("chandelier", "Statement brass chandelier", 0.85, 0.85, 0.8, Placement.CENTRE, front_clearance=0.0, cost=36_000)),
    ("Lighting", frozenset(_SITTING | _BEDS | {T.DINING, T.KITCHEN, T.STUDY}),
     _i("pendant_light", "Cluster pendant light", 0.6, 0.6, 0.7, Placement.FLOATING, front_clearance=0.0, cost=12_000)),
    ("Appliances", frozenset(_ANY_DRY - {T.FOYER, T.GYM}),
     _i("ac_split", "Inverter split AC", 0.96, 0.24, 0.32, Placement.AGAINST_WALL, front_clearance=0.0, cost=44_000)),
    ("Appliances", frozenset(_SITTING | _BEDS | {T.HOME_THEATRE, T.STUDY}),
     _i("tv_wall", "Wall-mounted 55\" OLED TV", 1.24, 0.08, 0.72, Placement.AGAINST_WALL, front_clearance=0.0, cost=65_000)),
    ("Appliances", frozenset(_BEDS | _SITTING | {T.STUDY}),
     _i("air_purifier", "Smart HEPA air purifier", 0.34, 0.34, 0.62, Placement.CORNER, front_clearance=0.15, cost=16_500)),
    ("Appliances", frozenset({T.UTILITY, T.BATHROOM, T.KITCHEN, T.BALCONY}),
     _i("washer_front", "Front-load washer-dryer", 0.6, 0.6, 0.85, Placement.AGAINST_WALL, front_clearance=0.7, cost=42_000)),

    # Decor & Greenery
    ("Decor", frozenset(_ANY_DRY | _OUTSIDE),
     _i("rug_dhurrie", "Handwoven area rug (5 × 8 ft)", 2.2, 1.5, 0.015, Placement.FLOATING, front_clearance=0.0, cost=14_500)),
    ("Decor", frozenset(_ANY_DRY | _OUTSIDE | {T.PUJA}),
     _i("rug_round", "Woven jute round rug", 1.55, 1.55, 0.015, Placement.FLOATING, front_clearance=0.0, cost=9_500)),
    ("Decor", frozenset(_ANY_DRY | _OUTSIDE),
     _i("plant_tall", "Fiddle-leaf fig in ceramic planter", 0.52, 0.52, 1.65, Placement.CORNER, front_clearance=0.1, cost=5_500)),
    ("Decor", frozenset(_ANY_DRY | _OUTSIDE),
     _i("plant_small", "Indoor snake plant in pot", 0.36, 0.36, 0.72, Placement.CORNER, front_clearance=0.1, cost=2_200)),
    ("Decor", frozenset(_ANY_DRY),
     _i("wall_art", "Framed feature artwork", 1.25, 0.05, 0.92, Placement.AGAINST_WALL, front_clearance=0.0, cost=14_000)),
    ("Decor", frozenset(_ANY_DRY),
     _i("mirror_full", "Arched full-length mirror", 0.65, 0.06, 1.75, Placement.AGAINST_WALL, front_clearance=0.5, cost=9_500)),
    ("Decor", frozenset(_ANY_DRY | _WET),
     _i("mirror_round", "Brass-rimmed round mirror", 0.75, 0.05, 0.75, Placement.AGAINST_WALL, front_clearance=0.0, cost=7_500)),
    ("Decor", frozenset(_ANY_DRY | _OUTSIDE),
     _i("urli", "Brass urli bowl with florals", 0.58, 0.58, 0.32, Placement.FLOATING, front_clearance=0.15, cost=7_500)),
    ("Decor", frozenset(_ANY_DRY),
     _i("wall_shelf", "Floating timber wall shelf", 1.2, 0.25, 0.3, Placement.AGAINST_WALL, front_clearance=0.0, cost=5_000)),
    ("Decor", frozenset(_SITTING | {T.FOYER, T.DINING}),
     _i("floor_vase", "Tall sculpted terracotta vase", 0.4, 0.4, 0.68, Placement.CORNER, front_clearance=0.1, cost=6_500)),
]

WALL_MOUNTED = {"tv_wall", "ac_split", "mirror_round", "chimney", "wall_art", "wall_shelf", "mandir_wall"}
CEILING_HUNG = {"chandelier", "pendant_light"}
FLOOR_LAYING = {"rug_dhurrie", "rug_round", "mat_area"}


def _ft(w_ft: float, d_ft: float) -> tuple[float, float]:
    return round(w_ft * 0.3048, 3), round(d_ft * 0.3048, 3)


SIZES: list[tuple[tuple[str, ...], list[tuple[str, float, float]]]] = [
    (("bed_bunk",), [("Single bunk", 3.2, 6.5), ("Wide bunk", 3.8, 6.5)]),
    (("bed",), [("Single 3 × 6.25 ft", 3.0, 6.25), ("Double 4.5 × 6.25 ft", 4.5, 6.25),
                ("Queen 5 × 6.5 ft", 5.0, 6.5), ("King 6 × 6.7 ft", 6.0, 6.66)]),
    (("dining_round",), [("2-seat round", 2.8, 2.8), ("4-seat round", 4.0, 4.0), ("6-seat round", 4.8, 4.8)]),
    (("dining",), [("4-seat 4 × 2.6 ft", 4.1, 2.6), ("6-seat 6 × 3 ft", 5.9, 3.0), ("8-seat 7.8 × 3.3 ft", 7.8, 3.3)]),
    (("sofa_l", "sectional"), [("Compact L 7 × 5 ft", 7.0, 5.0), ("Standard L 8 × 5.4 ft", 7.9, 5.4), ("Grand L 9 × 6 ft", 9.0, 6.0)]),
    (("sofa", "sofa_formal", "sofa_bed"), [("2-seater 5 ft", 5.0, 2.9), ("3-seater 7 ft", 6.9, 2.95), ("4-seater 8 ft", 8.0, 3.0)]),
    (("diwan", "baithak", "bench"), [("4 ft", 4.0, 2.0), ("5 ft", 5.0, 2.4), ("6 ft", 6.2, 2.6)]),
    (("wardrobe",), [("3-door 4.5 ft", 4.5, 2.0), ("4-door 6 ft", 6.0, 2.0), ("Sliding 8 ft", 7.9, 2.1)]),
    (("coffee_table", "centre_table", "family_table"), [("Compact 3 × 1.8 ft", 3.0, 1.8), ("Standard 3.8 × 2.1 ft", 3.8, 2.1), ("Large 4.6 × 2.5 ft", 4.6, 2.5)]),
    (("tv_unit", "family_tv"), [("5 ft", 5.0, 1.4), ("6 ft", 6.0, 1.5), ("7 ft", 7.0, 1.5), ("8 ft", 8.0, 1.5)]),
    (("tv_wall",), [("43 inch", 3.2, 0.26), ("55 inch", 4.05, 0.26), ("65 inch", 4.78, 0.26), ("75 inch", 5.5, 0.3)]),
    (("study_desk", "desk", "wfh_desk"), [("3.5 ft", 3.5, 2.0), ("4.5 ft", 4.5, 2.2), ("5.5 ft", 5.5, 2.3)]),
    (("rug",), [("4 × 6 ft", 6.0, 4.0), ("5 × 8 ft", 7.5, 5.0), ("6 × 9 ft", 9.0, 6.0), ("8 × 10 ft", 10.0, 8.0)]),
    (("bookshelf", "shelving", "bookwall"), [("3 ft", 3.0, 1.1), ("4 ft", 4.0, 1.15), ("6 ft", 6.0, 1.15)]),
    (("crockery", "sideboard", "console", "bar_cabinet"), [("3.5 ft", 3.5, 1.3), ("4.5 ft", 4.5, 1.5), ("5.5 ft", 5.5, 1.5)]),
    (("accent_chair", "armchair", "wing_chair", "reading_chair"), [("Compact", 2.3, 2.4), ("Standard", 2.55, 2.6), ("Lounge", 2.9, 2.9)]),
]


def sizes_for(item_id: str) -> list[dict[str, Any]]:
    for prefixes, sizes in SIZES:
        if item_id.startswith(prefixes):
            out = []
            for name, w_ft, d_ft in sizes:
                w, d = _ft(w_ft, d_ft)
                out.append({"name": name, "w": w, "d": d, "ft": f"{w_ft:g} × {d_ft:g} ft", "m": f"{w:.2f} × {d:.2f} m"})
            return out
    return []


_FABRIC_PREFIXES = (
    "sofa", "sectional", "recliner", "accent_chair", "wing_chair", "armchair",
    "reading_chair", "diwan", "baithak", "bean_bag", "pouffe", "bench", "rug",
    "sofa_bed", "task_chair",
)
_METAL_PREFIXES = ("diya_stand", "urli", "floor_lamp", "chandelier", "pendant_light", "mirror_round")


def colour_group(item_id: str) -> str:
    if item_id.startswith(("wc", "shower", "washer", "fridge", "chimney", "ac_split", "tv_wall",
                           "bathtub", "plant", "air_purifier", "treadmill", "mat_area", "floor_vase")):
        return "none"
    if item_id.startswith(_FABRIC_PREFIXES):
        return "fabric"
    if item_id.startswith(_METAL_PREFIXES):
        return "metal"
    return "wood"


def _group_of(it: FurnitureItem) -> str:
    iid = it.id
    if iid.startswith("bed") or iid == "crib":
        return "Beds"
    if iid.startswith(("sofa", "sectional", "recliner", "accent", "wing", "armchair", "reading",
                       "task_chair", "luggage", "diwan", "jhoola", "baithak", "egg", "bench", "pouffe", "bean")):
        return "Seating"
    if iid.startswith(("dining", "coffee", "centre", "family_table", "desk", "study_desk", "wfh_desk",
                       "nightstand", "dresser", "dressing", "side_table", "chowki")):
        return "Tables"
    if iid.startswith(("counter", "fridge", "tall_unit", "bar_counter", "chimney")):
        return "Kitchen"
    if iid.startswith(("mandir", "diya")):
        return "Puja"
    if iid.startswith(("wc", "basin", "shower", "bathtub", "bath_cabinet")):
        return "Bath"
    if iid.startswith(("floor_lamp", "chandelier", "pendant")):
        return "Lighting"
    if iid.startswith(("ac_", "tv_wall", "air_purifier", "washer", "utility_sink")):
        return "Appliances"
    if iid.startswith(("rug", "plant", "wall_art", "mirror", "urli", "wall_shelf", "floor_vase")):
        return "Decor"
    return "Storage"


def _build_all_items() -> dict[str, tuple[str, FurnitureItem]]:
    out: dict[str, tuple[str, FurnitureItem]] = {}
    for _rt, items in CATALOGUE.items():
        for it in items:
            out.setdefault(it.id, (_group_of(it), it))
    for group, _rooms, it in EXTRAS:
        out[it.id] = (group, it)
    return out


ALL_ITEMS: dict[str, tuple[str, FurnitureItem]] = _build_all_items()


def get_item(item_id: str) -> FurnitureItem | None:
    hit = ALL_ITEMS.get(item_id)
    return hit[1] if hit else None


# ---------------------------------------------------------------------------
# Architectural Finishes, Materials, Lighting, Decor Vocabularies
# ---------------------------------------------------------------------------

FLOORS: list[dict[str, Any]] = [
    {"id": "italian_marble", "name": "Italian Statuario marble", "hex": "#f0ece4", "tex": "marble", "rate_m2": 3200, "desc": "Honed white veined marble slabs"},
    {"id": "marble", "name": "White Makrana marble", "hex": "#e8e3d9", "tex": "marble", "rate_m2": 2100, "desc": "Classic cool Indian white marble"},
    {"id": "vitrified", "name": "Large vitrified porcelain", "hex": "#d8d3ca", "tex": "tile_grid", "rate_m2": 1350, "desc": "Seamless 1200 × 600 matte porcelain"},
    {"id": "herringbone_wood", "name": "Herringbone oak parquet", "hex": "#a87e52", "tex": "herringbone", "rate_m2": 2600, "desc": "Warm chevron-laid engineered oak"},
    {"id": "wood", "name": "Engineered walnut timber", "hex": "#7f5636", "tex": "timber", "rate_m2": 2100, "desc": "Brushed matte wide-plank timber"},
    {"id": "kota", "name": "Honed Kota stone", "hex": "#7f8a7c", "tex": "paving", "rate_m2": 1100, "desc": "Naturally cool olive-grey Indian limestone"},
    {"id": "jaisalmer", "name": "Jaisalmer honey stone", "hex": "#d4b474", "tex": "stone", "rate_m2": 1550, "desc": "Warm golden Rajasthan sandstone"},
    {"id": "athangudi", "name": "Athangudi heritage tile", "hex": "#a85a3c", "tex": "athangudi", "rate_m2": 1850, "desc": "Handcrafted Chettinad geometric cement tile"},
    {"id": "terrazzo", "name": "Artisan terrazzo", "hex": "#cfc6b6", "tex": "terrazzo", "rate_m2": 1950, "desc": "Cast-in-situ marble-chip terrazzo"},
    {"id": "microcement", "name": "Seamless micro-cement", "hex": "#b7b5b0", "tex": "concrete", "rate_m2": 2200, "desc": "Joint-free architectural waxed finish"},
    {"id": "slate_stone", "name": "Charcoal slate stone", "hex": "#3d4247", "tex": "slate", "rate_m2": 1600, "desc": "Deep cleft dark natural stone"},
    {"id": "moroccan_tile", "name": "Moroccan pattern tile", "hex": "#45687b", "tex": "athangudi", "rate_m2": 1750, "desc": "Artisanal glazed ceramic motif"},
    {"id": "granite", "name": "Flamed black granite", "hex": "#2f3033", "tex": "concrete", "rate_m2": 1700, "desc": "Leather-finish dark granite"},
    {"id": "redoxide", "name": "Traditional red oxide", "hex": "#8d3c2b", "tex": "limewash", "rate_m2": 1250, "desc": "Hand-burnished cool terracotta oxide"},
]
FLOORS_BY_ID = {f["id"]: f for f in FLOORS}

WALL_TREATMENTS: list[dict[str, Any]] = [
    {"id": "plaster", "name": "Smooth matte emulsion", "tex": "plaster", "rate_m2": 420, "desc": "Crisp low-VOC washable matte finish"},
    {"id": "limewash", "name": "Textured limewash", "tex": "limewash", "rate_m2": 720, "desc": "Hand-brushed mineral chalk clouding"},
    {"id": "fluted_wood", "name": "Fluted wood panelling", "tex": "fluted", "rate_m2": 1450, "desc": "Vertical timber battens on the feature wall"},
    {"id": "wainscoting", "name": "Classic wainscoting mouldings", "tex": "wainscot", "rate_m2": 1050, "desc": "Architectural dado rail & wall frame panels"},
    {"id": "exposed_brick", "name": "Exposed wirecut brick", "tex": "brick", "rate_m2": 1250, "desc": "Tactile kiln-fired brick feature wall"},
    {"id": "stone_cladding", "name": "Honed stone wall cladding", "tex": "stone", "rate_m2": 1650, "desc": "Stacked natural stone slabs on feature wall"},
    {"id": "linen_wallpaper", "name": "Woven linen wallpaper", "tex": "fabric", "rate_m2": 950, "desc": "Soft acoustic textile wallcovering"},
    {"id": "microcement_wall", "name": "Trowelled micro-cement", "tex": "concrete", "rate_m2": 1350, "desc": "Monolithic raw concrete aesthetic"},
]
WALL_TREATMENTS_BY_ID = {w["id"]: w for w in WALL_TREATMENTS}

CEILINGS: list[dict[str, Any]] = [
    {"id": "plain", "name": "Flush plaster slab", "rate_m2": 320, "desc": "Clean full-height ceiling with zero drop"},
    {"id": "cove", "name": "Perimeter cove LED ceiling", "rate_m2": 980, "desc": "Recessed gypsum tray with indirect warm glow"},
    {"id": "rafters", "name": "Exposed timber rafters", "rate_m2": 1450, "desc": "Warm architectural wooden ceiling beams"},
    {"id": "coffered", "name": "Coffered architectural grid", "rate_m2": 1650, "desc": "Sunken panel grid with refined cornice trims"},
    {"id": "minimal_drop", "name": "Minimal drop + magnetic tracks", "rate_m2": 1150, "desc": "75 mm sleek soffit with architectural linear light"},
]
CEILINGS_BY_ID = {c["id"]: c for c in CEILINGS}

LIGHTINGS: list[dict[str, Any]] = [
    {"id": "2700k", "name": "2700K Warm Amber", "kelvin": 2700, "hex": "#ffdfaf", "desc": "Intimate candlelit calm for lounges & bedrooms"},
    {"id": "3000k", "name": "3000K Soft Warm", "kelvin": 3000, "hex": "#fff0d8", "desc": "Balanced boutique-hotel residential glow"},
    {"id": "4000k", "name": "4000K Crisp Neutral", "kelvin": 4000, "hex": "#fffaf0", "desc": "True-colour clarity for kitchens, dining & study"},
    {"id": "5000k", "name": "5000K Daylight Task", "kelvin": 5000, "hex": "#f2f7ff", "desc": "Energising focus lighting for work & dressing"},
]
LIGHTINGS_BY_ID = {x["id"]: x for x in LIGHTINGS}

LIGHT_MOODS: list[dict[str, Any]] = [
    {"id": "daylight", "name": "Daylight", "desc": "Sunlit rooms with crisp natural shadows"},
    {"id": "golden", "name": "Golden hour", "desc": "Low afternoon amber light raking across interiors"},
    {"id": "evening", "name": "Warm evening", "desc": "Dusk outside with warm coves & lamps switched on"},
    {"id": "night", "name": "Cozy night", "desc": "Intimate night ambience driven by interior fixtures"},
]
LIGHT_MOOD_IDS = {x["id"] for x in LIGHT_MOODS}

FIXTURES: list[dict[str, Any]] = [
    {"id": "recessed", "name": "Minimal recessed downlights", "cost": 6_500, "desc": "Anti-glare trimless LED spots"},
    {"id": "pendant", "name": "Sculptural pendant cluster", "cost": 16_500, "desc": "Suspended statement drop pendants"},
    {"id": "chandelier", "name": "Architectural brass chandelier", "cost": 34_000, "desc": "Central multi-arm statement fixture"},
    {"id": "track", "name": "Magnetic track spotlights", "cost": 18_000, "desc": "Gallery-style directional linear track"},
    {"id": "sconces", "name": "Warm brass wall sconces", "cost": 14_000, "desc": "Soft eye-level wall-washing fixtures"},
]
FIXTURES_BY_ID = {f["id"]: f for f in FIXTURES}

CURTAINS: list[dict[str, Any]] = [
    {"id": "sheer_linen", "name": "Sheer linen drapes", "cost_per_win": 8_500, "desc": "Floor-to-ceiling airy daylight diffusion"},
    {"id": "blackout_velvet", "name": "Layered blackout drapes", "cost_per_win": 14_500, "desc": "Full privacy, acoustic & thermal softness"},
    {"id": "wooden_blinds", "name": "Timber venetian blinds", "cost_per_win": 9_500, "desc": "Adjustable natural wood slats"},
    {"id": "roman_shades", "name": "Tailored Roman shades", "cost_per_win": 7_500, "desc": "Crisp pleated fabric folds"},
    {"id": "none", "name": "Clean uncurtained frame", "cost_per_win": 0, "desc": "Minimal architectural window reveal"},
]
CURTAINS_BY_ID = {c["id"]: c for c in CURTAINS}

RUG_STYLES: list[dict[str, Any]] = [
    {"id": "none", "name": "Bare floor", "cost": 0, "desc": "Let the stone or wood flooring lead"},
    {"id": "jute", "name": "Natural braided jute", "cost": 9_500, "desc": "Earthy hand-braided tactile weave"},
    {"id": "dhurrie", "name": "Handloom cotton dhurrie", "cost": 13_500, "desc": "Flatweave Indian craft pattern"},
    {"id": "geometric", "name": "Tufted wool geometric", "cost": 22_000, "desc": "Plush sound-absorbing living rug"},
    {"id": "round", "name": "Sculptural round rug", "cost": 11_000, "desc": "Softens corners & reading nooks"},
]
RUG_STYLES_BY_ID = {r["id"]: r for r in RUG_STYLES}

WALL_ARTS: list[dict[str, Any]] = [
    {"id": "none", "name": "Minimal blank wall", "cost": 0, "desc": "Clean gallery breathing space"},
    {"id": "minimal", "name": "Minimal textured canvas", "cost": 12_000, "desc": "Large neutral abstract relief frame"},
    {"id": "heritage", "name": "Indian heritage Pichwai / art", "cost": 18_500, "desc": "Framed traditional craft centerpiece"},
    {"id": "gallery", "name": "Curated gallery trio", "cost": 16_000, "desc": "Three balanced architectural prints"},
    {"id": "botanical", "name": "Botanical linen diptych", "cost": 13_500, "desc": "Paired organic nature studies"},
]
WALL_ARTS_BY_ID = {a["id"]: a for a in WALL_ARTS}

GREENERY_LEVELS: list[dict[str, Any]] = [
    {"id": "minimal", "name": "Minimal", "cost": 2_000, "desc": "Clean & uncluttered"},
    {"id": "balanced", "name": "Balanced", "cost": 6_500, "desc": "One statement corner planter per main room"},
    {"id": "lush", "name": "Lush biophilic", "cost": 14_000, "desc": "Layered tall trees & tabletop foliage"},
]
GREENERY_BY_ID = {g["id"]: g for g in GREENERY_LEVELS}

# Curated named interior paints & finishes for every clickable/editable surface
PAINTS: dict[str, list[dict[str, str]]] = {
    "wall": [{"name": n, "hex": h} for n, h in (
        ("Alabaster White", "#f6f4ef"), ("Warm Ivory", "#f3ede1"), ("Lime White", "#efe9dc"),
        ("Chalk Linen", "#ebe5d9"), ("Soft Greige", "#d8d1c5"), ("Oatmeal Sand", "#e3d4bc"),
        ("Clay Blush", "#e8cfc6"), ("Jaipur Rose", "#e2b8a6"), ("Sage Mist", "#d5dccb"),
        ("Eucalyptus", "#c5d1be"), ("Pondy Mint", "#dbe7dc"), ("Coastal Mist", "#e4ecef"),
        ("Powder Blue", "#ccdbe6"), ("Warm Taupe", "#bfb3a3"), ("Haveli Cream", "#f1e3c4"),
        ("Pale Ochre", "#e8cf9b"), ("Warm Stone", "#cac3b7"), ("Dove Grey", "#d7d8d6"),
        ("Smoky Charcoal", "#474645"), ("Deep Olive", "#5a6246"),
    )],
    "accent": [{"name": n, "hex": h} for n, h in (
        ("Burnt Terracotta", "#b96042"), ("Sage Olive", "#7a8968"), ("Deep Forest", "#344a3c"),
        ("Emerald Jade", "#215747"), ("Peacock Teal", "#1f5a60"), ("Chettinad Indigo", "#3b4c73"),
        ("Midnight Navy", "#24344d"), ("Warm Charcoal", "#3c3b3a"), ("Espresso Umber", "#4d382c"),
        ("Desert Clay", "#c28061"), ("Kerala Ochre", "#cc9543"), ("Saffron Gold", "#d49432"),
        ("Muted Plum", "#634454"), ("Steel Slate", "#57626c"), ("Sandstone Taupe", "#a5927c"),
        ("Plaster Blush", "#d6a597"), ("Warm Greige", "#b5aa9b"), ("Chalk White", "#f3f0e8"),
    )],
    "ceiling_colour": [{"name": n, "hex": h} for n, h in (
        ("Pure White", "#fcfbf8"), ("Warm Chalk", "#f6f2ea"), ("Soft Cream", "#f2eadc"),
        ("Pale Greige", "#e5dfd5"), ("Warm Timber Tone", "#9c7450"), ("Moody Charcoal", "#3f3e3d"),
    )],
    "joinery": [{"name": n, "hex": h} for n, h in (
        ("Burma Teak", "#7a4b2a"), ("American Walnut", "#583a27"), ("Natural White Oak", "#bc9870"),
        ("Honey Ash", "#cbb08a"), ("Rosewood", "#472920"), ("Cane & Rattan", "#cca872"),
        ("Matte Ivory Lacquer", "#efeae0"), ("Warm Greige PU", "#cfc6b8"), ("Sage Matte PU", "#859479"),
        ("Charcoal Veneer", "#333231"), ("Indigo Lacquer", "#314166"), ("Terracotta Fluted", "#a4583c"),
    )],
    "upholstery": [{"name": n, "hex": h} for n, h in (
        ("Oatmeal Bouclé", "#e4dccd"), ("Warm Linen", "#d8cebc"), ("Sand Beige", "#cbbba1"),
        ("Stone Grey", "#9a9791"), ("Charcoal Weave", "#424140"), ("Mustard Velvet", "#c79434"),
        ("Rust Terracotta", "#a85334"), ("Olive Linen", "#6f754d"), ("Emerald Velvet", "#265d48"),
        ("Peacock Teal", "#215a5e"), ("Indigo Cotton", "#34446b"), ("Blush Velvet", "#cfa09a"),
        ("Cognac Leather", "#8a4d2c"), ("Maroon Silk", "#6e2932"),
    )],
    "metal": [{"name": n, "hex": h} for n, h in (
        ("Brushed Brass", "#b59148"), ("Matte Black", "#1f1e1d"), ("Antique Bronze", "#6f5638"),
        ("Warm Copper", "#b26940"), ("Brushed Nickel", "#a6a8aa"), ("Champagne Gold", "#cbb07a"),
    )],
    "curtain_colour": [{"name": n, "hex": h} for n, h in (
        ("Sheer Ivory", "#f4f0e6"), ("Warm Flax", "#e2d8c5"), ("Soft Greige", "#cdc5b8"),
        ("Sage Linen", "#b8c2ac"), ("Coastal Blue", "#b8cad6"), ("Terracotta Weave", "#b56d50"),
        ("Charcoal Blackout", "#3d3d3e"), ("Deep Navy", "#2a3950"),
    )],
    "rug_colour": [{"name": n, "hex": h} for n, h in (
        ("Natural Jute", "#c8b08a"), ("Ivory Wool", "#e8e1d3"), ("Sand Geometric", "#d4c4a8"),
        ("Terracotta Kilim", "#ad5d41"), ("Indigo Dhurrie", "#3b4c6e"), ("Sage Weave", "#8e9b80"),
        ("Charcoal Slate", "#4b4b4c"), ("Mustard Heritage", "#c4943e"),
    )],
    "counter": [{"name": n, "hex": h} for n, h in (
        ("White Quartz", "#f1eee8"), ("Statuario Vein", "#ebe7df"), ("Jet Black Granite", "#232325"),
        ("Warm Terrazzo", "#cfc5b4"), ("Sandstone Quartz", "#d9ccb6"), ("Charcoal Quartz", "#424346"),
    )],
    "linen": [{"name": n, "hex": h} for n, h in (
        ("Crisp White Cotton", "#f5f4f0"), ("Warm Ivory", "#f0e9dc"), ("Oatmeal Linen", "#dfd5c3"),
        ("Sage Cotton", "#cbd4c2"), ("Powder Blue", "#d2dfe8"), ("Blush Cotton", "#e8d2cc"),
    )],
}

# Clickable 3D interior part definitions: key -> (label, group, keywords, studio_field)
PARTS: dict[str, tuple[str, str, tuple[str, ...], str]] = {
    "int_wall": ("Room walls", "Walls & Ceiling", ("wall", "walls", "paint", "room wall", "interior wall"), "wall"),
    "int_accent": ("Feature / accent wall", "Walls & Ceiling", ("accent wall", "feature wall", "accent", "backdrop", "tv wall", "headboard wall"), "accent"),
    "int_ceiling": ("Ceiling & cove", "Walls & Ceiling", ("ceiling", "false ceiling", "cove", "soffit"), "ceiling_colour"),
    "int_floor": ("Flooring", "Floor & Rugs", ("floor", "flooring", "tiles", "marble", "parquet", "wood floor"), "floor"),
    "int_rug": ("Area rug", "Floor & Rugs", ("rug", "carpet", "dhurrie", "mat"), "rug_colour"),
    "int_joinery": ("Cabinetry & woodwork", "Furniture", ("wood", "woodwork", "cabinet", "cabinets", "wardrobe", "wardrobes", "joinery", "table", "bed frame", "tv unit", "shelf", "bookshelf", "mandir", "console"), "joinery"),
    "int_uph": ("Sofas & upholstery", "Furniture", ("sofa", "couch", "upholstery", "fabric", "chair", "chairs", "cushions", "seating", "diwan", "sectional"), "upholstery"),
    "int_linen": ("Bedding & linen", "Soft Furnishings", ("bedding", "bedsheet", "linen", "mattress", "duvet", "pillows"), "linen"),
    "int_curtain": ("Curtains & blinds", "Soft Furnishings", ("curtain", "curtains", "drapes", "blinds", "shades", "window treatment"), "curtain_colour"),
    "int_metal": ("Metal & hardware", "Finishes", ("metal", "hardware", "brass", "handles", "fixtures", "lamp", "chandelier"), "metal"),
    "int_counter": ("Countertop & vanity", "Kitchen & Bath", ("counter", "countertop", "kitchen counter", "vanity", "island"), "counter"),
    "int_art": ("Wall art & decor", "Decor", ("art", "wall art", "painting", "frame", "artwork"), "accent"),
    "int_tile_bath": ("Bathroom wall tile", "Kitchen & Bath", ("bath tile", "bathroom wall", "bathroom tile"), "wall"),
    "int_tile_kitchen": ("Kitchen backsplash", "Kitchen & Bath", ("backsplash", "kitchen tile", "dado"), "accent"),
}


# ---------------------------------------------------------------------------
# Curated Interior Lookbook Themes (24 Rich Whole-House & Room Themes)
# ---------------------------------------------------------------------------

STYLE_FAMILIES: list[dict[str, str]] = [
    {"id": "", "name": "All themes"},
    {"id": "warm_earthy", "name": "Warm & Earthy"},
    {"id": "minimal_calm", "name": "Minimal & Calm"},
    {"id": "indian_heritage", "name": "Indian Heritage"},
    {"id": "modern_luxe", "name": "Modern Luxe"},
    {"id": "coastal_airy", "name": "Coastal & Airy"},
    {"id": "bold_moody", "name": "Bold & Moody"},
]


def _theme(
    tid: str,
    name: str,
    story: str,
    family: str,
    mood: str,
    styles: str,
    *,
    wall: str,
    accent: str,
    ceiling_colour: str = "#f8f5ef",
    floor: str = "vitrified",
    wall_treatment: str = "plaster",
    ceiling: str = "cove",
    joinery: str = "#7a4b2a",
    upholstery: str = "#d8cebc",
    metal: str = "#b59148",
    curtain_colour: str = "#f0ebe1",
    rug_colour: str = "#c8b08a",
    counter: str = "#ebe7df",
    linen: str = "#f4f1ea",
    lighting: str = "3000k",
    light_mood: str = "daylight",
    fixture: str = "pendant",
    cove: bool = True,
    curtains: str = "sheer_linen",
    rug_style: str = "dhurrie",
    wall_art: str = "minimal",
    greenery: str = "balanced",
) -> dict[str, Any]:
    return {
        "id": tid,
        "name": name,
        "story": story,
        "family": family,
        "mood": mood,
        "styles": styles.split(),
        "wall": wall,
        "accent": accent,
        "ceiling_colour": ceiling_colour,
        "floor": floor,
        "wall_treatment": wall_treatment,
        "ceiling": ceiling,
        "joinery": joinery,
        "upholstery": upholstery,
        "metal": metal,
        "curtain_colour": curtain_colour,
        "rug_colour": rug_colour,
        "counter": counter,
        "linen": linen,
        "lighting": lighting,
        "light_mood": light_mood,
        "fixture": fixture,
        "cove": cove,
        "curtains": curtains,
        "rug_style": rug_style,
        "wall_art": wall_art,
        "greenery": greenery,
    }


THEMES: list[dict[str, Any]] = [
    _theme("dubai_hills_villa", "Dubai Hills Travertine & Walnut",
           "Honed warm travertine walls, vertical walnut panelling, Calacatta marble floors, royal-navy velvet lounge and champagne brass.",
           "modern_luxe", "light", "contemporary modern_minimal dubai_hills",
           wall="#eee7da", accent="#5a3d28", floor="italian_marble", wall_treatment="fluted_wood", ceiling="cove",
           joinery="#5c3e29", upholstery="#1e2d48", metal="#c8a45c", curtain_colour="#f4f0e6",
           rug_colour="#d7ccb8", counter="#f3f0ea", lighting="2700k", fixture="chandelier", curtains="sheer_linen",
           rug_style="geometric", wall_art="minimal", greenery="moderate"),
    _theme("modern_indian_warmth", "Modern Indian Warmth",
           "Warm lime walls, fluted Burma teak backdrop, honed Kota floors, oatmeal bouclé and brushed brass.",
           "warm_earthy", "earthy", "tropical_modern contemporary traditional_indian",
           wall="#f2ece1", accent="#8c6d52", floor="kota", wall_treatment="fluted_wood", ceiling="cove",
           joinery="#7a4b2a", upholstery="#dfd6c5", metal="#b59148", curtain_colour="#f3eee4",
           rug_colour="#c8b08a", counter="#2c2b2a", lighting="3000k", fixture="pendant", rug_style="dhurrie", wall_art="heritage"),
    _theme("japandi_calm", "Japandi Calm",
           "Wabi-sabi plaster, pale honey oak joinery, low serene linen seating, slatted timber feature and 2700K glow.",
           "minimal_calm", "light", "japandi scandinavian modern_minimal",
           wall="#f1ede5", accent="#b5a897", floor="herringbone_wood", wall_treatment="fluted_wood", ceiling="minimal_drop",
           joinery="#b99870", upholstery="#ded7ca", metal="#262524", curtain_colour="#f5f2eb",
           rug_colour="#d6cab4", counter="#ebe7df", lighting="2700k", fixture="pendant", rug_style="jute", wall_art="minimal"),
    _theme("kerala_teak_lime", "Kerala Teak & Lime",
           "Cool limewash walls, exposed teak ceiling rafters, honed Kota stone, ivory cotton and antique brass.",
           "indian_heritage", "earthy", "kerala_vernacular tropical_modern biophilic traditional_indian",
           wall="#efe9dc", accent="#cc9543", floor="kota", wall_treatment="limewash", ceiling="rafters",
           joinery="#6b3f22", upholstery="#ece4d4", metal="#b59148", curtain_colour="#f4efe4",
           rug_colour="#c4ab82", counter="#32312f", lighting="2700k", fixture="chandelier", curtains="wooden_blinds",
           rug_style="jute", wall_art="heritage", greenery="lush"),
    _theme("quiet_luxury_travertine", "Quiet Luxury Travertine",
           "Italian Statuario marble, sculptural wainscoting, warm greige bouclé, champagne brass and cove lighting.",
           "modern_luxe", "light", "contemporary modern_minimal",
           wall="#f4f0e8", accent="#a59684", floor="italian_marble", wall_treatment="wainscoting", ceiling="coffered",
           joinery="#6e5642", upholstery="#e4dccd", metal="#cbb07a", curtain_colour="#f2ece2",
           rug_colour="#dcd2c2", counter="#f1eee8", lighting="3000k", fixture="chandelier", curtains="sheer_linen",
           rug_style="geometric", wall_art="minimal"),
    _theme("chettinad_heritage", "Chettinad Heritage",
           "Egg-plaster cream, Athangudi geometric floors, deep rosewood joinery, indigo textiles and warm brass.",
           "indian_heritage", "colourful", "chettinad traditional_indian indo_saracenic",
           wall="#f2e4c8", accent="#3b4c73", floor="athangudi", wall_treatment="wainscoting", ceiling="rafters",
           joinery="#4a291e", upholstery="#34446b", metal="#b59148", curtain_colour="#efe4cc",
           rug_colour="#ad5d41", counter="#2b2724", lighting="2700k", fixture="chandelier", curtains="wooden_blinds",
           rug_style="dhurrie", wall_art="heritage"),
    _theme("mumbai_minimal", "Contemporary Minimal",
           "Crisp gallery white, seamless micro-cement floors, handleless matte lacquer and magnetic track lighting.",
           "minimal_calm", "light", "modern_minimal contemporary",
           wall="#f7f6f2", accent="#4b4a48", floor="microcement", wall_treatment="plaster", ceiling="minimal_drop",
           joinery="#e8e4dc", upholstery="#b4b0a8", metal="#1f1e1d", curtain_colour="#f4f3ef",
           rug_colour="#c8c5be", counter="#f1eee8", lighting="3000k", fixture="track", curtains="sheer_linen",
           rug_style="geometric", wall_art="minimal", greenery="minimal"),
    _theme("biophilic_courtyard", "Biophilic Sanctuary",
           "Sage limewash, natural rattan and oak joinery, terrazzo floors, indoor trees and soft daylight drapery.",
           "warm_earthy", "earthy", "biophilic tropical_modern kerala_vernacular",
           wall="#eceee4", accent="#6e7f5c", floor="terrazzo", wall_treatment="limewash", ceiling="rafters",
           joinery="#9b7b55", upholstery="#d8d1be", metal="#6f5638", curtain_colour="#f2f1e8",
           rug_colour="#b9a989", counter="#e6dfd2", lighting="3000k", fixture="pendant", curtains="sheer_linen",
           rug_style="jute", wall_art="botanical", greenery="lush"),
    _theme("midcentury_walnut", "Mid-Century Walnut",
           "Rich American walnut panelling, mustard velvet lounge seating, terrazzo floors, petrol teal and brass.",
           "modern_luxe", "colourful", "mid_century_modern contemporary",
           wall="#efe9dd", accent="#215a60", floor="terrazzo", wall_treatment="fluted_wood", ceiling="cove",
           joinery="#583a27", upholstery="#c79434", metal="#b59148", curtain_colour="#eae2d2",
           rug_colour="#d4c4a8", counter="#ebe7df", lighting="2700k", fixture="pendant", curtains="roman_shades",
           rug_style="geometric", wall_art="gallery"),
    _theme("goa_coastal", "Coastal Goa Linen",
           "Sun-washed alabaster walls, sea-mist accents, airy terrazzo, natural cane and peacock teal cushions.",
           "coastal_airy", "cool", "coastal tropical_modern contemporary",
           wall="#f0f4f5", accent="#7f9cb0", floor="terrazzo", wall_treatment="limewash", ceiling="rafters",
           joinery="#c8a472", upholstery="#e6e1d6", metal="#a6a8aa", curtain_colour="#f5f7f7",
           rug_colour="#c8b08a", counter="#f1eee8", lighting="3000k", fixture="pendant", curtains="sheer_linen",
           rug_style="jute", wall_art="botanical", greenery="lush"),
    _theme("jaipur_sandstone", "Jaipur Sandstone Rose",
           "Soft blush plaster, carved terracotta accents, Makrana marble floors, sheesham woodwork and brass.",
           "indian_heritage", "colourful", "rajasthani_haveli indo_saracenic traditional_indian",
           wall="#f3dfd5", accent="#b96042", floor="marble", wall_treatment="limewash", ceiling="coffered",
           joinery="#6b3f22", upholstery="#c79434", metal="#b59148", curtain_colour="#f6eae2",
           rug_colour="#ad5d41", counter="#ebe7df", lighting="2700k", fixture="chandelier", curtains="sheer_linen",
           rug_style="dhurrie", wall_art="heritage"),
    _theme("scandi_daylight", "Scandinavian Daylight",
           "Bright alabaster walls, herringbone blonde oak parquet, pale wool upholstery and calm Nordic minimalism.",
           "coastal_airy", "light", "scandinavian modern_minimal",
           wall="#f8f7f3", accent="#c3ccd0", floor="herringbone_wood", wall_treatment="plaster", ceiling="plain",
           joinery="#ceb592", upholstery="#d4d7d4", metal="#a6a8aa", curtain_colour="#faf9f6",
           rug_colour="#e4ded3", counter="#f1eee8", lighting="3000k", fixture="pendant", curtains="sheer_linen",
           rug_style="round", wall_art="gallery"),
    _theme("deccani_emerald", "Deccani Emerald Royal",
           "Statuario marble, deep emerald velvet, fluted walnut panels, royal jade accent wall and satin brass.",
           "modern_luxe", "dark", "contemporary indo_saracenic traditional_indian",
           wall="#f4f0e8", accent="#1f5343", floor="italian_marble", wall_treatment="wainscoting", ceiling="coffered",
           joinery="#4d3122", upholstery="#265d48", metal="#b59148", curtain_colour="#ece6da",
           rug_colour="#d6cab4", counter="#f1eee8", lighting="2700k", fixture="chandelier", curtains="blackout_velvet",
           rug_style="geometric", wall_art="heritage"),
    _theme("urban_loft", "Urban Industrial Loft",
           "Exposed wirecut brick feature wall, waxed micro-cement floor, reclaimed timber, cognac leather and black iron.",
           "bold_moody", "dark", "industrial contemporary",
           wall="#ded9d0", accent="#9e4a33", floor="microcement", wall_treatment="exposed_brick", ceiling="minimal_drop",
           joinery="#593c28", upholstery="#8a4d2c", metal="#1f1e1d", curtain_colour="#4a4948",
           rug_colour="#565452", counter="#2c2d2f", lighting="2700k", fixture="track", curtains="wooden_blinds",
           rug_style="geometric", wall_art="gallery"),
    _theme("charcoal_luxe", "Charcoal & Brass Luxe",
           "Warm greige rooms anchored by charcoal fluted walls, honed black granite, dark walnut and glowing brass.",
           "bold_moody", "dark", "contemporary modern_minimal industrial",
           wall="#ded9d0", accent="#383736", floor="granite", wall_treatment="fluted_wood", ceiling="cove",
           joinery="#4a3425", upholstery="#4d4c4a", metal="#b59148", curtain_colour="#464544",
           rug_colour="#b9b2a7", counter="#232325", lighting="2700k", light_mood="evening", fixture="sconces",
           curtains="blackout_velvet", rug_style="geometric", wall_art="minimal"),
    _theme("terracotta_earth", "Terracotta Earth",
           "Sun-baked sand plaster, hand-burnished red oxide floors, rust textiles, terracotta accents and warm copper.",
           "warm_earthy", "earthy", "bohemian traditional_indian tropical_modern",
           wall="#eee0cb", accent="#b55c3c", floor="redoxide", wall_treatment="limewash", ceiling="rafters",
           joinery="#6e4226", upholstery="#a85334", metal="#b26940", curtain_colour="#f0e4d2",
           rug_colour="#c8a87e", counter="#d9ccb6", lighting="2700k", fixture="pendant", curtains="sheer_linen",
           rug_style="dhurrie", wall_art="heritage", greenery="lush"),
    _theme("wabi_sabi_clay", "Wabi-Sabi Clay",
           "Monolithic trowelled clay plaster, raw travertine tones, smoked ash timber, bouclé and quiet shadows.",
           "minimal_calm", "earthy", "japandi wabi_sabi modern_minimal",
           wall="#e7dfd3", accent="#9d8d7b", floor="microcement", wall_treatment="microcement_wall", ceiling="plain",
           joinery="#5a493a", upholstery="#d9cfc0", metal="#3c3732", curtain_colour="#e8e0d2",
           rug_colour="#c7b9a2", counter="#d9ccb6", lighting="2700k", fixture="sconces", curtains="sheer_linen",
           rug_style="jute", wall_art="minimal"),
    _theme("indo_french_pondy", "Indo-French Pondicherry",
           "Mint stucco walls, Statuario marble, louvered timber shutters, rattan teak chairs and soft antique brass.",
           "coastal_airy", "cool", "traditional_indian coastal tropical_modern",
           wall="#e5ede6", accent="#6b8e7b", floor="italian_marble", wall_treatment="wainscoting", ceiling="coffered",
           joinery="#7a4b2a", upholstery="#ece5d7", metal="#b59148", curtain_colour="#f4f4ee",
           rug_colour="#c8b08a", counter="#f1eee8", lighting="3000k", fixture="chandelier", curtains="wooden_blinds",
           rug_style="dhurrie", wall_art="botanical", greenery="lush"),
    _theme("haveli_jaisalmer", "Haveli Gold & Sandstone",
           "Golden Jaisalmer stone floors, carved stone cladding, walnut cabinetry, maroon silk and brass sconces.",
           "indian_heritage", "earthy", "rajasthani_haveli indo_saracenic traditional_indian",
           wall="#f1e2c2", accent="#b58352", floor="jaisalmer", wall_treatment="stone_cladding", ceiling="coffered",
           joinery="#583a27", upholstery="#6e2932", metal="#b59148", curtain_colour="#f2e6ce",
           rug_colour="#c4943e", counter="#d9ccb6", lighting="2700k", fixture="sconces", curtains="roman_shades",
           rug_style="dhurrie", wall_art="heritage"),
    _theme("zen_slate", "Zen Slate Monochrome",
           "Gallery chalk walls, charcoal cleft slate floors, ebonised ash woodwork, grey linen and calm minimal light.",
           "bold_moody", "dark", "japandi modern_minimal industrial",
           wall="#eeece8", accent="#2e2f30", floor="slate_stone", wall_treatment="fluted_wood", ceiling="minimal_drop",
           joinery="#2e2d2c", upholstery="#8d8b87", metal="#1f1e1d", curtain_colour="#d6d5d1",
           rug_colour="#626160", counter="#232325", lighting="3000k", fixture="track", curtains="roman_shades",
           rug_style="geometric", wall_art="minimal"),
    _theme("coastal_indigo", "Coastal Indigo Breeze",
           "Crisp white walls, Moroccan pattern accent tile, bleached oak woodwork, indigo cotton and airy sheers.",
           "coastal_airy", "cool", "coastal contemporary tropical_modern",
           wall="#f5f6f3", accent="#2d496b", floor="moroccan_tile", wall_treatment="plaster", ceiling="cove",
           joinery="#bfa07a", upholstery="#34446b", metal="#a6a8aa", curtain_colour="#f6f7f5",
           rug_colour="#3b4c6e", counter="#f1eee8", lighting="3000k", fixture="pendant", curtains="sheer_linen",
           rug_style="dhurrie", wall_art="gallery"),
    _theme("art_deco_brass", "Art Deco Brass & Blush",
           "Soft desert-blush walls, fluted gold-rimmed mouldings, Italian marble, matte ivory millwork and velvet.",
           "modern_luxe", "colourful", "contemporary indo_saracenic",
           wall="#f2e2dc", accent="#c98f82", floor="italian_marble", wall_treatment="wainscoting", ceiling="coffered",
           joinery="#efeae0", upholstery="#cfa09a", metal="#cbb07a", curtain_colour="#f6ece8",
           rug_colour="#e5dad3", counter="#f1eee8", lighting="3000k", fixture="chandelier", curtains="sheer_linen",
           rug_style="round", wall_art="gallery"),
    _theme("monsoon_sage", "Monsoon Sage Retreat",
           "Calming eucalyptus walls, deep olive accent, engineered oak floors, linen upholstery and antique bronze.",
           "warm_earthy", "earthy", "biophilic tropical_modern contemporary",
           wall="#dfe5d7", accent="#4e5d44", floor="wood", wall_treatment="linen_wallpaper", ceiling="cove",
           joinery="#9b7852", upholstery="#6f754d", metal="#6f5638", curtain_colour="#edf0e6",
           rug_colour="#8e9b80", counter="#e6dfd2", lighting="3000k", fixture="pendant", curtains="sheer_linen",
           rug_style="jute", wall_art="botanical", greenery="lush"),
    _theme("kashmiri_saffron", "Kashmiri Walnut & Saffron",
           "Carved dark walnut joinery, rich saffron accent wall, emerald velvet, wood floors and hammered copper.",
           "indian_heritage", "colourful", "traditional_indian bohemian",
           wall="#f3ebd8", accent="#d48c28", floor="wood", wall_treatment="fluted_wood", ceiling="rafters",
           joinery="#4f3220", upholstery="#265d48", metal="#b26940", curtain_colour="#f2e6cf",
           rug_colour="#ad5d41", counter="#2c2b2a", lighting="2700k", fixture="chandelier", curtains="blackout_velvet",
           rug_style="dhurrie", wall_art="heritage"),
    _theme("indigo_serenity", "Indigo Night Serenity",
           "Soft powder-blue walls, midnight indigo feature, warm walnut woodwork, linen bedding and warm sconces.",
           "bold_moody", "cool", "contemporary scandinavian",
           wall="#dde6ee", accent="#2b3d5c", floor="herringbone_wood", wall_treatment="linen_wallpaper", ceiling="cove",
           joinery="#583a27", upholstery="#34446b", metal="#b59148", curtain_colour="#cdd9e3",
           rug_colour="#3b4c6e", counter="#ebe7df", lighting="2700k", light_mood="evening", fixture="sconces",
           curtains="blackout_velvet", rug_style="geometric", wall_art="minimal"),
]
THEMES_BY_ID = {t["id"]: t for t in THEMES}

# Coordinated Interior Colourways (for one-click colour flips on any theme!)
COLOURWAYS: list[dict[str, Any]] = [
    {"id": "warm_ivory", "name": "Warm Ivory & Teak", "wall": "#f3ede1", "accent": "#8c6d52", "joinery": "#7a4b2a", "upholstery": "#dfd6c5", "metal": "#b59148", "curtain_colour": "#f4efe4", "rug_colour": "#c8b08a"},
    {"id": "sage_oak", "name": "Sage & White Oak", "wall": "#dfe5d7", "accent": "#5d6e52", "joinery": "#b99870", "upholstery": "#d8d1be", "metal": "#6f5638", "curtain_colour": "#eff2ea", "rug_colour": "#8e9b80"},
    {"id": "terracotta_sand", "name": "Terracotta & Sand", "wall": "#eee0cb", "accent": "#b96042", "joinery": "#6b3f22", "upholstery": "#c79434", "metal": "#b26940", "curtain_colour": "#f4e8d6", "rug_colour": "#ad5d41"},
    {"id": "gallery_charcoal", "name": "Gallery & Charcoal", "wall": "#f6f4ef", "accent": "#3c3b3a", "joinery": "#4a3425", "upholstery": "#9a9791", "metal": "#1f1e1d", "curtain_colour": "#eceae5", "rug_colour": "#565452"},
    {"id": "coastal_indigo", "name": "Coastal Indigo", "wall": "#eff3f5", "accent": "#2d496b", "joinery": "#bfa07a", "upholstery": "#34446b", "metal": "#a6a8aa", "curtain_colour": "#f5f7f7", "rug_colour": "#3b4c6e"},
    {"id": "emerald_brass", "name": "Emerald & Brass", "wall": "#f4f0e8", "accent": "#215747", "joinery": "#583a27", "upholstery": "#265d48", "metal": "#b59148", "curtain_colour": "#f0ebe0", "rug_colour": "#d4c4a8"},
    {"id": "blush_marble", "name": "Desert Blush & Brass", "wall": "#f2e2dc", "accent": "#c28061", "joinery": "#efeae0", "upholstery": "#cfa09a", "metal": "#cbb07a", "curtain_colour": "#f6ece8", "rug_colour": "#e4dad2"},
    {"id": "ochre_rosewood", "name": "Ochre & Rosewood", "wall": "#f1e2c2", "accent": "#cc9543", "joinery": "#472920", "upholstery": "#6e2932", "metal": "#b59148", "curtain_colour": "#f3e7ce", "rug_colour": "#c4943e"},
]
COLOURWAYS_BY_ID = {c["id"]: c for c in COLOURWAYS}


# ---------------------------------------------------------------------------
# Helpers & Validation
# ---------------------------------------------------------------------------


def _hex(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lstrip("#").lower()
    return f"#{v}" if len(v) == 6 and all(c in "0123456789abcdef" for c in v) else None


def recommended_themes(plan: FloorPlan) -> list[dict[str, Any]]:
    """Rank all 24 themes so the plan's architectural style leads."""
    style = (plan.style or "contemporary").lower()
    hot = abs(float(getattr(plan.site, "latitude", 20.0))) < 28.0

    def key(th: dict[str, Any]) -> tuple[int, int, str]:
        style_hit = 0 if style in th["styles"] else 1
        cool_bonus = 0 if (hot and th["floor"] in {"kota", "marble", "italian_marble", "terrazzo", "athangudi", "redoxide"}) else 1
        return (style_hit, cool_bonus, th["name"])

    return sorted(THEMES, key=key)


def default_theme_for(plan: FloorPlan) -> dict[str, Any]:
    return recommended_themes(plan)[0]


def studio_rooms(plan: FloorPlan) -> list[dict[str, Any]]:
    """Every designable room on the plan with clean numbered labels, polygons, and openings."""
    from aip.engines.interior.engine import inner_room_box

    out: list[dict[str, Any]] = []
    for lv in plan.levels:
        kept = [r for r in lv.rooms if r.type not in _SKIP_ROOMS and len(r.polygon) >= 3]
        totals: dict[str, int] = {}
        for r in kept:
            base = r.display_name()
            totals[base] = totals.get(base, 0) + 1
        seen: dict[str, int] = {}
        for r in kept:
            base = r.display_name()
            seen[base] = seen.get(base, 0) + 1
            label = f"{base} {seen[base]}" if totals[base] > 1 else base
            box = r.bbox
            ibox = inner_room_box(plan, r, clearance=0.015)
            doors = []
            windows = []
            for w in lv.walls:
                if r.id not in w.rooms:
                    continue
                for op in w.openings:
                    pt = w.point_at(op.position)
                    along = w.direction_vector
                    half = along * (op.width / 2)
                    entry = {
                        "x0": round(pt.x - half.x, 3), "y0": round(pt.y - half.y, 3),
                        "x1": round(pt.x + half.x, 3), "y1": round(pt.y + half.y, 3),
                        "cx": round(pt.x, 3), "cy": round(pt.y, 3), "width": round(op.width, 3),
                    }
                    if op.kind.is_door:
                        doors.append(entry)
                    elif op.kind.is_glazed:
                        windows.append(entry)
            out.append({
                "room_id": r.id,
                "name": base,
                "label": label,
                "type": r.type.value,
                "level": lv.index,
                "level_name": lv.display_name(),
                "area_m2": round(r.area, 2),
                "direction": plan.direction_of_room(r).value,
                "is_wet": r.type.is_wet,
                "is_outdoor": r.type.is_outdoor,
                "bbox": {
                    "min_x": round(box.min_x, 3), "min_y": round(box.min_y, 3),
                    "max_x": round(box.max_x, 3), "max_y": round(box.max_y, 3),
                    "width": round(box.width, 3), "height": round(box.height, 3),
                },
                "inner_bbox": {
                    "min_x": round(ibox.min_x, 3), "min_y": round(ibox.min_y, 3),
                    "max_x": round(ibox.max_x, 3), "max_y": round(ibox.max_y, 3),
                    "width": round(ibox.width, 3), "height": round(ibox.height, 3),
                },
                "polygon": [[round(p.x, 3), round(p.y, 3)] for p in r.polygon],
                "doors": doors,
                "windows": windows,
            })
    return out


def catalogue_for_room(room_type: RoomType) -> list[dict[str, Any]]:
    """Grouped furniture & decor catalogue available for a given room type."""
    seen: set[str] = set()
    names: set[str] = set()
    groups: dict[str, list[dict[str, Any]]] = {}

    def add(group: str, it: FurnitureItem) -> None:
        if it.id in seen or it.name.lower() in names:
            return
        seen.add(it.id)
        names.add(it.name.lower())
        groups.setdefault(group, []).append({
            "id": it.id,
            "name": it.name,
            "width": it.width,
            "depth": it.depth,
            "height": it.height,
            "cost": it.cost,
            "colour_group": colour_group(it.id),
            "sizes": sizes_for(it.id),
            "placement": it.placement.value,
            "mount": "wall" if it.id in WALL_MOUNTED else "ceiling" if it.id in CEILING_HUNG else "floor_flat" if it.id in FLOOR_LAYING else "floor",
        })

    for it in CATALOGUE.get(room_type, []):
        add(_group_of(it), it)
    for group, rooms, it in EXTRAS:
        if room_type in rooms:
            add(group, it)
    return [{"name": g, "items": items} for g, items in groups.items()]


def grammar() -> dict[str, Any]:
    """Full interior designer vocabulary for the frontend studio."""
    return {
        "families": STYLE_FAMILIES,
        "colourways": COLOURWAYS,
        "floors": FLOORS,
        "wall_treatments": WALL_TREATMENTS,
        "ceilings": CEILINGS,
        "lightings": LIGHTINGS,
        "light_moods": LIGHT_MOODS,
        "fixtures": FIXTURES,
        "curtains": CURTAINS,
        "rug_styles": RUG_STYLES,
        "wall_arts": WALL_ARTS,
        "greenery_levels": GREENERY_LEVELS,
        "paints": PAINTS,
        "parts": [
            {"key": k, "label": v[0], "group": v[1], "field": v[3]}
            for k, v in PARTS.items()
        ],
        "layout_presets": [
            {"id": "standard", "name": "Balanced", "desc": "Optimal circulation & complete furnishing"},
            {"id": "minimal", "name": "Minimal Airy", "desc": "Essentials only — maximum open floor"},
            {"id": "cozy", "name": "Styled & Cozy", "desc": "Adds rug, floor lamp, tall plant & wall art"},
            {"id": "wfh", "name": "WFH Ready", "desc": "Adds ergonomic desk & chair where space allows"},
            {"id": "entertaining", "name": "Entertaining", "desc": "Generous seating, accent chairs & ambient lighting"},
        ],
    }


# ---------------------------------------------------------------------------
# State Storage & Mutation on Plan Metadata
# ---------------------------------------------------------------------------


_FINISH_KEYS = (
    "wall", "accent", "ceiling_colour", "joinery", "upholstery", "metal",
    "curtain_colour", "rug_colour", "counter", "linen",
    "floor", "wall_treatment", "ceiling", "lighting", "light_mood",
    "fixture", "cove", "curtains", "rug_style", "wall_art", "greenery",
)
_HEX_KEYS = {
    "wall", "accent", "ceiling_colour", "joinery", "upholstery", "metal",
    "curtain_colour", "rug_colour", "counter", "linen",
}


def _clean_finishes(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if v is None or v == "":
            continue
        if k in _HEX_KEYS:
            h = _hex(v)
            if h:
                out[k] = h
        elif k == "floor" and v in FLOORS_BY_ID:
            out[k] = v
        elif k == "wall_treatment" and v in WALL_TREATMENTS_BY_ID:
            out[k] = v
        elif k == "ceiling" and v in CEILINGS_BY_ID:
            out[k] = v
        elif k == "lighting" and v in LIGHTINGS_BY_ID:
            out[k] = v
        elif k == "light_mood" and v in LIGHT_MOOD_IDS:
            out[k] = v
        elif k == "fixture" and v in FIXTURES_BY_ID:
            out[k] = v
        elif k == "cove":
            out[k] = bool(v)
        elif k == "curtains" and v in CURTAINS_BY_ID:
            out[k] = v
        elif k == "rug_style" and v in RUG_STYLES_BY_ID:
            out[k] = v
        elif k == "wall_art" and v in WALL_ARTS_BY_ID:
            out[k] = v
        elif k == "greenery" and v in GREENERY_BY_ID:
            out[k] = v
    return out


def get_studio_state(plan: FloorPlan) -> dict[str, Any]:
    """Read (or lazily initialise) the plan's interior studio state."""
    meta = plan.metadata if isinstance(plan.metadata, dict) else {}
    saved = meta.get("interior_studio")
    if isinstance(saved, dict) and saved.get("theme_id") in THEMES_BY_ID:
        return saved
    theme = default_theme_for(plan)
    return {
        "rev": 1,
        "theme_id": theme["id"],
        "global": {},
        "rooms": {},
        "shortlist": [],
    }


def _state_hash(state: dict[str, Any]) -> str:
    raw = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:10]


def save_studio_state(plan: FloorPlan, state: dict[str, Any]) -> dict[str, Any]:
    state["rev"] = int(state.get("rev") or 0) + 1
    state["hash"] = _state_hash({k: v for k, v in state.items() if k not in ("rev", "hash")})
    if not isinstance(plan.metadata, dict):
        plan.metadata = {}
    plan.metadata["interior_studio"] = state
    return state


def resolve_room_finishes(plan: FloorPlan, room: Room, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Final merged finish & styling specification for one room."""
    st = state or get_studio_state(plan)
    room_cfg = (st.get("rooms") or {}).get(room.id) or {}
    theme_id = room_cfg.get("theme_id") or st.get("theme_id") or default_theme_for(plan)["id"]
    theme = THEMES_BY_ID.get(theme_id) or default_theme_for(plan)

    spec: dict[str, Any] = {k: theme[k] for k in _FINISH_KEYS if k in theme}
    spec["theme_id"] = theme["id"]
    spec["theme_name"] = theme["name"]

    # Smart room-type defaults before overrides (e.g., wet rooms keep tile/clean frame unless overridden)
    if room.type.is_wet:
        spec["curtains"] = "none"
        spec["rug_style"] = "none"
        spec["wall_art"] = "none"
        spec["greenery"] = "minimal"
        if spec["floor"] in {"wood", "herringbone_wood"}:
            spec["floor"] = "vitrified"
        if spec["wall_treatment"] in {"fluted_wood", "linen_wallpaper", "exposed_brick"}:
            spec["wall_treatment"] = "plaster"
    elif room.type is RoomType.KITCHEN:
        spec["rug_style"] = "none"
        if spec["floor"] in {"wood", "herringbone_wood"}:
            spec["floor"] = "vitrified"
        if spec["curtains"] in {"sheer_linen", "blackout_velvet"}:
            spec["curtains"] = "wooden_blinds"
    elif room.type.is_outdoor:
        spec["ceiling"] = "plain"
        spec["curtains"] = "none"
        spec["wall_art"] = "none"

    # Whole-house custom overrides (only apply when room didn't pick its own distinct theme)
    if not room_cfg.get("theme_id"):
        for k, v in (st.get("global") or {}).items():
            if k in _FINISH_KEYS:
                spec[k] = v

    # Per-room overrides always win
    for k, v in (room_cfg.get("finishes") or {}).items():
        if k in _FINISH_KEYS:
            spec[k] = v

    spec["has_override"] = bool(room_cfg.get("theme_id") or room_cfg.get("finishes") or room_cfg.get("items") is not None)
    return spec


# ---------------------------------------------------------------------------
# Furniture Placement, Cleaning, Auto-Add & Presets
# ---------------------------------------------------------------------------


def _rotated_extents(w: float, d: float, rot: float) -> tuple[float, float]:
    rad = math.radians(rot)
    c_abs, s_abs = abs(math.cos(rad)), abs(math.sin(rad))
    return w * c_abs + d * s_abs, w * s_abs + d * c_abs


def _item_footprint(x: float, y: float, w: float, d: float, rot: float) -> BoundingBox:
    rw, rd = _rotated_extents(w, d, rot)
    return BoundingBox(x - rw / 2, y - rd / 2, x + rw / 2, y + rd / 2)


def _overlaps(a: BoundingBox, b: BoundingBox, tol: float = 0.03) -> bool:
    return not (
        a.max_x <= b.min_x + tol
        or b.max_x <= a.min_x + tol
        or a.max_y <= b.min_y + tol
        or b.max_y <= a.min_y + tol
    )


def _door_zones(plan: FloorPlan, room: Room) -> list[BoundingBox]:
    from aip.engines.interior.engine import _door_obstacles

    return [o.box for o in _door_obstacles(plan, room)]


def default_items_for_room(plan: FloorPlan, room: Room, brief: ClientBrief | None = None) -> list[dict[str, Any]]:
    """Baseline auto-solved furniture items as editable dicts."""
    from aip.engines.interior.engine import _place_room

    brief = brief or ClientBrief()
    placed, _unplaced, _util, _notes = _place_room(plan, room, brief)
    out = []
    for idx, p in enumerate(placed):
        out.append({
            "uid": f"{room.id}_{idx}_{p.item_id}",
            "item_id": p.item_id,
            "name": p.name,
            "x": round(p.x, 3),
            "y": round(p.y, 3),
            "rotation": float(p.rotation % 360),
            "w": round(p.width, 3),
            "d": round(p.depth, 3),
            "h": round(p.height, 3),
            "cost": float(p.cost),
            "colour": None,
            "size": "",
            "mount": "wall" if p.item_id in WALL_MOUNTED else "ceiling" if p.item_id in CEILING_HUNG else "floor_flat" if p.item_id in FLOOR_LAYING else "floor",
        })
    return out


def clean_room_items(plan: FloorPlan, room: Room, raw_items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate, wall-inset clamp, and collision-separate edited furniture items strictly inside clear interior walls."""
    from aip.engines.interior.engine import inner_room_box, occupied_envelope

    notes: list[str] = []
    box = inner_room_box(plan, room, clearance=0.015)
    doors = _door_zones(plan, room)
    out: list[dict[str, Any]] = []
    for raw in (raw_items or [])[:48]:
        iid = str(raw.get("item_id") or "")
        cat = get_item(iid)
        if cat is None:
            notes.append(f"Ignored unknown catalogue item '{iid}'.")
            continue
        rot = round(float(raw.get("rotation", 0.0)) % 360.0, 1)
        if rot >= 360.0:
            rot = 0.0
        iw = float(raw.get("w") or cat.width)
        idp = float(raw.get("d") or cat.depth)
        ih = float(raw.get("h") or cat.height)
        size_name = str(raw.get("size") or "")
        # Clamp reasonable dimensions inside clear interior bounds
        iw = max(0.18, min(iw, max(box.width, box.height) - 0.02))
        idp = max(0.04, min(idp, max(box.width, box.height) - 0.02))
        rw, rd = _rotated_extents(iw, idp, rot)
        if rw > box.width + 0.01 or rd > box.height + 0.01:
            rw90, rd90 = _rotated_extents(iw, idp, (rot + 90.0) % 360.0)
            if rw90 <= box.width + 0.01 and rd90 <= box.height + 0.01:
                rot = round((rot + 90.0) % 360.0, 1)
                rw, rd = rw90, rd90
                notes.append(f"Rotated {cat.name.lower()} 90° to fit inside {room.display_name()}.")
            else:
                notes.append(f"{cat.name} ({rw:.2f} × {rd:.2f} m) is larger than {room.display_name()}.")
                continue
        x = float(raw.get("x", box.centre.x))
        y = float(raw.get("y", box.centre.y))
        cx = min(max(x, box.min_x + rw / 2), box.max_x - rw / 2)
        cy = min(max(y, box.min_y + rd / 2), box.max_y - rd / 2)
        if math.hypot(cx - x, cy - y) > 0.06:
            notes.append(f"Kept {cat.name.lower()} inside {room.display_name()} walls.")
        fp = _item_footprint(cx, cy, iw, idp, rot)
        if iid not in WALL_MOUNTED and iid not in CEILING_HUNG and iid not in FLOOR_LAYING:
            if any(_overlaps(fp, dz, tol=0.02) for dz in doors):
                notes.append(f"{cat.name} sits close to a door swing — consider nudging it.")
        scale_ratio = (iw * idp) / max(cat.width * cat.depth, 0.01)
        cost = round(cat.cost * (0.65 + 0.35 * min(1.8, max(0.6, scale_ratio))) / 500) * 500 if cat.cost else 0.0
        out.append({
            "uid": str(raw.get("uid") or f"it_{uuid.uuid4().hex[:8]}"),
            "item_id": iid,
            "name": str(raw.get("name") or cat.name),
            "x": round(cx, 3),
            "y": round(cy, 3),
            "rotation": rot,
            "w": round(iw, 3),
            "d": round(idp, 3),
            "h": round(ih, 3),
            "cost": float(cost),
            "colour": _hex(raw.get("colour")),
            "size": size_name,
            "mount": "wall" if iid in WALL_MOUNTED else "ceiling" if iid in CEILING_HUNG else "floor_flat" if iid in FLOOR_LAYING else "floor",
        })

    # Iterative SAT separation pass so edited/resized solid floor items never stack on top of each other
    non_solid = WALL_MOUNTED | CEILING_HUNG | FLOOR_LAYING
    for _pass in range(4):
        moved_any = False
        for i in range(len(out)):
            a = out[i]
            if a["item_id"] in non_solid:
                continue
            for j in range(i + 1, len(out)):
                b = out[j]
                if b["item_id"] in non_solid:
                    continue
                fp_a = occupied_envelope(a["item_id"], _item_footprint(a["x"], a["y"], a["w"], a["d"], a["rotation"]), a["rotation"])
                fp_b = occupied_envelope(b["item_id"], _item_footprint(b["x"], b["y"], b["w"], b["d"], b["rotation"]), b["rotation"])
                pen_x = min(fp_a.max_x, fp_b.max_x) - max(fp_a.min_x, fp_b.min_x) + 0.02
                pen_y = min(fp_a.max_y, fp_b.max_y) - max(fp_a.min_y, fp_b.min_y) + 0.02
                if pen_x > 0.025 and pen_y > 0.025:
                    rw_b, rd_b = _rotated_extents(b["w"], b["d"], b["rotation"])
                    if pen_x <= pen_y:
                        sgn = 1.0 if b["x"] >= a["x"] else -1.0
                        b["x"] = round(min(max(b["x"] + sgn * pen_x, box.min_x + rw_b / 2), box.max_x - rw_b / 2), 3)
                    else:
                        sgn = 1.0 if b["y"] >= a["y"] else -1.0
                        b["y"] = round(min(max(b["y"] + sgn * pen_y, box.min_y + rd_b / 2), box.max_y - rd_b / 2), 3)
                    moved_any = True
        if not moved_any:
            break

    return out, notes


def auto_place_item(
    plan: FloorPlan,
    room: Room,
    existing: list[dict[str, Any]],
    item_id: str,
    *,
    colour: str | None = None,
    size_w: float | None = None,
    size_d: float | None = None,
    size_name: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """Find a strictly collision-free position for a newly added item in `room`.

    Hard-rejects wall-thickness clipping, solid furniture-vs-furniture overlaps
    (including dining chairs & bar stools), door-swing collisions, and tall items
    covering glazed windows. Automatically tries standard compact size step-downs
    before declining when a room is too tight.
    """
    from aip.engines.interior.engine import (
        blocks_window_opening,
        effective_item_height,
        inner_room_box,
        occupied_envelope,
        window_openings_for_room,
    )

    cat = get_item(item_id)
    if cat is None:
        return None, f"Unknown item '{item_id}'."
    box = inner_room_box(plan, room, clearance=0.015)
    base_iw = size_w or cat.width
    base_idp = size_d or cat.depth
    doors = _door_zones(plan, room)
    win_openings = window_openings_for_room(plan, room)
    occupied = [
        occupied_envelope(
            str(e.get("item_id") or ""),
            _item_footprint(e["x"], e["y"], e["w"], e["d"], e["rotation"]),
            float(e.get("rotation") or 0.0),
        )
        for e in existing
        if e.get("item_id") not in (WALL_MOUNTED | CEILING_HUNG | FLOOR_LAYING)
    ]
    eff_h = effective_item_height(item_id, cat.height)

    # Ceiling / rug items go naturally near the room centre (or under anchor furniture for rugs!)
    if item_id in CEILING_HUNG or item_id in FLOOR_LAYING:
        rot = 0.0
        if base_iw > box.width - 0.1 and base_idp <= box.width - 0.1 and base_iw <= box.height - 0.1:
            rot = 90.0
        w_fit = min(base_iw, max(0.5, (box.height if rot == 90 else box.width) - 0.20))
        d_fit = min(base_idp, max(0.5, (box.width if rot == 90 else box.height) - 0.20))
        cx, cy = box.centre.x, box.centre.y
        if item_id in FLOOR_LAYING:
            anchor = next(
                (
                    e for e in existing
                    if any(k in e.get("item_id", "") for k in ("coffee_table", "centre_table", "dining_", "bed_", "sofa_"))
                ),
                None,
            )
            if anchor is not None:
                rw = d_fit if rot == 90 else w_fit
                rd = w_fit if rot == 90 else d_fit
                cx = max(box.min_x + rw / 2 + 0.04, min(box.max_x - rw / 2 - 0.04, float(anchor["x"])))
                cy = max(box.min_y + rd / 2 + 0.04, min(box.max_y - rd / 2 - 0.04, float(anchor["y"])))
        return {
            "uid": f"it_{uuid.uuid4().hex[:8]}",
            "item_id": item_id,
            "name": cat.name,
            "x": round(cx, 3),
            "y": round(cy, 3),
            "rotation": rot,
            "w": round(w_fit, 3),
            "d": round(d_fit, 3),
            "h": cat.height,
            "cost": cat.cost,
            "colour": _hex(colour),
            "size": size_name,
            "mount": "ceiling" if item_id in CEILING_HUNG else "floor_flat",
        }, ""

    # Task chair placed beside an existing desk whenever present!
    if "chair" in item_id and item_id.startswith("task_"):
        desk = next((e for e in existing if "desk" in str(e.get("item_id", ""))), None)
        if desk is not None:
            pr = round(float(desk.get("rotation") or 0.0)) % 360
            fx, fy = (0, 1) if pr == 0 else (-1, 0) if pr == 90 else (0, -1) if pr == 180 else (1, 0)
            dfp = _item_footprint(desk["x"], desk["y"], desk["w"], desk["d"], pr)
            c_rot = (pr + 180.0) % 360.0
            cx = float(desk["x"]) + fx * ((dfp.width if abs(fx) > 0.5 else dfp.height) / 2 + base_idp / 2 + 0.08)
            cy = float(desk["y"]) + fy * ((dfp.height if abs(fy) > 0.5 else dfp.width) / 2 + base_idp / 2 + 0.08)
            fp = _item_footprint(cx, cy, base_iw, base_idp, c_rot)
            if (
                fp.min_x >= box.min_x - 0.004 and fp.max_x <= box.max_x + 0.004
                and fp.min_y >= box.min_y - 0.004 and fp.max_y <= box.max_y + 0.004
                and not any(_overlaps(fp, dz, tol=-0.01) for dz in doors)
                and not any(_overlaps(fp, occ, tol=-0.02) for occ in occupied)
                and not blocks_window_opening(fp, eff_h, win_openings)
            ):
                return {
                    "uid": f"it_{uuid.uuid4().hex[:8]}",
                    "item_id": item_id,
                    "name": cat.name,
                    "x": round(cx, 3),
                    "y": round(cy, 3),
                    "rotation": c_rot,
                    "w": round(base_iw, 3),
                    "d": round(base_idp, 3),
                    "h": cat.height,
                    "cost": cat.cost,
                    "colour": _hex(colour),
                    "size": size_name,
                    "mount": "floor",
                }, ""

    # Build size trial ladder (requested size first, then graceful compact step-downs if unrequested)
    size_trials: list[tuple[float, float, str]] = [(base_iw, base_idp, size_name)]
    if size_w is None and size_d is None:
        if item_id == "dining_8":
            size_trials.extend([(1.85, 0.90, "6-Seater"), (1.50, 0.85, "Compact 6-Seater"), (1.25, 0.80, "4-Seater")])
        elif item_id == "dining_6":
            size_trials.extend([(1.40, 0.85, "4-Seater"), (1.15, 0.78, "Compact 4-Seater")])
        elif item_id == "dining_round":
            size_trials.append((0.95, 0.95, "Compact Round"))
        elif item_id in ("sofa_l", "sectional"):
            size_trials.extend([(2.15, 1.50, "Compact L"), (1.90, 1.35, "Studio L")])
        elif item_id in ("wfh_desk", "desk", "study_desk"):
            size_trials.extend([(1.10, 0.55, "Compact"), (0.95, 0.50, "Slim")])
        elif item_id in ("bookshelf_x", "bookshelf", "bar_cabinet", "crockery_unit"):
            size_trials.extend([(0.85, min(base_idp, 0.36), "Compact"), (0.70, min(base_idp, 0.34), "Slim")])
        elif item_id == "bar_counter":
            size_trials.extend([(1.40, 0.55, "Compact Bar"), (1.15, 0.50, "Slim Bar")])
        elif item_id in ("floor_lamp", "plant_tall", "plant_small", "pouffe"):
            size_trials.append((max(0.32, base_iw * 0.82), max(0.32, base_idp * 0.82), "Compact"))
        elif "wardrobe" in item_id:
            size_trials.extend([(1.60, base_idp, "Medium"), (1.30, base_idp, "Compact")])

    # Wall-mounted items also need to check against tall furniture on the same wall
    tall_occupied = [
        _item_footprint(e["x"], e["y"], e["w"], e["d"], e["rotation"])
        for e in existing
        if e.get("item_id") not in (CEILING_HUNG | FLOOR_LAYING)
        and effective_item_height(str(e.get("item_id") or ""), float(e.get("h") or 0.8)) >= 1.25
    ]

    for iw, idp, sname in size_trials:
        candidates: list[tuple[float, float, float, float]] = []
        wall_defs = [
            (0.0, box.min_y + idp / 2, "x"),     # south wall facing north
            (180.0, box.max_y - idp / 2, "x"),   # north wall facing south
            (90.0, box.max_x - idp / 2, "y"),    # east wall facing west
            (270.0, box.min_x + idp / 2, "y"),   # west wall facing east
        ]

        def score_pose(cx: float, cy: float, rot: float) -> float | None:
            fp = _item_footprint(cx, cy, iw, idp, rot)
            env = occupied_envelope(item_id, fp, rot)
            if (
                env.min_x < box.min_x - 0.004 or env.max_x > box.max_x + 0.004
                or env.min_y < box.min_y - 0.004 or env.max_y > box.max_y + 0.004
            ):
                return None

            if item_id in WALL_MOUNTED:
                # Wall art / mirrors / split ACs must NEVER sit over windows, doors, or tall furniture!
                if blocks_window_opening(fp, max(eff_h, 1.85), win_openings):
                    return None
                if any(_overlaps(fp, dz, tol=0.05) for dz in doors):
                    return None
                pad_fp = BoundingBox(fp.min_x - 0.14, fp.min_y - 0.14, fp.max_x + 0.14, fp.max_y + 0.14)
                if any(_overlaps(pad_fp, tocc, tol=0.01) for tocc in tall_occupied):
                    return None
                sc = 1.0
            else:
                # HARD-REJECT door swings & solid furniture overlaps (including dining chairs!)
                if any(_overlaps(env, dz, tol=-0.01) for dz in doors):
                    return None
                if any(_overlaps(env, occ, tol=-0.02) for occ in occupied):
                    return None
                # HARD-REJECT tall furniture blocking windows!
                if win_openings and blocks_window_opening(fp, eff_h, win_openings):
                    return None
                sc = 1.0
                if cat.front_clearance > 0.1:
                    pr = round(rot) % 360
                    fx, fy = (0, 1) if pr == 0 else (-1, 0) if pr == 90 else (0, -1) if pr == 180 else (1, 0)
                    fc = min(cat.front_clearance, 0.75)
                    clr = BoundingBox(
                        fp.min_x + (fc if fx > 0 else 0.0) - (fc if fx < 0 else 0.0),
                        fp.min_y + (fc if fy > 0 else 0.0) - (fc if fy < 0 else 0.0),
                        fp.max_x + (fc if fx > 0 else 0.0) - (fc if fx < 0 else 0.0),
                        fp.max_y + (fc if fy > 0 else 0.0) - (fc if fy < 0 else 0.0),
                    )
                    if clr.min_x < box.min_x - 0.04 or clr.max_x > box.max_x + 0.04 or clr.min_y < box.min_y - 0.04 or clr.max_y > box.max_y + 0.04:
                        sc -= 1.2

            if cat.placement is Placement.CORNER:
                cd = min(Vec2(cx, cy).distance_to(Vec2(px, py)) for px in (box.min_x, box.max_x) for py in (box.min_y, box.max_y))
                sc += max(0.0, 1.2 - cd * 0.5)
            elif cat.placement is Placement.CENTRE:
                sc += max(0.0, 1.2 - Vec2(cx, cy).distance_to(box.centre) * 0.5)
            else:
                sc += 0.3 * Vec2(cx, cy).distance_to(box.centre) / max(box.width, box.height, 1.0)
            return sc

        for rot, fixed, axis in wall_defs:
            steps = 15
            for k in range(steps):
                t = (k + 0.5) / steps
                if axis == "x":
                    if box.width < iw:
                        continue
                    cx = box.min_x + iw / 2 + t * max(0.0, box.width - iw)
                    cy = fixed
                else:
                    if box.height < iw:
                        continue
                    cx = fixed
                    cy = box.min_y + iw / 2 + t * max(0.0, box.height - iw)
                sc = score_pose(cx, cy, rot)
                if sc is not None:
                    candidates.append((sc, cx, cy, rot))

        if cat.placement in (Placement.CENTRE, Placement.FLOATING, Placement.CORNER) or (not candidates and item_id not in WALL_MOUNTED):
            for rot in (0.0, 90.0):
                rw, rd = (idp, iw) if rot == 90.0 else (iw, idp)
                if rw > box.width or rd > box.height:
                    continue
                for ix in range(11):
                    for iy in range(11):
                        cx = box.min_x + rw / 2 + (ix / 10) * max(0.0, box.width - rw)
                        cy = box.min_y + rd / 2 + (iy / 10) * max(0.0, box.height - rd)
                        sc = score_pose(cx, cy, rot)
                        if sc is not None:
                            candidates.append((sc, cx, cy, rot))

        if candidates:
            candidates.sort(key=lambda c: -c[0])
            _best_sc, bx, by, brot = candidates[0]
            scale_ratio = (iw * idp) / max(cat.width * cat.depth, 0.01)
            cost = round(cat.cost * (0.65 + 0.35 * min(1.8, max(0.6, scale_ratio))) / 500) * 500 if cat.cost else 0.0
            placed = {
                "uid": f"it_{uuid.uuid4().hex[:8]}",
                "item_id": item_id,
                "name": cat.name,
                "x": round(bx, 3),
                "y": round(by, 3),
                "rotation": brot,
                "w": round(iw, 3),
                "d": round(idp, 3),
                "h": cat.height,
                "cost": float(cost),
                "colour": _hex(colour),
                "size": sname,
                "mount": "wall" if item_id in WALL_MOUNTED else "floor",
            }
            return placed, ""

    return None, f"{cat.name} needs more clear floor space in {room.display_name()} without blocking doors or windows."


def apply_layout_preset(plan: FloorPlan, room: Room, preset: str, brief: ClientBrief | None = None) -> list[dict[str, Any]]:
    """Build a curated, zero-overlap furniture arrangement for a room."""
    base = default_items_for_room(plan, room, brief)
    if preset == "standard":
        return base
    if preset == "minimal":
        essentials = {it.id for it in items_for(room.type) if it.essential}
        kept = [x for x in base if x["item_id"] in essentials]
        return kept or base[:2]

    items = list(base)
    extras_by_preset: list[str] = []
    if preset == "cozy":
        if room.type in _SITTING:
            extras_by_preset = ["rug_dhurrie", "floor_lamp", "plant_tall", "wall_art", "pouffe"]
        elif room.type in _BEDS:
            extras_by_preset = ["rug_round", "floor_lamp", "plant_small", "wall_art", "bench"]
        elif room.type is RoomType.DINING:
            extras_by_preset = ["rug_dhurrie", "pendant_light", "plant_tall", "wall_art"]
        elif room.type in {T.STUDY, T.HOME_OFFICE}:
            extras_by_preset = ["rug_round", "floor_lamp", "plant_tall", "bookshelf_x"]
        else:
            extras_by_preset = ["plant_small", "mirror_round"]
    elif preset == "wfh":
        if room.type in (_BEDS | _SITTING | {T.STUDY, T.HOME_OFFICE, T.LIBRARY}):
            if not any("desk" in x["item_id"] for x in items):
                extras_by_preset.append("wfh_desk")
            if not any("chair" in x["item_id"] for x in items):
                extras_by_preset.append("task_chair")
            extras_by_preset.extend(["floor_lamp", "plant_small", "bookshelf_x"])
    elif preset == "entertaining":
        if room.type in _SITTING:
            # Upgrade standard sofa to L-shaped sectional ONLY if it fits cleanly; otherwise keep original sofa!
            without_sofa = [x for x in items if x["item_id"] not in ("sofa_3", "sofa_2")]
            l_sofa, _ = auto_place_item(plan, room, without_sofa, "sofa_l")
            if l_sofa is not None:
                items = [*without_sofa, l_sofa]
            extras_by_preset = ["accent_chair_x", "bar_cabinet", "rug_dhurrie", "chandelier", "plant_tall"]
        elif room.type is RoomType.DINING:
            without_din = [x for x in items if not x["item_id"].startswith("dining")]
            d8, _ = auto_place_item(plan, room, without_din, "dining_8")
            if d8 is not None:
                items = [*without_din, d8]
            extras_by_preset = ["bar_cabinet", "chandelier", "plant_tall"]
        elif room.type is RoomType.KITCHEN:
            extras_by_preset = ["bar_counter", "pendant_light"]
        else:
            extras_by_preset = ["accent_chair_x", "floor_lamp", "plant_tall"]

    have = {x["item_id"] for x in items}
    for eid in extras_by_preset:
        if eid in have:
            continue
        placed, _note = auto_place_item(plan, room, items, eid)
        if placed is not None:
            items.append(placed)
            have.add(eid)
    return items


# ---------------------------------------------------------------------------
# Room Resolution & Live BOQ / Costing
# ---------------------------------------------------------------------------


def resolve_room_items(plan: FloorPlan, room: Room, state: dict[str, Any], brief: ClientBrief | None = None) -> list[dict[str, Any]]:
    room_cfg = (state.get("rooms") or {}).get(room.id) or {}
    if isinstance(room_cfg.get("items"), list):
        return copy.deepcopy(room_cfg["items"])
    return default_items_for_room(plan, room, brief)


def room_boq(plan: FloorPlan, room: Room, spec: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    """Itemised live cost breakdown for one room (in INR)."""
    area = max(room.area, 1.0)
    perim = 2 * (room.bbox.width + room.bbox.height)
    wall_area = perim * 2.85  # net paintable wall area approx

    floor_info = FLOORS_BY_ID.get(spec["floor"], FLOORS_BY_ID["vitrified"])
    wall_info = WALL_TREATMENTS_BY_ID.get(spec["wall_treatment"], WALL_TREATMENTS_BY_ID["plaster"])
    ceil_info = CEILINGS_BY_ID.get(spec["ceiling"], CEILINGS_BY_ID["plain"])
    fix_info = FIXTURES_BY_ID.get(spec["fixture"], FIXTURES_BY_ID["recessed"])
    curt_info = CURTAINS_BY_ID.get(spec["curtains"], CURTAINS_BY_ID["none"])
    rug_info = RUG_STYLES_BY_ID.get(spec["rug_style"], RUG_STYLES_BY_ID["none"])
    art_info = WALL_ARTS_BY_ID.get(spec["wall_art"], WALL_ARTS_BY_ID["none"])
    green_info = GREENERY_BY_ID.get(spec["greenery"], GREENERY_BY_ID["minimal"])

    # Count glazed openings in this room
    level = plan.level_at(room.level)
    win_count = 0
    if level is not None:
        win_count = sum(
            1 for w in level.walls if room.id in w.rooms for op in w.openings if op.kind.is_glazed
        )

    floor_cost = round(area * floor_info["rate_m2"], -2)
    # Wall treatment applies to accent wall (~25% of wall area), emulsion to remaining 75%
    accent_area = wall_area * 0.28
    other_wall_area = wall_area * 0.72
    wall_cost = round(accent_area * wall_info["rate_m2"] + other_wall_area * 420, -2)
    ceiling_cost = round(area * ceil_info["rate_m2"] + (6_500 if spec.get("cove") and spec["ceiling"] != "plain" else 0), -2)
    lighting_cost = round(fix_info["cost"] + max(1, round(area / 3.8)) * 1_100, -2)
    curtain_cost = round(max(1, win_count) * curt_info["cost_per_win"], -2) if (win_count > 0 and curt_info["cost_per_win"] > 0) else 0
    # Avoid double-charging rug/art if user already placed explicit rug/art furniture pieces
    has_rug_item = any(x["item_id"].startswith("rug") for x in items)
    has_art_item = any(x["item_id"] == "wall_art" for x in items)
    soft_decor_cost = (
        (0 if has_rug_item else rug_info["cost"])
        + (0 if has_art_item else art_info["cost"])
        + (green_info["cost"] if not room.type.is_wet else 0)
    )
    furniture_cost = round(sum(float(x.get("cost") or 0) for x in items), -2)
    finishes_cost = floor_cost + wall_cost + ceiling_cost + lighting_cost + curtain_cost + soft_decor_cost

    # Floor utilisation (exclude wall-mounted, ceiling-hung, rugs)
    covered = sum(
        float(x["w"]) * float(x["d"])
        for x in items
        if x.get("item_id") not in (WALL_MOUNTED | CEILING_HUNG | FLOOR_LAYING)
    )
    utilisation = round(min(1.0, covered / area), 3)

    return {
        "floor_cost": floor_cost,
        "wall_cost": wall_cost,
        "ceiling_cost": ceiling_cost,
        "lighting_cost": lighting_cost,
        "curtain_cost": curtain_cost,
        "decor_cost": soft_decor_cost,
        "finishes_cost": finishes_cost,
        "furniture_cost": furniture_cost,
        "total_cost": finishes_cost + furniture_cost,
        "utilisation": utilisation,
        "window_count": win_count,
        "lines": [
            {"category": "Flooring", "spec": floor_info["name"], "qty": f"{area:.1f} m²", "amount": floor_cost},
            {"category": "Walls & feature", "spec": wall_info["name"], "qty": f"{wall_area:.0f} m²", "amount": wall_cost},
            {"category": "False ceiling", "spec": ceil_info["name"], "qty": f"{area:.1f} m²", "amount": ceiling_cost},
            {"category": "Lighting & fixtures", "spec": f"{fix_info['name']} ({spec['lighting'].upper()})", "qty": "1 lot", "amount": lighting_cost},
            *([{"category": "Window drapery", "spec": curt_info["name"], "qty": f"{win_count} win", "amount": curtain_cost}] if curtain_cost else []),
            *([{"category": "Soft decor & plants", "spec": f"{rug_info['name']} · {art_info['name']}", "qty": "1 set", "amount": soft_decor_cost}] if soft_decor_cost else []),
            {"category": "Furniture & millwork", "spec": f"{len(items)} pieces", "qty": f"{len(items)} nos", "amount": furniture_cost},
        ],
    }


def apply_studio_patch(plan: FloorPlan, patch: dict[str, Any], brief: ClientBrief | None = None) -> tuple[dict[str, Any], list[str], list[str]]:
    """Apply a structured mutation to the plan's interior studio state.

    Supported keys in `patch`:
    - `scope`: `"house"` (default) or a `room_id`
    - `theme_id`: switch whole house or one room to a curated theme
    - `colourway_id`: apply a coordinated colourway to house or room
    - `finishes`: dict of finish/colour/lighting/decor overrides
    - `clear_finishes`: list of finish keys to clear back to theme defaults
    - `apply_room_to_house`: bool — copy active room's finishes to the whole house
    - `reset_room`: bool — clear per-room overrides & restore default layout
    - `reset_house`: bool — reset all per-room & global overrides
    - `layout_preset`: `"standard"|"minimal"|"cozy"|"wfh"|"entertaining"` for active room
    - `items`: full replacement list of furniture items for active room
    - `add_item`: `{"item_id": ..., "colour"?: ..., "w"?: ..., "d"?: ..., "size"?: ...}`
    - `update_item`: `{"uid": ..., "x"?, "y"?, "dx"?, "dy"?, "rotation"?, "rotate_by"?, "snap"?, "colour"?, "w"?, "d"?, "size"?}`
    - `remove_item`: `uid` string
    - `toggle_shortlist`: `theme_id` string
    """
    st = copy.deepcopy(get_studio_state(plan))
    changed: list[str] = []
    notes: list[str] = []
    scope = str(patch.get("scope") or "house")
    room = plan.room_by_id(scope) if scope != "house" else None

    if patch.get("toggle_shortlist"):
        tid = str(patch["toggle_shortlist"])
        if tid in THEMES_BY_ID:
            sl = list(st.get("shortlist") or [])
            if tid in sl:
                sl.remove(tid)
                changed.append(f"Removed {THEMES_BY_ID[tid]['name']} from shortlist")
            else:
                sl.append(tid)
                changed.append(f"Shortlisted {THEMES_BY_ID[tid]['name']}")
            st["shortlist"] = sl

    if patch.get("reset_house"):
        st["global"] = {}
        st["rooms"] = {}
        changed.append("Reset whole house to theme defaults")

    if patch.get("reset_room") and room is not None:
        st.setdefault("rooms", {}).pop(room.id, None)
        changed.append(f"Reset {room.display_name()} to whole-house design")

    if patch.get("theme_id"):
        tid = str(patch["theme_id"])
        if tid in THEMES_BY_ID:
            tname = THEMES_BY_ID[tid]["name"]
            if room is None:
                st["theme_id"] = tid
                st["global"] = {}
                # Clear per-room theme overrides when explicitly applying a theme to the whole house
                for rcfg in (st.get("rooms") or {}).values():
                    rcfg.pop("theme_id", None)
                    rcfg.pop("finishes", None)
                changed.append(f"Applied {tname} to the whole house")
            else:
                rcfg = st.setdefault("rooms", {}).setdefault(room.id, {})
                rcfg["theme_id"] = tid
                rcfg["finishes"] = {}
                changed.append(f"Applied {tname} to {room.display_name()}")

    if patch.get("colourway_id"):
        cid = str(patch["colourway_id"])
        cw = COLOURWAYS_BY_ID.get(cid)
        if cw:
            cw_fin = _clean_finishes({k: v for k, v in cw.items() if k in _HEX_KEYS})
            if room is None:
                st.setdefault("global", {}).update(cw_fin)
                changed.append(f"Applied {cw['name']} colourway")
            else:
                rcfg = st.setdefault("rooms", {}).setdefault(room.id, {})
                rcfg.setdefault("finishes", {}).update(cw_fin)
                changed.append(f"Applied {cw['name']} colourway to {room.display_name()}")

    if isinstance(patch.get("finishes"), dict):
        cleaned = _clean_finishes(patch["finishes"])
        if cleaned:
            if room is None:
                st.setdefault("global", {}).update(cleaned)
                changed.append(f"Updated {', '.join(k.replace('_', ' ') for k in cleaned)} across house")
            else:
                rcfg = st.setdefault("rooms", {}).setdefault(room.id, {})
                rcfg.setdefault("finishes", {}).update(cleaned)
                changed.append(f"Updated {', '.join(k.replace('_', ' ') for k in cleaned)} in {room.display_name()}")

    if isinstance(patch.get("clear_finishes"), list):
        target = st.setdefault("global", {}) if room is None else st.setdefault("rooms", {}).setdefault(room.id, {}).setdefault("finishes", {})
        for k in patch["clear_finishes"]:
            if k in target:
                del target[k]
                changed.append(f"Reset {k.replace('_', ' ')}")

    if patch.get("apply_room_to_house") and room is not None:
        spec = resolve_room_finishes(plan, room, st)
        st["theme_id"] = spec["theme_id"]
        st["global"] = _clean_finishes({k: spec[k] for k in _FINISH_KEYS if k in spec})
        for rcfg in (st.get("rooms") or {}).values():
            rcfg.pop("theme_id", None)
            rcfg.pop("finishes", None)
        changed.append(f"Applied {room.display_name()} styling across the whole house")

    # Room-specific furniture operations
    if room is not None:
        rcfg = st.setdefault("rooms", {}).setdefault(room.id, {})
        if patch.get("layout_preset"):
            preset = str(patch["layout_preset"])
            rcfg["items"] = apply_layout_preset(plan, room, preset, brief)
            rcfg["layout_preset"] = preset
            changed.append(f"Switched {room.display_name()} layout to {preset}")

        if isinstance(patch.get("items"), list):
            cleaned_items, item_notes = clean_room_items(plan, room, patch["items"])
            rcfg["items"] = cleaned_items
            notes.extend(item_notes)
            changed.append(f"Updated furniture in {room.display_name()}")

        if isinstance(patch.get("add_item"), dict):
            req_add = patch["add_item"]
            req_iid = str(req_add.get("item_id") or "")
            cur_items = resolve_room_items(plan, room, st, brief)
            placed, add_note = auto_place_item(
                plan, room, cur_items, req_iid,
                colour=req_add.get("colour"),
                size_w=float(req_add["w"]) if req_add.get("w") else None,
                size_d=float(req_add["d"]) if req_add.get("d") else None,
                size_name=str(req_add.get("size") or ""),
            )
            # If user explicitly adds a primary anchor (e.g. L-sofa, king bed, 8-seater dining)
            # that cannot coexist with an existing primary piece of the same category, upgrade cleanly!
            if placed is None:
                swap_groups = (
                    ({"sofa_l", "sectional", "sofa_3", "sofa_formal"}, ("sofa_3", "sofa_2", "sofa_l", "sectional", "sofa_formal")),
                    ({"bed_king", "bed_queen", "bed_single", "bed_palang", "bed_bunk"}, ("bed_king", "bed_queen", "bed_single", "bed_palang", "bed_bunk")),
                    ({"dining_8", "dining_6", "dining_4", "dining_round"}, ("dining_8", "dining_6", "dining_4", "dining_round")),
                )
                for triggers, removable in swap_groups:
                    if req_iid in triggers and any(x["item_id"] in removable for x in cur_items):
                        trimmed = [x for x in cur_items if x["item_id"] not in removable]
                        placed2, add_note2 = auto_place_item(
                            plan, room, trimmed, req_iid,
                            colour=req_add.get("colour"),
                            size_w=float(req_add["w"]) if req_add.get("w") else None,
                            size_d=float(req_add["d"]) if req_add.get("d") else None,
                            size_name=str(req_add.get("size") or ""),
                        )
                        if placed2 is not None:
                            cur_items = trimmed
                            placed = placed2
                            add_note = f"Replaced existing piece so {placed['name']} fits cleanly."
                        break
            if placed is not None:
                cur_items.append(placed)
                rcfg["items"] = cur_items
                changed.append(f"Added {placed['name']} to {room.display_name()}")
            if add_note:
                notes.append(add_note)

        if isinstance(patch.get("update_item"), dict):
            from aip.engines.interior.engine import inner_room_box

            upd = patch["update_item"]
            uid = str(upd.get("uid") or "")
            cur_items = resolve_room_items(plan, room, st, brief)
            found = next((x for x in cur_items if x["uid"] == uid), None)
            if found is not None:
                if "x" in upd:
                    found["x"] = float(upd["x"])
                if "y" in upd:
                    found["y"] = float(upd["y"])
                if "dx" in upd:
                    found["x"] = float(found["x"]) + float(upd["dx"])
                if "dy" in upd:
                    found["y"] = float(found["y"]) + float(upd["dy"])
                if "rotation" in upd:
                    found["rotation"] = float(upd["rotation"])
                if "rotate_by" in upd:
                    found["rotation"] = (float(found["rotation"]) + float(upd["rotate_by"])) % 360
                if "w" in upd and upd["w"]:
                    found["w"] = float(upd["w"])
                if "d" in upd and upd["d"]:
                    found["d"] = float(upd["d"])
                if "snap" in upd:
                    box = inner_room_box(plan, room, clearance=0.015)
                    snap = str(upd["snap"])
                    # Set target rotation FIRST, then compute rotated extents so back sits flush inside clear inner wall!
                    if snap == "north":
                        found["rotation"] = 180.0
                        found["y"] = box.max_y - found["d"] / 2
                    elif snap == "south":
                        found["rotation"] = 0.0
                        found["y"] = box.min_y + found["d"] / 2
                    elif snap == "east":
                        found["rotation"] = 90.0
                        found["x"] = box.max_x - found["d"] / 2
                    elif snap == "west":
                        found["rotation"] = 270.0
                        found["x"] = box.min_x + found["d"] / 2
                    elif snap == "centre":
                        found["x"] = box.centre.x
                        found["y"] = box.centre.y
                if "size" in upd:
                    found["size"] = str(upd["size"] or "")
                if "colour" in upd:
                    found["colour"] = _hex(upd["colour"]) if upd["colour"] else None
                cleaned_items, item_notes = clean_room_items(plan, room, cur_items)
                rcfg["items"] = cleaned_items
                notes.extend(item_notes)
                changed.append(f"Updated {found['name']} in {room.display_name()}")

        if patch.get("remove_item"):
            uid = str(patch["remove_item"])
            cur_items = resolve_room_items(plan, room, st, brief)
            removed = next((x for x in cur_items if x["uid"] == uid), None)
            if removed is not None:
                rcfg["items"] = [x for x in cur_items if x["uid"] != uid]
                changed.append(f"Removed {removed['name']} from {room.display_name()}")

    saved = save_studio_state(plan, st)
    return saved, changed, notes


def build_studio_snapshot(plan: FloorPlan, brief: ClientBrief | None = None) -> dict[str, Any]:
    """Complete Interior Studio state payload for the frontend."""
    st = get_studio_state(plan)
    rooms_meta = studio_rooms(plan)
    rooms_out: list[dict[str, Any]] = []
    house_furniture = 0.0
    house_finishes = 0.0
    by_category: dict[str, float] = {}

    for rm in rooms_meta:
        room = plan.room_by_id(rm["room_id"])
        if room is None:
            continue
        spec = resolve_room_finishes(plan, room, st)
        items = resolve_room_items(plan, room, st, brief)
        boq = room_boq(plan, room, spec, items)
        house_furniture += boq["furniture_cost"]
        house_finishes += boq["finishes_cost"]
        for ln in boq["lines"]:
            by_category[ln["category"]] = by_category.get(ln["category"], 0.0) + ln["amount"]
        rooms_out.append({
            **rm,
            "spec": spec,
            "items": items,
            "boq": boq,
            "catalogue": catalogue_for_room(room.type),
            "layout_preset": ((st.get("rooms") or {}).get(room.id) or {}).get("layout_preset", "standard"),
        })

    active_theme = THEMES_BY_ID.get(st.get("theme_id", ""), default_theme_for(plan))
    global_spec = {k: active_theme[k] for k in _FINISH_KEYS if k in active_theme}
    global_spec.update(st.get("global") or {})
    global_spec["theme_id"] = active_theme["id"]
    global_spec["theme_name"] = active_theme["name"]

    return {
        "plan_id": plan.id,
        "rev": st.get("rev", 1),
        "hash": st.get("hash") or _state_hash(st),
        "style": plan.style or "contemporary",
        "active_theme": active_theme,
        "global_spec": global_spec,
        "shortlist": list(st.get("shortlist") or []),
        "themes": recommended_themes(plan),
        "grammar": grammar(),
        "rooms": rooms_out,
        "totals": {
            "furniture_cost": round(house_furniture, 2),
            "finishes_cost": round(house_finishes, 2),
            "total_cost": round(house_furniture + house_finishes, 2),
            "currency": "INR",
            "by_category": [{"category": k, "amount": round(v, 2)} for k, v in by_category.items()],
        },
    }


__all__ = [
    "ALL_ITEMS",
    "CEILINGS",
    "CEILING_HUNG",
    "COLOURWAYS",
    "CURTAINS",
    "EXTRAS",
    "FIXTURES",
    "FLOORS",
    "FLOORS_BY_ID",
    "FLOOR_LAYING",
    "GREENERY_LEVELS",
    "LIGHTINGS",
    "LIGHT_MOODS",
    "PAINTS",
    "PARTS",
    "RUG_STYLES",
    "THEMES",
    "THEMES_BY_ID",
    "WALL_ARTS",
    "WALL_MOUNTED",
    "WALL_TREATMENTS",
    "apply_layout_preset",
    "apply_studio_patch",
    "auto_place_item",
    "build_studio_snapshot",
    "catalogue_for_room",
    "clean_room_items",
    "colour_group",
    "default_items_for_room",
    "default_theme_for",
    "get_item",
    "get_studio_state",
    "grammar",
    "recommended_themes",
    "resolve_room_finishes",
    "resolve_room_items",
    "room_boq",
    "save_studio_state",
    "sizes_for",
    "studio_rooms",
]
