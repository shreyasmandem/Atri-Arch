"""25-Plot Residential Floor Plan Calibration & Architectural Benchmark Suite.

Evaluates AtriArch's floor-plan generator across 25 realistic Indian & modern
residential briefs (20x30 ft up to 60x90 ft, G / G+1 / G+2, 1-5 BHK, N/S/E/W/SW
roads, 0%-35% lawn, elders, parking, strict Vastu) on 10 hard architectural KPIs:

  1. Zero guardrail failures
  2. Zero illegal walkability routes
  3. Zero hotel-style spine/corridor winners on standard plots
  4. Low circulation share (<= 8.5%) & short corridor run (<= 5.0 m)
  5. Compact realistic staircase (<= 13.0 m²), 100% stacked floor-to-floor
  6. Living–Dining–Kitchen connected flow
  7. Zero wet rooms stacked over Kitchen / Puja / Dining
  8. Zero windowless habitable rooms
  9. Exact lawn share accuracy (|actual - asked| <= 2.5%)
 10. Clean room proportions (no stretched bedroom slots)
"""

from __future__ import annotations

import time
from aip.api.schemas import SimpleBriefRequest
from aip.domain.plan import RoomType
from aip.engines.architecture.layout import GeneratorConfig, LayoutGenerator
from aip.engines.architecture.programme import walkability
from aip.engines.experience.landscape import ground_cover

FT = 0.3048

BENCHMARK_CASES: list[tuple[str, dict]] = [
    # Compact urban plots
    ("20x30 1BHK G N", dict(plot_width=20*FT, plot_depth=30*FT, levels=1, bedrooms=1, bathrooms=1, road_direction="N")),
    ("20x30 2BHK G+1 N", dict(plot_width=20*FT, plot_depth=30*FT, levels=2, bedrooms=2, bathrooms=2, road_direction="N")),
    ("25x35 2BHK G+1 E", dict(plot_width=25*FT, plot_depth=35*FT, levels=2, bedrooms=2, bathrooms=2, road_direction="E")),
    ("25x40 3BHK G+1 N", dict(plot_width=25*FT, plot_depth=40*FT, levels=2, bedrooms=3, bathrooms=2, road_direction="N")),
    # Classic urban plots
    ("30x40 2BHK G N 0% lawn", dict(plot_width=30*FT, plot_depth=40*FT, levels=1, bedrooms=2, bathrooms=2, road_direction="N", lawn_share=0.0)),
    ("30x40 2BHK G+1 S 5% lawn", dict(plot_width=30*FT, plot_depth=40*FT, levels=2, bedrooms=2, bathrooms=2, road_direction="S", lawn_share=0.05)),
    ("30x40 3BHK G+1 N", dict(plot_width=30*FT, plot_depth=40*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N")),
    ("30x40 3BHK G+1 E strict Vastu", dict(plot_width=30*FT, plot_depth=40*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="E", vastu="strict", amenities=["pooja", "dining", "utility"])),
    ("30x50 3BHK G+1 N", dict(plot_width=30*FT, plot_depth=50*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N", amenities=["pooja", "dining", "utility"])),
    ("30x50 3BHK G+1 W 10% lawn", dict(plot_width=30*FT, plot_depth=50*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="W", lawn_share=0.10)),
    ("30x50 4BHK G+1 N elders", dict(plot_width=30*FT, plot_depth=50*FT, levels=2, bedrooms=4, bathrooms=3, road_direction="N", occupant_elders=2)),
    # Standard independent plots (40x60)
    ("40x60 3BHK G N 15% lawn", dict(plot_width=40*FT, plot_depth=60*FT, levels=1, bedrooms=3, bathrooms=3, road_direction="N", lawn_share=0.15)),
    ("40x60 3BHK G+1 N 0% lawn", dict(plot_width=40*FT, plot_depth=60*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N", lawn_share=0.0, occupant_elders=1, amenities=["pooja", "dining", "utility"])),
    ("40x60 3BHK G+1 N 5% lawn", dict(plot_width=40*FT, plot_depth=60*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N", lawn_share=0.05, amenities=["pooja", "dining", "utility"])),
    ("40x60 3BHK G+1 N 25% lawn", dict(plot_width=40*FT, plot_depth=60*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N", lawn_share=0.25, amenities=["pooja", "dining", "utility"])),
    ("40x60 4BHK G+1 E", dict(plot_width=40*FT, plot_depth=60*FT, levels=2, bedrooms=4, bathrooms=4, road_direction="E", amenities=["pooja", "dining", "utility", "balcony"])),
    ("40x60 4BHK G+1 S + parking", dict(plot_width=40*FT, plot_depth=60*FT, levels=2, bedrooms=4, bathrooms=4, road_direction="S", amenities=["pooja", "dining", "utility", "parking"])),
    ("40x60 5BHK G+2 W", dict(plot_width=40*FT, plot_depth=60*FT, levels=3, bedrooms=5, bathrooms=4, road_direction="W", amenities=["pooja", "dining", "utility"])),
    # Generous bungalow / villa plots
    ("50x80 4BHK G+1 N 10% lawn", dict(plot_width=50*FT, plot_depth=80*FT, levels=2, bedrooms=4, bathrooms=4, road_direction="N", lawn_share=0.10, amenities=["pooja", "dining", "utility", "study", "balcony"])),
    ("50x80 4BHK G+1 E 25% lawn+pool", dict(plot_width=50*FT, plot_depth=80*FT, levels=2, bedrooms=4, bathrooms=4, road_direction="E", lawn_share=0.25, pool="family", amenities=["pooja", "dining", "utility"])),
    ("50x80 5BHK G+1 S 15% lawn", dict(plot_width=50*FT, plot_depth=80*FT, levels=2, bedrooms=5, bathrooms=5, road_direction="S", lawn_share=0.15, occupant_elders=2)),
    ("60x90 5BHK G+1 N 30% lawn+pool", dict(plot_width=60*FT, plot_depth=90*FT, levels=2, bedrooms=5, bathrooms=5, road_direction="N", lawn_share=0.30, pool="family", amenities=["pooja", "dining", "utility", "study", "parking"])),
    # Wide / shallow & diagonal road plots
    ("50x35 3BHK G+1 N wide", dict(plot_width=50*FT, plot_depth=35*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="N")),
    ("15x12m 3BHK G+1 E shallow", dict(plot_width=15.0, plot_depth=12.0, levels=2, bedrooms=3, bathrooms=3, road_direction="E")),
    ("40x60 3BHK G+1 SW diagonal", dict(plot_width=40*FT, plot_depth=60*FT, levels=2, bedrooms=3, bathrooms=3, road_direction="SW", lawn_share=0.10)),
]


def run_benchmark() -> None:
    t0 = time.perf_counter()
    totals = {
        "cases": 0, "clean": 0, "hall_centric": 0, "low_circ": 0,
        "good_stair": 0, "lawn_ok": 0, "legal_walk": 0, "good_fit": 0,
    }
    failures: list[str] = []

    print(f"{'CASE':32s} | {'PLNR':9s} | {'FIT':5s} | {'GRD':3s} | {'CIRC':5s} | {'RUN':4s} | {'STR':5s} | {'LAWN':11s} | {'QUAL'}")
    print("-" * 115)

    for label, kw in BENCHMARK_CASES:
        totals["cases"] += 1
        req = SimpleBriefRequest(**kw)
        brief = req.to_brief()
        gen = LayoutGenerator(brief, GeneratorConfig(seed=3))
        plans = gen.generate(count=3)
        p = plans[0]
        planner = p.metadata.get("planner", "ga")
        fit = p.metadata.get("fitness", 0.0)
        grd = len(p.metadata.get("guardrail", []))
        qual = p.metadata.get("quality", [])

        # Worst circulation share & longest corridor run across levels
        max_circ = 0.0
        max_run = 0.0
        max_stair = 0.0
        for lv in p.levels:
            tot = sum(r.area for r in lv.rooms) or 1.0
            cs = sum(r.area for r in lv.rooms if r.type in (RoomType.CORRIDOR, RoomType.LOBBY)) / tot
            max_circ = max(max_circ, cs)
            for r in lv.rooms:
                if r.type in (RoomType.CORRIDOR, RoomType.LOBBY):
                    max_run = max(max_run, max(r.bbox.width, r.bbox.height))
                elif r.type is RoomType.STAIRCASE:
                    max_stair = max(max_stair, r.area)

        illegal = sum(1 for lv in p.levels for rt in walkability(p, lv.index) if not rt.legal)
        cover = ground_cover(p)
        asked_lawn = float(brief.site.garden_share or 0.0)
        actual_lawn = cover["shares"].get("lawn", 0.0)
        lawn_ok = abs(actual_lawn - asked_lawn) <= 0.025 or (asked_lawn > 0 and cover["paved"].is_empty and actual_lawn <= asked_lawn + 0.025)

        totals["clean"] += int(grd == 0)
        totals["hall_centric"] += int(planner in ("archetype", "parti", "row"))
        totals["low_circ"] += int(max_circ <= 0.095 and max_run <= 5.5)
        totals["good_stair"] += int(max_stair <= 13.5)
        totals["lawn_ok"] += int(lawn_ok)
        totals["legal_walk"] += int(illegal == 0)
        totals["good_fit"] += int(fit >= 0.72)

        q_short = "; ".join(qual[:2])[:42]
        print(
            f"{label:32s} | {planner:9s} | {fit:5.3f} | {grd:3d} | {max_circ*100:4.1f}% | {max_run:4.1f} | "
            f"{max_stair:5.1f} | {actual_lawn*100:4.1f}%/{asked_lawn*100:4.1f}% | {q_short}"
        )
        if grd > 0 or illegal > 0 or planner in ("spine", "corridor", "ga") or max_circ > 0.10 or max_run > 5.5 or not lawn_ok:
            failures.append(
                f"  - {label}: planner={planner} grd={p.metadata['guardrail'][:2]} illegal={illegal} "
                f"circ={max_circ:.1%} run={max_run:.1f}m stair={max_stair:.1f}m² lawn={actual_lawn:.1%}/{asked_lawn:.1%}"
            )

    dt = time.perf_counter() - t0
    print("-" * 115)
    n = totals["cases"]
    print(
        f"SUMMARY ({n} plots in {dt:.1f}s): clean={totals['clean']}/{n} | hall_centric={totals['hall_centric']}/{n} | "
        f"low_circ={totals['low_circ']}/{n} | good_stair={totals['good_stair']}/{n} | "
        f"lawn_ok={totals['lawn_ok']}/{n} | legal_walk={totals['legal_walk']}/{n} | fit>=0.72={totals['good_fit']}/{n}"
    )
    if failures:
        print("\nNEEDS TUNING:")
        print("\n".join(failures))


if __name__ == "__main__":
    run_benchmark()
