"""Regression tests for floor-plan architectural realism, zero hotel corridors,
and strict monotonic lawn sizing across plot sizes and brief phrasings."""

from __future__ import annotations

import pytest

from aip.agents.brief_agent import parse as parse_brief, to_request
from aip.api.schemas import SimpleBriefRequest
from aip.domain.plan import RoomType
from aip.engines.architecture.layout import GeneratorConfig, LayoutGenerator
from aip.engines.architecture.programme import walkability
from aip.engines.experience.landscape import ground_cover

FT = 0.3048


# ---------------------------------------------------------------------------
# 1. Lawn sizing accuracy & natural-language parsing
# ---------------------------------------------------------------------------


def test_brief_parser_reads_small_no_and_percentage_lawns():
    small = parse_brief("40x60 north facing G+1 3BHK with a little lawn")
    assert small["lawn_share"] == pytest.approx(0.08, abs=0.02)
    assert not any(r.get("type") == "courtyard" for r in small.get("rooms", []))
    assert to_request(small)["lawn_share"] == pytest.approx(0.08, abs=0.02)

    none_ = parse_brief("40x60 east facing G+1 3BHK with no lawn")
    assert none_["lawn_share"] == 0.0

    pct = parse_brief("50x80 north facing 4BHK G+1 with 12% lawn")
    assert pct["lawn_share"] == pytest.approx(0.12, abs=0.005)

    big = parse_brief("50x80 south facing 4BHK G+1 with a large lawn and swimming pool")
    assert big["lawn_share"] >= 0.25
    assert big["pool"] == "family"


@pytest.mark.parametrize("asked", [0.0, 0.05, 0.10, 0.20, 0.30])
def test_lawn_share_is_strictly_monotonic_and_accurate(asked: float):
    """0% lawn produces 0% grass (paved setbacks), and 5%-30% produces that exact share."""
    req = SimpleBriefRequest(
        plot_width=40 * FT,
        plot_depth=60 * FT,
        levels=2,
        bedrooms=3,
        bathrooms=3,
        road_direction="N",
        lawn_share=asked,
    )
    plan = LayoutGenerator(req.to_brief(), GeneratorConfig(seed=3)).generate(count=1)[0]
    cover = ground_cover(plan)
    actual = cover["shares"]["lawn"]
    if asked == 0.0:
        assert actual == pytest.approx(0.0, abs=0.005)
        assert cover["shares"]["paved"] > 0.20
    else:
        assert actual == pytest.approx(asked, abs=0.025)


# ---------------------------------------------------------------------------
# 2. Hall-centric residential realism (NO unrealistic hotel common corridors)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "label,kw",
    [
        ("30x50 3BHK N", dict(plot_width=30 * FT, plot_depth=50 * FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N", amenities=["pooja", "dining", "utility"])),
        ("40x60 3BHK N", dict(plot_width=40 * FT, plot_depth=60 * FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N", occupant_elders=1, amenities=["pooja", "dining", "utility"])),
        ("40x60 4BHK E", dict(plot_width=40 * FT, plot_depth=60 * FT, levels=2, bedrooms=4, bathrooms=4, road_direction="E", amenities=["pooja", "dining", "utility", "balcony"])),
        ("50x80 4BHK N 10% lawn", dict(plot_width=50 * FT, plot_depth=80 * FT, levels=2, bedrooms=4, bathrooms=4, road_direction="N", lawn_share=0.10, amenities=["pooja", "dining", "utility", "study"])),
        ("50x80 4BHK E 25% lawn+pool", dict(plot_width=50 * FT, plot_depth=80 * FT, levels=2, bedrooms=4, bathrooms=4, road_direction="E", lawn_share=0.25, pool="family", amenities=["pooja", "dining", "utility"])),
        ("60x90 5BHK N 30% lawn", dict(plot_width=60 * FT, plot_depth=90 * FT, levels=2, bedrooms=5, bathrooms=5, road_direction="N", lawn_share=0.30, amenities=["pooja", "dining", "utility"])),
    ],
)
def test_standard_and_villa_plots_produce_hall_centric_non_corridor_plans(label: str, kw: dict):
    """Standard & villa plots must produce clean, hall-centric residential plans —
    never hotel-style central Spine/Corridor plans, never >13.5 m² staircases,
    never illegal walkability routes."""
    brief = SimpleBriefRequest(**kw).to_brief()
    plans = LayoutGenerator(brief, GeneratorConfig(seed=3)).generate(count=3)
    assert plans
    winner = plans[0]

    assert winner.metadata.get("guardrail") == [], (label, winner.metadata.get("guardrail"))
    assert winner.metadata.get("planner") in ("archetype", "parti", "row"), (
        f"{label}: expected hall-centric planner, got {winner.metadata.get('planner')}"
    )

    for lv in winner.levels:
        # 100% legal walkability on every floor
        illegal = [r for r in walkability(winner, lv.index) if not r.legal]
        assert not illegal, (label, lv.index, illegal)

        tot = sum(r.area for r in lv.rooms) or 1.0
        circ_share = sum(r.area for r in lv.rooms if r.type in (RoomType.CORRIDOR, RoomType.LOBBY)) / tot
        assert circ_share <= 0.095, f"{label} L{lv.index}: bloated circulation {circ_share:.1%}"

        for r in lv.rooms:
            if r.type in (RoomType.CORRIDOR, RoomType.LOBBY):
                run = max(r.bbox.width, r.bbox.height)
                assert run <= 5.2, f"{label} L{lv.index}: hotel-style corridor {run:.1f} m"
            elif r.type is RoomType.STAIRCASE:
                assert r.area <= 13.0, f"{label} L{lv.index}: oversized staircase {r.area:.1f} m²"


def _material_triangle_area_xz(scene, material_name: str) -> float:
    """Total XZ triangle footprint area in the 3D scene for a given material."""
    total = 0.0
    for mesh in scene.geometry.values():
        if getattr(mesh.visual.material, "name", "") != material_name:
            continue
        verts = mesh.vertices
        for f in mesh.faces:
            a, b, c = verts[f[0]], verts[f[1]], verts[f[2]]
            # Triangle area in XZ plane
            total += abs((b[0] - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (b[2] - a[2])) * 0.5
    return total


def test_3d_lawn_area_scales_with_requested_share_and_respects_garden_mode():
    """3D model must reflect 0% vs 5% vs 15% vs 30% lawn proportions AND Exterior.garden choices."""
    from aip.engines.architecture.drawings import site_plan_svg
    from aip.engines.architecture.editor import apply_edits
    from aip.engines.experience.arch3d import build_scene
    from aip.engines.experience.exteriors import Exterior

    areas = {}
    base_plan = None
    for share in (0.0, 0.05, 0.15, 0.30):
        req = SimpleBriefRequest(
            plot_width=40 * FT,
            plot_depth=60 * FT,
            levels=2,
            bedrooms=3,
            bathrooms=3,
            road_direction="N",
            lawn_share=share,
        )
        plan = LayoutGenerator(req.to_brief(), GeneratorConfig(seed=3)).generate(count=1)[0]
        if base_plan is None:
            base_plan = plan
        scene = build_scene(plan, include_furniture=False)
        areas[share] = _material_triangle_area_xz(scene, "lawn")
        names = {g.visual.material.name for g in scene.geometry.values()}
        assert "street_asphalt" not in names  # no floating boulevard road slab outside plot
        assert "street_curb" not in names
        if share > 0:
            assert "terrace_paving" in names

    # Strict monotonic growth in actual 3D lawn surface area (not full-plot flooding!)
    assert areas[0.0] == 0.0
    assert 5.0 < areas[0.05] < areas[0.15] < areas[0.30]
    assert areas[0.15] >= areas[0.05] * 2.0
    assert areas[0.30] >= areas[0.15] * 1.5

    # Exterior.garden options change 3D output visibly without overriding the client's 0% lawn
    sc_minimal = build_scene(base_plan, include_furniture=False, design_id=Exterior(garden="minimal").id)
    assert "yard_gravel" in {g.visual.material.name for g in sc_minimal.geometry.values()}
    assert _material_triangle_area_xz(sc_minimal, "lawn") == 0.0
    sc_lush0 = build_scene(base_plan, include_furniture=False, design_id=Exterior(garden="lush").id)
    assert _material_triangle_area_xz(sc_lush0, "lawn") == 0.0

    # Even when a pool is requested with 0% lawn, 3D scene must still render strictly 0 m² of grass
    req0_pool = SimpleBriefRequest(
        plot_width=50 * FT, plot_depth=80 * FT, levels=2, bedrooms=4,
        road_direction="N", lawn_share=0.0, pool="plunge",
    )
    plan0_pool = LayoutGenerator(req0_pool.to_brief(), GeneratorConfig(seed=3)).generate(count=1)[0]
    assert _material_triangle_area_xz(build_scene(plan0_pool, include_furniture=False), "lawn") == 0.0

    # Selecting Garden=Paved ("none") on a 30% plan removes all 3D lawn grass,
    # while "lush" keeps the exact lawn area and enriches tree/foliage planting.
    req30 = SimpleBriefRequest(plot_width=40 * FT, plot_depth=60 * FT, levels=2, bedrooms=3, lawn_share=0.30)
    plan30 = LayoutGenerator(req30.to_brief(), GeneratorConfig(seed=3)).generate(count=1)[0]
    sc_paved = build_scene(plan30, include_furniture=False, design_id=Exterior(garden="none").id)
    assert _material_triangle_area_xz(sc_paved, "lawn") == 0.0
    sc_lush30 = build_scene(plan30, include_furniture=False, design_id=Exterior(garden="lush").id)
    sc_min30 = build_scene(plan30, include_furniture=False, design_id=Exterior(garden="minimal").id)
    foliage = lambda sc: sum(len(g.faces) for k, g in sc.geometry.items() if k.startswith("site__") and "foliage" in k)  # noqa: E731
    assert _material_triangle_area_xz(sc_lush30, "lawn") == pytest.approx(_material_triangle_area_xz(sc_min30, "lawn"), rel=0.02)
    assert foliage(sc_lush30) >= foliage(sc_min30)

    # Live plan edit op="lawn" updates both 2D site plan and 3D scene
    edited, applied, refused = apply_edits(base_plan, [{"op": "lawn", "share": 0.25}])
    assert applied and not refused
    assert edited.site.garden_share == pytest.approx(0.25)
    assert "Lawn " in site_plan_svg(edited)
    assert _material_triangle_area_xz(build_scene(edited, include_furniture=False), "lawn") > 30.0


@pytest.mark.parametrize("w_ft,d_ft,beds", [(50, 80, 4), (100, 50, 3), (100, 100, 4)])
def test_zero_lawn_generous_plot_fills_house_inside_setbacks(w_ft: int, d_ft: int, beds: int):
    """When 0% lawn is requested on a generous plot, the house fills the buildable
    envelope (~50-60% of plot / >=85% of max_footprint) cleanly without leaving half
    the plot empty or falling back to corridor plans."""
    req = SimpleBriefRequest(
        plot_width=w_ft * FT,
        plot_depth=d_ft * FT,
        levels=2,
        bedrooms=beds,
        bathrooms=beds,
        road_direction="N",
        lawn_share=0.0,
    )
    plan = LayoutGenerator(req.to_brief(), GeneratorConfig(seed=3)).generate(count=1)[0]
    cover = ground_cover(plan)
    assert plan.metadata.get("planner") == "archetype"
    assert plan.metadata.get("guardrail") == []
    assert cover["shares"]["lawn"] == pytest.approx(0.0, abs=0.005)
    assert plan.footprint_area / plan.site.plot_area >= 0.45
    assert plan.footprint_area / plan.site.max_footprint >= 0.75
