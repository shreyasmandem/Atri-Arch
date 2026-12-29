"""Comprehensive tests for the Interior Design Studio engine, AI chat, 3D geometry & REST API."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from aip.agents.interior_chat import edit_interior_chat
from aip.api.app import app
from aip.api.store import get_plan_store
from aip.domain.brief import default_residence_brief
from aip.engines.architecture.layout import GeneratorConfig, LayoutGenerator
from aip.engines.experience.arch3d import build_scene, export_presentation_glb
from aip.engines.interior.studio import (
    THEMES,
    apply_studio_patch,
    build_studio_snapshot,
    grammar,
    recommended_themes,
)


def _sample_plan():
    brief = default_residence_brief()
    return LayoutGenerator(brief, GeneratorConfig(seed=42)).generate()[0]


def test_interior_grammar_and_themes_complete() -> None:
    plan = _sample_plan()
    g = grammar()
    assert len(THEMES) >= 25
    assert len(g["floors"]) == 14
    assert len(g["wall_treatments"]) == 8
    assert len(g["ceilings"]) == 5
    assert len(g["curtains"]) == 5
    assert len(g["colourways"]) >= 8
    assert len(g["parts"]) >= 12
    ranked = recommended_themes(plan)
    assert len(ranked) >= 25


def test_studio_whole_house_and_per_room_overrides_and_boq() -> None:
    plan = _sample_plan()
    snap0 = build_studio_snapshot(plan)
    assert snap0["rooms"]
    assert snap0["totals"]["total_cost"] > 0

    living = next(r for r in snap0["rooms"] if r["type"] == "living")
    bed = next(r for r in snap0["rooms"] if "bedroom" in r["type"])

    # Switch whole house to Quiet Luxury Travertine (Italian Statuario marble + coffered ceiling)
    _st, changed, _notes = apply_studio_patch(plan, {"scope": "house", "theme_id": "quiet_luxury_travertine"})
    assert changed
    snap1 = build_studio_snapshot(plan)
    assert snap1["active_theme"]["id"] == "quiet_luxury_travertine"

    # Override just the bedroom to Kota floor & fluted wood wall & sage accent
    _st, changed2, _ = apply_studio_patch(plan, {
        "scope": bed["room_id"],
        "finishes": {"floor": "kota", "wall_treatment": "fluted_wood", "accent": "#7a8968", "ceiling": "rafters"},
    })
    assert changed2
    snap2 = build_studio_snapshot(plan)
    liv2 = next(r for r in snap2["rooms"] if r["room_id"] == living["room_id"])
    bed2 = next(r for r in snap2["rooms"] if r["room_id"] == bed["room_id"])
    # Living stayed Italian marble; bedroom changed to Kota + fluted wood
    assert liv2["spec"]["floor"] == "italian_marble"
    assert bed2["spec"]["floor"] == "kota"
    assert bed2["spec"]["wall_treatment"] == "fluted_wood"
    assert bed2["spec"]["accent"] == "#7a8968"
    assert bed2["spec"]["has_override"] is True

    # Upgrade bedroom floor from Kota to Italian marble -> finishes cost must increase
    kota_cost = bed2["boq"]["floor_cost"]
    apply_studio_patch(plan, {"scope": bed["room_id"], "finishes": {"floor": "italian_marble"}})
    snap3 = build_studio_snapshot(plan)
    bed3 = next(r for r in snap3["rooms"] if r["room_id"] == bed["room_id"])
    assert bed3["boq"]["floor_cost"] > kota_cost

    # Apply bedroom styling to whole house
    apply_studio_patch(plan, {"scope": bed["room_id"], "apply_room_to_house": True})
    snap4 = build_studio_snapshot(plan)
    liv4 = next(r for r in snap4["rooms"] if r["room_id"] == living["room_id"])
    assert liv4["spec"]["wall_treatment"] == "fluted_wood"

    # Shortlist toggle
    apply_studio_patch(plan, {"toggle_shortlist": "japandi_calm"})
    apply_studio_patch(plan, {"toggle_shortlist": "kerala_teak_lime"})
    assert set(build_studio_snapshot(plan)["shortlist"]) == {"japandi_calm", "kerala_teak_lime"}


def test_furniture_editing_presets_bounds_and_costs() -> None:
    plan = _sample_plan()
    snap = build_studio_snapshot(plan)
    living = next(r for r in snap["rooms"] if r["type"] == "living")
    rid = living["room_id"]

    # Add an L-shaped sofa and tall plant
    before_count = len(living["items"])
    before_cost = living["boq"]["furniture_cost"]
    _st, ch, _ = apply_studio_patch(plan, {"scope": rid, "add_item": {"item_id": "plant_tall"}})
    assert ch
    snap1 = build_studio_snapshot(plan)
    liv1 = next(r for r in snap1["rooms"] if r["room_id"] == rid)
    assert len(liv1["items"]) == before_count + 1
    assert liv1["boq"]["furniture_cost"] > before_cost

    # Rotate, nudge (out of bounds -> clamped!), recolour, snap to north, then remove
    added = liv1["items"][-1]
    apply_studio_patch(plan, {
        "scope": rid,
        "update_item": {"uid": added["uid"], "rotate_by": 90, "dx": 50.0, "dy": -50.0, "colour": "#265d48"},
    })
    snap2 = build_studio_snapshot(plan)
    liv2 = next(r for r in snap2["rooms"] if r["room_id"] == rid)
    moved = next(x for x in liv2["items"] if x["uid"] == added["uid"])
    box = liv2["bbox"]
    assert box["min_x"] <= moved["x"] <= box["max_x"]
    assert box["min_y"] <= moved["y"] <= box["max_y"]

    apply_studio_patch(plan, {"scope": rid, "update_item": {"uid": added["uid"], "snap": "centre"}})
    apply_studio_patch(plan, {"scope": rid, "remove_item": added["uid"]})
    snap3 = build_studio_snapshot(plan)
    liv3 = next(r for r in snap3["rooms"] if r["room_id"] == rid)
    assert len(liv3["items"]) == before_count

    # Layout presets
    for preset in ("minimal", "cozy", "wfh", "entertaining", "standard"):
        apply_studio_patch(plan, {"scope": rid, "layout_preset": preset})
        s_p = build_studio_snapshot(plan)
        l_p = next(r for r in s_p["rooms"] if r["room_id"] == rid)
        assert l_p["layout_preset"] == preset
        assert len(l_p["items"]) >= 1


def test_interior_chat_offline_rules_natural_language() -> None:
    plan = _sample_plan()
    snap0 = build_studio_snapshot(plan)
    living = next(r for r in snap0["rooms"] if r["type"] == "living")
    master = next(r for r in snap0["rooms"] if r["type"] == "master_bedroom")

    # 1. Room-scoped theme + wall treatment + lighting
    r1 = asyncio.run(edit_interior_chat(
        plan, living["room_id"],
        "Make this room Japandi with fluted wood wall and warm 2700K cove lighting",
        use_llm=False,
    ))
    assert r1["by"] == "rules"
    assert r1["changed"]
    snap1 = build_studio_snapshot(plan)
    liv1 = next(r for r in snap1["rooms"] if r["room_id"] == living["room_id"])
    assert liv1["spec"]["theme_id"] == "japandi_calm"
    assert liv1["spec"]["wall_treatment"] == "fluted_wood"
    assert liv1["spec"]["lighting"] == "2700k"
    assert liv1["spec"]["ceiling"] == "cove"

    # 2. Targeting ANOTHER room by name from the sentence
    r2 = asyncio.run(edit_interior_chat(
        plan, "house",
        "Paint the master bedroom accent wall sage green and switch floor to herringbone oak parquet",
        use_llm=False,
    ))
    assert r2["changed"]
    snap2 = build_studio_snapshot(plan)
    m2 = next(r for r in snap2["rooms"] if r["room_id"] == master["room_id"])
    assert m2["spec"]["accent"] == "#8b9b7d"
    assert m2["spec"]["floor"] == "herringbone_wood"

    # 3. Furniture add via chat
    before = len(liv1["items"])
    r3 = asyncio.run(edit_interior_chat(
        plan, living["room_id"],
        "Add a dhurrie rug and a floor lamp",
        use_llm=False,
    ))
    assert r3["changed"]
    snap3 = build_studio_snapshot(plan)
    liv3 = next(r for r in snap3["rooms"] if r["room_id"] == living["room_id"])
    assert len(liv3["items"]) >= before + 2


def test_arch3d_renders_interior_studio_geometry_and_clickable_parts() -> None:
    plan = _sample_plan()
    snap = build_studio_snapshot(plan)
    living = next(r for r in snap["rooms"] if r["type"] == "living")
    apply_studio_patch(plan, {
        "scope": living["room_id"],
        "finishes": {
            "floor": "herringbone_wood",
            "wall_treatment": "fluted_wood",
            "ceiling": "cove",
            "fixture": "chandelier",
            "curtains": "sheer_linen",
            "rug_style": "dhurrie",
            "wall_art": "gallery",
            "greenery": "lush",
        },
        "add_item": {"item_id": "sofa_l", "colour": "#265d48"},
    })
    scene = build_scene(plan, include_furniture=True, interior_mode=True)
    names = list(scene.geometry.keys())
    assert any("__int_floor_r" in n for n in names)
    assert any("__int_wall_r" in n for n in names)
    assert any("__int_accent_r" in n for n in names)
    assert any("__ceilings__" in n for n in names)
    assert any("__int_joinery_r" in n for n in names)
    assert any("__int_uph_r" in n for n in names)
    assert any("__int_rug_r" in n for n in names)
    assert any("custom_fabric_265d48" in n for n in names)

    glb = export_presentation_glb(plan, interior_mode=True)
    assert glb[:4] == b"glTF"
    assert len(glb) > 20_000

    # Theme preview override does not mutate saved state
    preview_glb = export_presentation_glb(plan, interior_theme="chettinad_heritage", include_ground=False)
    assert preview_glb[:4] == b"glTF"
    assert build_studio_snapshot(plan)["rooms"][0]["spec"]["theme_id"] != "chettinad_heritage"


def test_interior_studio_rest_endpoints() -> None:
    plan = _sample_plan()
    with TestClient(app) as client:
        r_res = client.post("/api/v1/plans/restore", json={"plan": plan.model_dump(mode="json")})
        assert r_res.status_code == 200

        r_get = client.get(f"/api/v1/plans/{plan.id}/interiors")
        assert r_get.status_code == 200
        data = r_get.json()
        assert len(data["themes"]) >= 25
        assert data["rooms"]
        rid = data["rooms"][0]["room_id"]

        r_apply = client.post(f"/api/v1/plans/{plan.id}/interiors/apply", json={
            "scope": rid,
            "theme_id": "kerala_teak_lime",
            "finishes": {"ceiling": "rafters", "curtains": "wooden_blinds"},
        })
        assert r_apply.status_code == 200
        body = r_apply.json()
        assert body["changed"]
        rm_now = next(r for r in body["studio"]["rooms"] if r["room_id"] == rid)
        assert rm_now["spec"]["theme_id"] == "kerala_teak_lime"
        assert rm_now["spec"]["ceiling"] == "rafters"

        r_chat = client.post(f"/api/v1/plans/{plan.id}/interiors/chat", json={
            "scope": rid,
            "message": "Paint the accent wall terracotta and add a floor lamp",
        })
        assert r_chat.status_code == 200
        cbody = r_chat.json()
        assert cbody["changed"]
        assert cbody["reply"]

        r_exp = client.get(f"/api/v1/plans/{plan.id}/interiors/export")
        assert r_exp.status_code == 200
        exp_json = r_exp.json()
        assert exp_json["plan_id"] == plan.id
        assert exp_json["totals"]["total_cost"] > 0

        r_glb = client.get(f"/api/v1/plans/{plan.id}/model.glb?interior_mode=true&irev=2")
        assert r_glb.status_code == 200
        assert r_glb.content[:4] == b"glTF"


def test_zero_interior_overlaps_walls_doors_chairs_and_presets() -> None:
    """Guard against regressions in wall-thickness clipping, pairwise furniture/chair
    overlaps, door-swing blocks, nightstand headboard alignment, and wall snapping."""
    import math
    from aip.domain.geometry import BoundingBox
    from aip.engines.interior.engine import _door_obstacles, inner_room_box, occupied_envelope
    from aip.engines.interior.studio import CEILING_HUNG, FLOOR_LAYING, WALL_MOUNTED

    plan = _sample_plan()
    by_id = {r.id: r for r in plan.all_rooms}

    def _fp(it: dict) -> BoundingBox:
        rot = float(it.get("rotation") or 0.0)
        sw = abs(math.sin(math.radians(rot))) > 0.5
        w, d = float(it["w"]), float(it["d"])
        rw, rd = (d, w) if sw else (w, d)
        return BoundingBox(it["x"] - rw / 2, it["y"] - rd / 2, it["x"] + rw / 2, it["y"] + rd / 2)

    def _area(a: BoundingBox, b: BoundingBox) -> float:
        dx = min(a.max_x, b.max_x) - max(a.min_x, b.min_x)
        dy = min(a.max_y, b.max_y) - max(a.min_y, b.min_y)
        return max(0.0, dx) * max(0.0, dy)

    def _assert_clean(room_id: str, items: list[dict]) -> None:
        rm = by_id[room_id]
        if rm.type.is_outdoor:
            return
        wall_face = inner_room_box(plan, rm, clearance=0.0)
        doors = [o.box for o in _door_obstacles(plan, rm)]
        floor_solid = [
            (it, _fp(it), occupied_envelope(it["item_id"], _fp(it), it["rotation"]))
            for it in items
            if it["item_id"] not in (CEILING_HUNG | FLOOR_LAYING | WALL_MOUNTED)
        ]
        for it, fp, env in floor_solid:
            assert fp.min_x >= wall_face.min_x - 0.015, f"{rm.display_name()} {it['item_id']} clips west wall"
            assert fp.max_x <= wall_face.max_x + 0.015, f"{rm.display_name()} {it['item_id']} clips east wall"
            assert fp.min_y >= wall_face.min_y - 0.015, f"{rm.display_name()} {it['item_id']} clips south wall"
            assert fp.max_y <= wall_face.max_y + 0.015, f"{rm.display_name()} {it['item_id']} clips north wall"
            for dz in doors:
                assert _area(env, dz) <= 0.01, f"{rm.display_name()} {it['item_id']} overlaps door swing"
        for i in range(len(floor_solid)):
            for j in range(i + 1, len(floor_solid)):
                assert _area(floor_solid[i][2], floor_solid[j][2]) <= 0.005, (
                    f"{rm.display_name()} {floor_solid[i][0]['item_id']} overlaps {floor_solid[j][0]['item_id']}"
                )
        beds = [(it, fp) for it, fp, _ in floor_solid if it["item_id"].startswith("bed")]
        nstands = [(it, fp) for it, fp, _ in floor_solid if it["item_id"] == "nightstand"]
        for b_it, b_fp in beds:
            brot = round(float(b_it["rotation"])) % 360
            for _, n_fp in nstands:
                drift = (
                    abs(n_fp.min_y - b_fp.min_y) if brot == 0
                    else abs(n_fp.max_x - b_fp.max_x) if brot == 90
                    else abs(n_fp.max_y - b_fp.max_y) if brot == 180
                    else abs(n_fp.min_x - b_fp.min_x)
                )
                assert drift <= 0.15, f"{rm.display_name()} nightstand drifted {drift:.2f}m from bed headboard"

    # 1. Check default rooms
    snap0 = build_studio_snapshot(plan)
    for rm in snap0["rooms"]:
        _assert_clean(rm["room_id"], rm["items"])

    # 2. Check all presets on habitable rooms
    for preset in ("minimal", "cozy", "wfh", "entertaining", "standard"):
        for rm in snap0["rooms"]:
            if rm["is_wet"] or rm["is_outdoor"]:
                continue
            apply_studio_patch(plan, {"scope": rm["room_id"], "layout_preset": preset})
        s_now = build_studio_snapshot(plan)
        for rm in s_now["rooms"]:
            _assert_clean(rm["room_id"], rm["items"])

    # 3. Check snapping an item to all 4 walls stays strictly inside clear inner walls
    living = next(r for r in snap0["rooms"] if r["type"] == "living")
    rid = living["room_id"]
    first_solid = next(x for x in living["items"] if x["item_id"] not in (CEILING_HUNG | FLOOR_LAYING | WALL_MOUNTED))
    for wall_dir in ("north", "east", "south", "west"):
        apply_studio_patch(plan, {"scope": rid, "update_item": {"uid": first_solid["uid"], "snap": wall_dir}})
        s_snap = build_studio_snapshot(plan)
        l_snap = next(r for r in s_snap["rooms"] if r["room_id"] == rid)
        moved = next(x for x in l_snap["items"] if x["uid"] == first_solid["uid"])
        wf = inner_room_box(plan, by_id[rid], clearance=0.0)
        mfp = _fp(moved)
        assert mfp.min_x >= wf.min_x - 0.015 and mfp.max_x <= wf.max_x + 0.015
        assert mfp.min_y >= wf.min_y - 0.015 and mfp.max_y <= wf.max_y + 0.015

    # 4. Check continuous 360-degree rotation (e.g. 45 deg) is preserved cleanly
    apply_studio_patch(plan, {"scope": rid, "update_item": {"uid": first_solid["uid"], "rotation": 45.0}})
    s_rot = build_studio_snapshot(plan)
    l_rot = next(r for r in s_rot["rooms"] if r["room_id"] == rid)
    rot_item = next(x for x in l_rot["items"] if x["uid"] == first_solid["uid"])
    assert abs(float(rot_item["rotation"]) - 45.0) < 0.2
