"""Architectural 3D model: a building you could show a client, not a stack of blocks.

`model3d` extrudes the plan into coloured boxes. This module builds the house
an architect would model for a presentation, from the same `FloorPlan`:

* **Site** - the plot as lawn, a compound wall with a gate on the road, a paved
  drive to the door, a walkway, and trees and shrubs placed in the free setback
  space so they never stand inside the building or across the drive.
* **Structure** - a raised plinth with entrance steps, floor slabs with a
  projecting drip band at every level, walls to the slab soffit, a staircase
  modelled as real flights, a landing and a handrail.
* **Facade** - exterior plaster in the style's colour with the road elevation of
  the ground floor clad in stone, framed windows with mullions, glass, stone
  sills and concrete sunshades (chajjas) over every exterior window, framed
  door leaves, a canopy over the main entrance, glass-and-steel railings on
  balconies and terraces.
* **Roof** - a tiled hip roof with deep eaves for the vernacular and tropical
  styles, a flat roof with parapet, coping, stair head-room and water tank for
  the rest, and a timber pergola on tropical-modern terraces.
* **Interior** - floor finishes per room (timber in bedrooms, stone in living,
  matt tile in wet rooms), and the interior engine's own furniture placements
  built as recognisable pieces (a bed has a headboard, mattress and pillows; a
  sofa has a seat, back and arms) in the style palette's colours, plus a ceiling
  light per room that glows in a night view.

Materials are glTF PBR (base colour, metalness, roughness, alpha) so a standard
viewer lights them correctly, and geometry is flat-shaded per face so edges read
crisply. Nodes are grouped `site`, `level_<n>/<part>` and `roof`, so a viewer
can lift the roof or upper floors away to look inside.

Plan coordinates are metres, +Y north. The model is Y-up (glTF): plan (x, y) at
height h maps to (x, h, -y).
"""

from __future__ import annotations

import hashlib
import io
import math
import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np

from aip.core.logging import get_logger, log_event
from aip.domain.geometry import BoundingBox, Vec2
from aip.domain.plan import FloorPlan, Level, Opening, OpeningKind, Room, RoomType, Wall, WallKind

logger = get_logger("aip.experience.arch3d")

PLINTH = 0.45          # m: ground floor finished level above the site
SLAB = 0.15            # m: structural slab
DRIP = 0.08            # m: how far the floor band projects past the wall face
PARAPET = 1.0          # m
CHAJJA_DEPTH = 0.55    # m: sunshade projection
EAVE = 0.85            # m: roof overhang
ROOF_PITCH = math.radians(24)


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Material:
    """A glTF metallic-roughness material."""

    name: str
    rgb: tuple[float, float, float]
    roughness: float = 0.8
    metallic: float = 0.0
    alpha: float = 1.0
    emissive: tuple[float, float, float] = (0.0, 0.0, 0.0)


def _linear(c: float) -> float:
    """sRGB channel to linear light."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _hex(value: str, fallback: tuple[float, float, float]) -> tuple[float, float, float]:
    try:
        v = value.strip().lstrip("#")
        return tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except Exception:  # noqa: BLE001 - a malformed palette entry must not break the model
        return fallback


#: Exterior character per style: plaster, cladding, roof form and roof tone.
_EXTERIOR: dict[str, dict[str, Any]] = {
    "tropical_modern": {"plaster": (0.93, 0.91, 0.87), "clad": (0.55, 0.50, 0.44), "roof": "flat", "pergola": True},
    "contemporary": {"plaster": (0.95, 0.95, 0.93), "clad": (0.42, 0.42, 0.42), "roof": "flat"},
    "modern_minimal": {"plaster": (0.96, 0.96, 0.95), "clad": (0.30, 0.30, 0.31), "roof": "flat"},
    "scandinavian": {"plaster": (0.95, 0.94, 0.91), "clad": (0.62, 0.50, 0.36), "roof": "hip", "tile": (0.30, 0.31, 0.33)},
    "industrial": {"plaster": (0.62, 0.62, 0.60), "clad": (0.48, 0.30, 0.24), "roof": "flat"},
    "mid_century_modern": {"plaster": (0.92, 0.89, 0.82), "clad": (0.52, 0.36, 0.22), "roof": "flat"},
    "traditional_indian": {"plaster": (0.94, 0.86, 0.72), "clad": (0.60, 0.40, 0.28), "roof": "hip", "tile": (0.62, 0.28, 0.18)},
    "kerala_vernacular": {"plaster": (0.95, 0.92, 0.84), "clad": (0.50, 0.32, 0.20), "roof": "hip", "tile": (0.60, 0.26, 0.16)},
    "chettinad": {"plaster": (0.93, 0.84, 0.66), "clad": (0.58, 0.36, 0.22), "roof": "hip", "tile": (0.64, 0.30, 0.18)},
    "indo_saracenic": {"plaster": (0.93, 0.83, 0.70), "clad": (0.70, 0.52, 0.38), "roof": "flat"},
    "biophilic": {"plaster": (0.92, 0.92, 0.88), "clad": (0.45, 0.40, 0.32), "roof": "flat", "pergola": True},
    "japandi": {"plaster": (0.92, 0.90, 0.86), "clad": (0.36, 0.30, 0.24), "roof": "hip", "tile": (0.24, 0.24, 0.25)},
    "luxury_classical": {"plaster": (0.91, 0.87, 0.79), "clad": (0.72, 0.66, 0.56), "roof": "hip", "tile": (0.18, 0.19, 0.22)},
}


class Palette:
    """Every material the model uses, resolved once for the plan's style."""

    def __init__(self, style: str, scheme: Any = None) -> None:
        ext = _EXTERIOR.get(style, _EXTERIOR["contemporary"])
        interior = None
        try:
            from aip.domain.brief import DesignStyle
            from aip.engines.interior.catalog import palette_for

            interior = palette_for(DesignStyle(style))
        except Exception:  # noqa: BLE001 - unknown style falls back to neutral interiors
            interior = None
        self.roof_kind: str = ext["roof"]
        self.pergola: bool = bool(ext.get("pergola"))
        # Set by the exterior design: the boundary wall and balustrade kinds.
        self.boundary: str = ""
        self.railing: str = ""
        self.shade: str = ""
        self.canopy: str = ""
        self.gate: str = ""
        self.garden: str = ""
        self.solar: bool = False
        self.parapet: str = ""
        self.deck: str = ""
        self.lights: str = ""
        self.yard: str = ""
        self.garage: str = ""
        self.interior_specs: dict[str, dict[str, Any]] = {}
        self.room_tags: dict[str, str] = {}
        self.studio_active: bool = False
        joinery = _hex(interior.joinery, (0.45, 0.32, 0.22)) if interior else (0.45, 0.32, 0.22)
        uph = _hex(interior.upholstery, (0.72, 0.68, 0.62)) if interior else (0.72, 0.68, 0.62)
        accent = _hex(interior.accent, (0.36, 0.42, 0.40)) if interior else (0.36, 0.42, 0.40)
        metal = _hex(interior.metal, (0.20, 0.20, 0.21)) if interior else (0.20, 0.20, 0.21)
        wall_in = _hex(interior.wall, (0.94, 0.93, 0.90)) if interior else (0.94, 0.93, 0.90)
        wall_acc = _hex(interior.wall_accent, (0.80, 0.74, 0.66)) if interior else (0.80, 0.74, 0.66)
        floor = _hex(interior.floor, (0.78, 0.72, 0.64)) if interior else (0.78, 0.72, 0.64)
        self.m: dict[str, Material] = {
            "plaster": Material("plaster", ext["plaster"], 0.92),
            "clad": Material("stone_cladding", ext["clad"], 0.85),
            "wall_in": Material("interior_paint", wall_in, 0.95),
            "wall_accent": Material("accent_wall", wall_acc, 0.9),
            "slab": Material("concrete_band", (0.80, 0.79, 0.77), 0.9),
            "plinth": Material("plinth_stone", (0.46, 0.44, 0.41), 0.9),
            "glass": Material("glass", (0.62, 0.74, 0.80), 0.05, 0.0, 0.32),
            "frame": Material("window_frame", (0.17, 0.16, 0.15), 0.4, 0.6),
            "sill": Material("stone_sill", (0.68, 0.66, 0.62), 0.6),
            "door": Material("door_timber", (0.40, 0.26, 0.15), 0.55),
            "main_door": Material("main_door_teak", (0.33, 0.20, 0.11), 0.45),
            "rail_glass": Material("railing_glass", (0.70, 0.80, 0.84), 0.05, 0.0, 0.28),
            "rail_metal": Material("railing_steel", (0.22, 0.22, 0.23), 0.35, 0.8),
            "roof_tile": Material("roof_tile", ext.get("tile", (0.58, 0.27, 0.17)), 0.75),
            "roof_flat": Material("roof_screed", (0.72, 0.71, 0.69), 0.95),
            "timber": Material("pergola_timber", (0.46, 0.31, 0.19), 0.7),
            # The gate has finishes of its own, so it can be painted apart from the pergola and railings.
            "gate": Material("gate_timber", (0.46, 0.31, 0.19), 0.7),
            "gate_steel": Material("gate_steel", (0.22, 0.22, 0.23), 0.35, 0.8),
            "shutter": Material("rolling_shutter", (0.60, 0.61, 0.62), 0.45, 0.6),
            "car": Material("car_paint", (0.62, 0.64, 0.66), 0.3, 0.6),
            "car_glass": Material("car_glass", (0.08, 0.09, 0.10), 0.1, 0.3),
            "tyre": Material("tyre", (0.06, 0.06, 0.06), 0.9),
            # A deep grass green: the sun on open ground lifts it a long way.
            "lawn": Material("lawn", (0.21, 0.36, 0.14), 1.0),
            "roof_lawn": Material("roof_lawn", (0.21, 0.36, 0.14), 1.0),
            "paving": Material("paving", (0.70, 0.67, 0.62), 0.9),
            "compound": Material("compound_wall", (0.86, 0.84, 0.80), 0.95),
            "trunk": Material("tree_trunk", (0.33, 0.24, 0.17), 0.95),
            "leaf": Material("foliage", (0.24, 0.42, 0.20), 0.9),
            "leaf2": Material("foliage_light", (0.36, 0.52, 0.26), 0.9),
            "water": Material("water_tank", (0.20, 0.20, 0.21), 0.6),
            "pool_water": Material("pool_water", (0.22, 0.62, 0.70), 0.06, 0.1, 0.9),
            "pool_tile": Material("pool_tile", (0.55, 0.78, 0.82), 0.3),
            "bamboo": Material("bamboo_pole", (0.71, 0.60, 0.38), 0.6),
            "yard_gravel": Material("yard_gravel", (0.64, 0.62, 0.58), 0.92),
            "boulder": Material("boulder_stone", (0.48, 0.46, 0.42), 0.9),
            "f_wood": Material("floor_timber", (0.58, 0.42, 0.28), 0.6),
            "f_stone": Material("floor_stone", floor, 0.35),
            "f_tile": Material("floor_tile_matt", (0.78, 0.79, 0.78), 0.7),
            "f_out": Material("floor_outdoor", (0.62, 0.58, 0.52), 0.9),
            "f_kota": Material("floor_kota", (0.52, 0.56, 0.52), 0.6),
            "joinery": Material("joinery", joinery, 0.55),
            "uph": Material("upholstery", uph, 0.95),
            "accent": Material("accent", accent, 0.85),
            "metal": Material("metal", metal, 0.35, 0.8),
            "linen": Material("linen", (0.93, 0.92, 0.89), 0.95),
            "ceramic": Material("ceramic", (0.96, 0.96, 0.95), 0.2),
            "counter": Material("counter_stone", (0.20, 0.20, 0.21), 0.3),
            "appliance": Material("appliance", (0.82, 0.83, 0.84), 0.3, 0.6),
            "screen": Material("screen", (0.05, 0.05, 0.06), 0.2),
            "brass": Material("brass", (0.78, 0.60, 0.28), 0.3, 0.9),
            "light": Material("light", (1.0, 0.95, 0.84), 0.5, 0.0, 1.0, (1.0, 0.86, 0.62)),
            # Exterior skins.
            "ex_brick": Material("brick", (0.56, 0.30, 0.22), 0.9),
            "ex_concrete": Material("board_concrete", (0.62, 0.61, 0.58), 0.95),
            "ex_timber": Material("timber_boards", (0.55, 0.37, 0.22), 0.7),
            "ex_metal": Material("dark_metal", (0.16, 0.16, 0.17), 0.45, 0.6),
            "ex_glassband": Material("glazing_band", (0.10, 0.12, 0.14), 0.08, 0.4),
            "ex_accent": Material("exterior_accent", (0.54, 0.42, 0.30), 0.5, 0.3),
            "ex_roof": Material("roof_metal", (0.16, 0.16, 0.17), 0.45, 0.6),
            # Matte enough not to mirror the sky white from above.
            "solar": Material("solar_panel", (0.09, 0.13, 0.22), 0.45, 0.05),
            "solar_frame": Material("solar_frame", (0.72, 0.73, 0.74), 0.35, 0.8),
            "ex_terracotta": Material("terracotta_tile", (0.69, 0.38, 0.26), 0.85),
            "ex_acp": Material("acp_panel", (0.56, 0.57, 0.58), 0.35, 0.5),
            "ex_slate": Material("slate_stack", (0.31, 0.32, 0.33), 0.8),
            # A glass curtain wall: dark, smooth and a little reflective, opaque so no room shows through raw.
            "ex_curtain": Material("curtain_glass", (0.19, 0.25, 0.30), 0.07, 0.35),
            "ex_corten": Material("corten_steel", (0.47, 0.23, 0.11), 0.8, 0.3),
            # The garden's colour and its fire.
            "flower_pink": Material("flower_pink", (0.86, 0.36, 0.52), 0.9),
            "flower_yellow": Material("flower_yellow", (0.95, 0.77, 0.22), 0.9),
            "flower_white": Material("flower_white", (0.95, 0.94, 0.90), 0.9),
            "soil": Material("garden_soil", (0.30, 0.21, 0.14), 1.0),
            # Crisp warm architectural limestone for the perimeter footpath & courtyard walkways.
            "terrace": Material("terrace_paving", (0.76, 0.74, 0.70), 0.88),
            # Landscaped residential boulevard road & curbs outside the front gate.
            "asphalt": Material("street_asphalt", (0.20, 0.21, 0.23), 0.92),
            "curb": Material("street_curb", (0.68, 0.65, 0.60), 0.85),
            "fire": Material("fire_glow", (1.0, 0.52, 0.16), 0.6, 0.0, 1.0, (1.0, 0.42, 0.08)),
            "ex_panel": Material("panel_stone_cladding", ext["clad"], 0.85),
            # Warm facade lighting: a lamp, so it glows in the night view.
            "facade_light": Material("facade_light", (0.95, 0.93, 0.88), 0.4, 0.0, 1.0, (1.0, 0.8, 0.52)),
        }
        self.scheme = scheme
        if scheme is not None:
            self._apply(scheme)

    def _apply(self, scheme: Any) -> None:
        """Recolour every surface from a coordinated scheme, and add a paint per kind of room."""
        e, i = scheme.exterior, scheme.interior
        recolour = {
            "plaster": e["plaster"], "clad": e["clad"], "roof_tile": e["roof"], "frame": e["frame"],
            "main_door": e["door"], "rail_metal": e["metal"], "compound": e["compound"], "slab": e["trim"],
            "sill": e["trim"], "wall_in": i["circulation"], "wall_accent": i["accent_wall"],
            "f_stone": i["floor_stone"], "f_wood": i["floor_wood"], "f_tile": i["floor_tile"],
            "joinery": i["joinery"], "door": i["joinery"], "uph": i["upholstery"], "accent": i["accent"],
            "metal": i["metal_in"],
        }
        for key, hex_ in recolour.items():
            m = self.m[key]
            self.m[key] = Material(m.name, _hex(hex_, m.rgb), m.roughness, m.metallic, m.alpha, m.emissive)
        for slot in ("living", "dining", "bedroom", "master", "kids", "kitchen", "study", "puja",
                     "circulation", "ceiling"):
            self.m[f"paint_{slot}"] = Material(f"paint_{slot}", _hex(i[slot], (0.93, 0.92, 0.89)), 0.93)
        self.m["tile_bath"] = Material("wall_tile_bath", _hex(i["bath_tile"], (0.85, 0.84, 0.82)), 0.25)
        self.m["tile_kitchen"] = Material("backsplash_kitchen", _hex(i["kitchen_tile"], (0.6, 0.6, 0.6)), 0.2)

    def register_interior_studio(self, plan: FloorPlan, interior_theme: str | None = None) -> dict[str, Any]:
        """Register per-room PBR interior materials from the Interior Studio state (or a preview theme)."""
        from aip.engines.interior.studio import (
            FLOORS_BY_ID,
            LIGHTINGS_BY_ID,
            THEMES_BY_ID,
            WALL_TREATMENTS_BY_ID,
            get_studio_state,
            resolve_room_finishes,
        )

        st = get_studio_state(plan)
        if interior_theme and interior_theme in THEMES_BY_ID:
            st = {"rev": 0, "theme_id": interior_theme, "global": {}, "rooms": {}, "shortlist": []}
        self.studio_active = True

        # Kelvin -> emissive RGB
        kelvin_rgb = {
            "2700k": (1.0, 0.78, 0.48),
            "3000k": (1.0, 0.87, 0.65),
            "4000k": (1.0, 0.96, 0.88),
            "5000k": (0.93, 0.97, 1.0),
        }

        idx = 0
        for lv in plan.levels:
            for room in lv.rooms:
                if room.type is RoomType.SHAFT or len(room.polygon) < 3:
                    continue
                tag = f"r{idx}"
                idx += 1
                self.room_tags[room.id] = tag
                spec = resolve_room_finishes(plan, room, st)
                self.interior_specs[room.id] = spec

                fl_info = FLOORS_BY_ID.get(spec["floor"], FLOORS_BY_ID["vitrified"])
                wt_info = WALL_TREATMENTS_BY_ID.get(spec["wall_treatment"], WALL_TREATMENTS_BY_ID["plaster"])
                fl_tex = fl_info.get("tex", "tile_grid")
                wt_tex = wt_info.get("tex", "plaster")
                fl_rough = 0.13 if spec["floor"] in {"italian_marble", "marble", "granite"} else (
                    0.34 if spec["floor"] in {"vitrified", "terrazzo", "microcement"} else (
                        0.38 if spec["floor"] in {"herringbone_wood", "wood"} else 0.56
                    )
                )
                wall_tex = "limewash" if spec["wall_treatment"] == "limewash" else "plaster"
                art_style = spec.get("wall_art", "minimal")
                if art_style not in {"minimal", "botanical", "heritage", "gallery"}:
                    art_style = "minimal"
                rug_style = spec.get("rug_style", "dhurrie")
                if rug_style not in {"jute", "dhurrie", "geometric", "round"}:
                    rug_style = "dhurrie"

                self.m[f"int_wall_{tag}"] = Material(f"int_wall_{wall_tex}_{tag}", _hex(spec["wall"], (0.94, 0.92, 0.89)), 0.93)
                self.m[f"int_accent_{tag}"] = Material(f"int_accent_{wt_tex}_{tag}", _hex(spec["accent"], (0.55, 0.45, 0.36)), 0.82)
                self.m[f"int_floor_{tag}"] = Material(f"int_floor_{fl_tex}_{tag}", _hex(fl_info["hex"], (0.78, 0.75, 0.70)), fl_rough)
                self.m[f"int_ceiling_{tag}"] = Material(f"int_ceiling_{tag}", _hex(spec["ceiling_colour"], (0.97, 0.96, 0.94)), 0.95)
                self.m[f"int_joinery_{tag}"] = Material(f"int_timber_{tag}", _hex(spec["joinery"], (0.48, 0.30, 0.17)), 0.40)
                self.m[f"int_uph_{tag}"] = Material(f"int_fabric_{tag}", _hex(spec["upholstery"], (0.82, 0.78, 0.72)), 0.93)
                self.m[f"int_metal_{tag}"] = Material(f"int_metal_{tag}", _hex(spec["metal"], (0.71, 0.57, 0.28)), 0.20, 0.92)
                sheer = spec.get("curtains") == "sheer_linen"
                self.m[f"int_curtain_{tag}"] = Material(
                    f"int_drape_{tag}", _hex(spec["curtain_colour"], (0.94, 0.92, 0.88)),
                    0.94, 0.0, 0.80 if sheer else 1.0,
                )
                self.m[f"int_rug_{tag}"] = Material(f"int_rug_{rug_style}_{tag}", _hex(spec["rug_colour"], (0.78, 0.69, 0.54)), 0.96)
                self.m[f"int_counter_{tag}"] = Material(f"int_counter_marble_{tag}", _hex(spec["counter"], (0.92, 0.90, 0.87)), 0.14)
                self.m[f"int_linen_{tag}"] = Material(f"int_fabric_linen_{tag}", _hex(spec["linen"], (0.95, 0.94, 0.91)), 0.95)
                self.m[f"int_art_{tag}"] = Material(f"int_art_{art_style}_{tag}", _hex(spec["accent"], (0.65, 0.45, 0.35)), 0.62)
                self.m[f"int_tile_bath_{tag}"] = Material(f"int_subway_bath_{tag}", _hex(spec["wall"], (0.90, 0.89, 0.86)), 0.16)
                self.m[f"int_tile_kitchen_{tag}"] = Material(f"int_subway_kit_{tag}", _hex(spec["accent"], (0.55, 0.58, 0.55)), 0.16)
                em = kelvin_rgb.get(spec.get("lighting", "3000k"), (1.0, 0.87, 0.65))
                lt_hex = LIGHTINGS_BY_ID.get(spec.get("lighting", "3000k"), LIGHTINGS_BY_ID["3000k"])["hex"]
                self.m[f"int_light_{tag}"] = Material(f"int_light_{tag}", _hex(lt_hex, (1.0, 0.94, 0.84)), 0.4, 0.0, 1.0, em)
        return st

    def side_finish(self, room: Room | None, accent: bool = False) -> list[tuple[float, str]]:
        """A wall face's finish as bands from the floor up: (top of band, material)."""
        if self.studio_active and room is not None and room.id in self.room_tags:
            tag = self.room_tags[room.id]
            if room.type.is_wet:
                return [(2.15, f"int_tile_bath_{tag}"), (99.0, f"int_ceiling_{tag}")]
            if room.type is RoomType.KITCHEN:
                return [(0.86, f"int_wall_{tag}"), (1.52, f"int_tile_kitchen_{tag}"), (99.0, f"int_wall_{tag}")]
            return [(99.0, f"int_accent_{tag}" if accent else f"int_wall_{tag}")]
        if self.scheme is None or room is None:
            return [(99.0, "wall_in")]
        from aip.engines.experience.palettes import room_slot

        slot = room_slot(room.type.value)
        if slot == "bath_tile":
            # Wet walls are tiled to door height and painted above.
            return [(2.1, "tile_bath"), (99.0, "paint_ceiling")]
        paint = "wall_accent" if accent else f"paint_{slot}"
        if slot == "kitchen":
            # A splashback between counter and wall cabinets.
            return [(0.86, paint), (1.5, "tile_kitchen"), (99.0, paint)]
        return [(99.0, paint)]


# ---------------------------------------------------------------------------
# Geometry primitives (flat-shaded: every face owns its vertices)
# ---------------------------------------------------------------------------


def _compute_normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Compute per-vertex normals from incident triangles (crisp flat normals
    for unmerged architectural faces, smooth averages where vertices are shared)."""
    v = np.asarray(verts, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    norms = np.zeros_like(v)
    if len(f):
        v0 = v[f[:, 0]]
        v1 = v[f[:, 1]]
        v2 = v[f[:, 2]]
        fn = np.cross(v1 - v0, v2 - v0)
        np.add.at(norms, f[:, 0], fn)
        np.add.at(norms, f[:, 1], fn)
        np.add.at(norms, f[:, 2], fn)
    lens = np.linalg.norm(norms, axis=1, keepdims=True)
    bad = (lens[:, 0] < 1e-10)
    norms = norms / np.maximum(lens, 1e-10)
    if np.any(bad):
        norms[bad] = np.array([0.0, 1.0, 0.0])
    return norms


class Builder:
    """Collects triangles & vertex normals per (node, material) and emits a glTF scene."""

    def __init__(self, palette: Palette) -> None:
        self.p = palette
        self.buckets: dict[tuple[str, str], list[tuple[np.ndarray, np.ndarray, np.ndarray]]] = defaultdict(list)
        # Animated sub-assemblies (doors, sliding gates): pivot_id -> {group, origin, items}
        self.pivots: dict[str, dict[str, Any]] = {}
        self._pivot_seq = 0

    def add(
        self,
        node: str,
        mat: str,
        verts: np.ndarray,
        faces: np.ndarray,
        normals: np.ndarray | None = None,
    ) -> None:
        if len(faces):
            v = np.asarray(verts, dtype=np.float64)
            f = np.asarray(faces, dtype=np.int64)
            n = np.asarray(normals, dtype=np.float64) if normals is not None else _compute_normals(v, f)
            self.buckets[(node, mat)].append((v, f, n))

    def new_pivot(self, group: str, tag: str, origin: tuple[float, float, float]) -> str:
        """Register a local transform pivot (for hinged doors & sliding gates)."""
        self._pivot_seq += 1
        pid = f"{group}__{tag}_{self._pivot_seq}"
        self.pivots[pid] = {
            "group": group,
            "origin": np.array(origin, dtype=np.float64),
            "buckets": defaultdict(list),
        }
        return pid

    def box_pivoted(self, pid: str, mat: str, centre: tuple[float, float, float],
                    size: tuple[float, float, float], yaw: float = 0.0) -> None:
        """Build a box attached to pivot `pid` (stored in local coords around `origin`)."""
        pv = self.pivots[pid]
        hx, hy, hz = (s / 2 for s in size)
        quads = [
            [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)],
            [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz)],
            [(-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz)],
            [(hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz)],
            [(-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz)],
            [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)],
        ]
        v = np.array([c for q in quads for c in q], dtype=np.float64)
        if yaw:
            c, s = math.cos(yaw), math.sin(yaw)
            v = v @ np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]]).T
        v += np.array(centre) - pv["origin"]
        f = np.array([[i, i + 1, i + 2] for i in range(0, 24, 4)] + [[i, i + 2, i + 3] for i in range(0, 24, 4)])
        pv["buckets"][mat].append((v, f))

    # --- primitives in model space (x, up, z) ---------------------------------

    def box(self, node: str, mat: str, centre: tuple[float, float, float],
            size: tuple[float, float, float], yaw: float = 0.0) -> None:
        """A box, optionally turned about the vertical axis by `yaw` radians."""
        hx, hy, hz = (s / 2 for s in size)
        quads = [  # each face as four corners, counter-clockwise from outside
            [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)],
            [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz)],
            [(-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz)],
            [(hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz)],
            [(-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz)],
            [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)],
        ]
        v = np.array([c for q in quads for c in q], dtype=np.float64)
        if yaw:
            c, s = math.cos(yaw), math.sin(yaw)
            v = v @ np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]]).T
        v += np.array(centre)
        f = np.array([[i, i + 1, i + 2] for i in range(0, 24, 4)] + [[i, i + 2, i + 3] for i in range(0, 24, 4)])
        self.add(node, mat, v, f)

    def quad_strip(self, node: str, mat: str, a: tuple, b: tuple, c: tuple, d: tuple) -> None:
        """One planar quad (a, b, c, d counter-clockwise from its front), both sides."""
        v = np.array([a, b, c, d], dtype=np.float64)
        self.add(node, mat, v, np.array([[0, 1, 2], [0, 2, 3]]))
        self.add(node, mat, v.copy(), np.array([[0, 2, 1], [0, 3, 2]]))

    def tri(self, node: str, mat: str, a: tuple, b: tuple, c: tuple) -> None:
        v = np.array([a, b, c], dtype=np.float64)
        self.add(node, mat, v, np.array([[0, 1, 2]]))
        self.add(node, mat, v.copy(), np.array([[0, 2, 1]]))

    def slab(self, node: str, mat: str, polygon: list[Vec2], y0: float, y1: float) -> None:
        """Extrude a plan polygon (any simple shape) between two heights."""
        from shapely.geometry import Polygon
        from shapely.ops import triangulate

        poly = Polygon([(p.x, p.y) for p in polygon]).buffer(0)
        if poly.is_empty or poly.area < 1e-4:
            return
        tris = [t for t in triangulate(poly) if poly.contains(t.representative_point())]
        for t in tris:
            (x0, z0), (x1, z1), (x2, z2) = list(t.exterior.coords)[:3]
            top = np.array([[x0, y1, -z0], [x1, y1, -z1], [x2, y1, -z2]])
            bot = np.array([[x0, y0, -z0], [x1, y0, -z1], [x2, y0, -z2]])
            self.add(node, mat, top, np.array([[0, 1, 2]]))
            self.add(node, mat, bot, np.array([[0, 2, 1]]))
        ring = list(poly.exterior.coords)
        for (xa, za), (xb, zb) in zip(ring, ring[1:]):
            self.quad_strip(node, mat, (xa, y0, -za), (xb, y0, -zb), (xb, y1, -zb), (xa, y1, -za))

    def cylinder(self, node: str, mat: str, base: tuple[float, float, float], radius: float,
                 height: float, sections: int = 10) -> None:
        import trimesh

        m = trimesh.creation.cylinder(radius=radius, height=height, sections=sections)
        m.apply_translation((0, 0, height / 2))
        m.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, (1, 0, 0)))
        m.apply_translation(base)
        m.unmerge_vertices()
        self.add(node, mat, np.asarray(m.vertices), np.asarray(m.faces))

    def blob(self, node: str, mat: str, centre: tuple[float, float, float], radius: float,
             squash: float = 1.0) -> None:
        import trimesh

        m = trimesh.creation.icosphere(subdivisions=1, radius=radius)
        m.apply_scale((1.0, squash, 1.0))
        m.apply_translation(centre)
        m.unmerge_vertices()
        self.add(node, mat, np.asarray(m.vertices), np.asarray(m.faces))

    # --- export ----------------------------------------------------------------

    def scene(self):
        import trimesh
        from trimesh.visual.material import PBRMaterial

        scene = trimesh.Scene()
        made: dict[str, PBRMaterial] = {}
        parents: set[str] = set()
        def _pbr(key: str) -> PBRMaterial:
            if key not in made:
                mat = self.p.m[key]
                # Colours are authored as sRGB; glTF factors are linear. Without
                # the conversion every finish renders washed out and pale.
                made[key] = PBRMaterial(
                    name=mat.name,
                    baseColorFactor=[*(_linear(c) for c in mat.rgb), mat.alpha],
                    metallicFactor=mat.metallic,
                    roughnessFactor=mat.roughness,
                    emissiveFactor=[_linear(c) for c in mat.emissive],
                    alphaMode="BLEND" if mat.alpha < 1 else "OPAQUE",
                    doubleSided=mat.alpha < 1,
                )
            return made[key]

        for (node, key), parts in sorted(self.buckets.items()):
            mat = self.p.m[key]
            pbr = _pbr(key)
            verts, faces, norms, offset = [], [], [], 0
            for v, f, n in parts:
                verts.append(v)
                faces.append(f + offset)
                norms.append(n)
                offset += len(v)
            mesh = trimesh.Trimesh(
                np.vstack(verts),
                np.vstack(faces),
                vertex_normals=np.vstack(norms),
                process=False,
            )
            mesh.visual = trimesh.visual.TextureVisuals(material=pbr)
            group = node.split("/")[0]
            if group not in parents:
                scene.graph.update(frame_to=group, frame_from=scene.graph.base_frame)
                parents.add(group)
            # glTF loaders strip "/" from names, so the path uses "__".
            # The material key last, so a click in the viewer knows which part it hit.
            label = f"{node}/{mat.name}/{key}".replace("/", "__")
            scene.add_geometry(mesh, node_name=label, geom_name=label,
                               parent_node_name=group)

        for pid, pv in self.pivots.items():
            group = pv["group"]
            if group not in parents:
                scene.graph.update(frame_to=group, frame_from=scene.graph.base_frame)
                parents.add(group)
            xf = np.eye(4, dtype=np.float64)
            xf[:3, 3] = pv["origin"]
            scene.graph.update(frame_to=pid, frame_from=group, matrix=xf)
            for key, parts in pv["buckets"].items():
                mat = self.p.m[key]
                pbr = _pbr(key)
                verts, faces, norms, offset = [], [], [], 0
                for v, f in parts:
                    verts.append(v)
                    faces.append(f + offset)
                    norms.append(_compute_normals(v, f))
                    offset += len(v)
                mesh = trimesh.Trimesh(
                    np.vstack(verts),
                    np.vstack(faces),
                    vertex_normals=np.vstack(norms),
                    process=False,
                )
                mesh.visual = trimesh.visual.TextureVisuals(material=pbr)
                label = f"{group}/{pid}/{mat.name}/{key}".replace("/", "__")
                scene.add_geometry(mesh, node_name=label, geom_name=label,
                                   parent_node_name=pid)
        return scene


# ---------------------------------------------------------------------------
# Plan helpers
# ---------------------------------------------------------------------------


def _footprint(level: Level):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    polys = [Polygon([(p.x, p.y) for p in r.polygon]).buffer(0) for r in level.rooms if len(r.polygon) >= 3]
    return unary_union(polys).buffer(0.12, join_style=2).buffer(-0.0, join_style=2) if polys else None


def _poly_pts(geom) -> list[Vec2]:
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "MultiPolygon":
        geom = max(geom.geoms, key=lambda g: g.area)
    return [Vec2(x, y) for x, y in list(geom.exterior.coords)[:-1]]


def _yaw(direction: Vec2) -> float:
    """Yaw that turns a box's +X axis onto a plan direction (plan Y is model -Z)."""
    return math.atan2(direction.y, direction.x)


def _room_floor_material(room: Room, palette: Palette | None = None) -> str:
    if palette is not None and palette.studio_active and room.id in palette.room_tags and not room.type.is_outdoor:
        return f"int_floor_{palette.room_tags[room.id]}"
    t = room.type
    if t in {RoomType.BATHROOM, RoomType.TOILET, RoomType.POWDER, RoomType.UTILITY}:
        return "f_tile"
    if t in {RoomType.MASTER_BEDROOM, RoomType.BEDROOM, RoomType.GUEST_BEDROOM, RoomType.CHILDREN_BEDROOM,
             RoomType.STUDY, RoomType.HOME_OFFICE}:
        return "f_wood"
    if t in {RoomType.BALCONY, RoomType.TERRACE, RoomType.VERANDAH, RoomType.COURTYARD, RoomType.GARAGE}:
        return "f_out"
    if t in {RoomType.KITCHEN, RoomType.STORE}:
        return "f_kota"
    return "f_stone"


_OPEN_TO_SKY = {RoomType.COURTYARD}
_RAILED = {RoomType.BALCONY, RoomType.TERRACE}


# ---------------------------------------------------------------------------
# The building
# ---------------------------------------------------------------------------


def _accent_walls(level: Level, *, all_habitable: bool = False) -> dict[str, str]:
    """One feature wall per habitable room: maps wall_id -> room_id."""
    picks: dict[str, str] = {}
    targets = (
        {RoomType.LIVING, RoomType.DRAWING, RoomType.FAMILY, RoomType.DINING,
         RoomType.MASTER_BEDROOM, RoomType.BEDROOM, RoomType.GUEST_BEDROOM,
         RoomType.CHILDREN_BEDROOM, RoomType.STUDY, RoomType.HOME_OFFICE, RoomType.PUJA}
        if all_habitable
        else {RoomType.LIVING, RoomType.MASTER_BEDROOM}
    )
    for room in level.rooms:
        if room.type not in targets:
            continue
        solid = [w for w in level.walls if room.id in w.rooms and not w.openings
                 and w.kind not in (WallKind.EXTERIOR, WallKind.PARAPET)]
        solid = solid or [w for w in level.walls if room.id in w.rooms and not w.openings]
        if solid:
            best = max(solid, key=lambda w: w.length)
            picks.setdefault(best.id, room.id)
    return picks


def _merged_walls(level: Level) -> list[Wall]:
    """The level's walls with collinear overlaps merged into one.

    A plan can carry two walls along the same line (a partition drawn over
    an interior wall). Built as they are, their faces coincide and flicker,
    and with a different paint on each the flicker is plain to see. Each run
    of overlapping collinear walls becomes one wall: the thickest, the most
    exterior kind, every room it bounds and every opening either carried.
    """
    rank = {WallKind.EXTERIOR: 0, WallKind.PARAPET: 1, WallKind.SHEAR: 2, WallKind.RETAINING: 3,
            WallKind.INTERIOR: 4, WallKind.PARTITION: 5}
    walls = [w for w in level.walls if w.length > 0.02]
    used = [False] * len(walls)
    out: list[Wall] = []
    for i, w in enumerate(walls):
        if used[i]:
            continue
        used[i] = True
        u = w.direction_vector.normalised()
        n = Vec2(-u.y, u.x)
        o = w.start
        group = [w]
        lo, hi = 0.0, w.length
        grew = True
        while grew:
            grew = False
            for j, v in enumerate(walls):
                if used[j]:
                    continue
                dv = v.direction_vector.normalised()
                if abs(dv.x * u.y - dv.y * u.x) > 0.03:
                    continue
                if abs((v.start - o).dot(n)) > 0.06 or abs((v.end - o).dot(n)) > 0.06:
                    continue
                a, b = sorted(((v.start - o).dot(u), (v.end - o).dot(u)))
                if b < lo + 0.05 or a > hi - 0.05:
                    continue
                used[j] = True
                group.append(v)
                lo, hi = min(lo, a), max(hi, b)
                grew = True
        if len(group) == 1:
            out.append(w)
            continue
        main = min(group, key=lambda g: (rank.get(g.kind, 9), -g.thickness))
        start, end = o + u * lo, o + u * hi
        length = hi - lo
        openings, centres = [], []
        for g in group:
            gu = g.direction_vector.normalised()
            for op in g.openings:
                c = ((g.start + gu * (op.position * g.length)) - start).dot(u)
                if any(abs(c - k) < 0.3 for k in centres):
                    continue
                centres.append(c)
                openings.append(op.model_copy(update={"position": min(1.0, max(0.0, c / length))}))
        rooms = list(dict.fromkeys(r for g in group for r in g.rooms))
        out.append(main.model_copy(update={
            "start": start, "end": end, "openings": openings, "rooms": rooms,
            "thickness": max(g.thickness for g in group),
        }))
    return out


def _garage_faces(level: Level, walls: list, road: Vec2 | None) -> dict[int, tuple[float, float, Room]]:
    """The street face of each car porch: (start, end) along that wall, by wall.
    The porch's outside wall that faces the road most, or its longest."""
    out: dict[int, tuple[float, float, Room]] = {}
    centre = level.envelope().centre
    for g in (r for r in level.rooms if r.type is RoomType.GARAGE and len(r.polygon) >= 3):
        best, score = None, -9.0
        for w in walls:
            if w.kind is not WallKind.EXTERIOR or g.id not in w.rooms:
                continue
            d = w.end - w.start
            if d.length < 1.5:
                continue
            u = d.normalised()
            ts = [(p - w.start).dot(u) for p in g.polygon]
            t0, t1 = max(0.0, min(ts)), min(d.length, max(ts))
            if t1 - t0 < 1.5:
                continue
            sc = (w.outward_normal(centre).dot(road) if road is not None else 0.0) + (t1 - t0) * 0.01
            if sc > score:
                best, score = (id(w), t0, t1), sc
        if best:
            out[best[0]] = (best[1], best[2], g)
    return out


def _car(b: Builder, node: str, g: Room, base: float, along: Vec2) -> None:
    """A car parked in the porch, nose to the street: its width runs along the
    street wall, its length into the porch."""
    c = g.centre
    yaw = _yaw(along)
    for dz, w, h, l, mat in ((0.42, 1.78, 0.62, 4.3, "car"), (0.98, 1.6, 0.5, 2.3, "car_glass"), (1.24, 1.5, 0.04, 2.1, "car")):
        b.box(node, mat, (c.x, base + dz, -c.y), (w, h, l), yaw)
    n = Vec2(-along.y, along.x)
    for s1 in (-1, 1):
        for s2 in (-1, 1):
            p = c + along * (s2 * 0.82) + n * (s1 * 1.35)
            b.box(node, "tyre", (p.x, base + 0.32, -p.y), (0.24, 0.62, 0.62), yaw)


def _walls(b: Builder, plan: FloorPlan, level: Level, base: float, node: str, road: Vec2 | None) -> None:
    by_id = {r.id: r for r in level.rooms}
    accents = _accent_walls(level, all_habitable=b.p.studio_active)
    centre = level.envelope().centre
    height = level.floor_to_floor - SLAB
    walls = _merged_walls(level)
    porches = _garage_faces(level, walls, road) if level.index == 0 else {}
    for wall in walls:
        d = wall.end - wall.start
        length = d.length
        if length < 0.02:
            continue
        unit = d.normalised()
        yaw = _yaw(unit)
        exterior = wall.kind in (WallKind.EXTERIOR, WallKind.PARAPET)
        bounded = [by_id[r] for r in wall.rooms if r in by_id]
        railed = exterior and bounded and all(r.type in _RAILED for r in bounded)
        out = wall.outward_normal(centre) if exterior else Vec2(0, 0)
        cladded = (exterior and level.index == 0 and road is not None and out.dot(road) > 0.7)
        mat = "clad" if cladded else ("plaster" if exterior else "wall_in")
        if exterior and getattr(b.p, "skins", None) and level.index in b.p.skins:
            mat = b.p.skins[level.index]
        t = wall.thickness
        # Which room lies on which face: + is the side the left normal points to.
        n = Vec2(-unit.y, unit.x)
        mid_w = wall.start + unit * (length / 2)
        sides: dict[int, Room | None] = {1: None, -1: None}
        for r in bounded:
            sgn = 1 if (r.centre - mid_w).dot(n) >= 0 else -1
            sides[sgn] = sides[sgn] or r
        if exterior:
            sgn_out = 1 if out.dot(n) >= 0 else -1
            sides[sgn_out] = None
        finishes = {
            sgn: ([(99.0, mat)] if exterior and sgn == (1 if out.dot(n) >= 0 else -1)
                  else b.p.side_finish(sides[sgn], accent=(wall.id in accents and (not b.p.studio_active or (sides[sgn] is not None and accents.get(wall.id) == sides[sgn].id)))))
            for sgn in (1, -1)
        }
        two_sided = b.p.scheme is not None or b.p.studio_active

        if railed:
            _railing(b, node, wall.start, wall.end, base, out)
            continue

        def piece(u0: float, u1: float, y0: float, y1: float, m: str = mat) -> None:
            if u1 - u0 < 0.01 or y1 - y0 < 0.01:
                return
            mid = wall.start + unit * ((u0 + u1) / 2)
            if not two_sided:
                b.box(node, m, (mid.x, base + (y0 + y1) / 2, -mid.y), (u1 - u0, y1 - y0, t), yaw)
                return
            # Two half-thickness leaves, each finished for the room it faces,
            # banded where a room needs it (tiles, a splashback).
            for sgn in (1, -1):
                c = mid + n * (sgn * t / 4)
                lo = y0
                for top, finish in finishes[sgn]:
                    hi = min(y1, top)
                    if hi - lo > 0.005:
                        b.box(node, finish, (c.x, base + (lo + hi) / 2, -c.y), (u1 - u0, hi - lo, t / 2), yaw)
                    lo = max(lo, hi)
                    if lo >= y1:
                        break

        cursor = 0.0
        porch = porches.get(id(wall))
        openings = sorted(wall.openings, key=lambda o: o.position)
        if porch:
            # The car porch's street face: open under a beam, or a rolling shutter.
            g0, g1, groom = porch
            openings = [o for o in openings if not (g0 - 0.1 <= o.position * length <= g1 + 0.1)]
            shut = getattr(b.p, "garage", "") == "closed"
            span = (g0 + 0.15, g1 - 0.15)
            opening_head = min(2.6, height - 0.3)
            done = False
            for o in openings + [None]:
                c = o.position * length if o else length + 1
                if not done and c > span[0]:
                    piece(cursor, span[0], 0.0, height)
                    piece(span[0], span[1], opening_head, height)
                    mid = wall.start + unit * ((span[0] + span[1]) / 2)
                    if shut:
                        w_ = span[1] - span[0]
                        b.box(node, "shutter", (mid.x, base + opening_head / 2, -mid.y), (w_, opening_head, 0.05), yaw)
                        for k in range(1, int(opening_head / 0.09)):
                            q = mid + out * 0.03
                            b.box(node, "shutter", (q.x, base + k * 0.09, -q.y), (w_, 0.012, 0.02), yaw)
                        hood = mid + out * 0.12
                        b.box(node, "shutter", (hood.x, base + opening_head + 0.12, -hood.y), (w_ + 0.1, 0.24, 0.24), yaw)
                    else:
                        _car(b, node, groom, base, unit)
                    cursor, done = span[1], True
                if o is None:
                    break
                left, right = max(0.0, c - o.width / 2), min(length, c + o.width / 2)
                if right <= left:
                    continue
                piece(cursor, left, 0.0, height)
                sill = 0.0 if o.kind.is_door else min(o.sill_height, height)
                head = min(o.head_height, height - 0.05)
                piece(left, right, 0.0, sill)
                piece(left, right, head, height)
                m_ = wall.start + unit * c
                if o.kind.is_door:
                    _door(b, node, o, m_, yaw, base, head, t, main=False)
                else:
                    _window(b, node, o, m_, yaw, base, sill, head, t, out)
                cursor = right
            piece(cursor, length, 0.0, height)
            continue
        for o in openings:
            c = o.position * length
            left, right = max(0.0, c - o.width / 2), min(length, c + o.width / 2)
            if right <= left:
                continue
            piece(cursor, left, 0.0, height)
            sill = 0.0 if o.kind.is_door else min(o.sill_height, height)
            head = min(o.head_height, height - 0.05)
            piece(left, right, 0.0, sill)
            piece(left, right, head, height)
            mid = wall.start + unit * c
            if o.kind.is_door:
                _door(b, node, o, mid, yaw, base, head, t, main=exterior and level.index == 0 and o.width >= 0.95)
                if exterior and level.index == 0 and o.width >= 0.95:
                    _entrance(b, plan, mid, out, o.width, base, head, yaw)
            else:
                _window(b, node, o, mid, yaw, base, sill, head, t, out if exterior else None)
            cursor = right
        piece(cursor, length, 0.0, height)


def _window(b: Builder, node: str, o: Opening, mid: Vec2, yaw: float, base: float,
            sill: float, head: float, t: float, out: Vec2 | None) -> None:
    w, h = o.width, head - sill
    if h <= 0.1:
        return
    fr = 0.055
    y0 = base + sill
    cx, cz = mid.x, -mid.y
    # Frame: two jambs, head and sill members, and a mullion on wide openings.
    off = lambda u: (cx + math.cos(yaw) * u, cz - math.sin(yaw) * u)  # noqa: E731
    for u in (-w / 2 + fr / 2, w / 2 - fr / 2):
        x, z = off(u)
        b.box(node, "frame", (x, y0 + h / 2, z), (fr, h, 0.09), yaw)
    for y in (y0 + fr / 2, y0 + h - fr / 2):
        b.box(node, "frame", (cx, y, cz), (w, fr, 0.09), yaw)
    if w > 1.3:
        n = 2 if w <= 2.4 else 3
        for k in range(1, n):
            x, z = off(-w / 2 + w * k / n)
            b.box(node, "frame", (x, y0 + h / 2, z), (fr * 0.8, h, 0.08), yaw)
    b.box(node, "glass", (cx, y0 + h / 2, cz), (w - fr, h - fr, 0.012), yaw)
    if out is not None:
        # Stone sill and a concrete sunshade, both projecting outward.
        sx, sz = cx + out.x * (t / 2 + 0.03), cz - out.y * (t / 2 + 0.03)
        b.box(node, "sill", (sx, y0 - 0.025, sz), (w + 0.12, 0.05, 0.12), yaw)
        shade = getattr(b.p, "shade", "") or "slim"
        if shade == "box":
            # A projecting box frame round the opening, in the accent.
            d = 0.38
            px, pz = cx + out.x * (t / 2 + d / 2), cz - out.y * (t / 2 + d / 2)
            b.box(node, "ex_accent", (px, y0 + h + 0.06, pz), (w + 0.24, 0.12, d), yaw)
            b.box(node, "ex_accent", (px, y0 - 0.06, pz), (w + 0.24, 0.12, d), yaw)
            for u in (-w / 2 - 0.06, w / 2 + 0.06):
                x, z = off(u)
                b.box(node, "ex_accent", (x + out.x * (t / 2 + d / 2), y0 + h / 2, z - out.y * (t / 2 + d / 2)), (0.12, h + 0.24, d), yaw)
        elif shade != "none":
            depth = 0.9 if shade == "deep" else CHAJJA_DEPTH
            hx, hz = cx + out.x * (t / 2 + depth / 2), cz - out.y * (t / 2 + depth / 2)
            b.box(node, "slab", (hx, base + head + 0.12, hz), (w + (0.6 if shade == "deep" else 0.3), 0.1 if shade == "deep" else 0.075, depth), yaw)
        if "fins" in (o.notes or "") and shade != "box":
            # A west window's vertical fins: the low afternoon sun a chajja lets under.
            d = 0.45
            for u in (-w / 2 - 0.1, w / 2 + 0.1):
                x, z = off(u)
                b.box(node, "slab", (x + out.x * (t / 2 + d / 2), y0 + h / 2 + 0.05, z - out.y * (t / 2 + d / 2)),
                      (0.08, h + 0.3, d), yaw)


def _door(b: Builder, node: str, o: Opening, mid: Vec2, yaw: float, base: float, head: float,
          t: float, *, main: bool) -> None:
    w = o.width
    fr = 0.06
    cx, cz = mid.x, -mid.y
    group = node.split("/")[0]
    off = lambda u: (cx + math.cos(yaw) * u, cz - math.sin(yaw) * u)  # noqa: E731
    for u in (-w / 2 + fr / 2, w / 2 - fr / 2):
        x, z = off(u)
        b.box(node, "frame", (x, base + head / 2, z), (fr, head, t + 0.02), yaw)
    b.box(node, "frame", (cx, base + head - fr / 2, cz), (w, fr, t + 0.02), yaw)
    # Open cased archway: jambs + header trim only, NO solid door leaf!
    if o.kind is OpeningKind.ARCH:
        return
    # Sliding glass door: two slim-framed glass leaves on offset tracks, NO swing leaf!
    if o.kind is OpeningKind.SLIDING_DOOR:
        leaf_h = head - fr
        panel_w = (w - 2 * fr) * 0.54
        for s, dz in ((-1, -0.025), (1, 0.025)):
            px, pz = off(s * (w - 2 * fr - panel_w) / 2)
            px += -math.sin(yaw) * dz
            pz += -math.cos(yaw) * dz
            b.box(node, "glass", (px, base + leaf_h / 2, pz), (panel_w - 0.06, leaf_h - 0.08, 0.015), yaw)
            b.box(node, "frame", (px, base + leaf_h - 0.025, pz), (panel_w, 0.05, 0.035), yaw)
            b.box(node, "frame", (px, base + 0.025, pz), (panel_w, 0.05, 0.035), yaw)
            for eu in (-panel_w / 2 + 0.025, panel_w / 2 - 0.025):
                ex = px + math.cos(yaw) * eu
                ez = pz - math.sin(yaw) * eu
                b.box(node, "frame", (ex, base + leaf_h / 2, ez), (0.05, leaf_h, 0.035), yaw)
        return
    leaf = "main_door" if main else "door"
    leaf_h = head - fr
    if main and w > 1.2:
        half_w = (w - 2 * fr) / 2 - 0.01
        for s in (-1, 1):
            hinge_x, hinge_z = off(s * (w / 2 - fr))
            pid = b.new_pivot(group, f"doorpivot_s{1 if s > 0 else -1}", (hinge_x, base, hinge_z))
            x, z = off(s * (w - 2 * fr) / 4)
            b.box_pivoted(pid, leaf, (x, base + leaf_h / 2, z), (half_w, leaf_h, 0.045), yaw)
            hx, hz = off(s * 0.06)
            b.box_pivoted(pid, "brass", (hx, base + 1.05, hz), (0.032, 0.56, 0.075), yaw)
    else:
        hinge_x, hinge_z = off(-(w / 2 - fr))
        pid = b.new_pivot(group, "doorpivot_s1", (hinge_x, base, hinge_z))
        b.box_pivoted(pid, leaf, (cx, base + leaf_h / 2, cz), (w - 2 * fr, leaf_h, 0.04), yaw)
        hx, hz = off((w - 2 * fr) / 2 - 0.08)
        b.box_pivoted(pid, "brass" if main else "metal", (hx, base + 1.0, hz), (0.12, 0.025, 0.075), yaw)


def _entrance(b: Builder, plan: FloorPlan, mid: Vec2, out: Vec2, width: float, base: float,
              head: float, yaw: float) -> None:
    """Steps down the plinth and a canopy over the main door."""
    steps = 3
    rise = PLINTH / steps
    for k in range(steps):
        depth = 0.32 * (k + 1)
        c = mid + out * (0.15 + depth / 2)
        b.box("site", "plinth", (c.x, rise * (steps - k) / 2, -c.y), (width + 1.2, rise * (steps - k), depth), yaw)
    kind = getattr(b.p, "canopy", "") or "slab"
    if kind == "none":
        return
    cdepth = 1.4
    c = mid + out * (cdepth / 2)
    y = base + head + 0.25
    if kind == "glass":
        # A glass canopy on two steel brackets.
        b.box("level_0/facade", "rail_glass", (c.x, y, -c.y), (width + 1.4, 0.03, cdepth), yaw)
        for s in (-1, 1):
            q = c + Vec2(math.cos(yaw), math.sin(yaw)) * (s * (width / 2 + 0.4))
            b.box("level_0/facade", "rail_metal", (q.x, y - 0.06, -q.y), (0.05, 0.1, cdepth), yaw)
        return
    if kind == "pergola":
        # Timber rafters on two posts: shade with the sky through it.
        along = Vec2(math.cos(yaw), math.sin(yaw))
        for k in range(int((width + 1.6) / 0.3) + 1):
            q = c + along * (-(width + 1.6) / 2 + k * 0.3)
            b.box("level_0/facade", "timber", (q.x, y, -q.y), (0.06, 0.16, cdepth + 0.3), yaw)
        for s in (-1, 1):
            q = mid + out * (cdepth - 0.1) + along * (s * (width / 2 + 0.6))
            b.box("level_0/facade", "timber", (q.x, PLINTH / 2 + y / 2 - 0.05, -q.y), (0.14, y - PLINTH / 2, 0.14), yaw)
        return
    b.box("level_0/facade", "slab", (c.x, y, -c.y), (width + 1.6, 0.12, cdepth), yaw)


def _railing(b: Builder, node: str, a: Vec2, c: Vec2, base: float, out: Vec2) -> None:
    d = c - a
    length = d.length
    yaw = _yaw(d.normalised())
    mid = (a + c) * 0.5
    kind = getattr(b.p, "railing", "") or "glass"
    if kind == "solid":
        # A solid parapet, plastered, with a coping.
        b.box(node, "plaster", (mid.x, base + 0.5, -mid.y), (length, 1.0, 0.14), yaw)
        b.box(node, "slab", (mid.x, base + 1.03, -mid.y), (length + 0.06, 0.06, 0.22), yaw)
        return
    if kind == "metal":
        # Square balusters at a child-safe spacing under a flat top rail.
        k = max(2, int(length / 0.12))
        for i in range(k + 1):
            p = a + d * (i / k)
            b.box(node, "rail_metal", (p.x, base + 0.52, -p.y), (0.022, 0.92, 0.022), yaw)
    else:
        b.box(node, "rail_glass", (mid.x, base + 0.5, -mid.y), (length, 0.95, 0.015), yaw)
    b.box(node, "rail_metal", (mid.x, base + 1.0, -mid.y), (length, 0.05, 0.06), yaw)
    b.box(node, "slab", (mid.x, base + 0.05, -mid.y), (length, 0.1, 0.18), yaw)
    n = max(2, int(length / 1.2) + 1)
    for k in range(n):
        p = a + d * (k / (n - 1))
        b.box(node, "rail_metal", (p.x, base + 0.5, -p.y), (0.04, 1.0, 0.04), yaw)


def _stair(b: Builder, room: Room, base: float, rise: float, node: str) -> None:
    """A dog-leg: two flights along the long side, a landing at the far end."""
    box = room.bbox
    along_x = box.width >= box.height
    long_len = box.width if along_x else box.height
    short = box.height if along_x else box.width
    risers = max(10, round(rise / 0.17))
    per_flight = risers // 2
    riser = rise / risers
    landing = min(1.2, short / 2)
    going = max(0.22, (long_len - landing - 0.1) / max(per_flight, 1))
    half = short / 2

    def put(u: float, v: float, du: float, dv: float, y0: float, y1: float) -> None:
        # u along the long side from its start, v across.
        if along_x:
            x, z = box.min_x + u + du / 2, box.min_y + v + dv / 2
            b.box(node, "slab", (x, base + (y0 + y1) / 2, -z), (du, y1 - y0, dv))
        else:
            x, z = box.min_x + v + dv / 2, box.min_y + u + du / 2
            b.box(node, "slab", (x, base + (y0 + y1) / 2, -z), (dv, y1 - y0, du))

    for k in range(per_flight):
        top = (k + 1) * riser
        put(k * going, 0.0, going, half - 0.05, max(0.0, top - 0.18), top)
    land_y = per_flight * riser
    put(long_len - landing, 0.0, landing, short, land_y - 0.18, land_y)
    for k in range(risers - per_flight):
        top = land_y + (k + 1) * riser
        u = long_len - landing - (k + 1) * going
        put(u, half + 0.05, going, half - 0.05, top - 0.18, top)
    # Handrails along the inner edge of both flights.
    for v, y0, y1 in ((half - 0.07, 0.9, 0.9 + land_y), (half + 0.07, 0.9 + land_y, 0.9 + rise)):
        u0, u1 = 0.0, long_len - landing
        length = math.hypot(u1 - u0, y1 - y0)
        ang = math.atan2(y1 - y0, u1 - u0)
        if along_x:
            cx, cz = box.min_x + (u0 + u1) / 2, box.min_y + v
            yaw = 0.0
        else:
            cx, cz = box.min_x + v, box.min_y + (u0 + u1) / 2
            yaw = math.pi / 2
        import trimesh

        m = trimesh.creation.box(extents=(length, 0.05, 0.05))
        m.apply_transform(trimesh.transformations.rotation_matrix(ang if along_x else -ang, (0, 0, 1)))
        m.apply_transform(trimesh.transformations.rotation_matrix(yaw, (0, 1, 0)))
        m.apply_translation((cx, base + (y0 + y1) / 2, -cz))
        m.unmerge_vertices()
        b.add(node, "rail_metal", np.asarray(m.vertices), np.asarray(m.faces))


def _hip_roof(b: Builder, env: BoundingBox, y: float) -> None:
    x0, x1 = env.min_x - EAVE, env.max_x + EAVE
    z0, z1 = env.min_y - EAVE, env.max_y + EAVE
    w, d = x1 - x0, z1 - z0
    rise = min(w, d) / 2 * math.tan(ROOF_PITCH)
    top = y + rise
    if w >= d:
        r0, r1 = (x0 + d / 2, (z0 + z1) / 2), (x1 - d / 2, (z0 + z1) / 2)
        P = lambda x, z, h: (x, h, -z)  # noqa: E731
        A, B, C, D = P(x0, z0, y), P(x1, z0, y), P(x1, z1, y), P(x0, z1, y)
        R0, R1 = P(r0[0], r0[1], top), P(r1[0], r1[1], top)
        b.quad_strip("roof", "roof_tile", A, B, R1, R0)
        b.quad_strip("roof", "roof_tile", C, D, R0, R1)
        b.tri("roof", "roof_tile", B, C, R1)
        b.tri("roof", "roof_tile", D, A, R0)
    else:
        r0, r1 = ((x0 + x1) / 2, z0 + w / 2), ((x0 + x1) / 2, z1 - w / 2)
        P = lambda x, z, h: (x, h, -z)  # noqa: E731
        A, B, C, D = P(x0, z0, y), P(x1, z0, y), P(x1, z1, y), P(x0, z1, y)
        R0, R1 = P(r0[0], r0[1], top), P(r1[0], r1[1], top)
        b.quad_strip("roof", "roof_tile", B, C, R1, R0)
        b.quad_strip("roof", "roof_tile", D, A, R0, R1)
        b.tri("roof", "roof_tile", A, B, R0)
        b.tri("roof", "roof_tile", C, D, R1)
    # A fascia band along the eaves.
    for (xa, za), (xb, zb) in (((x0, z0), (x1, z0)), ((x1, z0), (x1, z1)), ((x1, z1), (x0, z1)), ((x0, z1), (x0, z0))):
        mid = ((xa + xb) / 2, (za + zb) / 2)
        length = math.hypot(xb - xa, zb - za)
        yaw = math.atan2(zb - za, xb - xa)
        b.box("roof", "timber", (mid[0], y - 0.06, -mid[1]), (length, 0.14, 0.05), yaw)


def _flat_roof_extras(b: Builder, top: Level, y: float) -> None:
    """The stair head-room and water tank, on a roof without a parapet."""
    stair = next((r for r in top.rooms if r.type is RoomType.STAIRCASE), None)
    if stair is not None:
        bb = stair.bbox
        b.box("roof", "plaster", (bb.centre.x, y + 0.18 + 1.3, -bb.centre.y), (bb.width, 2.6, bb.height))
        b.box("roof", "slab", (bb.centre.x, y + 0.18 + 2.66, -bb.centre.y), (bb.width + 0.3, 0.12, bb.height + 0.3))


def _flat_roof(b: Builder, plan: FloorPlan, top: Level, y: float, footprint, palette: Palette) -> None:
    pts = _poly_pts(footprint)
    if not pts:
        return
    b.slab("roof", "roof_flat", pts, y - SLAB, y)
    ring = pts + pts[:1]
    for a, c in zip(ring, ring[1:]):
        d = c - a
        if d.length < 0.05:
            continue
        mid = (a + c) * 0.5
        yaw = _yaw(d.normalised())
        _parapet(b, palette.parapet, a, c, mid, d, yaw, y)
    # Stair head-room and a water tank over it.
    stair = next((r for r in top.rooms if r.type is RoomType.STAIRCASE), None)
    if stair is not None:
        bb = stair.bbox
        b.box("roof", "plaster", (bb.centre.x, y + 1.3, -bb.centre.y), (bb.width, 2.6, bb.height))
        b.box("roof", "slab", (bb.centre.x, y + 2.66, -bb.centre.y), (bb.width + 0.3, 0.12, bb.height + 0.3))
        b.cylinder("roof", "water", (bb.centre.x, y + 2.72, -bb.centre.y), 0.65, 1.1, 16)
    if palette.deck == "garden":
        _roof_garden(b, top, footprint, y)
    if palette.pergola:
        env = top.envelope()
        # Timber slats over the half of the terrace away from the stair head-room.
        x0, x1 = env.min_x + 0.4, env.min_x + env.width * 0.45
        for k in range(int((x1 - x0) / 0.35) + 1):
            x = x0 + k * 0.35
            b.box("roof", "timber", (x, y + 2.6, -env.centre.y), (0.08, 0.16, env.height - 0.8))
        for z in (env.min_y + 0.4, env.max_y - 0.4):
            for x in (x0, x1):
                b.box("roof", "timber", (x, y + 1.3, -z), (0.15, 2.6, 0.15))


def _parapet(b: Builder, kind: str, a: Vec2, c: Vec2, mid: Vec2, d: Vec2, yaw: float, y: float) -> None:
    """One run of the parapet, the crown of a flat-roofed house: plain, a glass
    strip over a low wall, grooved bands, a CNC-cut screen, or stepped like a haveli's."""
    L = d.length
    if kind == "glass":
        b.box("roof", "plaster", (mid.x, y + 0.25, -mid.y), (L + 0.12, 0.5, 0.14), yaw)
        b.box("roof", "rail_glass", (mid.x, y + 0.82, -mid.y), (L, 0.62, 0.02), yaw)
        b.box("roof", "rail_metal", (mid.x, y + 1.15, -mid.y), (L + 0.1, 0.04, 0.06), yaw)
        return
    if kind == "screen":
        b.box("roof", "plaster", (mid.x, y + 0.12, -mid.y), (L + 0.12, 0.24, 0.12), yaw)
        u = d.normalised()
        k = max(2, int(L / 0.16))
        for i in range(k):
            p = a + u * ((i + 0.5) * L / k)
            b.box("roof", "slab", (p.x, y + 0.62, -p.y), (0.06, 0.76, 0.1), yaw)
        b.box("roof", "slab", (mid.x, y + PARAPET + 0.03, -mid.y), (L + 0.2, 0.06, 0.2), yaw)
        return
    b.box("roof", "plaster", (mid.x, y + PARAPET / 2, -mid.y), (L + 0.12, PARAPET, 0.12), yaw)
    b.box("roof", "slab", (mid.x, y + PARAPET + 0.03, -mid.y), (L + 0.2, 0.06, 0.2), yaw)
    if kind == "grooved":
        for gy in (y + 0.35, y + 0.65):
            b.box("roof", "frame", (mid.x, gy, -mid.y), (L + 0.13, 0.03, 0.125), yaw)
    elif kind == "stepped":
        u = d.normalised()
        k = max(1, int(L / 0.9))
        for i in range(k):
            p = a + u * ((i + 0.5) * L / k)
            b.box("roof", "plaster", (p.x, y + PARAPET + 0.25, -p.y), (0.45, 0.44, 0.16), yaw)
            b.box("roof", "slab", (p.x, y + PARAPET + 0.49, -p.y), (0.52, 0.05, 0.22), yaw)


def _roof_garden(b: Builder, top: Level, footprint, y: float) -> None:
    """A planted terrace: a lawn bed over most of the roof, planters round it."""
    from shapely.geometry import box as sbox

    bed = footprint.buffer(-1.0)
    stair = next((r for r in top.rooms if r.type is RoomType.STAIRCASE), None)
    if stair is not None:
        bb = stair.bbox
        bed = bed.difference(sbox(bb.min_x - 0.8, bb.min_y - 0.8, bb.max_x + 0.8, bb.max_y + 0.8))
    for g in getattr(bed, "geoms", [bed]):
        if g.is_empty or g.geom_type != "Polygon" or g.area < 2.0:
            continue
        b.slab("roof", "roof_lawn", [Vec2(px, py) for px, py in list(g.exterior.coords)[:-1]], y, y + 0.12)
        ring_ = g.exterior
        k = max(2, int(ring_.length / 1.6))
        for i in range(k):
            q = ring_.interpolate(i / k, normalized=True)
            b.box("roof", "ex_concrete", (q.x, y + 0.25, -q.y), (0.5, 0.5, 0.5))
            b.blob("roof", "leaf" if i % 2 else "leaf2", (q.x, y + 0.7, -q.y), 0.38, 0.85)


def _yard(b: Builder, kind: str, c: Vec2, r: float) -> None:
    """One garden feature centred at c within radius r."""
    def ring(radius: float, n: int = 16) -> list[Vec2]:
        return [Vec2(c.x + radius * math.cos(2 * math.pi * i / n), c.y + radius * math.sin(2 * math.pi * i / n)) for i in range(n)]

    if kind == "tulsi":
        # The Vrindavan: a stepped plinth with the tulsi growing from its top.
        b.box("site", "sill", (c.x, 0.15, -c.y), (1.0, 0.3, 1.0))
        b.box("site", "plaster", (c.x, 0.55, -c.y), (0.7, 0.5, 0.7))
        b.box("site", "ex_accent", (c.x, 0.82, -c.y), (0.8, 0.06, 0.8))
        b.blob("site", "leaf", (c.x, 1.05, -c.y), 0.28, 0.9)
    elif kind == "jhoola":
        # A swing on a timber frame over a stone pad.
        b.slab("site", "paving", ring(r * 0.9, 12), 0.0, 0.04)
        for s in (-1, 1):
            b.box("site", "timber", (c.x + s * 1.1, 1.2, -c.y), (0.14, 2.4, 0.14))
        b.box("site", "timber", (c.x, 2.4, -c.y), (2.5, 0.16, 0.16))
        for s in (-1, 1):
            b.box("site", "rail_metal", (c.x + s * 0.55, 1.6, -c.y), (0.02, 1.6, 0.02))
        b.box("site", "timber", (c.x, 0.8, -c.y), (1.3, 0.06, 0.5))
    elif kind == "waterwall":
        # A stone wall with a sheet of water down its face into a basin.
        b.box("site", "clad", (c.x, 0.9, -c.y), (2.2, 1.8, 0.3))
        b.box("site", "pool_water", (c.x, 0.95, -(c.y - 0.17)), (1.6, 1.4, 0.02))
        b.slab("site", "sill", [Vec2(c.x - 1.15, c.y - 0.2), Vec2(c.x + 1.15, c.y - 0.2), Vec2(c.x + 1.15, c.y - 0.9), Vec2(c.x - 1.15, c.y - 0.9)], 0.0, 0.25)
        b.slab("site", "pool_water", [Vec2(c.x - 1.0, c.y - 0.3), Vec2(c.x + 1.0, c.y - 0.3), Vec2(c.x + 1.0, c.y - 0.8), Vec2(c.x - 1.0, c.y - 0.8)], 0.253, 0.27)
    elif kind == "koipond":
        # A round pond in a ring of boulders, stepping stones across it.
        # A dark tiled bed and the water over it, each clear of the other and of the lawn.
        b.slab("site", "pool_tile", ring(r * 0.85, 20), 0.004, 0.03)
        b.slab("site", "pool_water", ring(r * 0.84, 20), 0.033, 0.07)
        for p in ring(r * 0.92, 12):
            b.blob("site", "boulder", (p.x, 0.05, -p.y), 0.22, 0.6)
        for k in (-0.5, 0.0, 0.5):
            b.cylinder("site", "paving", (c.x + k * r, 0.0, -(c.y + 0.1 * k)), 0.22, 0.06, 10)
        b.blob("site", "leaf2", (c.x + r * 0.6, 0.2, -(c.y + r * 0.5)), 0.3, 0.8)
    elif kind == "gazebo":
        # An octagonal pavilion: eight posts and a tiled pyramid roof.
        b.slab("site", "paving", ring(1.7, 8), 0.0, 0.12)
        posts = ring(1.5, 8)
        for p in posts:
            b.box("site", "timber", (p.x, 1.25, -p.y), (0.12, 2.3, 0.12))
        top = (c.x, 3.3, -c.y)
        eaves = ring(1.9, 8)
        for a, d in zip(eaves, eaves[1:] + eaves[:1]):
            b.tri("site", "roof_tile", (a.x, 2.4, -a.y), (d.x, 2.4, -d.y), top)
    elif kind == "rockgarden":
        # A gravel bed with boulders and low planting, raked smooth.
        b.slab("site", "yard_gravel", ring(r, 14), 0.0, 0.04)
        for k, p in enumerate(ring(r * 0.55, 5)):
            b.blob("site", "boulder", (p.x, 0.12, -p.y), 0.22 + 0.08 * (k % 3), 0.65)
        b.blob("site", "leaf", (c.x, 0.2, -c.y), 0.3, 0.7)
    elif kind == "fountain":
        # A tiered stone fountain in a round basin: a coping of stone blocks, water inside, a bowl on a stem.
        R = r * 0.85
        b.slab("site", "pool_tile", ring(R - 0.08, 20), 0.004, 0.06)
        b.slab("site", "pool_water", ring(R - 0.1, 20), 0.063, 0.3)
        n = 16
        for i in range(n):
            a = 2 * math.pi * i / n
            q = Vec2(c.x + R * math.cos(a), c.y + R * math.sin(a))
            b.box("site", "sill", (q.x, 0.2, -q.y), (2 * math.pi * R / n + 0.04, 0.4, 0.2), a + math.pi / 2)
        b.cylinder("site", "sill", (c.x, 0.0, -c.y), 0.16, 1.05, 12)
        b.cylinder("site", "sill", (c.x, 1.0, -c.y), 0.5, 0.14, 16)
        b.cylinder("site", "pool_water", (c.x, 1.12, -c.y), 0.44, 0.035, 16)
        b.cylinder("site", "sill", (c.x, 1.14, -c.y), 0.07, 0.35, 8)
        b.cylinder("site", "pool_water", (c.x, 1.48, -c.y), 0.035, 0.18, 6)
    elif kind == "firepit":
        # A ring of stone round the embers on a paved circle, four timber chairs drawn up to it.
        b.slab("site", "paving", ring(r * 0.95, 16), 0.0, 0.05)
        for i in range(10):
            a = 2 * math.pi * i / 10
            q = Vec2(c.x + 0.55 * math.cos(a), c.y + 0.55 * math.sin(a))
            b.box("site", "clad", (q.x, 0.2, -q.y), (0.38, 0.32, 0.2), a + math.pi / 2)
        b.blob("site", "fire", (c.x, 0.22, -c.y), 0.26, 0.55)
        for i in range(4):
            a = math.pi / 4 + i * math.pi / 2
            q = Vec2(c.x + 1.3 * math.cos(a), c.y + 1.3 * math.sin(a))
            bk = Vec2(c.x + 1.58 * math.cos(a), c.y + 1.58 * math.sin(a))
            b.box("site", "timber", (q.x, 0.38, -q.y), (0.62, 0.07, 0.6), a + math.pi / 2)
            b.box("site", "timber", (q.x, 0.19, -q.y), (0.5, 0.36, 0.45), a + math.pi / 2)
            b.box("site", "timber", (bk.x, 0.68, -bk.y), (0.62, 0.6, 0.07), a + math.pi / 2)
    elif kind == "lounge":
        # A raised timber deck on the lawn: two loungers, a side table and a square parasol.
        b.box("site", "timber", (c.x, 0.08, -c.y), (3.2, 0.16, 2.3), 0.0)
        for s in (-1, 1):
            p = Vec2(c.x + s * 0.75, c.y - 0.15)
            b.box("site", "timber", (p.x, 0.28, -p.y), (0.6, 0.22, 1.7))
            b.box("site", "linen", (p.x, 0.43, -p.y), (0.58, 0.08, 1.65))
        b.box("site", "timber", (c.x, 0.4, -(c.y - 0.6)), (0.45, 0.45, 0.45))
        b.cylinder("site", "rail_metal", (c.x, 0.16, -(c.y + 0.7)), 0.03, 2.2, 6)
        b.box("site", "linen", (c.x, 2.36, -(c.y + 0.7)), (2.4, 0.06, 2.4))
    elif kind == "flowerbeds":
        # Three round beds of mixed flowers in dark soil, each with a little green at its heart.
        cols = ("flower_pink", "flower_yellow", "flower_white")
        for k in range(3):
            a = 2 * math.pi * k / 3 + 0.4
            q = Vec2(c.x + r * 0.5 * math.cos(a), c.y + r * 0.5 * math.sin(a))
            bed = [Vec2(q.x + 0.62 * math.cos(2 * math.pi * i / 14), q.y + 0.62 * math.sin(2 * math.pi * i / 14)) for i in range(14)]
            b.slab("site", "soil", bed, 0.0, 0.07)
            b.blob("site", "leaf2", (q.x, 0.2, -q.y), 0.26, 0.7)
            for i in range(7):
                t = 2 * math.pi * i / 7 + k
                f = Vec2(q.x + 0.38 * math.cos(t), q.y + 0.38 * math.sin(t))
                b.blob("site", cols[(i + k) % 3], (f.x, 0.17, -f.y), 0.12, 0.8)
    elif kind == "sitout":
        # A stone pad under a shade tree with two benches.
        b.slab("site", "paving", ring(r * 0.9, 12), 0.0, 0.05)
        for s in (-1, 1):
            b.box("site", "timber", (c.x + s * 0.9, 0.42, -c.y), (0.45, 0.08, 1.4))
            b.box("site", "plinth", (c.x + s * 0.9, 0.2, -c.y), (0.35, 0.4, 1.1))
        b.cylinder("site", "trunk", (c.x, 0.0, -(c.y + r * 0.6)), 0.12, 2.4, 8)
        b.blob("site", "leaf", (c.x, 3.0, -(c.y + r * 0.6)), 1.3, 0.85)


def _lawn_life(b: Builder, plot, footprint, gate_c: Vec2, pool, yard, lawn_zone=None) -> None:
    """What makes a lawn a garden: low lamps lining the drive (they glow at
    night), and a stepping-stone path from the drive across the grass to the
    garden's feature - each kept off the house, the pool and the plot's edge."""
    from shapely.geometry import LineString, Point

    from aip.engines.experience.landscape import DRIVE_HALF, drive_line

    keep_off = footprint.buffer(0.5)
    if pool is not None:
        keep_off = keep_off.union(pool.buffer(1.0))
    inside = plot.buffer(-0.45)
    line = drive_line(footprint, gate_c)
    # Lamps about every 2.4 m down both sides of the drive, spaced evenly over however long it is.
    n = max(1, int(line.length / 2.4))
    d = Vec2(line.coords[-1][0] - line.coords[0][0], line.coords[-1][1] - line.coords[0][1]).normalised()
    side = Vec2(-d.y, d.x)
    for i in range(n):
        q = line.interpolate((i + 0.5) * line.length / n)
        for s_ in (-1, 1):
            p = Vec2(q.x + side.x * s_ * (DRIVE_HALF + 0.35), q.y + side.y * s_ * (DRIVE_HALF + 0.35))
            if not inside.contains(Point(p.x, p.y)) or keep_off.contains(Point(p.x, p.y)):
                continue
            b.cylinder("site", "rail_metal", (p.x, 0.0, -p.y), 0.05, 0.62, 8)
            b.box("site", "light", (p.x, 0.68, -p.y), (0.13, 0.12, 0.13))
    # Stepping stones across the grass to the garden's feature (never orphaned dots on bare paving).
    if yard is None or lawn_zone is None or lawn_zone.is_empty:
        return
    c, r = yard
    drive = line.buffer(DRIVE_HALF)
    start = drive.exterior.interpolate(drive.exterior.project(Point(c.x, c.y)))
    path = LineString([(start.x, start.y), (c.x, c.y)])
    stop = path.length - r - 0.2
    k = 0.45
    while k < stop:
        q = path.interpolate(k)
        if inside.contains(q) and lawn_zone.contains(q) and not keep_off.contains(q) and not drive.contains(q):
            b.cylinder("site", "paving", (q.x, 0.0, -q.y), 0.26, 0.05, 10)
        k += 0.72


def _pool(b: Builder, rect) -> None:
    """A pool set into a stone deck a step above the lawn: the tank tiled,
    the water a hand's width below a stone coping, two loungers on the deck."""
    from aip.engines.experience.landscape import POOL_DECK

    DECK, WATER, COPE = 0.30, 0.20, 0.30       # deck top, water level, coping width
    x0, y0, x1, y1 = rect.bounds
    d = POOL_DECK

    def frame(mat: str, out: float, z0: float, z1: float, inset: float = 0.0) -> None:
        # Four boxes round the tank, so the tank itself stays open.
        a0, b0, a1, b1 = x0 + inset, y0 + inset, x1 - inset, y1 - inset
        for (u0, v0, u1, v1) in ((a0 - out, b0 - out, a1 + out, b0), (a0 - out, b1, a1 + out, b1 + out),
                                 (a0 - out, b0, a0, b1), (a1, b0, a1 + out, b1)):
            if u1 - u0 > 0.01 and v1 - v0 > 0.01:
                b.box("site", mat, ((u0 + u1) / 2, (z0 + z1) / 2, -(v0 + v1) / 2), (u1 - u0, z1 - z0, v1 - v0))

    frame("paving", d, 0.0, DECK)                       # the deck
    frame("sill", COPE, DECK - 0.03, DECK + 0.05)       # the coping, proud of the deck
    frame("pool_tile", 0.06, 0.0, DECK - 0.03, inset=0.06)   # the tank's tiled walls
    b.box("site", "pool_tile", ((x0 + x1) / 2, 0.01, -(y0 + y1) / 2), (x1 - x0, 0.02, y1 - y0))
    # The water clear of the tiles by a few millimetres, so no face is shared.
    b.box("site", "pool_water", ((x0 + x1) / 2, (0.026 + WATER) / 2, -(y0 + y1) / 2),
          (x1 - x0 - 0.13, WATER - 0.026, y1 - y0 - 0.13))
    # Two sculpted Blender teak & linen sun loungers on the deck, facing the pool water.
    from aip.engines.experience.blender_assets import stamp_asset

    along_x = (x1 - x0) >= (y1 - y0)
    mid = (COPE + d) / 2
    for k in (0.3, 0.62):
        if along_x:
            p = Vec2(x0 + (x1 - x0) * k, y1 + mid)
            if not stamp_asset(b, "site", "sun_lounger", (p.x, DECK, -p.y), (0.68, 0.72, 1.85), math.pi):
                b.box("site", "timber", (p.x, DECK + 0.1, -p.y), (0.45, 0.2, 1.5))
                b.box("site", "linen", (p.x, DECK + 0.235, -p.y), (0.55, 0.07, 1.75))
        else:
            p = Vec2(x1 + mid, y0 + (y1 - y0) * k)
            if not stamp_asset(b, "site", "sun_lounger", (p.x, DECK, -p.y), (0.68, 0.72, 1.85), math.pi / 2):
                b.box("site", "timber", (p.x, DECK + 0.1, -p.y), (1.5, 0.2, 0.45))
                b.box("site", "linen", (p.x, DECK + 0.235, -p.y), (1.75, 0.07, 0.55))


def _boundary(b: Builder, kind: str, a: Vec2, c: Vec2, mid: Vec2, length: float, yaw: float) -> None:
    """One run of the boundary: a full wall (plaster, stone, brick), a low
    wall under a sculpted Blender hedge, or a low wall under a metal grille."""
    if kind == "hedge":
        from aip.engines.experience.blender_assets import stamp_asset

        b.box("site", "compound", (mid.x, 0.3, -mid.y), (length, 0.6, 0.22), yaw)
        b.box("site", "slab", (mid.x, 0.62, -mid.y), (length + 0.05, 0.05, 0.28), yaw)
        k = max(1, int(round(length / 1.45)))
        seg_w = length / k
        for i in range(k):
            p = a + (c - a) * ((i + 0.5) / k)
            if not stamp_asset(b, "site", "hedge_unit", (p.x, 0.64, -p.y), (seg_w * 1.03, 0.76, 0.42), yaw):
                b.blob("site", "leaf" if i % 2 else "leaf2", (p.x, 1.05, -p.y), 0.42, 0.95)
        return
    if kind == "grille":
        b.box("site", "compound", (mid.x, 0.35, -mid.y), (length, 0.7, 0.22), yaw)
        b.box("site", "slab", (mid.x, 0.72, -mid.y), (length + 0.05, 0.05, 0.28), yaw)
        b.box("site", "rail_metal", (mid.x, 1.62, -mid.y), (length, 0.05, 0.06), yaw)
        k = max(2, int(length / 0.14))
        for i in range(k + 1):
            p = a + (c - a) * (i / k)
            b.box("site", "rail_metal", (p.x, 1.18, -p.y), (0.025, 0.9, 0.025), yaw)
        return
    b.box("site", "compound", (mid.x, 0.75, -mid.y), (length, 1.5, 0.2), yaw)
    b.box("site", "slab", (mid.x, 1.53, -mid.y), (length + 0.05, 0.06, 0.28), yaw)


def _gate(b: Builder, kind: str, seg, at: Vec2) -> None:
    """A gate across the opening in the boundary: steel bars or timber boards."""
    from shapely.geometry import Point

    if kind not in ("sliding", "timber"):
        return
    (xa, ya), (xb, yb) = seg.coords[0], seg.coords[-1]
    d = Vec2(xb - xa, yb - ya).normalised()
    t = seg.project(Point(at.x, at.y))
    c = Vec2(xa, ya) + d * t
    yaw = math.atan2(d.y, d.x)
    w = 3.6
    # Mount both gate leaves on individual swing/pivot hinges so the front entrance
    # gate opens smoothly as you walk or drive up the street!
    half_g = w * 0.49
    for s in (-1, 1):
        hinge = c + d * (s * (w / 2))
        leaf_c = c + d * (s * (w / 4))
        pid = b.new_pivot("site", f"gatepivot_s{1 if s > 0 else -1}", (hinge.x, 0.0, -hinge.y))
        if kind == "timber":
            b.box_pivoted(pid, "gate", (leaf_c.x, 0.85, -leaf_c.y), (half_g, 1.5, 0.06), yaw)
            for k in range(1, 6):
                b.box_pivoted(pid, "gate_steel", (leaf_c.x, 0.1 + k * 0.28, -leaf_c.y), (half_g, 0.02, 0.08), yaw)
        else:
            b.box_pivoted(pid, "gate_steel", (leaf_c.x, 1.55, -leaf_c.y), (half_g, 0.06, 0.06), yaw)
            b.box_pivoted(pid, "gate_steel", (leaf_c.x, 0.15, -leaf_c.y), (half_g, 0.06, 0.06), yaw)
            bars = max(4, int(half_g / 0.12))
            for k in range(bars + 1):
                q = hinge - d * (s * (0.04 + k * (half_g - 0.08) / bars))
                b.box_pivoted(pid, "gate_steel", (q.x, 0.85, -q.y), (0.025, 1.4, 0.025), yaw)
    for s in (-1, 1):
        q = c + d * (s * (w / 2 + 0.12))
        b.box("site", "compound", (q.x, 0.85, -q.y), (0.3, 1.7, 0.3), yaw)


def _solar(b: Builder, top: Level, footprint, y: float) -> None:
    """Rows of panels over the roof, tilted to the sun, clear of the stair head-room."""
    from shapely.geometry import box as sbox

    if footprint is None or footprint.is_empty:
        return
    free = footprint.buffer(-0.9)
    stair = next((r for r in top.rooms if r.type is RoomType.STAIRCASE), None)
    if stair is not None:
        bb = stair.bbox
        free = free.difference(sbox(bb.min_x - 0.4, bb.min_y - 0.4, bb.max_x + 0.4, bb.max_y + 0.4))
    if free.is_empty:
        return
    x0, y0, x1, y1 = free.bounds
    pw, pd, rise = 1.0, 1.7, 0.42          # a panel, landscape across, and its tilt
    yy = y0
    while yy + pd * 0.95 <= y1:
        xx = x0
        while xx + pw <= x1:
            if free.contains(sbox(xx, yy, xx + pw, yy + pd * 0.95)):
                lo, hi = y + 0.25, y + 0.25 + rise
                a, bq, c, d = (xx, lo, -yy), (xx + pw, lo, -yy), (xx + pw, hi, -(yy + pd * 0.95)), (xx, hi, -(yy + pd * 0.95))
                b.quad_strip("roof", "solar", a, bq, c, d)
                b.box("roof", "solar_frame", (xx + pw / 2, lo - 0.02, -yy), (pw, 0.04, 0.04))
                for px in (xx + 0.1, xx + pw - 0.1):
                    b.box("roof", "solar_frame", (px, y + 0.12 + rise / 2, -(yy + pd * 0.9)), (0.04, rise + 0.2, 0.04))
            xx += pw + 0.05
        yy += pd + 0.6


def _site(b: Builder, plan: FloorPlan, footprint, road: Vec2 | None) -> None:
    from shapely.geometry import LineString, Point, Polygon

    if not plan.site.boundary:
        return
    plot = Polygon([(p.x, p.y) for p in plan.site.boundary]).buffer(0)
    from aip.engines.experience.landscape import ground_cover, simple_parts

    cover = ground_cover(plan)
    garden_mode = getattr(b.p, "garden", "") or ""
    # Always lay the base plinth beneath the plot in warm architectural sandstone so
    # selecting 0%, 5%, 10%, 25%, or 50% lawn draws the exact proportional lawn zone.
    b.slab("site", "terrace", [Vec2(x, y) for x, y in list(plot.exterior.coords)[:-1]], -0.12, 0.0)
    # Plinth under the building.
    if footprint is not None:
        b.slab("site", "plinth", _poly_pts(footprint.buffer(0.15, join_style=2)), 0.0, PLINTH)

    # Compound wall with a gate aligned cleanly with the main entrance door.
    from aip.engines.experience.landscape import _gate as _landscape_gate

    ring = list(plot.exterior.coords)
    gate_c = None
    if road is not None:
        gpt = _landscape_gate(plan, plot)
        if gpt is not None:
            gate_c = Vec2(gpt.x, gpt.y)
    for (xa, ya), (xb, yb) in zip(ring, ring[1:]):
        seg = LineString([(xa, ya), (xb, yb)])
        pieces = [seg]
        if gate_c is not None and seg.distance(Point(gate_c.x, gate_c.y)) < 0.5:
            gate = Point(gate_c.x, gate_c.y).buffer(1.9)
            diff = seg.difference(gate)
            pieces = list(getattr(diff, "geoms", [diff]))
            _gate(b, getattr(b.p, "gate", ""), seg, gate_c)
        for pc in pieces:
            if pc.is_empty or pc.length < 0.1:
                continue
            (x0, y0), (x1, y1) = pc.coords[0], pc.coords[-1]
            mid = Vec2((x0 + x1) / 2, (y0 + y1) / 2)
            yaw = math.atan2(y1 - y0, x1 - x0)
            bkind = getattr(b.p, "boundary", "")
            if cover["lawn"].is_empty and bkind == "hedge":
                bkind = "plaster"
            _boundary(b, bkind, Vec2(x0, y0), Vec2(x1, y1), mid, pc.length, yaw)

    # Drive from the gate to the building.
    drive = None
    if gate_c is not None and footprint is not None:
        from aip.engines.experience.landscape import DRIVE_HALF, drive_line

        drive = drive_line(footprint, gate_c).buffer(DRIVE_HALF, cap_style=2)
        drive = drive.intersection(plot).difference(footprint.buffer(0.15))
        for g in getattr(drive, "geoms", [drive]):
            if g.geom_type == "Polygon" and g.area > 0.5:
                b.slab("site", "paving", [Vec2(x, y) for x, y in list(g.exterior.coords)[:-1]], 0.0, 0.03)

    # The pool the client asked for, in the open garden away from the road.
    from aip.engines.experience.landscape import pool_rect

    pool = pool_rect(plan)
    if pool is not None:
        _pool(b, pool[0])

    # Ground cover & footpaths: honour the exact requested lawn share (`ground_cover`)
    # plus Exterior -> Garden (`standard`, `lush`, `minimal`, `none`), with a tidy
    # stone footpath apron hugging the house and leading to the pool.
    footpath_geom = Polygon()
    if footprint is not None:
        apron = footprint.buffer(1.25, join_style=2).difference(footprint.buffer(0.15, join_style=2)).intersection(plot)
        if drive is not None:
            apron = apron.difference(drive)
        if pool is not None:
            apron = apron.difference(pool[0].buffer(0.05))
        footpath_geom = apron
    if pool is not None and footprint is not None:
        from shapely.ops import nearest_points
        p_house, p_pool = nearest_points(footprint, pool[0])
        link = LineString([p_house, p_pool]).buffer(0.50, cap_style=2).intersection(plot)
        link = link.difference(footprint.buffer(0.15)).difference(pool[0].buffer(0.05))
        footpath_geom = footpath_geom.union(link) if not footpath_geom.is_empty else link

    lawn_geom = Polygon()
    gravel_geom = Polygon()
    paved_geom = cover["paved"]

    if garden_mode == "none":
        # Explicit Paved garden choice: all open yard cleanly paved, zero grass.
        paved_geom = cover["paved"].union(cover["lawn"]).buffer(0)
    elif cover["lawn"].is_empty:
        # 0% lawn asked in Brief: strictly ZERO grass (even with a pool) — clean paved terrace/walks!
        if garden_mode == "minimal":
            paved_geom = footpath_geom.intersection(cover["paved"])
            gravel_geom = cover["paved"].difference(footpath_geom).buffer(0)
    else:
        # Non-zero lawn requested (5%..50%): ALWAYS draw lush green grass lawn for the
        # exact requested share + tidy stone footpaths around the house (never grey it out!).
        lawn_geom = cover["lawn"]
        if garden_mode == "minimal":
            paved_geom = footpath_geom.intersection(cover["paved"])
            gravel_geom = cover["paved"].difference(footpath_geom).buffer(0)

    for g in simple_parts(paved_geom):
        b.slab("site", "terrace", [Vec2(x, y) for x, y in list(g.exterior.coords)[:-1]], 0.0, 0.020)
    if not footpath_geom.is_empty and garden_mode != "none":
        # Subtle raised house-apron & pool footpath edge over sandstone/gravel yards.
        for g in simple_parts(footpath_geom.intersection(paved_geom)):
            if g.area > 0.2:
                b.slab("site", "terrace", [Vec2(x, y) for x, y in list(g.exterior.coords)[:-1]], 0.0, 0.026)
    for g in simple_parts(gravel_geom):
        b.slab("site", "yard_gravel", [Vec2(x, y) for x, y in list(g.exterior.coords)[:-1]], 0.0, 0.018)
    for g in simple_parts(lawn_geom):
        b.slab("site", "lawn", [Vec2(x, y) for x, y in list(g.exterior.coords)[:-1]], 0.0, 0.028)
    if not lawn_geom.is_empty:
        hard = paved_geom.union(gravel_geom)
        if not hard.is_empty:
            edge_line = lawn_geom.boundary.intersection(hard.buffer(0.12))
            if not edge_line.is_empty:
                kerb = edge_line.buffer(0.055, cap_style=2, join_style=2).intersection(plot).difference(lawn_geom.buffer(-0.02))
                for g in simple_parts(kerb):
                    if g.area > 0.06:
                        b.slab("site", "sill", [Vec2(x, y) for x, y in list(g.exterior.coords)[:-1]], 0.0, 0.036)
    lawn_only = lawn_geom

    # The garden feature the design carries, in its traditional quarter (only when there is a lawn).
    from aip.engines.experience.landscape import yard_spot

    yard = yard_spot(plan, getattr(b.p, "yard", "")) if (getattr(b.p, "yard", "") and not lawn_only.is_empty) else None
    if yard is not None:
        _yard(b, b.p.yard, yard[0], yard[1])

    # A lawn is lived on: lamps along the drive, and stones across the grass to the garden's feature.
    if garden_mode != "none" and not lawn_only.is_empty and footprint is not None and gate_c is not None:
        _lawn_life(b, plot, footprint, gate_c, pool[0] if pool is not None else None, yard, lawn_zone=lawn_only)

    # A lush garden plants the inside of the boundary too, only inside an actual lawn.
    if garden_mode == "lush" and not lawn_only.is_empty:
        edge = plot.buffer(-0.5)
        keep_off = (footprint.buffer(0.6) if footprint is not None else Polygon()).union(
            drive.buffer(0.4) if drive is not None else Polygon())
        if gate_c is not None:
            keep_off = keep_off.union(Point(gate_c.x, gate_c.y).buffer(2.3))
        if pool is not None:
            keep_off = keep_off.union(pool[0].buffer(1.3))
        if not edge.is_empty and edge.geom_type == "Polygon":
            from aip.engines.experience.blender_assets import stamp_asset as _stamp_sh

            ring_ = edge.exterior
            k = int(ring_.length / 1.1)
            for i in range(k):
                q = ring_.interpolate(i / k, normalized=True)
                if keep_off.contains(q) or (not lawn_only.is_empty and not lawn_only.contains(q)):
                    continue
                if not _stamp_sh(b, "site", "shrub_organic", (q.x, 0.0, -q.y), (0.85, 0.72, 0.85), i * 1.3):
                    b.blob("site", "leaf" if i % 3 else "leaf2", (q.x, 0.45, -q.y), 0.48, 0.85)

    # Trees and shrubs inside the actual lawn zone, kept clear of house, drive & pool.
    free = plot.buffer(-0.75)
    if footprint is not None:
        free = free.difference(footprint.buffer(1.5))
    if drive is not None:
        free = free.difference(drive.buffer(0.8))
    if pool is not None:
        free = free.difference(pool[0].buffer(2.2))       # no canopy over the water
    if yard is not None:
        free = free.difference(Point(yard[0].x, yard[0].y).buffer(yard[1] + 0.9))
    if not lawn_only.is_empty and garden_mode != "none":
        free = free.intersection(lawn_only.buffer(-0.30))   # trees grow in the lawn, not through the terrace
    else:
        free = Polygon()
    if not free.is_empty:
        rng = random.Random(int(hashlib.md5(plan.id.encode()).hexdigest()[:8], 16))
        fx0, fy0, fx1, fy1 = free.bounds
        # Scale tree density by the actual lawn area so 5%, 10%, 25%, 50% feel distinct.
        lawn_area = float(lawn_only.area)
        max_trees = {
            "lush": max(2, min(18, int(lawn_area / 11.0) + 2)),
            "minimal": max(1, min(4, int(lawn_area / 32.0) + 1)),
            "none": 0,
        }.get(garden_mode, max(1, min(12, int(lawn_area / 18.0) + 1)))
        small_lawn = lawn_area < 28.0
        min_gap = 2.2 if small_lawn else 3.1
        placed: list[Vec2] = []
        for _ in range(400):
            if len(placed) >= max_trees:
                break
            p = Vec2(rng.uniform(fx0, fx1), rng.uniform(fy0, fy1))
            if not free.contains(Point(p.x, p.y)) or any(p.distance_to(q) < min_gap for q in placed):
                continue
            placed.append(p)
            if rng.random() < 0.65:
                from aip.engines.experience.blender_assets import stamp_asset

                h = rng.uniform(2.8, 4.0) if small_lawn else rng.uniform(3.4, 5.4)
                span = h * (0.62 if small_lawn else 0.72)
                if not stamp_asset(b, "site", "tree_tropical", (p.x, 0.0, -p.y), (span, h, span), rng.uniform(0, 2 * math.pi)):
                    b.cylinder("site", "trunk", (p.x, 0.0, -p.y), 0.10 if small_lawn else 0.12, h * 0.55, 8)
                    for k in range(3):
                        a = rng.uniform(0, 2 * math.pi)
                        r = rng.uniform(0.0, 0.35 if small_lawn else 0.5)
                        rad = rng.uniform(0.65, 0.95) if small_lawn else rng.uniform(0.9, 1.35)
                        b.blob("site", "leaf" if k % 2 else "leaf2",
                               (p.x + math.cos(a) * r, h * (0.62 + 0.12 * k), -(p.y + math.sin(a) * r)),
                               rad, 0.85)
            else:
                from aip.engines.experience.blender_assets import stamp_asset

                sh = rng.uniform(0.75, 1.15)
                if not stamp_asset(b, "site", "shrub_organic", (p.x, 0.0, -p.y), (sh * 1.1, sh * 0.85, sh * 1.1), rng.uniform(0, 2 * math.pi)):
                    b.blob("site", "leaf2", (p.x, 0.35, -p.y), rng.uniform(0.40, 0.65), 0.7)

    # Always render the landscaped residential boulevard outside the road frontage!
    _boulevard_context(b, plot, road, gate_c)


def _boulevard_context(b: Builder, plot, road: Vec2 | None, gate_c: Vec2 | None) -> None:
    """Clean residential boulevard & warm streetlamps outside the road frontage."""
    if road is None:
        return
    minx, miny, maxx, maxy = plot.bounds
    rx, ry = road.x, road.y
    norm = math.hypot(rx, ry) or 1.0
    nx, ny = rx / norm, ry / norm
    # Snap cardinal / diagonal road to dominant edge normal so the avenue aligns cleanly
    if abs(nx) >= abs(ny):
        nx, ny = (1.0 if nx >= 0 else -1.0), 0.0
    else:
        nx, ny = 0.0, (1.0 if ny >= 0 else -1.0)
    tx, ty = -ny, nx  # tangent along the street
    cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
    half_span = ((maxx - minx) / 2.0 if abs(tx) > 0.5 else (maxy - miny) / 2.0) + 4.5
    front_dist = (maxx - minx) / 2.0 if abs(nx) > 0.5 else (maxy - miny) / 2.0
    yaw = math.atan2(ty, tx)

    def pt(along: float, out: float) -> tuple[float, float]:
        return cx + tx * along + nx * (front_dist + out), cy + ty * along + ny * (front_dist + out)

    def strip(mat: str, out0: float, out1: float, y0: float, y1: float) -> None:
        p0 = pt(-half_span, out0)
        p1 = pt(half_span, out0)
        p2 = pt(half_span, out1)
        p3 = pt(-half_span, out1)
        b.slab("site", mat, [Vec2(*p0), Vec2(*p1), Vec2(*p2), Vec2(*p3)], y0, y1)

    # 1.5 m limestone sidewalk + raised curb + 5.8 m asphalt residential boulevard + far curb
    # Grounded flush at y = -0.12 (matching plot plinth) so road never floats above the ground plane!
    strip("curb", 0.02, 1.55, -0.12, 0.04)
    strip("asphalt", 1.55, 7.35, -0.12, -0.01)
    strip("curb", 7.35, 8.20, -0.12, 0.04)

    # Subtle road centre dashed lane markings
    s_cur = -half_span + 1.2
    while s_cur < half_span - 1.2:
        mx, my = pt(s_cur + 0.9, 4.45)
        b.box("site", "curb", (mx, 0.0, -my), (1.7, 0.014, 0.11), yaw)
        s_cur += 3.6

    # Modern architectural streetlights along the sidewalk (Blender curved poles + LED heads!)
    from aip.engines.experience.blender_assets import stamp_asset

    lamp_rot = math.atan2(-nx, ny)
    lamp_offsets = [-half_span * 0.72, 0.0, half_span * 0.72]
    for along in lamp_offsets:
        lx, ly = pt(along, 1.28)
        if gate_c is not None and math.hypot(lx - gate_c.x, ly - gate_c.y) < 2.6:
            lx, ly = pt(along + 3.2, 1.28)
        if not stamp_asset(b, "site", "streetlamp_arch", (lx, 0.04, -ly), (1.1, 3.75, 1.1), lamp_rot):
            b.cylinder("site", "gate_steel", (lx, 0.04, -ly), 0.055, 3.6, 8)
            hx, hy = pt(along + (3.2 if gate_c is not None and math.hypot(pt(along, 1.28)[0] - gate_c.x, pt(along, 1.28)[1] - gate_c.y) < 2.6 else 0.0), 1.62)
            b.box("site", "gate_steel", ((lx + hx) / 2, 3.62, -(ly + hy) / 2), (0.09, 0.07, 0.52), yaw + math.pi / 2)
            b.box("site", "facade_light", (hx, 3.55, -hy), (0.34, 0.06, 0.16), yaw)

    # Low warm architectural garden bollards flanking the front boundary & gate
    step = 2.6
    s_bol = -half_span + 4.8
    while s_bol <= half_span - 4.8:
        bx, by = pt(s_bol, 0.38)
        if gate_c is None or math.hypot(bx - gate_c.x, by - gate_c.y) > 2.3:
            if not stamp_asset(b, "site", "bollard_modern", (bx, 0.04, -by), (0.24, 0.68, 0.24), 0.0):
                b.cylinder("site", "gate_steel", (bx, 0.04, -by), 0.06, 0.34, 8)
                b.blob("site", "facade_light", (bx, 0.44, -by), 0.14, 0.95)
        s_bol += step

    # Two sculptural Blender boulevard palm trees framing the approach
    for side in (-1.0, 1.0):
        px, py = pt(side * (half_span - 2.0), 0.92)
        if not stamp_asset(b, "site", "tree_palm", (px, 0.04, -py), (3.4, 5.2, 3.4), 0.8 if side > 0 else 2.5):
            b.cylinder("site", "trunk", (px, 0.04, -py), 0.14, 4.4, 8)
            for k in range(5):
                ang = k * (2.0 * math.pi / 5.0)
                b.blob("site", "leaf" if k % 2 else "leaf2",
                       (px + math.cos(ang) * 0.72, 4.35 + (k % 2) * 0.22, -(py + math.sin(ang) * 0.72)),
                       0.95, 0.48)


# ---------------------------------------------------------------------------
# Furniture
# ---------------------------------------------------------------------------


def _mat_for(b: Builder, base_key: str, tag: str | None, custom_hex: str | None = None, custom_group: str = "") -> str:
    """Resolve a furniture material key (room-scoped + optional per-item custom colour)."""
    if custom_hex and base_key in (custom_group, "joinery" if custom_group == "wood" else "uph" if custom_group == "fabric" else "metal"):
        hx = custom_hex.lstrip("#").lower()
        ckey = f"custom_{custom_group}_{hx}"
        if ckey not in b.p.m:
            tex = "int_fabric" if custom_group == "fabric" else "int_timber" if custom_group == "wood" else "int_metal"
            rough = 0.94 if custom_group == "fabric" else 0.52 if custom_group == "wood" else 0.30
            metal = 0.85 if custom_group == "metal" else 0.0
            b.p.m[ckey] = Material(f"{tex}_c_{hx}", _hex(custom_hex, (0.6, 0.5, 0.4)), rough, metal)
        return ckey
    if tag and b.p.studio_active:
        mapping = {
            "joinery": f"int_joinery_{tag}",
            "uph": f"int_uph_{tag}",
            "accent": f"int_accent_{tag}",
            "metal": f"int_metal_{tag}",
            "brass": f"int_metal_{tag}",
            "linen": f"int_linen_{tag}",
            "counter": f"int_counter_{tag}",
            "rug": f"int_rug_{tag}",
            "art": f"int_art_{tag}",
            "light": f"int_light_{tag}",
        }
        mapped = mapping.get(base_key)
        if mapped and mapped in b.p.m:
            return mapped
    if base_key == "rug":
        return "uph"
    if base_key == "art":
        return "accent"
    return base_key


def _furniture(
    b: Builder,
    item: Any,
    base: float,
    node: str,
    *,
    room_tag: str | None = None,
    ceil_h: float = 2.85,
    inner_box: BoundingBox | None = None,
    door_boxes: tuple[BoundingBox, ...] | list[BoundingBox] = (),
    win_openings: tuple[tuple[Vec2, Vec2, Any, float, float], ...] | list[tuple[Vec2, Vec2, Any, float, float]] = (),
    other_fps: tuple[BoundingBox, ...] | list[BoundingBox] = (),
) -> None:
    """One catalogue item as a recognisable 3D piece, in the item's local frame."""
    if isinstance(item, dict):
        iid = str(item["item_id"])
        w = float(item["w"])
        d = float(item["d"])
        h = float(item.get("h") or 0.8)
        rot = math.radians(float(item.get("rotation") or 0.0))
        cx, cz = float(item["x"]), -float(item["y"])
        custom_hex = item.get("colour")
    else:
        iid = item.item_id
        w, d, h = item.width, item.depth, item.height
        rot = math.radians(item.rotation)
        cx, cz = item.x, -item.y
        custom_hex = None

    from aip.engines.interior.studio import colour_group

    cgroup = colour_group(iid)

    def m(k: str) -> str:
        return _mat_for(b, k, room_tag, custom_hex, cgroup)

    def to_world(u: float, v: float, sd: float) -> tuple[float, float]:
        lx, lz = u, -(d / 2 - v - sd / 2)
        x = cx + lx * math.cos(rot) - lz * math.sin(rot)
        z = cz - (lx * math.sin(rot) + lz * math.cos(rot))
        return x, z

    def _box_hits(a: BoundingBox, o: BoundingBox, tol: float = 0.01) -> bool:
        return not (
            a.max_x <= o.min_x + tol
            or o.max_x <= a.min_x + tol
            or a.max_y <= o.min_y + tol
            or o.max_y <= a.min_y + tol
        )

    def _chair_clear(wx: float, wz: float, half_sz: float) -> bool:
        py = -wz
        cb = BoundingBox(wx - half_sz, py - half_sz, wx + half_sz, py + half_sz)
        if inner_box is not None:
            if (
                cb.min_x < inner_box.min_x - 0.015
                or cb.max_x > inner_box.max_x + 0.015
                or cb.min_y < inner_box.min_y - 0.015
                or cb.max_y > inner_box.max_y + 0.015
            ):
                return False
        if any(_box_hits(cb, dz, tol=0.01) for dz in door_boxes):
            return False
        if any(_box_hits(cb, ofp, tol=0.01) for ofp in other_fps):
            return False
        return True

    def _counter_window_spans(y_cutoff: float = 2.22) -> list[tuple[float, float]]:
        """Project room windows sitting behind the counter's back edge (v=0) into local u in [-w/2, w/2]."""
        if not win_openings:
            return []
        bx0, bz0 = to_world(-w / 2, 0.0, 0.0)
        bx1, bz1 = to_world(w / 2, 0.0, 0.0)
        p0 = Vec2(bx0, -bz0)
        p1 = Vec2(bx1, -bz1)
        seg = p1 - p0
        slen = seg.length
        if slen < 0.2:
            return []
        uvec = seg.normalised()
        nvec = Vec2(-uvec.y, uvec.x)
        spans: list[tuple[float, float]] = []
        for wa, wb, _f, sill, head in win_openings:
            if sill >= y_cutoff or head <= 0.92:
                continue
            da = abs((wa - p0).dot(nvec))
            db = abs((wb - p0).dot(nvec))
            if max(da, db) > 0.42:
                continue
            ta = (wa - p0).dot(uvec) - w / 2
            tb = (wb - p0).dot(uvec) - w / 2
            lo, hi = max(-w / 2, min(ta, tb) - 0.06), min(w / 2, max(ta, tb) + 0.06)
            if hi - lo > 0.08:
                spans.append((lo, hi))
        if not spans:
            return []
        spans.sort()
        merged = [spans[0]]
        for lo, hi in spans[1:]:
            if lo <= merged[-1][1] + 0.05:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
            else:
                merged.append((lo, hi))
        return merged

    def _back_window_min_sill(y_cutoff: float = 2.60) -> float | None:
        """Lowest sill height of any glazed opening directly behind this item's back edge (v=0)."""
        if not win_openings:
            return None
        bx0, bz0 = to_world(-w / 2, 0.0, 0.0)
        bx1, bz1 = to_world(w / 2, 0.0, 0.0)
        p0 = Vec2(bx0, -bz0)
        p1 = Vec2(bx1, -bz1)
        seg = p1 - p0
        if seg.length < 0.15:
            return None
        uvec = seg.normalised()
        nvec = Vec2(-uvec.y, uvec.x)
        min_sill: float | None = None
        for wa, wb, _f, sill, head in win_openings:
            if sill >= y_cutoff or head <= 0.40:
                continue
            da = abs((wa - p0).dot(nvec))
            db = abs((wb - p0).dot(nvec))
            if max(da, db) > 0.45:
                continue
            ta = (wa - p0).dot(uvec) - w / 2
            tb = (wb - p0).dot(uvec) - w / 2
            lo, hi = max(-w / 2, min(ta, tb) - 0.04), min(w / 2, max(ta, tb) + 0.04)
            if hi - lo > 0.06:
                min_sill = sill if min_sill is None else min(min_sill, sill)
        return min_sill
    def _solid_counter_spans(win_spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
        cur = -w / 2
        out_s: list[tuple[float, float]] = []
        for lo, hi in win_spans:
            if lo - cur >= 0.26:
                out_s.append((cur, lo))
            cur = max(cur, hi)
        if w / 2 - cur >= 0.26:
            out_s.append((cur, w / 2))
        return out_s

    def part(mk: str, u: float, v: float, y0: float, sw: float, sd: float, sh: float) -> None:
        """A box at (u across, v front-to-back from the back edge) in the item's frame."""
        x, z = to_world(u, v, sd)
        b.box(node, m(mk), (x, base + y0 + sh / 2, z), (sw, sh, sd), -rot)

    def cyl(mk: str, u: float, v: float, y0: float, radius: float, sh: float, segs: int = 12) -> None:
        x, z = to_world(u, v, 0.0)
        b.cylinder(node, m(mk), (x, base + y0, z), radius, sh, segs)

    from aip.engines.experience.blender_assets import stamp_asset as _stamp

    def _mat_slot(slot: str) -> str:
        if slot in ("leaf", "leaf2", "trunk", "soil", "pool_water", "screen", "appliance", "ceramic", "glass"):
            return slot
        return m(slot)

    def stamp(asset: str, sw: float = w, sh: float = h, sd: float = d, *,
              u: float = 0.0, v: float = d / 2, y0: float = 0.0, drot: float = 0.0,
              tgt_node: str = node) -> bool:
        x, z = to_world(u, v, 0.0)
        return _stamp(b, tgt_node, asset, (x, base + y0, z), (sw, sh, sd), rot + drot, _mat_slot)

    if iid == "bed_bunk":
        for su in (-1, 1):
            for sv in (0, 1):
                part("joinery", su * (w / 2 - 0.04), sv * (d - 0.08), 0.0, 0.07, 0.07, h)
        part("joinery", 0, 0, 0.25, w, d, 0.14)
        part("linen", 0, 0.06, 0.39, w - 0.08, d - 0.12, 0.16)
        part("joinery", 0, 0, 1.15, w, d, 0.14)
        part("linen", 0, 0.06, 1.29, w - 0.08, d - 0.12, 0.16)
        part("joinery", -w / 2 + 0.03, 0.2, 1.45, 0.04, d - 0.4, 0.26)
        part("accent", 0, d * 0.6, 0.55, w - 0.06, d * 0.28, 0.03)
    elif iid == "bed_palang":
        part("joinery", 0, 0, 0.0, w, d, 0.34)
        part("linen", 0, 0.08, 0.34, w - 0.08, d - 0.12, 0.22)
        part("joinery", 0, 0, 0.0, w + 0.04, 0.09, 1.25)
        for su in (-1, 1):
            for sv in (0, 1):
                part("joinery", su * (w / 2 - 0.04), sv * (d - 0.08), 0.0, 0.08, 0.08, min(h, 2.05))
        part("joinery", 0, 0, min(h, 2.05) - 0.06, w, 0.06, 0.06)
        part("joinery", 0, d - 0.06, min(h, 2.05) - 0.06, w, 0.06, 0.06)
        for k in range(2):
            u = (k - 0.5) * (w / 2)
            part("ceramic", u, 0.14, 0.56, w / 2 - 0.14, 0.36, 0.13)
        part("accent", 0, d * 0.62, 0.56, w - 0.04, d * 0.3, 0.035)
    elif iid.startswith("bed"):
        win_sill = _back_window_min_sill(1.40)
        bed_h = min(max(h, 1.24), max(0.76, win_sill - 0.04)) if (win_sill is not None and win_sill >= 0.78) else max(h, 1.24)
        if stamp("bed_luxury", w, bed_h, d):
            return
        # Fallback procedural bed if Blender asset missing
        part("joinery", 0, 0.04, 0.0, w - 0.08, d - 0.08, 0.14)
        part("joinery", 0, 0.02, 0.14, w + 0.02, d - 0.02, 0.18)
        part("linen", 0, 0.08, 0.32, w - 0.06, d - 0.10, 0.23)
    elif iid in ("sofa_l", "sectional"):
        if stamp("sofa_sectional", w, max(h, 0.86), d):
            return
        part("uph", 0, 0, 0.07, w, d, 0.72)
    elif iid.startswith(("sofa", "recliner")):
        if stamp("sofa_modern", w, max(h, 0.86), d):
            return
        part("uph", 0, 0, 0.07, w, d, 0.72)
    elif iid in ("diwan", "baithak"):
        base_h = 0.26 if iid == "diwan" else 0.12
        part("joinery", 0, 0, 0.0, w, d, base_h)
        part("uph", 0, 0.03, base_h, w - 0.04, d - 0.06, 0.16)
        part("accent", -w / 2 + 0.14, 0.12, base_h + 0.16, 0.20, d - 0.24, 0.20)
        part("accent", w / 2 - 0.14, 0.12, base_h + 0.16, 0.20, d - 0.24, 0.20)
        part("accent", 0, 0.04, base_h + 0.16, w * 0.55, 0.15, 0.34)
    elif iid == "jhoola":
        part("joinery", 0, 0.1, 0.48, w - 0.18, d - 0.18, 0.08)
        part("uph", 0, 0.14, 0.56, w - 0.22, d - 0.24, 0.10)
        part("joinery", 0, 0.1, 0.56, w - 0.18, 0.08, 0.45)
        for su in (-1, 1):
            cyl("brass", su * (w / 2 - 0.14), d / 2, 0.54, 0.015, max(1.4, ceil_h - 0.58), 8)
    elif iid == "egg_swing":
        cyl("metal", 0, d / 2, 0.0, min(w, d) * 0.44, 0.04, 14)
        cyl("metal", 0, 0.12, 0.04, 0.03, 1.85, 8)
        part("joinery", 0, 0.18, 0.45, w * 0.72, d * 0.65, 1.05)
        part("uph", 0, 0.26, 0.52, w * 0.60, d * 0.52, 0.14)
    elif iid in ("pouffe", "bean_bag"):
        cyl("uph", 0, d / 2, 0.0, min(w, d) / 2, h, 14)
    elif iid.startswith(("bench",)):
        part("joinery", 0, 0, 0.0, w, d, 0.06)
        for su in (-1, 1):
            part("joinery", su * (w / 2 - 0.08), 0.04, 0.0, 0.06, d - 0.08, h - 0.10)
        part("uph" if iid == "bench" else "joinery", 0, 0, h - 0.10, w, d, 0.10)
    elif iid.startswith(("accent_chair", "wing_chair", "armchair", "reading_chair")):
        if stamp("armchair_lounge", w, max(h, 0.86), d):
            return
        for su in (-1, 1):
            for sv in (0, 1):
                part("joinery", su * (w / 2 - 0.06), sv * (d - 0.08), 0.0, 0.045, 0.045, 0.28)
        part("uph", 0, 0.1, 0.24, w, d - 0.1, 0.20)
        part("uph", 0, 0, 0.24, w, 0.14, 0.68)
        for s in (-1, 1):
            part("uph", s * (w / 2 - 0.07), 0.12, 0.28, 0.12, d - 0.18, 0.32)
    elif iid.startswith(("coffee", "centre_table", "family_table", "side_table", "chowki")):
        if iid in ("coffee_table_x", "coffee_table", "centre_table", "family_table") and w >= 0.65:
            if stamp("coffee_table_arch", w, max(h, 0.58), d):
                return
        top_m = "counter" if iid in ("coffee_table_x", "coffee_table", "centre_table") else "joinery"
        part(top_m, 0, 0, h - 0.05, w, d, 0.05)
        for su in (-1, 1):
            for sv in (0, 1):
                part("metal" if iid != "chowki" else "joinery", su * (w / 2 - 0.05), sv * (d - 0.06), 0.0, 0.04, 0.05, h - 0.05)
    elif iid == "dining_round":
        rad = min(w, d) / 2
        if stamp("dining_round", rad * 2, 0.92, rad * 2):
            for k in range(4):
                ang = k * math.pi / 2 + math.pi / 4
                for r_try in (rad + 0.30, rad + 0.23):
                    x, z = cx + math.cos(ang) * r_try, cz - math.sin(ang) * r_try
                    if _chair_clear(x, z, 0.22):
                        _stamp(b, node, "dining_chair", (x, base, z), (0.46, 0.84, 0.46), math.atan2(math.cos(ang), -math.sin(ang)), _mat_slot)
                        break
            return
        cyl("counter", 0, d / 2, 0.72, rad, 0.045, 22)
        cyl("joinery", 0, d / 2, 0.0, 0.18, 0.72, 14)
    elif iid.startswith(("dining", "table")):
        if stamp("dining_table", w, 0.94, d):
            seats = max(2, min(4, int(w / 0.58)))
            for k in range(seats):
                u = -w / 2 + w * (k + 0.5) / seats
                for v_pair, drot in (((-0.30, -0.22), 0.0), ((d + 0.30, d + 0.22), math.pi)):
                    for v_try in v_pair:
                        wx, wz = to_world(u, v_try, 0.0)
                        if _chair_clear(wx, wz, 0.22):
                            stamp("dining_chair", 0.46, 0.84, 0.46, u=u, v=v_try, drot=drot)
                            break
            return
        part("counter" if w >= 1.4 else "joinery", 0, 0, 0.72, w, d, 0.05)
    elif iid == "tv_unit_modern" or iid.startswith(("tv_unit", "family_tv", "media", "screen_wall")):
        panel_h = max(h, 2.05) if iid == "screen_wall" else min(2.05, max(1.85, ceil_h - 0.55))
        if stamp("tv_console", w, panel_h, d):
            return
        part("joinery", 0, 0.04, 0.22, w, d - 0.04, 0.34)
        part("screen", 0, 0.06, 0.92, min(1.5, w * 0.68), 0.04, 0.85)
    elif iid == "wardrobe_glass":
        # Luxury tinted-glass boutique wardrobe with internal shelves, vertical LED wash & bronze mullions
        part("metal", 0, 0.04, 0.0, w - 0.04, d - 0.06, 0.07)
        part("joinery", 0, 0, 0.07, w, d - 0.05, h - 0.14)
        for sh_y in (0.48, 0.92, 1.36, 1.82):
            if sh_y < h - 0.25:
                part("joinery", 0, 0.08, sh_y, w - 0.08, d - 0.14, 0.03)
        # Warm vertical interior LED strips
        for s_x in (-w / 2 + 0.06, w / 2 - 0.06):
            part("light", s_x, d - 0.14, 0.16, 0.022, 0.02, h - 0.34)
        part("glass", 0, d - 0.03, 0.08, w - 0.06, 0.018, h - 0.16)
        n = max(2, int(w / 0.62))
        for k in range(n + 1):
            part("metal", -w / 2 + w * k / n, d - 0.032, 0.07, 0.026, 0.03, h - 0.14)
            if 0 < k < n:
                part("brass", -w / 2 + w * k / n + 0.04, d - 0.012, h * 0.44, 0.016, 0.026, 0.46)
        part("joinery", 0, 0, h - 0.07, w + 0.02, d, 0.07)
    elif iid.startswith(("wardrobe", "tall_unit", "crockery", "storage", "shoe", "bookshelf",
                         "bookwall", "shelving", "sideboard", "bar_cabinet", "chest_drawers", "bath_cabinet")):
        if iid.startswith(("bookshelf", "bookwall", "shelving")):
            # Open architectural display bookcase with staggered styled shelves, books & ceramic accents
            part("joinery", 0, 0, 0.0, w, d, 0.08)
            part("joinery", 0, 0, 0.08, w, 0.03, h - 0.08)
            for sx in (-w / 2 + 0.02, w / 2 - 0.02):
                part("joinery", sx, 0, 0.08, 0.04, d, h - 0.08)
            tiers = max(3, int(h / 0.38))
            for k in range(1, tiers + 1):
                sy = 0.08 + k * ((h - 0.12) / tiers)
                part("joinery", 0, 0, sy, w, d, 0.035)
                if k < tiers:
                    # Books & sculpted vessel props on alternating bays
                    bx = -w * 0.24 if k % 2 == 0 else w * 0.22
                    part("accent", bx, 0.08, sy + 0.035, min(0.26, w * 0.22), d * 0.65, 0.24)
                    part("linen", bx + 0.12, 0.09, sy + 0.035, 0.05, d * 0.58, 0.20)
                    cyl("ceramic", -bx * 0.8, d * 0.52, sy + 0.035, 0.055, 0.18, 10)
        else:
            # Recessed toe-kick plinth + framed shaker doors + brass pulls + crown fascia
            plinth_h = 0.07
            part("metal", 0, 0.04, 0.0, w - 0.06, d - 0.07, plinth_h)
            part("joinery", 0, 0, plinth_h, w, d - 0.03, h - plinth_h - 0.05)
            part("joinery", 0, 0, h - 0.05, w + 0.02, d, 0.05)
            n = max(1, int(w / 0.56))
            dw_ = (w - 0.04) / n
            for k in range(n):
                uc = -w / 2 + 0.02 + (k + 0.5) * dw_
                part("joinery", uc, d - 0.032, plinth_h + 0.02, dw_ - 0.022, 0.028, h - plinth_h - 0.09)
                # Subtle recessed border moulding & slim vertical brass handle
                pull_u = uc + (dw_ * 0.36 if k % 2 == 0 else -dw_ * 0.36)
                part("brass", pull_u, d - 0.008, min(h * 0.45, 0.96), 0.015, 0.024, min(0.36, h * 0.32))
            if iid in ("bar_cabinet", "crockery_x"):
                part("glass", 0, d - 0.022, h * 0.44, w - 0.12, 0.018, h * 0.44)
                part("light", 0, d - 0.10, h * 0.86, w - 0.14, 0.025, 0.02)
                for bu in (-w * 0.24, 0.0, w * 0.24):
                    cyl("brass", bu, d * 0.48, h * 0.46, 0.04, 0.24, 10)
            elif iid in ("sideboard", "chest_drawers"):
                if stamp("console_sideboard", w, max(h, 1.15), d):
                    return
                # Fallback styled ceramic vase + tray on top surface
                part("brass", -w * 0.22, d * 0.34, h, min(0.30, w * 0.28), d * 0.42, 0.02)
                cyl("ceramic", -w * 0.22, d * 0.54, h + 0.02, 0.07, 0.24, 12)
                cyl("leaf", -w * 0.22, d * 0.54, h + 0.26, 0.12, 0.18, 10)
    elif iid == "counter_l":
        # Bespoke modular L-kitchen: plinth, dado marble backsplash, under-cabinet LED glow,
        # recessed sink + Blender gooseneck brass faucet, 4-burner hob & angled chimney hood
        win_spans = _counter_window_spans()
        solid_spans = _solid_counter_spans(win_spans) if win_spans else [(-w / 2, w / 2)]
        part("metal", 0, 0.04, 0.0, w - 0.04, 0.56, 0.09)
        part("joinery", 0, 0, 0.09, w, 0.60, 0.77)
        part("counter", 0, 0, 0.86, w, 0.62, 0.045)
        for s0, s1 in solid_spans:
            sw_s = s1 - s0
            su_c = (s0 + s1) / 2
            part("counter", su_c, 0, 0.905, sw_s, 0.028, 0.60)
            if sw_s >= 0.36:
                part("light", su_c, 0.06, 1.47, sw_s - 0.10, 0.03, 0.02)
                part("joinery", su_c, 0, 1.50, sw_s, 0.36, 0.72)
        cn = max(3, int(w / 0.58))
        for k in range(cn):
            cu = -w / 2 + (k + 0.5) * (w / cn)
            part("brass", cu, 0.60, 0.80, (w / cn) - 0.08, 0.015, 0.016)
        part("metal", w / 2 - 0.30, 0.60, 0.0, 0.54, d - 0.64, 0.09)
        part("joinery", w / 2 - 0.31, 0.60, 0.09, 0.62, d - 0.60, 0.77)
        part("counter", w / 2 - 0.31, 0.60, 0.86, 0.62, d - 0.60, 0.045)
        # Put sink beneath the window when present, otherwise at -w/4; hob + chimney strictly on a solid wall span!
        if win_spans:
            sink_u = max(-w / 2 + 0.35, min(w / 2 - 0.35, (win_spans[0][0] + win_spans[0][1]) / 2))
        else:
            sink_u = -w / 4
        part("metal", sink_u, 0.14, 0.90, min(0.62, w * 0.34), 0.44, 0.02)
        if not stamp("faucet_gooseneck", 0.22, 0.36, 0.24, u=sink_u, v=0.14, y0=0.905):
            cyl("brass", sink_u, 0.10, 0.92, 0.018, 0.30, 8)
            part("brass", sink_u, 0.10, 1.20, 0.03, 0.16, 0.028)
        hob_span = max(solid_spans, key=lambda sp: sp[1] - sp[0], default=None)
        if hob_span is not None and (hob_span[1] - hob_span[0]) >= 0.64:
            hob_u = (hob_span[0] + hob_span[1]) / 2 if win_spans else w / 5
            hob_u = max(hob_span[0] + 0.33, min(hob_span[1] - 0.33, hob_u))
            part("appliance", hob_u, 0.12, 0.905, 0.58, 0.44, 0.018)
            for bx in (-0.14, 0.14):
                for bz in (0.24, 0.42):
                    cyl("brass", hob_u + bx, bz, 0.924, 0.065, 0.014, 12)
            part("appliance", hob_u, 0.02, 1.62, min(0.66, hob_span[1] - hob_span[0] - 0.02), 0.44, 0.08)
            part("appliance", hob_u, 0.02, 1.70, 0.24, 0.24, 0.56)
        else:
            # All-window wall: put induction hob on side opposite sink, omit wall chimney so window stays clear
            hob_u = max(-w / 2 + 0.35, min(w / 2 - 0.35, w / 4 if sink_u <= 0 else -w / 4))
            part("appliance", hob_u, 0.12, 0.905, 0.54, 0.42, 0.018)
            for bx in (-0.12, 0.12):
                for bz in (0.24, 0.40):
                    cyl("brass", hob_u + bx, bz, 0.924, 0.06, 0.014, 12)
        # Lived-in countertop props (backyard-pov KITCHEN/PROPS): oak chopping board, espresso unit & spice jars
        part("joinery", 0.02, 0.16, 0.905, 0.34, 0.24, 0.024)
        part("metal", w / 2 - 0.34, 0.72, 0.905, 0.24, 0.28, 0.30)
        part("brass", w / 2 - 0.34, 0.92, 1.08, 0.10, 0.08, 0.06)
        for sj in (-0.11, 0.0, 0.11):
            cyl("ceramic", -w / 2 + 0.28 + sj, 0.12, 0.905, 0.036, 0.13, 10)
    elif iid.startswith("counter_run"):
        # Linear modular kitchen: window-aware upper cabinetry & chimney so kitchen windows NEVER get covered!
        win_spans = _counter_window_spans()
        solid_spans = _solid_counter_spans(win_spans) if win_spans else [(-w / 2, w / 2)]
        part("metal", 0, 0.04, 0.0, w - 0.04, d - 0.06, 0.09)
        part("joinery", 0, 0, 0.09, w, d - 0.02, 0.77)
        part("counter", 0, 0, 0.86, w, d, 0.045)
        for s0, s1 in solid_spans:
            sw_s = s1 - s0
            su_c = (s0 + s1) / 2
            part("counter", su_c, 0, 0.905, sw_s, 0.028, 0.60)
            if sw_s >= 0.36:
                part("light", su_c, 0.06, 1.47, sw_s - 0.10, 0.03, 0.02)
                part("joinery", su_c, 0, 1.50, sw_s, 0.36, 0.72)
        cn = max(3, int(w / 0.60))
        for k in range(cn):
            cu = -w / 2 + (k + 0.5) * (w / cn)
            part("brass", cu, d - 0.015, 0.80, (w / cn) - 0.08, 0.015, 0.016)
        if win_spans:
            sink_u = max(-w / 2 + 0.34, min(w / 2 - 0.34, (win_spans[0][0] + win_spans[0][1]) / 2))
        else:
            sink_u = -w / 4
        part("metal", sink_u, 0.15, 0.90, min(0.60, w * 0.34), 0.44, 0.02)
        if not stamp("faucet_gooseneck", 0.22, 0.36, 0.24, u=sink_u, v=0.15, y0=0.905):
            cyl("brass", sink_u, 0.11, 0.92, 0.018, 0.30, 8)
            part("brass", sink_u, 0.11, 1.20, 0.03, 0.16, 0.028)
        hob_span = max(solid_spans, key=lambda sp: sp[1] - sp[0], default=None)
        if hob_span is not None and (hob_span[1] - hob_span[0]) >= 0.64:
            hob_u = (hob_span[0] + hob_span[1]) / 2 if win_spans else w / 4
            hob_u = max(hob_span[0] + 0.33, min(hob_span[1] - 0.33, hob_u))
            part("appliance", hob_u, 0.12, 0.905, 0.58, 0.44, 0.018)
            for bx in (-0.14, 0.14):
                for bz in (0.24, 0.42):
                    cyl("brass", hob_u + bx, bz, 0.924, 0.065, 0.014, 12)
            part("appliance", hob_u, 0.02, 1.62, min(0.66, hob_span[1] - hob_span[0] - 0.02), 0.44, 0.08)
            part("appliance", hob_u, 0.02, 1.70, 0.24, 0.24, 0.56)
        else:
            hob_u = max(-w / 2 + 0.34, min(w / 2 - 0.34, w / 4 if sink_u <= 0 else -w / 4))
            part("appliance", hob_u, 0.12, 0.905, 0.54, 0.42, 0.018)
            for bx in (-0.12, 0.12):
                for bz in (0.24, 0.40):
                    cyl("brass", hob_u + bx, bz, 0.924, 0.06, 0.014, 12)
    elif iid == "bar_counter":
        # Sculptural waterfall stone island + warm under-counter LED strip + collision-checked barstools
        part("joinery", 0, 0.02, 0.0, w - 0.08, d * 0.72, 0.94)
        part("counter", 0, 0, 0.94, w, d, 0.06)
        part("counter", -w / 2 + 0.03, 0, 0.0, 0.06, d, 0.94)
        part("counter", w / 2 - 0.03, 0, 0.0, 0.06, d, 0.94)
        part("light", 0, d * 0.72, 0.88, w - 0.16, 0.03, 0.03)
        for su in (-w * 0.26, 0.0, w * 0.26):
            for v_try in (d + 0.22, d + 0.16):
                wx, wz = to_world(su, v_try, 0.0)
                if _chair_clear(wx, wz, 0.19):
                    if not stamp("bar_stool", 0.38, 0.92, 0.38, u=su, v=v_try, drot=math.pi):
                        cyl("metal", su, v_try, 0.0, 0.028, 0.68, 8)
                        cyl("uph", su, v_try, 0.68, 0.18, 0.08, 14)
                    break
    elif iid.startswith("fridge"):
        if stamp("fridge_modern", w, h, d):
            return
        part("appliance", 0, 0, 0.0, w, d, h)
        part("metal", -w * 0.06, d, h * 0.52, 0.02, 0.03, 0.55)
    elif iid == "wfh_desk":
        part("joinery", 0, 0, 0.73, w, d, 0.04)
        for su in (-1, 1):
            part("metal", su * (w / 2 - 0.08), 0.1, 0.0, 0.05, d - 0.2, 0.73)
        part("screen", -0.26, 0.14, 0.86, 0.52, 0.03, 0.32)
        part("screen", 0.28, 0.14, 0.86, 0.52, 0.03, 0.32)
        part("metal", 0.0, 0.38, 0.77, 0.42, 0.14, 0.014)
        cyl("light", -w / 2 + 0.14, 0.20, 0.77, 0.085, 0.34, 10)
    elif iid.startswith(("desk", "study_desk", "console", "mirror_console", "dresser", "dressing")):
        if iid.startswith(("desk", "study_desk")):
            if stamp("study_desk", w, 1.15, d):
                return
        elif iid == "console":
            if stamp("console_sideboard", w, 1.15, d):
                return
        part("joinery", 0, 0, 0.72, w, d, 0.04)
        part("joinery", -w / 2 + 0.22, 0, 0.0, 0.40, d, 0.72)
        part("brass", -w / 2 + 0.22, d - 0.005, 0.56, 0.14, 0.018, 0.016)
        part("brass", -w / 2 + 0.22, d - 0.005, 0.32, 0.14, 0.018, 0.016)
        part("metal", w / 2 - 0.04, 0.02, 0.0, 0.04, d - 0.04, 0.72)
        if iid.startswith(("dresser", "dressing", "mirror_console")):
            # Backlit brass-framed vanity mirror + perfume tray + ceramic vase
            part("light", 0, 0.012, 0.94, w * 0.74, 0.018, 0.88)
            part("metal", 0, 0.02, 0.96, w * 0.70, 0.02, 0.84)
            part("glass", 0, 0.03, 0.98, w * 0.65, 0.02, 0.80)
            part("brass", w * 0.18, d * 0.36, 0.76, 0.26, 0.18, 0.02)
            cyl("ceramic", -w * 0.24, d * 0.46, 0.76, 0.055, 0.22, 10)
        else:
            part("brass", -w * 0.18, d * 0.34, 0.76, 0.28, 0.18, 0.02)
            cyl("ceramic", w * 0.22, d * 0.52, 0.76, 0.065, 0.26, 12)
            cyl("leaf", w * 0.22, d * 0.52, 1.02, 0.13, 0.20, 10)
    elif iid.startswith("task_chair"):
        if stamp("task_chair", w, max(h, 0.96), d):
            return
        part("uph", 0, 0.05, 0.42, 0.48, 0.45, 0.08)
        part("uph", 0, 0, 0.5, 0.45, 0.06, 0.5)
        part("metal", 0, 0.25, 0.0, 0.06, 0.06, 0.42)
    elif iid.startswith("nightstand"):
        if stamp("nightstand_modern", w, max(h, 0.96), d):
            return
        part("metal", 0, 0.04, 0.0, w - 0.06, d - 0.06, 0.05)
        part("joinery", 0, 0, 0.05, w, d, h - 0.05)
    elif iid.startswith("rug"):
        if iid == "rug_round":
            cyl("rug", 0, d / 2, 0.022, min(w, d) / 2, 0.012, 24)
        else:
            part("rug", 0, 0, 0.022, w, d, 0.012)
    elif iid in ("plant_tall", "plant_small"):
        ph = max(h, 1.48) if iid == "plant_tall" else max(h, 0.62)
        pw = min(w, d)
        if stamp("plant_fiddle", pw, ph, pw):
            return
        pot_r = min(w, d) * 0.36
        cyl("ceramic", 0, d / 2, 0.04, pot_r, 0.35, 14)
    elif iid == "floor_lamp":
        if stamp("floor_lamp_arc", w, max(h, 1.78), d):
            return
        cyl("metal", 0, d / 2, 0.0, min(w, d) * 0.36, 0.03, 12)
        cyl("metal", 0, d / 2, 0.03, 0.018, max(0.8, h - 0.36), 8)
        cyl("light", 0, d / 2, max(0.85, h - 0.34), min(w, d) * 0.42, 0.28, 14)
    elif iid in ("chandelier", "pendant_light"):
        y_top = max(base + 2.0, base + ceil_h - 0.05)
        drop = 0.62 if iid == "chandelier" else 0.72
        span_c = min(w, 0.85) if iid == "chandelier" else 0.65
        if stamp("pendant_chandelier", span_c, drop, span_c, y0=(y_top - drop - base)):
            return
        x, z = to_world(0, d / 2, 0.0)
        b.cylinder(node, m("metal"), (x, y_top - drop, z), 0.018, drop, 8)
    elif iid == "wall_art":
        # Gallery frame with linen mat board, inner canvas & subtle brass picture light
        part("joinery", 0, 0.0, 1.15, w, 0.035, h)
        part("linen", 0, 0.022, 1.19, max(0.24, w - 0.08), 0.018, max(0.24, h - 0.08))
        part("art", 0, 0.032, 1.25, max(0.18, w - 0.20), 0.022, max(0.18, h - 0.20))
        part("brass", 0, 0.03, 1.15 + h + 0.05, min(0.62, w * 0.52), 0.08, 0.025)
        part("light", 0, 0.07, 1.15 + h + 0.035, min(0.56, w * 0.46), 0.03, 0.018)
    elif iid == "mirror_full":
        part("metal", 0, 0.0, 0.05, w, 0.04, h)
        part("glass", 0, 0.025, 0.10, w - 0.08, 0.02, h - 0.10)
    elif iid == "mirror_round":
        part("metal", 0, 0.0, 1.15, w, 0.04, h)
        part("glass", 0, 0.025, 1.20, w - 0.08, 0.02, h - 0.08)
    elif iid == "wall_shelf":
        part("joinery", 0, 0.0, 1.45, w, d, 0.045)
    elif iid == "ac_split":
        part("ceramic", 0, 0.0, 2.25, w, d, h)
    elif iid == "tv_wall":
        part("screen", 0, 0.0, 1.22, w, 0.05, h)
    elif iid == "chimney":
        part("appliance", 0, 0.0, 1.65, w, d, 0.18)
        part("appliance", 0, 0.0, 1.83, 0.30, 0.28, 0.55)
    elif iid == "urli":
        cyl("brass", 0, d / 2, 0.0, min(w, d) * 0.46, 0.22, 16)
        cyl("flower_yellow", 0, d / 2, 0.20, min(w, d) * 0.36, 0.04, 12)
    elif iid == "floor_vase":
        cyl("accent", 0, d / 2, 0.0, min(w, d) * 0.42, h, 14)
    elif iid == "jaali_screen":
        part("joinery", 0, 0, 0.0, w, 0.06, 0.08)
        part("joinery", 0, 0, h - 0.08, w, 0.06, 0.08)
        bars = max(5, int(w / 0.16))
        for k in range(bars):
            u = -w / 2 + (k + 0.5) * (w / bars)
            part("joinery", u, 0.01, 0.08, 0.04, 0.04, h - 0.16)
    elif iid == "bathtub":
        if stamp("bathtub_freestanding", w, max(h, 0.88), d):
            return
        part("ceramic", 0, 0, 0.0, w, d, h - 0.04)
    elif iid.startswith(("wc",)):
        if stamp("toilet_modern", w, 0.88, d):
            return
        part("ceramic", 0, 0.0, 0.0, w * 0.78, 0.16, 0.86)
    elif iid.startswith(("basin", "utility_sink")):
        win_sill = _back_window_min_sill(2.20)
        van_h = min(1.92, max(1.55, win_sill - 0.04)) if (win_sill is not None and win_sill >= 1.55) else 1.92
        if stamp("vanity_basin", w, van_h, d):
            return
        part("joinery", 0, 0, 0.36, w, d - 0.02, 0.46)
    elif iid.startswith("shower"):
        # Raised stone tray + rain shower column + glass screen + lit niche (trimmed beneath high ventilators!)
        win_sill = _back_window_min_sill(2.40)
        screen_top = min(2.13, max(1.70, win_sill - 0.05)) if (win_sill is not None and win_sill >= 1.65) else 2.13
        glass_h = screen_top - 0.05
        part("counter", 0, 0, 0.0, w, d, 0.05)
        part("glass", 0, d - 0.02, 0.05, w, 0.018, glass_h)
        part("metal", 0, d - 0.02, screen_top, w, 0.034, 0.034)
        part("brass", w * 0.34, d - 0.01, 0.96, 0.022, 0.045, 0.30)
        cyl("brass", 0, 0.06, 0.95, 0.018, max(0.70, screen_top - 1.03), 8)
        cyl("brass", 0, 0.22, screen_top - 0.08, 0.12, 0.024, 14)
        part("light", -w * 0.32, 0.015, 1.18, 0.34, 0.025, 0.24)
    elif iid.startswith(("washer", "air_purifier")):
        part("appliance", 0, 0, 0.0, w, d, h)
    elif iid.startswith("mandir"):
        if iid != "mandir_wall" and stamp("mandir_arch", w, max(h, 2.02), d):
            return
        y0 = 1.05 if iid == "mandir_wall" else 0.0
        part("joinery" if iid != "mandir_corian" else "ceramic", 0, 0, y0, w, d, 0.8 if y0 == 0 else 0.12)
        part("brass", 0, 0.05, y0 + (0.8 if y0 == 0 else 0.12), w * 0.8, d * 0.7, 0.82)
        part("joinery" if iid != "mandir_corian" else "ceramic", 0, 0, y0 + (1.62 if y0 == 0 else 0.94), w + 0.05, d + 0.05, 0.08)
    elif iid == "diya_stand":
        cyl("brass", 0, d / 2, 0.0, 0.14, 0.04, 12)
        cyl("brass", 0, d / 2, 0.04, 0.022, h - 0.16, 8)
        cyl("light", 0, d / 2, h - 0.12, 0.11, 0.08, 12)
    else:
        part("joinery", 0, 0, 0.0, w, d, max(h, 0.1))


def _room_architectural_details(
    b: Builder,
    plan: FloorPlan,
    level: Level,
    room: Room,
    base: float,
    spec: dict[str, Any],
    items: list[dict[str, Any]],
    accents: dict[str, str],
) -> None:
    """Build 3D architectural interior details for one room with full collision awareness:
    accent wall relief (fluted slats / wainscoting) + framed wall art,
    window curtains / blinds, skirting & crown, collision-free floor lamp / AC /
    switchplate / bathroom mirror, false ceiling + lighting, area rug & corner plants."""
    from aip.engines.interior.engine import (
        _door_obstacles,
        effective_item_height,
        inner_room_box,
        occupied_envelope,
        window_openings_for_room,
    )
    from aip.engines.interior.studio import CEILING_HUNG, FLOOR_LAYING, WALL_MOUNTED

    tag = b.p.room_tags.get(room.id)
    if not tag:
        return
    node_int = f"level_{level.index}/furniture"
    node_ceil = f"level_{level.index}/ceilings"
    node_light = f"level_{level.index}/lights"
    h_room = level.floor_to_floor - SLAB
    box = room.bbox
    inner = inner_room_box(plan, room, clearance=0.015)
    cx, cy = box.centre.x, box.centre.y
    w_rm, d_rm = box.width, box.height
    door_boxes = [o.box for o in _door_obstacles(plan, room)]

    def _hit(a: BoundingBox, o: BoundingBox, tol: float = 0.01) -> bool:
        return not (
            a.max_x <= o.min_x + tol
            or o.max_x <= a.min_x + tol
            or a.max_y <= o.min_y + tol
            or o.max_y <= a.min_y + tol
        )

    def _item_box(it: dict[str, Any]) -> BoundingBox:
        rot_deg = float(it.get("rotation") or 0.0)
        swapped = abs(math.sin(math.radians(rot_deg))) > 0.5
        iw, idp = float(it.get("w") or 0.6), float(it.get("d") or 0.6)
        rw, rd = (idp, iw) if swapped else (iw, idp)
        ix, iy = float(it.get("x") or 0.0), float(it.get("y") or 0.0)
        fp = BoundingBox(ix - rw / 2, iy - rd / 2, ix + rw / 2, iy + rd / 2)
        return occupied_envelope(str(it.get("item_id") or ""), fp, rot_deg)

    solid_items: list[tuple[dict[str, Any], BoundingBox, float]] = []
    for it in items:
        iid = str(it.get("item_id") or "")
        if iid in CEILING_HUNG or iid in FLOOR_LAYING:
            continue
        fp = _item_box(it)
        eff_h = effective_item_height(iid, float(it.get("h") or 0.8))
        solid_items.append((it, fp, eff_h))

    extra_floor_obstacles: list[BoundingBox] = []

    def _wall_room_span(wall) -> tuple[float, float, Vec2, Vec2, float]:
        dvec = wall.end - wall.start
        wlen = dvec.length
        unit = dvec.normalised()
        yaw = _yaw(unit)
        n = Vec2(-unit.y, unit.x)
        ts = [(p - wall.start).dot(unit) for p in room.polygon]
        u0, u1 = max(0.0, min(ts)), min(wlen, max(ts))
        mid_w = wall.start + unit * ((u0 + u1) / 2)
        if (room.centre - mid_w).dot(n) < 0:
            n = n * -1
        # Inset slightly from perpendicular room walls so moldings/curtains/art stay cleanly inside
        return u0 + 0.08, u1 - 0.08, unit, n, yaw

    def _subtract_intervals(u_lo: float, u_hi: float, blocked: list[tuple[float, float]], min_len: float = 0.20) -> list[tuple[float, float]]:
        if u_hi <= u_lo:
            return []
        b_sorted = sorted((max(u_lo, a), min(u_hi, b_)) for a, b_ in blocked if b_ > u_lo and a < u_hi)
        cur = u_lo
        spans: list[tuple[float, float]] = []
        for a, b_ in b_sorted:
            if a - cur >= min_len:
                spans.append((cur, a))
            cur = max(cur, b_)
        if u_hi - cur >= min_len:
            spans.append((cur, u_hi))
        return spans

    def _wall_opening_blocks(wall, pad: float = 0.08) -> list[tuple[float, float]]:
        wlen = (wall.end - wall.start).length
        return [
            (op.position * wlen - op.width / 2 - pad, op.position * wlen + op.width / 2 + pad)
            for op in wall.openings
        ]

    def _wall_furniture_blocks(wall, unit: Vec2, n: Vec2, min_height: float, pad: float = 0.08) -> list[tuple[float, float]]:
        blocks: list[tuple[float, float]] = []
        reach = wall.thickness / 2 + 0.50
        for _it, fp, eff_h in solid_items:
            if eff_h < min_height:
                continue
            corners = [
                Vec2(fp.min_x, fp.min_y),
                Vec2(fp.max_x, fp.min_y),
                Vec2(fp.max_x, fp.max_y),
                Vec2(fp.min_x, fp.max_y),
            ]
            ndists = [(c - wall.start).dot(n) for c in corners]
            if min(ndists) > reach or max(ndists) < -0.10:
                continue
            us = [(c - wall.start).dot(unit) for c in corners]
            blocks.append((min(us) - pad, max(us) + pad))
        return blocks

    # Track accent art span so AC/switchplate never overlap placed art or picture light
    art_wall_span: tuple[str, float, float] | None = None

    # 1. Accent wall 3D treatment (fluted timber slats / wainscoting) + collision-free Wall Art
    wt = spec.get("wall_treatment", "plaster")
    art_style = spec.get("wall_art", "none")
    has_art_item = any(x.get("item_id") == "wall_art" for x in items)
    if not room.type.is_wet and not room.type.is_outdoor:
        for wall in level.walls:
            if accents.get(wall.id) != room.id or wall.length < 1.2:
                continue
            u_lo, u_hi, unit, n, yaw = _wall_room_span(wall)
            if u_hi - u_lo < 1.0:
                continue
            open_blocks = _wall_opening_blocks(wall, pad=0.06)
            clear_wall_spans = _subtract_intervals(u_lo, u_hi, open_blocks, min_len=0.35)
            face_off = wall.thickness / 2 + 0.025
            if wt == "fluted_wood":
                for s0, s1 in clear_wall_spans:
                    slat_n = min(32, max(3, int((s1 - s0 - 0.08) / 0.11)))
                    for k in range(slat_n):
                        t_along = s0 + 0.04 + (k + 0.5) * ((s1 - s0 - 0.08) / slat_n)
                        pt = wall.start + unit * t_along + n * face_off
                        b.box(node_int, f"int_joinery_{tag}", (pt.x, base + h_room / 2, -pt.y), (0.032, h_room - 0.16, 0.028), yaw)
            elif wt == "wainscoting":
                for s0, s1 in clear_wall_spans:
                    slen = s1 - s0
                    pt_m = wall.start + unit * ((s0 + s1) / 2) + n * face_off
                    b.box(node_int, f"int_accent_{tag}", (pt_m.x, base + 1.05, -pt_m.y), (slen, 0.055, 0.03), yaw)
                    b.box(node_int, f"int_accent_{tag}", (pt_m.x, base + 0.08, -pt_m.y), (slen, 0.12, 0.025), yaw)
                    panels = max(1, min(5, int((slen - 0.16) / 0.85)))
                    pw = (slen - 0.12) / panels
                    for k in range(panels):
                        u_c = s0 + 0.06 + (k + 0.5) * pw
                        p_c = wall.start + unit * u_c + n * (face_off + 0.006)
                        b.box(node_int, f"int_ceiling_{tag}", (p_c.x, base + 0.58, -p_c.y), (max(0.18, pw - 0.14), 0.64, 0.015), yaw)
            # Framed wall art ONLY on a span clear of openings AND tall furniture (h >= 1.28 m: wardrobes, TVs, bookshelves, dressers)
            if art_style != "none" and not has_art_item:
                tall_blocks = _wall_furniture_blocks(wall, unit, n, min_height=1.28, pad=0.10)
                art_spans = _subtract_intervals(u_lo, u_hi, open_blocks + tall_blocks, min_len=1.05)
                if art_spans:
                    s0, s1 = max(art_spans, key=lambda sp: sp[1] - sp[0])
                    span_w = s1 - s0
                    mid_u = (s0 + s1) / 2
                    mid_pt = wall.start + unit * mid_u
                    art_off = face_off + (0.03 if wt == "fluted_wood" else 0.015)
                    used_half = 0.0
                    if art_style == "gallery" and span_w >= 2.15:
                        for du in (-0.64, 0.0, 0.64):
                            pt = mid_pt + unit * du + n * art_off
                            b.box(node_int, f"int_joinery_{tag}", (pt.x, base + 1.60, -pt.y), (0.50, 0.68, 0.03), yaw)
                            b.box(node_int, f"int_art_{tag}", (pt.x + n.x * 0.012, base + 1.60, -(pt.y + n.y * 0.012)), (0.40, 0.58, 0.02), yaw)
                        used_half = 0.92
                    elif art_style == "botanical" and span_w >= 1.65:
                        for du in (-0.38, 0.38):
                            pt = mid_pt + unit * du + n * art_off
                            b.box(node_int, f"int_joinery_{tag}", (pt.x, base + 1.60, -pt.y), (0.58, 0.78, 0.03), yaw)
                            b.box(node_int, f"int_art_{tag}", (pt.x + n.x * 0.012, base + 1.60, -(pt.y + n.y * 0.012)), (0.48, 0.68, 0.02), yaw)
                        used_half = 0.72
                    else:
                        aw = min(1.30, span_w - 0.24)
                        pt = mid_pt + n * art_off
                        b.box(node_int, f"int_joinery_{tag}", (pt.x, base + 1.60, -pt.y), (aw, 0.82, 0.032), yaw)
                        b.box(node_int, f"int_linen_{tag}", (pt.x + n.x * 0.010, base + 1.60, -(pt.y + n.y * 0.010)), (aw - 0.09, 0.73, 0.02), yaw)
                        b.box(node_int, f"int_art_{tag}", (pt.x + n.x * 0.016, base + 1.60, -(pt.y + n.y * 0.016)), (aw - 0.22, 0.60, 0.02), yaw)
                        lp = mid_pt + n * (art_off + 0.055)
                        b.box(node_light, f"int_metal_{tag}", (lp.x, base + 2.08, -lp.y), (min(0.60, aw * 0.50), 0.024, 0.06), yaw)
                        b.box(node_light, f"int_light_{tag}", (lp.x, base + 2.065, -lp.y), (min(0.54, aw * 0.44), 0.018, 0.03), yaw)
                        used_half = aw / 2 + 0.06
                    # Flanking brass wall sconces ONLY when clear span comfortably accommodates them!
                    if span_w >= used_half * 2 + 0.72 and spec.get("fixture", "pendant") in ("sconces", "chandelier", "pendant"):
                        span_s = min(used_half + 0.28, span_w / 2 - 0.16)
                        for side_sc in (-1, 1):
                            sp = mid_pt + unit * (side_sc * span_s) + n * (face_off + 0.032)
                            b.box(node_light, f"int_metal_{tag}", (sp.x, base + 1.64, -sp.y), (0.07, 0.26, 0.035), yaw)
                            b.cylinder(node_light, f"int_light_{tag}", (sp.x + n.x * 0.03, base + 1.50, -(sp.y + n.y * 0.03)), 0.036, 0.28, 10)
                        used_half = span_s + 0.12
                    art_wall_span = (wall.id, mid_u - used_half - 0.15, mid_u + used_half + 0.15)
            break

    # 2. Window treatments (drapes / blinds / roman shades) — clamped inside room corners & clear of furniture!
    curtain_kind = spec.get("curtains", "none")
    if curtain_kind != "none" and not room.type.is_wet and not room.type.is_outdoor:
        for wall in level.walls:
            if room.id not in wall.rooms:
                continue
            dvec = wall.end - wall.start
            if dvec.length < 0.4:
                continue
            u_lo, u_hi, unit, n, yaw = _wall_room_span(wall)
            if u_hi - u_lo < 0.4:
                continue
            in_off = wall.thickness / 2 + 0.070
            furn_blocks_near_wall = _wall_furniture_blocks(wall, unit, n, min_height=0.35, pad=0.05)
            for op in wall.openings:
                if not op.kind.is_glazed:
                    continue
                cu = op.position * dvec.length
                if cu < u_lo - 0.15 or cu > u_hi + 0.15:
                    continue
                ww = op.width
                head = min(op.head_height, h_room - 0.10)
                sill = min(op.sill_height, head - 0.20)
                rod_y = min(h_room - 0.14, head + 0.10)
                if curtain_kind in ("sheer_linen", "blackout_velvet"):
                    # Strictly clamp curtain rod & finials inside room's perpendicular inner walls!
                    rod_lo = max(u_lo + 0.04, cu - ww / 2 - 0.24)
                    rod_hi = min(u_hi - 0.04, cu + ww / 2 + 0.24)
                    if rod_hi - rod_lo < 0.40:
                        continue
                    rod_w = rod_hi - rod_lo
                    rod_mid_u = (rod_lo + rod_hi) / 2
                    rp = wall.start + unit * rod_mid_u + n * in_off
                    b.box(node_int, f"int_metal_{tag}", (rp.x, base + rod_y, -rp.y), (rod_w, 0.024, 0.026), yaw)
                    for fu in (rod_lo, rod_hi):
                        fp = wall.start + unit * fu + n * in_off
                        b.blob(node_int, f"int_metal_{tag}", (fp.x, base + rod_y, -fp.y), 0.028, 1.0)
                    # Check if furniture sits beneath the window; if so, use clean sill-length drapes!
                    has_under_furn = any(fb_hi > rod_lo and fb_lo < rod_hi for fb_lo, fb_hi in furn_blocks_near_wall)
                    y_bot = max(0.04, sill - 0.04) if (has_under_furn and sill >= 0.45) else 0.04
                    drop_h = max(0.35, rod_y - y_bot)
                    panel_w = min(rod_w * 0.26, max(0.18, ww * (0.24 if curtain_kind == "blackout_velvet" else 0.20)))
                    panel_d = 0.055 if curtain_kind == "blackout_velvet" else 0.040
                    folds = 3
                    fold_w = panel_w / folds
                    if curtain_kind == "blackout_velvet" and ww >= 0.9:
                        sp_v = wall.start + unit * rod_mid_u + n * (in_off - 0.032)
                        b.box(node_int, f"int_linen_{tag}", (sp_v.x, base + y_bot + drop_h / 2, -sp_v.y), (max(0.3, rod_w - 0.08), drop_h, 0.014), yaw)
                    for base_u in (rod_lo + panel_w / 2 + 0.02, rod_hi - panel_w / 2 - 0.02):
                        for fk in range(folds):
                            du = (fk - (folds - 1) / 2) * fold_w
                            ripple = 0.014 if fk % 2 == 0 else -0.011
                            pp = wall.start + unit * (base_u + du) + n * (in_off + ripple)
                            b.box(node_int, f"int_curtain_{tag}", (pp.x, base + y_bot + drop_h / 2, -pp.y), (fold_w * 0.86, drop_h, panel_d), yaw)
                elif curtain_kind == "wooden_blinds":
                    wh = max(0.3, head - sill)
                    slats = max(4, min(10, int(wh / 0.12)))
                    bw = min(ww - 0.06, u_hi - u_lo - 0.04)
                    if bw >= 0.25:
                        bp = wall.start + unit * max(u_lo + bw / 2, min(u_hi - bw / 2, cu)) + n * (wall.thickness / 2 + 0.028)
                        for k in range(slats):
                            sy = sill + (k + 0.5) * (wh / slats)
                            b.box(node_int, f"int_joinery_{tag}", (bp.x, base + sy, -bp.y), (bw, 0.035, 0.028), yaw)
                elif curtain_kind == "roman_shades":
                    wh = max(0.3, head - sill) * 0.36
                    bw = min(ww + 0.04, u_hi - u_lo - 0.04)
                    if bw >= 0.25:
                        bp = wall.start + unit * max(u_lo + bw / 2, min(u_hi - bw / 2, cu)) + n * (wall.thickness / 2 + 0.04)
                        b.box(node_int, f"int_curtain_{tag}", (bp.x, base + head - wh / 2, -bp.y), (bw, wh, 0.036), yaw)

    # 2b. Skirting, Crown Moulding, Floor Lamp, Split AC & Wall Switchplate (independent of curtains!)
    if not room.type.is_wet and not room.type.is_outdoor:
        for wall in level.walls:
            if room.id not in wall.rooms or wall.length < 0.8:
                continue
            u_lo, u_hi, unit, n, yaw = _wall_room_span(wall)
            if u_hi - u_lo < 0.5:
                continue
            clear_sk = _subtract_intervals(u_lo, u_hi, _wall_opening_blocks(wall, pad=0.05), min_len=0.30)
            for s0, s1 in clear_sk:
                sk = wall.start + unit * ((s0 + s1) / 2) + n * (wall.thickness / 2 + 0.009)
                b.box(node_int, f"int_joinery_{tag}", (sk.x, base + 0.045, -sk.y), (s1 - s0, 0.09, 0.016), yaw)
            cr = wall.start + unit * ((u_lo + u_hi) / 2) + n * (wall.thickness / 2 + 0.010)
            b.box(node_int, f"int_accent_{tag}", (cr.x, base + h_room - 0.055, -cr.y), (u_hi - u_lo, 0.065, 0.020), yaw)

        # Designer brass & warm-linen sculptural floor lamp ONLY in a collision-free inner corner!
        if room.type in (RoomType.LIVING, RoomType.FAMILY, RoomType.MASTER_BEDROOM) and room.area >= 11.0:
            has_flamp = any("lamp" in str(x.get("item_id", "")) for x in items)
            if not has_flamp:
                lamp_corners = [
                    (inner.min_x + 0.28, inner.max_y - 0.28),
                    (inner.max_x - 0.28, inner.max_y - 0.28),
                    (inner.min_x + 0.28, inner.min_y + 0.28),
                    (inner.max_x - 0.28, inner.min_y + 0.28),
                ]
                for lx, ly in lamp_corners:
                    lfp = BoundingBox(lx - 0.24, ly - 0.24, lx + 0.24, ly + 0.24)
                    if any(_hit(lfp, fp, tol=-0.03) for _it, fp, _h in solid_items):
                        continue
                    if any(_hit(lfp, dz, tol=-0.02) for dz in door_boxes):
                        continue
                    # Grounded base + continuous stem (0.04 -> 1.42 m) + linen shade (1.36 -> 1.70 m)
                    b.cylinder(node_int, f"int_metal_{tag}", (lx, base + 0.012, -ly), 0.15, 0.028, 14)
                    b.cylinder(node_int, f"int_metal_{tag}", (lx, base + 0.040, -ly), 0.015, 1.38, 10)
                    b.cylinder(node_light, f"int_light_{tag}", (lx, base + 1.36, -ly), 0.19, 0.34, 16)
                    extra_floor_obstacles.append(BoundingBox(lx - 0.30, ly - 0.30, lx + 0.30, ly + 0.30))
                    break

        # Split AC (skip if user already has ac_split; strictly clear of openings, tall cabinetry & art!)
        has_ac_item = any(x.get("item_id") == "ac_split" for x in items)
        if not has_ac_item and room.type in (RoomType.LIVING, RoomType.FAMILY, RoomType.MASTER_BEDROOM, RoomType.BEDROOM, RoomType.GUEST_BEDROOM, RoomType.STUDY) and room.area >= 9.0:
            for wall in level.walls:
                if room.id not in wall.rooms or wall.length < 1.8:
                    continue
                u_lo, u_hi, unit, n, yaw = _wall_room_span(wall)
                blocks = _wall_opening_blocks(wall, pad=0.12) + _wall_furniture_blocks(wall, unit, n, min_height=h_room - 0.70, pad=0.12)
                if art_wall_span and art_wall_span[0] == wall.id:
                    blocks.append((art_wall_span[1], art_wall_span[2]))
                ac_spans = _subtract_intervals(u_lo, u_hi, blocks, min_len=1.10)
                if not ac_spans:
                    continue
                s0, s1 = max(ac_spans, key=lambda sp: sp[1] - sp[0])
                ac_u = (s0 + s1) / 2
                ac_p = wall.start + unit * ac_u + n * (wall.thickness / 2 + 0.105)
                b.box(node_int, f"int_ceiling_{tag}", (ac_p.x, base + h_room - 0.34, -ac_p.y), (0.92, 0.26, 0.20), yaw)
                b.box(node_int, f"int_metal_{tag}", (ac_p.x + n.x * 0.10, base + h_room - 0.42, -(ac_p.y + n.y * 0.10)), (0.80, 0.042, 0.014), yaw)
                break

        # Slim brushed wall switchplate at 1.18 m strictly beside a door jamb on a solid wall strip!
        sw_placed = False
        for wall in level.walls:
            if sw_placed or room.id not in wall.rooms or wall.length < 1.2:
                continue
            door_ops = [op for op in wall.openings if op.kind.is_door]
            if not door_ops:
                continue
            u_lo, u_hi, unit, n, yaw = _wall_room_span(wall)
            wlen = (wall.end - wall.start).length
            blocks = _wall_opening_blocks(wall, pad=0.10) + _wall_furniture_blocks(wall, unit, n, min_height=1.05, pad=0.10)
            solid_sw = _subtract_intervals(u_lo, u_hi, blocks, min_len=0.22)
            if not solid_sw:
                continue
            # Pick the clear point closest to a door jamb (~18 cm beside frame)
            best_u = None
            best_dist = 999.0
            for dop in door_ops:
                du = dop.position * wlen
                for target_u in (du - dop.width / 2 - 0.18, du + dop.width / 2 + 0.18):
                    for s0, s1 in solid_sw:
                        cand_u = max(s0 + 0.08, min(s1 - 0.08, target_u))
                        if s0 + 0.06 <= cand_u <= s1 - 0.06:
                            dist = abs(cand_u - target_u)
                            if dist < best_dist:
                                best_dist = dist
                                best_u = cand_u
            if best_u is not None and best_dist <= 0.65:
                sw_p = wall.start + unit * best_u + n * (wall.thickness / 2 + 0.008)
                b.box(node_int, f"int_ceiling_{tag}", (sw_p.x, base + 1.18, -sw_p.y), (0.12, 0.085, 0.012), yaw)
                b.box(node_int, f"int_metal_{tag}", (sw_p.x + n.x * 0.006, base + 1.18, -(sw_p.y + n.y * 0.006)), (0.08, 0.04, 0.008), yaw)
                sw_placed = True

    # Bathroom backlit LED vanity mirror ONLY when no vanity_basin/basin/mirror asset already provides one!
    has_bath_mirror = any(
        str(x.get("item_id", "")) in ("basin", "vanity_basin", "utility_sink", "mirror_full", "mirror_round")
        for x in items
    )
    if room.type.is_wet and not has_bath_mirror and room.area >= 2.2:
        for wall in level.walls:
            if room.id not in wall.rooms or wall.length < 1.1:
                continue
            u_lo, u_hi, unit, n, yaw = _wall_room_span(wall)
            blocks = _wall_opening_blocks(wall, pad=0.10) + _wall_furniture_blocks(wall, unit, n, min_height=1.25, pad=0.10)
            m_spans = _subtract_intervals(u_lo, u_hi, blocks, min_len=0.75)
            if not m_spans:
                continue
            s0, s1 = max(m_spans, key=lambda sp: sp[1] - sp[0])
            mp = wall.start + unit * ((s0 + s1) / 2) + n * (wall.thickness / 2 + 0.022)
            mw = min(0.90, (s1 - s0) - 0.14)
            b.box(node_light, f"int_light_{tag}", (mp.x - n.x * 0.01, base + 1.48, -(mp.y - n.y * 0.01)), (mw + 0.06, 0.84, 0.015), yaw)
            b.box(node_int, "glass", (mp.x + n.x * 0.008, base + 1.48, -(mp.y + n.y * 0.008)), (mw, 0.78, 0.012), yaw)
            break

    # 3. False Ceiling (on toggleable `level_<n>/ceilings`) & Statement Lighting (on `level_<n>/lights`)
    if room.type not in _OPEN_TO_SKY and room.type not in _RAILED and room.area > 2.0:
        ceil_kind = spec.get("ceiling", "plain")
        ceil_y = base + h_room
        # Main ceiling cap slab (thin) so eye-level interior views have a real ceiling!
        b.slab(node_ceil, f"int_ceiling_{tag}", room.polygon, ceil_y - 0.03, ceil_y)

        if ceil_kind == "cove" and w_rm > 1.8 and d_rm > 1.8:
            drop = 0.14
            rim = min(0.42, min(w_rm, d_rm) * 0.16)
            # Four perimeter soffit bands
            b.box(node_ceil, f"int_ceiling_{tag}", (cx, ceil_y - drop / 2, -(box.min_y + rim / 2)), (w_rm, drop, rim))
            b.box(node_ceil, f"int_ceiling_{tag}", (cx, ceil_y - drop / 2, -(box.max_y - rim / 2)), (w_rm, drop, rim))
            b.box(node_ceil, f"int_ceiling_{tag}", (box.min_x + rim / 2, ceil_y - drop / 2, -cy), (rim, drop, max(0.1, d_rm - 2 * rim)))
            b.box(node_ceil, f"int_ceiling_{tag}", (box.max_x - rim / 2, ceil_y - drop / 2, -cy), (rim, drop, max(0.1, d_rm - 2 * rim)))
            if spec.get("cove", True):
                # Emissive cove strips tucked along the inner perimeter
                iw = max(0.2, w_rm - 2 * rim)
                id_ = max(0.2, d_rm - 2 * rim)
                b.box(node_light, f"int_light_{tag}", (cx, ceil_y - drop + 0.03, -(box.min_y + rim + 0.02)), (iw, 0.035, 0.035))
                b.box(node_light, f"int_light_{tag}", (cx, ceil_y - drop + 0.03, -(box.max_y - rim - 0.02)), (iw, 0.035, 0.035))
                b.box(node_light, f"int_light_{tag}", (box.min_x + rim + 0.02, ceil_y - drop + 0.03, -cy), (0.035, 0.035, id_))
                b.box(node_light, f"int_light_{tag}", (box.max_x - rim - 0.02, ceil_y - drop + 0.03, -cy), (0.035, 0.035, id_))
        elif ceil_kind == "rafters":
            along_x = w_rm >= d_rm
            span_n = max(3, min(9, int((w_rm if along_x else d_rm) / 0.78)))
            for k in range(span_n):
                t = (k + 0.5) / span_n
                if along_x:
                    rx = box.min_x + t * w_rm
                    b.box(node_ceil, f"int_joinery_{tag}", (rx, ceil_y - 0.09, -cy), (0.09, 0.14, d_rm - 0.08))
                else:
                    ry = box.min_y + t * d_rm
                    b.box(node_ceil, f"int_joinery_{tag}", (cx, ceil_y - 0.09, -ry), (w_rm - 0.08, 0.14, 0.09))
        elif ceil_kind == "coffered" and w_rm > 2.0 and d_rm > 2.0:
            for frac in (0.33, 0.67):
                b.box(node_ceil, f"int_ceiling_{tag}", (box.min_x + frac * w_rm, ceil_y - 0.08, -cy), (0.14, 0.12, d_rm - 0.06))
                b.box(node_ceil, f"int_ceiling_{tag}", (cx, ceil_y - 0.08, -(box.min_y + frac * d_rm)), (w_rm - 0.06, 0.12, 0.14))
        elif ceil_kind == "minimal_drop":
            b.box(node_ceil, f"int_metal_{tag}", (cx, ceil_y - 0.06, -cy), (min(2.2, w_rm * 0.65), 0.04, 0.045))

        # Statement ceiling fixture (Blender opal-globe chandelier, clustered pendant, track or glow)
        from aip.engines.experience.blender_assets import stamp_asset as _stamp_det

        def _det_mat(slot: str) -> str:
            if slot == "light":
                return f"int_light_{tag}"
            if slot in ("brass", "metal"):
                return f"int_metal_{tag}"
            return slot

        fix = spec.get("fixture", "recessed")
        if fix in ("chandelier", "pendant") and room.area >= 6.5:
            span_c = min(0.92, min(w_rm, d_rm) * 0.24) if fix == "chandelier" else min(0.68, min(w_rm, d_rm) * 0.18)
            drop_c = 0.62 if fix == "chandelier" else 0.68
            if not _stamp_det(b, node_light, "pendant_chandelier", (cx, ceil_y - drop_c, -cy), (span_c, drop_c, span_c), 0.0, _det_mat):
                b.cylinder(node_light, f"int_light_{tag}", (cx, ceil_y - 0.12, -cy), 0.22, 0.06, 16)
        elif fix == "track":
            b.box(node_light, f"int_metal_{tag}", (cx, ceil_y - 0.07, -cy), (min(2.0, w_rm * 0.6), 0.035, 0.04))
            for du in (-0.65, 0.0, 0.65):
                b.cylinder(node_light, f"int_light_{tag}", (cx + du, ceil_y - 0.15, -cy), 0.045, 0.08, 10)
        else:
            b.cylinder(node_light, f"int_light_{tag}", (cx, ceil_y - 0.06, -cy), 0.22, 0.04, 16)
        # Architectural corner downlights on larger rooms for warm depth in twilight walkthroughs
        if room.area >= 12.0 and w_rm >= 3.0 and d_rm >= 3.0:
            for su in (-0.30, 0.30):
                for sv in (-0.30, 0.30):
                    b.cylinder(node_light, f"int_light_{tag}", (cx + su * w_rm, ceil_y - 0.05, -(cy + sv * d_rm)), 0.06, 0.03, 10)

    # 4. Automatic theme Area Rug & Corner Greenery (if not manually overridden by explicit items)
    if not room.type.is_wet and not room.type.is_outdoor and room.type is not RoomType.KITCHEN:
        rug_style = spec.get("rug_style", "none")
        has_rug = any(str(x.get("item_id", "")).startswith("rug") for x in items)
        if rug_style != "none" and not has_rug and room.area >= 7.5:
            rw = min(2.6, max(1.3, w_rm * 0.56))
            rd = min(2.0, max(1.1, d_rm * 0.52))
            # Anchor rug cleanly beneath the room's coffee table, dining table, bed, or sofa!
            rug_x, rug_y = cx, cy
            anchor = next(
                (
                    it for it in items
                    if any(k in str(it.get("item_id", "")) for k in ("coffee_table", "centre_table", "family_table", "dining_", "bed_", "sofa_"))
                ),
                None,
            )
            if anchor is not None:
                rug_x = max(box.min_x + rw / 2 + 0.10, min(box.max_x - rw / 2 - 0.10, float(anchor.get("x", cx))))
                rug_y = max(box.min_y + rd / 2 + 0.10, min(box.max_y - rd / 2 - 0.10, float(anchor.get("y", cy))))
            if rug_style == "round":
                b.cylinder(node_int, f"int_rug_{tag}", (rug_x, base + 0.022, -rug_y), min(rw, rd) * 0.48, 0.012, 28)
            else:
                b.box(node_int, f"int_rug_{tag}", (rug_x, base + 0.028, -rug_y), (rw, 0.012, rd))

        greenery = spec.get("greenery", "balanced")
        has_plant = any("plant" in str(x.get("item_id", "")) for x in items)
        if greenery in ("balanced", "lush") and not has_plant and room.area >= 8.0:
            corners = [
                (inner.min_x + 0.30, inner.min_y + 0.30),
                (inner.max_x - 0.30, inner.max_y - 0.30),
                (inner.max_x - 0.30, inner.min_y + 0.30),
                (inner.min_x + 0.30, inner.max_y - 0.30),
            ]
            want = 2 if (greenery == "lush" and room.area >= 13.0) else 1
            placed_plants = 0
            r_wins_pl = window_openings_for_room(plan, room)
            for px, py in corners:
                if placed_plants >= want:
                    break
                pbox = BoundingBox(px - 0.28, py - 0.28, px + 0.28, py + 0.28)
                if any(_hit(pbox, fp, tol=-0.03) for _it, fp, _h in solid_items):
                    continue
                if any(_hit(pbox, dz, tol=-0.02) for dz in door_boxes):
                    continue
                if any(_hit(pbox, eo, tol=-0.03) for eo in extra_floor_obstacles):
                    continue
                # Avoid blocking glazed windows with tall corner foliage
                from aip.engines.interior.engine import blocks_window_opening as _bwo_pl
                if r_wins_pl and _bwo_pl(pbox, 1.42, r_wins_pl, normal_reach=0.38):
                    continue
                from aip.engines.experience.blender_assets import stamp_asset as _stamp_pl

                if not _stamp_pl(b, node_int, "plant_fiddle", (px, base + 0.01, -py), (0.48, 1.42, 0.48), placed_plants * 1.9):
                    b.cylinder(node_int, "ceramic", (px, base + 0.02, -py), 0.16, 0.34, 10)
                    b.cylinder(node_int, "trunk", (px, base + 0.34, -py), 0.026, 0.56, 6)
                    b.blob(node_int, "leaf", (px, base + 1.00, -py), 0.26, 1.1)
                    b.blob(node_int, "leaf2", (px + 0.07, base + 1.18, -py - 0.05), 0.20, 1.0)
                extra_floor_obstacles.append(pbox)
                placed_plants += 1


def _interiors(b: Builder, plan: FloorPlan, bases: list[float], studio_state: dict[str, Any] | None = None) -> None:
    from aip.engines.interior.engine import _door_obstacles, inner_room_box, window_openings_for_room
    from aip.engines.interior.studio import CEILING_HUNG, FLOOR_LAYING, WALL_MOUNTED

    def _fp_of(it: Any) -> BoundingBox:
        if isinstance(it, dict):
            rot_deg = float(it.get("rotation") or 0.0)
            iw, idp = float(it["w"]), float(it["d"])
            ix, iy = float(it["x"]), float(it["y"])
        else:
            rot_deg = float(it.rotation)
            iw, idp = float(it.width), float(it.depth)
            ix, iy = float(it.x), float(it.y)
        swapped = abs(math.sin(math.radians(rot_deg))) > 0.5
        rw, rd = (idp, iw) if swapped else (iw, idp)
        return BoundingBox(ix - rw / 2, iy - rd / 2, ix + rw / 2, iy + rd / 2)

    def _iid_of(it: Any) -> str:
        return str(it["item_id"]) if isinstance(it, dict) else str(it.item_id)

    if b.p.studio_active and studio_state is not None:
        from aip.engines.interior.studio import resolve_room_items

        for lv in plan.levels:
            if lv.index >= len(bases):
                continue
            accents = _accent_walls(lv, all_habitable=True)
            node = f"level_{lv.index}/furniture"
            ceil_h = lv.floor_to_floor - SLAB
            for room in lv.rooms:
                if room.type is RoomType.SHAFT or len(room.polygon) < 3:
                    continue
                if room.type is RoomType.COURTYARD and lv.index == 0:
                    from aip.engines.experience.blender_assets import stamp_asset as _stamp_ct

                    bb = room.bbox
                    cx_c, cy_c = (bb.min_x + bb.max_x) / 2, (bb.min_y + bb.max_y) / 2
                    span_c = max(1.15, min(2.2, min(bb.width, bb.height) * 0.56))
                    h_c = max(2.4, min(4.2, lv.floor_to_floor * (1.25 if len(plan.levels) > 1 else 0.92)))
                    _stamp_ct(b, node, "courtyard_tree", (cx_c, bases[lv.index] + 0.01, -cy_c), (span_c, h_c, span_c), 0.35)
                    continue
                tag = b.p.room_tags.get(room.id)
                spec = b.p.interior_specs.get(room.id)
                items = resolve_room_items(plan, room, studio_state)
                r_inner = inner_room_box(plan, room, clearance=0.015)
                r_doors = [o.box for o in _door_obstacles(plan, room)]
                r_wins = window_openings_for_room(plan, room)
                solid_fps = [
                    (idx_i, _fp_of(it))
                    for idx_i, it in enumerate(items)
                    if _iid_of(it) not in (CEILING_HUNG | FLOOR_LAYING | WALL_MOUNTED)
                ]
                for idx_i, item in enumerate(items):
                    try:
                        others = [fp for j, fp in solid_fps if j != idx_i]
                        _furniture(
                            b, item, bases[lv.index], node,
                            room_tag=tag, ceil_h=ceil_h,
                            inner_box=r_inner, door_boxes=r_doors,
                            win_openings=r_wins, other_fps=others,
                        )
                    except Exception:  # noqa: BLE001
                        continue
                if spec:
                    try:
                        _room_architectural_details(b, plan, lv, room, bases[lv.index], spec, items, accents)
                    except Exception:  # noqa: BLE001
                        continue
        return

    try:
        from aip.engines.interior.engine import design_interior

        scheme = design_interior(plan)
    except Exception as exc:  # noqa: BLE001 - a model without furniture beats no model
        log_event(logger, "arch3d.interior_failed", plan=plan.id, error=str(exc))
        return
    room_by_id = {r.id: (lv.index, r) for lv in plan.levels for r in lv.rooms}
    for ri in scheme.rooms:
        entry = room_by_id.get(ri.room_id)
        if entry is None:
            continue
        li, room = entry
        if li >= len(bases):
            continue
        node = f"level_{li}/furniture"
        r_inner = inner_room_box(plan, room, clearance=0.015)
        r_doors = [o.box for o in _door_obstacles(plan, room)]
        r_wins = window_openings_for_room(plan, room)
        solid_fps = [
            (idx_i, _fp_of(it))
            for idx_i, it in enumerate(ri.furniture)
            if _iid_of(it) not in (CEILING_HUNG | FLOOR_LAYING | WALL_MOUNTED)
        ]
        for idx_i, item in enumerate(ri.furniture):
            try:
                others = [fp for j, fp in solid_fps if j != idx_i]
                _furniture(
                    b, item, bases[li], node,
                    inner_box=r_inner, door_boxes=r_doors,
                    win_openings=r_wins, other_fps=others,
                )
            except Exception:  # noqa: BLE001 - one odd item must not lose the room
                continue


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def _road(plan: FloorPlan) -> Vec2 | None:
    dirs = plan.site.road_directions
    if not dirs:
        return None
    bearing = math.radians((dirs[0].bearing + plan.site.north_angle) % 360)
    return Vec2(math.sin(bearing), math.cos(bearing))


def build_scene(plan: FloorPlan, *, include_furniture: bool = True, include_ground: bool = True,
                palette_id: str | None = None, colour_text: str | None = None,
                design_id: str | None = None, interior_theme: str | None = None,
                interior_mode: bool = False):
    """The full presentation model as a trimesh Scene.

    Coloured with `palette_id` if given, otherwise with the scheme the palette
    ranking recommends for this plan; `colour_text` (the client's own words)
    adds liked and avoided colours and exact per-surface overrides.
    When the plan carries Interior Studio customisations (or `interior_theme` /
    `interior_mode` is set), every room's floor, walls, accent treatment,
    false ceiling, window drapery, lighting, rugs, plants and edited furniture
    are modelled directly in 3D.
    """
    from aip.engines.experience.palettes import preferences_from_text, resolve

    prefs = preferences_from_text(colour_text) if colour_text else None
    try:
        scheme = resolve(plan, palette_id, prefs)
    except Exception:  # noqa: BLE001 - colour must never stop the model being built
        scheme = None
    palette = Palette(plan.style or "contemporary", scheme)
    has_studio = isinstance((plan.metadata or {}).get("interior_studio"), dict)
    studio_state: dict[str, Any] | None = None
    if has_studio or interior_theme or interior_mode:
        try:
            studio_state = palette.register_interior_studio(plan, interior_theme=interior_theme)
        except Exception as exc:  # noqa: BLE001
            log_event(logger, "arch3d.interior_studio_failed", plan=plan.id, error=str(exc))

    b = Builder(palette)
    road = _road(plan)
    ground_fp = _footprint(plan.levels[0]) if plan.levels else None

    from aip.engines.experience import exteriors, facades

    ex = exteriors.Exterior.parse(design_id)
    if ex is None and design_id not in facades.DESIGNS:
        ex = exteriors.generate(plan, 1)[0]
    # The outside face of each floor's walls takes the design's skin.
    if ex is not None:
        ex, _ = ex.fitted(len(plan.levels) <= 1)
    palette.skins = exteriors.skins(ex, len(plan.levels)) if ex is not None else {}
    if ex is not None:
        if ex.roof == "slab":
            # A slab roof plate is concrete until the design tints it.
            palette.m["ex_roof"] = Material("roof_plate", palette.m["slab"].rgb, 0.9)
        exteriors.recolour(palette, ex)
    # The site after the design: its boundary wall is part of the design.
    if include_ground:
        _site(b, plan, ground_fp, road)

    bases: list[float] = []
    dressed: list[tuple[Level, float, Any]] = []
    y = PLINTH
    for level in plan.levels:
        bases.append(y)
        node = f"level_{level.index}"
        fp = _footprint(level)
        dressed.append((level, y, fp))
        pts = _poly_pts(fp)
        if pts:
            # Floor slab with a projecting band at the edge.
            from shapely.geometry import Polygon

            band = _poly_pts(Polygon([(p.x, p.y) for p in pts]).buffer(DRIP, join_style=2))
            if level.index > 0:
                b.slab(f"{node}/structure", "slab", band, y - SLAB, y)
        for room in level.rooms:
            if room.type is RoomType.SHAFT or len(room.polygon) < 3:
                continue
            b.slab(f"{node}/floors", _room_floor_material(room, palette), room.polygon, y, y + 0.02)
            if not palette.studio_active and room.type not in _OPEN_TO_SKY and room.type not in _RAILED and room.area > 2.0:
                c = room.centre
                b.cylinder(f"{node}/lights", "light", (c.x, y + level.floor_to_floor - SLAB - 0.06, -c.y),
                           0.22, 0.04, 16)
        _walls(b, plan, level, y, f"{node}/structure", road)
        for room in level.rooms:
            if room.type is RoomType.STAIRCASE and level.index < len(plan.levels) - 1:
                _stair(b, room, y, level.floor_to_floor, f"{node}/structure")
        y += level.floor_to_floor

    # The facade: the exterior grammar's design, or a named legacy language.

    try:
        if ex is not None:
            over = exteriors.apply(b, plan, ex, dressed, road, y)
        else:
            over = facades.apply(b, plan, facades.choose(plan, design_id), dressed, road, y)
    except Exception as exc:  # noqa: BLE001 - a plain facade beats no model
        log_event(logger, "arch3d.facade_failed", plan=plan.id, design=design_id, error=str(exc))
        over = {}
    roof_kind = over.get("roof", palette.roof_kind)
    if plan.levels:
        top = plan.levels[-1]
        fp = _footprint(top)
        if roof_kind in ("slab", "butterfly", "gable", "vault", "sawtooth"):
            b.slab("roof", "slab", _poly_pts(fp), y - SLAB, y)
            exteriors.roof(b, roof_kind, fp, y, road, slab_mat="ex_roof" if ex is not None else "slab")
            if roof_kind == "slab":
                _flat_roof_extras(b, top, y)
        elif roof_kind == "pitch":
            b.slab("roof", "slab", _poly_pts(fp), y - SLAB, y)
            facades.pitch_roof(b, fp, y, road)
        elif roof_kind == "hip":
            env = top.envelope()
            b.slab("roof", "slab", _poly_pts(fp), y - SLAB, y)
            _hip_roof(b, env, y)
        else:
            _flat_roof(b, plan, top, y, fp, palette)
        if palette.solar and roof_kind in ("flat", "slab"):
            _solar(b, top, fp, y + (0.18 if roof_kind == "slab" else 0.0))
    if include_furniture:
        _interiors(b, plan, bases, studio_state=studio_state)
    return b.scene()


def export_presentation_glb(plan: FloorPlan, **options: Any) -> bytes:  # options: see build_scene
    scene = build_scene(plan, **options)
    buffer = io.BytesIO()
    scene.export(buffer, file_type="glb")
    data = buffer.getvalue()
    log_event(logger, "arch3d.exported", plan=plan.id, bytes=len(data), nodes=len(scene.geometry))
    return data
