"""Plan retrieval: drawings, 3D model, walkthrough data and analysis re-runs."""

from __future__ import annotations

import json
from typing import Any

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from aip.api.schemas import CostRequest, VastuRequest
from aip.api.security import Principal, get_principal
from aip.api.store import get_plan_store
from aip.core.logging import get_logger
from aip.db.session import get_session
from aip.domain.geometry import Direction
from aip.domain.plan import FloorPlan
from aip.engines.architecture.airflow import airflow_svg
from aip.engines.architecture.codes import compliance_analysis
from aip.engines.architecture.drawings import (
    DrawingStyle,
    elevation_svg,
    floor_plan_svg,
    roof_plan_svg,
    section_svg,
    site_plan_svg,
)
from aip.engines.architecture.dxf import export_dxf
from aip.engines.architecture.metrics import analyse_all
from aip.engines.cost.estimator import estimate_cost
from aip.engines.cost.rates import FinishTier, default_schedule
from aip.engines.experience.model3d import (
    camera_waypoints,
    export_glb,
    export_obj,
    model_statistics,
)
from aip.engines.vastu.engine import analyse_vastu

logger = get_logger("aip.api.plans")
router = APIRouter(prefix="/plans", tags=["plans"])

SVG_CACHE = "public, max-age=3600"


def _load(plan_id: str, principal: Principal) -> FloorPlan:
    plan = get_plan_store().get(plan_id, principal.firm.id)
    if plan is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Plan not found or expired. Generated schemes are cached for a "
                "limited time; re-run the design or use the saved project plan."
            ),
        )
    return plan


def _plan_from_payload(payload: dict[str, Any] | None, plan_id: str | None, principal: Principal) -> FloorPlan:
    if plan_id:
        return _load(plan_id, principal)
    if payload:
        try:
            return FloorPlan.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=422, detail=f"Invalid plan payload: {exc}") from exc
    raise HTTPException(status_code=422, detail="Provide either 'plan_id' or 'plan'.")


class RestoreRequest(BaseModel):
    plan: dict[str, Any]


@router.post("/restore")
async def restore_plan(payload: RestoreRequest, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    """Put a plan the client still holds back in the server's memory.

    Schemes live in memory on the instance that drew them; a restart (a deploy,
    a free instance waking from sleep) forgets them while a browser still shows
    them. The client keeps each plan's JSON and sends it back on a 404, so the
    drawing, the model and the analyses carry on instead of failing.
    """
    try:
        plan = FloorPlan.model_validate(payload.plan)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"Invalid plan: {exc}") from exc
    if not plan.id or not plan.levels:
        raise HTTPException(status_code=422, detail="That is not a plan.")
    get_plan_store().put(principal.firm.id, plan)
    return {"plan_id": plan.id}


class EditRequest(BaseModel):
    """Edits to a finished plan, applied in order. See `editor` for the kinds."""

    ops: list[dict[str, Any]] = Field(default_factory=list, max_length=16)


@router.get("/{plan_id}/rooms")
async def plan_rooms(plan_id: str, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    """The rooms of a plan as the editor lists them."""
    from aip.engines.architecture.editor import describe_rooms

    plan = _load(plan_id, principal)
    return {"plan_id": plan.id, "rooms": describe_rooms(plan),
            "levels": [{"index": lv.index, "name": lv.display_name()} for lv in plan.levels]}


@router.post("/{plan_id}/edit")
async def edit_plan(
    plan_id: str, payload: EditRequest, principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Change a finished plan in place - widen a room, swap two, rename, set a ceiling.

    Returns a new plan id (the original is kept, so an edit can be undone) with
    what was done and what was refused and why.
    """
    from aip.engines.architecture.editor import apply_edits, describe_rooms

    plan = _load(plan_id, principal)
    if not payload.ops:
        raise HTTPException(status_code=422, detail="No edits were given.")
    new, applied, refused = await asyncio.to_thread(apply_edits, plan, payload.ops)
    if not applied:
        raise HTTPException(status_code=422, detail=" ".join(refused) or "Nothing could be changed.")
    get_plan_store().put(principal.firm.id, new)
    return {"plan_id": new.id, "from_plan_id": plan.id, "applied": applied, "refused": refused,
            "rooms": describe_rooms(new)}


@router.get("/projects")
async def list_saved_projects(
    limit: int = Query(default=30, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """List recently saved projects from SQLite for the studio Saved Projects drawer."""
    from sqlalchemy import select
    from aip.db.models import Project

    rows = (
        await session.execute(
            select(Project)
            .where(Project.firm_id == principal.firm.id)
            .order_by(Project.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    items = []
    for p in rows:
        sp = p.selected_plan or {}
        if not sp or not sp.get("levels"):
            continue
        site = sp.get("site") or {}
        pts = site.get("boundary") or []
        xs = [q["x"] if isinstance(q, dict) else q[0] for q in pts] if pts else []
        ys = [q["y"] if isinstance(q, dict) else q[1] for q in pts] if pts else []
        w_m = (max(xs) - min(xs)) if xs else 0.0
        d_m = (max(ys) - min(ys)) if ys else 0.0
        roads = site.get("road_directions") or ["N"]
        items.append({
            "id": p.id,
            "name": p.name or sp.get("name") or "Saved Residence",
            "created_at": p.created_at.isoformat() if p.created_at else "",
            "plan_id": sp.get("id") or "",
            "plot_w_ft": round(w_m * 3.28084),
            "plot_d_ft": round(d_m * 3.28084),
            "road": roads[0] if roads else "N",
            "levels": len(sp.get("levels") or []),
            "built_area": round(float(sp.get("total_built_area") or 0.0), 1),
            "vastu_score": (p.vastu_report or {}).get("score"),
            "cost_total": (p.cost_estimate or {}).get("total"),
        })
    return {"projects": items}


@router.get("/projects/{project_id}")
async def load_saved_project(
    project_id: str,
    session: AsyncSession = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Rehydrate a saved SQLite project and its plans into memory so the studio can open it."""
    from sqlalchemy import select
    from aip.db.models import DesignSession, Project

    project = await session.get(Project, project_id)
    if project is None or project.firm_id != principal.firm.id:
        raise HTTPException(status_code=404, detail="Saved project not found.")
    sp_raw = project.selected_plan or {}
    if not sp_raw or not sp_raw.get("levels"):
        raise HTTPException(status_code=404, detail="This project has no saved floor plan.")

    plan = FloorPlan.model_validate(sp_raw)
    store = get_plan_store()
    store.put(principal.firm.id, plan)
    plan_ids = [plan.id]

    sess = (
        await session.execute(
            select(DesignSession)
            .where(DesignSession.project_id == project.id)
            .order_by(DesignSession.created_at.desc())
            .limit(1)
        )
    ).scalars().first()
    res = (sess.result or {}) if sess else {}
    consensus = (sess.consensus or res.get("consensus") or {}) if sess else {}
    if isinstance(res.get("all_plans"), list):
        for raw_p in res["all_plans"]:
            try:
                cp = FloorPlan.model_validate(raw_p)
                store.put(principal.firm.id, cp)
                if cp.id not in plan_ids:
                    plan_ids.append(cp.id)
            except Exception:
                continue
    if isinstance(res.get("plan_ids"), list):
        for pid in res["plan_ids"]:
            if pid not in plan_ids and store.get(pid, principal.firm.id) is not None:
                plan_ids.append(pid)

    vastu = project.vastu_report or json.loads(analyse_vastu(plan, 0.5).model_dump_json())
    cost = project.cost_estimate or json.loads(estimate_cost(plan, schedule=default_schedule()).model_dump_json())

    return {
        "project_id": project.id,
        "name": project.name,
        "brief": project.brief or {},
        "winner_plan_id": plan.id,
        "selected_candidate_id": res.get("selected_candidate_id") or plan.id,
        "plan_ids": plan_ids,
        "plan": json.loads(plan.model_dump_json()),
        "vastu": vastu,
        "cost": cost,
        "consensus": consensus,
        "explanation": res.get("explanation") or "",
        "recommendations": res.get("recommendations") or [],
        "voices": res.get("voices") or [],
        "drawing_urls": {},
        "export_urls": {},
    }


class BrochureRequest(BaseModel):
    project_name: str = Field(default="", max_length=200)
    exterior_png: str | None = Field(default=None)
    cutaway_png: str | None = Field(default=None)
    tradition_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    finish_tier: str | None = Field(default=None)
    region: str | None = Field(default=None)


@router.get("/{plan_id}/brochure.pdf", response_class=Response)
async def get_brochure_pdf(
    plan_id: str,
    project_name: str = Query(default=""),
    principal: Principal = Depends(get_principal),
) -> Response:
    """Download a branded multi-page Client Presentation PDF dossier for this scheme."""
    return await post_brochure_pdf(plan_id, BrochureRequest(project_name=project_name), principal)


@router.post("/{plan_id}/brochure.pdf", response_class=Response)
async def post_brochure_pdf(
    plan_id: str,
    payload: BrochureRequest,
    principal: Principal = Depends(get_principal),
) -> Response:
    """Generate a branded multi-page PDF dossier with live drawings, metrics, interiors, BOQ, NBC & Vastu."""
    from aip.domain.brief import ClientBrief
    from aip.engines.architecture.thermal import thermal
    from aip.engines.cost.estimator import _infer_region
    from aip.engines.experience.brochure import build_brochure_pdf
    from aip.engines.interior.studio import build_studio_snapshot

    plan = _load(plan_id, principal)

    def _compute_all() -> bytes:
        vastu_rep = json.loads(analyse_vastu(plan, payload.tradition_weight).model_dump_json())

        brief = ClientBrief()
        if plan.site.locality:
            brief.site.locality = plan.site.locality
        tier_raw = payload.finish_tier or (plan.metadata or {}).get("finish_tier")
        try:
            tier = FinishTier(str(tier_raw).lower()) if tier_raw else FinishTier.STANDARD
        except ValueError:
            tier = FinishTier.STANDARD
        region = payload.region or (_infer_region(brief) if plan.site.locality else principal.firm.region)
        schedule = default_schedule(region=region, finish_tier=tier)
        if principal.firm.rate_overrides:
            from dataclasses import replace

            for code, value in principal.firm.rate_overrides.items():
                existing = schedule.rates.get(code)
                if existing is not None:
                    schedule.rates[code] = replace(existing, rate=float(value))
        calibration = float(principal.firm.settings.get("cost_calibration", 1.0))
        cost_rep = json.loads(estimate_cost(plan, brief, schedule=schedule, calibration_factor=calibration).model_dump_json())

        comp = compliance_analysis(plan)
        comp_rep = {
            "score": float(comp.score),
            "summary": str(comp.summary),
            "detail": dict(comp.detail or {}),
            "findings": [
                {
                    "code": getattr(f, "code", ""),
                    "severity": getattr(getattr(f, "severity", None), "value", str(getattr(f, "severity", ""))),
                    "message": getattr(f, "message", "") or getattr(f, "summary", ""),
                    "remedy": getattr(f, "remedy", "") or "",
                }
                for f in (comp.findings or [])
            ],
        }
        from aip.engines.experience.brochure import _metric_report_to_dict
        metrics_rep = {k: _metric_report_to_dict(rep) for k, rep in analyse_all(plan).items()}
        try:
            thermal_rep = thermal(plan)
        except Exception:
            thermal_rep = {}
        try:
            interior_snap = build_studio_snapshot(plan)
        except Exception:
            interior_snap = {}

        return build_brochure_pdf(
            plan,
            project_name=payload.project_name or plan.name,
            vastu=vastu_rep,
            cost=cost_rep,
            compliance=comp_rep,
            metrics=metrics_rep,
            thermal_rep=thermal_rep,
            interior_snap=interior_snap,
            tradition_weight=payload.tradition_weight,
            exterior_png=payload.exterior_png,
            cutaway_png=payload.cutaway_png,
        )

    pdf_bytes = await asyncio.to_thread(_compute_all)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="atri-arch-{plan.id}-brochure.pdf"'},
    )


@router.get("/{plan_id}")
async def get_plan(plan_id: str, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    return json.loads(_load(plan_id, principal).model_dump_json())


@router.get("/{plan_id}/drawings/{name}.svg", response_class=Response)
async def get_drawing(
    plan_id: str,
    name: str,
    principal: Principal = Depends(get_principal),
    dimensions: bool = Query(default=True),
    grid: bool = Query(default=False),
    furniture: bool = Query(default=True),
    dark: bool = Query(default=False),
) -> Response:
    """Render one drawing as SVG.

    `name` is one of `plan_level_<n>`, `elevation_<N|E|S|W>`, `section_aa`,
    `section_bb`, `roof_plan`, `site_plan`.
    """
    plan = _load(plan_id, principal)
    style = DrawingStyle()
    if dark:
        # Inverted palette for dark themes: the studio's warm black and
        # cream, with wet rooms and circulation told apart by value alone.
        style.background = "#141312"
        style.wall_fill = "#ede6dc"
        style.wall_stroke = "#f6f1ea"
        style.room_fill = "#1d1c1a"
        style.room_fill_wet = "#22221f"
        style.room_fill_outdoor = "#1a1a17"
        style.room_fill_circulation = "#181715"
        style.text = "#ede6dc"
        style.text_muted = "#9a948b"
        style.dimension = "#8a847b"
        style.glass = "#a9b8c2"
        style.accent = "#c4553f"
        style.grid = "#2a2724"
        style.font = "'Geist', 'Segoe UI', system-ui, sans-serif"

    try:
        if name.startswith("plan_level_"):
            level_index = int(name.rsplit("_", 1)[1])
            svg = floor_plan_svg(
                plan, level_index, style=style,
                show_dimensions=dimensions, show_grid=grid, show_furniture=furniture,
            )
        elif name.startswith("elevation_"):
            direction = Direction(name.rsplit("_", 1)[1].upper())
            svg = elevation_svg(plan, direction, style=style)
        elif name in {"section_aa", "section_bb"}:
            svg = section_svg(plan, axis="x" if name.endswith("aa") else "y", style=style)
        elif name == "roof_plan":
            svg = roof_plan_svg(plan, style=style)
        elif name == "site_plan":
            svg = site_plan_svg(plan, style=style)
        elif name.startswith("airflow_level_"):
            level_index = int(name.rsplit("_", 1)[1])
            svg = airflow_svg(plan, level_index, style=style)
        else:
            raise HTTPException(status_code=404, detail=f"Unknown drawing '{name}'.")
    except (ValueError, IndexError) as exc:
        raise HTTPException(status_code=400, detail=f"Malformed drawing name '{name}'.") from exc

    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": SVG_CACHE, "Content-Disposition": f'inline; filename="{name}.svg"'},
    )


@router.get("/{plan_id}/airflow/{level_index}")
async def get_airflow_field(
    plan_id: str,
    level_index: int,
    principal: Principal = Depends(get_principal),
    wind: str | None = Query(default=None, description="Compass point the wind blows from, or a bearing in degrees"),
    speed: float | None = Query(default=None, gt=0, le=15, description="Optional override wind speed at window height (m/s); auto-resolved from city & floor height when omitted"),
    doors_open: bool = Query(default=True),
    rank: bool = Query(default=False, description="Also score the floor for each of the eight winds"),
) -> dict[str, Any]:
    """The solved wind field through one floor, for the live airflow view."""
    import asyncio

    from aip.engines.architecture.windflow import best_wind, solve_level

    plan = _load(plan_id, principal)
    w: Direction | float | None = None
    if wind:
        try:
            w = Direction(wind.upper())
        except ValueError:
            try:
                w = float(wind) % 360
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Unknown wind '{wind}'.") from exc
    try:
        result = await asyncio.to_thread(solve_level, plan, level_index, wind=w, speed=speed, doors_open=doors_open)
        if rank:
            result["ranking"] = await asyncio.to_thread(best_wind, plan, level_index, speed=speed, doors_open=doors_open)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail=f"No level {level_index}.") from exc
    return result


@router.get("/{plan_id}/thermal")
async def get_thermal(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    season: str = Query(default="summer", pattern="^(summer|monsoon|winter)$"),
    month: int | None = Query(default=None, ge=1, le=12, description="A month in particular, in place of the season"),
    windows: str = Query(default="open", pattern="^(open|night|shut)$"),
    fans: bool = Query(default=True),
    cool_roof: bool = Query(default=False),
    chajja: float = Query(default=0.6, ge=0.0, le=1.5, description="Sunshade depth over windows, metres"),
) -> dict[str, Any]:
    """Each room's temperature hour by hour through a design day of the
    nearest city's climate, how comfortable it feels, what heats it, the AC
    it needs, and what each fix would change."""
    import asyncio

    from aip.engines.architecture.thermal import Options, thermal

    plan = _load(plan_id, principal)
    opt = Options(season=season, month=month, windows=windows, fans=fans, cool_roof=cool_roof, chajja=chajja)
    return await asyncio.to_thread(thermal, plan, opt)


@router.get("/{plan_id}/thermal/fields/{level_index}")
async def get_thermal_fields(
    plan_id: str,
    level_index: int,
    principal: Principal = Depends(get_principal),
    season: str = Query(default="summer", pattern="^(summer|monsoon|winter)$"),
    month: int | None = Query(default=None, ge=1, le=12),
    windows: str = Query(default="open", pattern="^(open|night|shut)$"),
    fans: bool = Query(default=True),
    cool_roof: bool = Query(default=False),
    chajja: float = Query(default=0.6, ge=0.0, le=1.5),
) -> dict[str, Any]:
    """The temperature across the floor of every room on one level, hour by
    hour, for the thermal-camera view: walls, glass, sun patches, the breeze,
    people and appliances."""
    import asyncio

    from aip.engines.architecture.thermal import Options, room_fields

    plan = _load(plan_id, principal)
    if not any(lv.index == level_index for lv in plan.levels):
        raise HTTPException(status_code=404, detail=f"No level {level_index}.")
    opt = Options(season=season, month=month, windows=windows, fans=fans, cool_roof=cool_roof, chajja=chajja)
    return await asyncio.to_thread(room_fields, plan, level_index, opt)


@router.get("/{plan_id}/thermal/year")
async def get_thermal_year(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    windows: str = Query(default="open", pattern="^(open|night|shut)$"),
    fans: bool = Query(default=True),
    cool_roof: bool = Query(default=False),
    chajja: float = Query(default=0.6, ge=0.0, le=1.5),
) -> dict[str, Any]:
    """The house through its city's year: each month's average outdoor
    maximum and minimum beside the hottest room and the comfortable hours."""
    import asyncio

    from aip.engines.architecture.thermal import Options, thermal_year

    plan = _load(plan_id, principal)
    opt = Options(windows=windows, fans=fans, cool_roof=cool_roof, chajja=chajja)
    return await asyncio.to_thread(thermal_year, plan, opt)


@router.get("/{plan_id}/vastu3d")
async def get_vastu_placements(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    tradition: float = Query(default=0.5, ge=0.0, le=1.0),
) -> dict[str, Any]:
    """The Vastu zones and every assessed room's placement, as geometry for the 3D view."""
    from aip.engines.vastu.placements import placements

    return placements(_load(plan_id, principal), tradition)


@router.get("/{plan_id}/exteriors")
async def get_exteriors(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    prefs: str = Query(default="", max_length=1200, description="What the client said about the look they want"),
    seed: str | None = Query(default=None, max_length=40, description="Any value: a fresh batch from the grammar"),
    n: int = Query(default=12, ge=1, le=40, description="Designs in a fresh batch"),
    avoid: list[str] = Query(default=[], max_length=80, description="Design ids already shown, never repeated"),
    style: str | None = Query(default=None, max_length=40, description="Lead a fresh batch with this house style"),
) -> dict[str, Any]:
    """Distinct exterior designs for this plan, best first, with the grammar to
    customise them. Without `seed`, the exterior designer's set for what the
    client said; with one, a fresh batch kept far from everything in `avoid`."""
    from aip.engines.experience import registry
    from aip.engines.experience.exteriors import generate, grammar, heard, prefer_from_text

    plan = _load(plan_id, principal)
    if style == "signature":
        # The signature homes: whole houses after admired house types, each
        # in its colourways, fitted to this plan.
        from aip.engines.experience.looks import look_designs

        designs = [d for d in look_designs(plan) if d["id"] not in set(avoid)][:n]
    elif seed is not None:
        # The client's words steer the batch as well as the style, and no
        # building another house has claimed is offered again.
        designs = [e.to_dict() for e in generate(plan, n, seed=seed, avoid=set(avoid), style=style,
                                                 prefer=prefer_from_text(prefs), taken=registry.taken_forms(plan_id))]
    else:
        from aip.agents.exterior_agent import design_exteriors

        designs = await design_exteriors(plan, prefs)
    return {"designs": designs, "grammar": grammar(), "style": plan.style, "heard": heard(prefs)}


class DesignChatRequest(BaseModel):
    design: str = Field(..., max_length=600, description="The exterior design id being edited")
    message: str = Field(..., min_length=1, max_length=800, description="What the client wants changed")
    history: list[dict[str, str]] = Field(default_factory=list, max_length=12)
    parts: list[str] = Field(default_factory=list, max_length=80, description="Part keys the 3D model shows")


@router.post("/{plan_id}/exteriors/chat")
async def exterior_chat(plan_id: str, req: DesignChatRequest,
                        principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    """Change the outside of the house by saying so: "paint the boundary wall
    charcoal", "a tiled hip roof", "make the gate teak". Returns the edited
    design, a reply, and a line per change."""
    from aip.agents.design_chat import edit_exterior

    plan = _load(plan_id, principal)
    try:
        return await edit_exterior(plan, req.design, req.message, req.history, parts=req.parts)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{plan_id}/exteriors/grammar")
async def exterior_grammar(plan_id: str, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    """The customising vocabulary and colour schemes, with the plan's style and
    the design its model shows when none is chosen: what a drawing sheet needs
    to offer colours without loading a gallery."""
    from aip.engines.experience.exteriors import generate, grammar

    plan = _load(plan_id, principal)
    return {"grammar": grammar(), "style": plan.style, "default": generate(plan, 1)[0].id}


@router.post("/{plan_id}/exteriors/claim")
async def claim_exterior(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    design: str = Query(..., max_length=240, description="The exterior this house settles on"),
) -> dict[str, Any]:
    """Claim an exact exterior for this house, so no other house is offered
    it; says whether another house already has it."""
    from aip.engines.experience import registry

    _load(plan_id, principal)
    return registry.claim(plan_id, design)


@router.get("/{plan_id}/exteriors/fit")
async def fit_exterior(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    design: str = Query(..., max_length=200, description="A design id (ex:...), possibly customised"),
) -> dict[str, Any]:
    """A customised design made buildable on this plan: its normalised id,
    name and story, and a note for anything that had to change."""
    from aip.engines.experience.exteriors import Exterior

    ex = Exterior.parse(design)
    if ex is None:
        raise HTTPException(status_code=422, detail="Not an exterior design id.")
    fitted, notes = ex.fitted(len(_load(plan_id, principal).levels) <= 1)
    return {"design": fitted.to_dict(), "notes": notes}


@router.get("/{plan_id}/pools")
async def get_pools(plan_id: str, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    """Which pools fit round this house, and where: each kind with the places
    it fits (empty when it fits nowhere), and the pool the plan has now."""
    from aip.engines.experience.landscape import pool_options, pool_placement

    plan = _load(plan_id, principal)
    placed = pool_placement(plan)
    return {
        "options": pool_options(plan),
        "current": {"kind": placed[1], "place": placed[2]} if placed else None,
    }


@router.get("/{plan_id}/palettes")
async def get_palettes(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    colours: str | None = Query(default=None, max_length=600, description="The client's colour preferences, in words"),
) -> dict[str, Any]:
    """Coordinated exterior and interior colour schemes for this plan, best first, with reasons."""
    from aip.engines.experience.palettes import ColourPrefs, preferences_from_text, rank

    plan = _load(plan_id, principal)
    prefs = preferences_from_text(colours) if colours else ColourPrefs.from_dict(
        (plan.metadata or {}).get("colour_preferences"))
    from aip.engines.experience.facades import DESIGNS, ranked_designs

    return {"preferences": prefs.as_dict(), "schemes": rank(plan, prefs),
            "designs": [{"id": k, "name": DESIGNS[k]["name"], "story": DESIGNS[k]["story"]} for k in ranked_designs(plan)]}


@router.get("/{plan_id}/model.glb", response_class=Response)
async def get_model_glb(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    furniture: bool = Query(default=True),
    ground: bool = Query(default=True),
    palette: str | None = Query(default=None, description="Colour scheme id; the recommended one if omitted"),
    colours: str | None = Query(default=None, max_length=600, description="The client's colour preferences, in words"),
    design: str | None = Query(default=None, description="Facade design language; the recommended one if omitted"),
    interior_theme: str | None = Query(default=None, max_length=60, description="Preview a specific interior theme without saving"),
    interior_mode: bool = Query(default=False, description="Render full Interior Studio room materials, ceilings & drapery"),
    blender: bool = Query(default=False, description="Apply headless Blender edge-bevel & weighted-normal studio pass"),
    irev: str | None = Query(default=None, max_length=32, description="Interior studio revision cache-buster"),
) -> Response:
    """Binary glTF for the 3D viewer, VR walkthrough and AR placement."""
    import asyncio

    plan = _load(plan_id, principal)
    data = await asyncio.to_thread(
        export_glb, plan, include_furniture=furniture, include_ground=ground,
        palette_id=palette, colour_text=colours, design_id=design,
        interior_theme=interior_theme, interior_mode=interior_mode,
    )
    if blender:
        from aip.engines.experience.blender_assets import refine_glb_with_blender

        data = await asyncio.to_thread(refine_glb_with_blender, data)
    cache = SVG_CACHE if (interior_theme and not irev) else "no-cache"
    return Response(
        content=data,
        media_type="model/gltf-binary",
        headers={
            "Cache-Control": cache,
            "Content-Disposition": f'inline; filename="{plan_id}.glb"',
        },
    )


@router.get("/{plan_id}/level-{level_index}.dxf", response_class=Response)
async def get_level_dxf(
    plan_id: str,
    level_index: int,
    principal: Principal = Depends(get_principal),
) -> Response:
    """AutoCAD R12 DXF for one level.

    This is the export that makes the generated layout the practice's own: the
    walls, openings, grid and room schedule arrive as editable CAD entities on
    conventional layers, not as an image to trace over.
    """
    plan = _load(plan_id, principal)
    if plan.level_at(level_index) is None:
        raise HTTPException(status_code=404, detail=f"Plan has no level {level_index}.")
    return Response(
        content=export_dxf(plan, level_index),
        media_type="image/vnd.dxf",
        headers={
            "Cache-Control": SVG_CACHE,
            "Content-Disposition": f'attachment; filename="{plan_id}_level_{level_index}.dxf"',
        },
    )


@router.get("/{plan_id}/model.obj", response_class=Response)
async def get_model_obj(plan_id: str, principal: Principal = Depends(get_principal)) -> Response:
    """Wavefront OBJ, for import into the CAD tools a practice already owns."""
    plan = _load(plan_id, principal)
    return Response(
        content=export_obj(plan),
        media_type="text/plain",
        headers={"Content-Disposition": f'attachment; filename="{plan_id}.obj"'},
    )


@router.get("/{plan_id}/walkthrough")
async def get_walkthrough(
    plan_id: str, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    """Everything the WebXR viewer needs: waypoints, model stats and narration."""
    plan = _load(plan_id, principal)
    waypoints = camera_waypoints(plan)
    return {
        "plan_id": plan.id,
        "model_url": f"/api/v1/plans/{plan.id}/model.glb",
        "waypoints": waypoints,
        "statistics": model_statistics(plan),
        "narration": _narration(plan, waypoints),
        "ar": {
            "supported_formats": ["glb"],
            "placement": "floor",
            "scale_metres": 1.0,
            "note": (
                "GLB is placed directly by WebXR and Android Scene Viewer. "
                "iOS Quick Look additionally requires a USDZ conversion, which "
                "needs Apple's tooling and is not performed server-side."
            ),
        },
    }


def _narration(plan: FloorPlan, waypoints: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Per-room narration script for the voice assistant.

    Spoken client-side by the Web Speech API, so it costs nothing and needs no
    text-to-speech service.
    """
    lines: list[dict[str, str]] = [
        {
            "room_id": "",
            "text": (
                f"This is {plan.name}, a {plan.total_built_area:.0f} square metre "
                f"home across {len(plan.levels)} "
                f"{'level' if len(plan.levels) == 1 else 'levels'}. "
                f"Let me walk you through it."
            ),
        }
    ]
    for waypoint in waypoints:
        room = plan.room_by_id(str(waypoint["room_id"]))
        if room is None:
            continue
        direction = plan.direction_of_room(room)
        lines.append(
            {
                "room_id": room.id,
                "text": (
                    f"The {room.display_name().lower()} is {room.area:.0f} square "
                    f"metres and faces {direction.value}. "
                    + (
                        "It has windows on more than one side, so it will feel airy."
                        if len({o.id for w in plan.all_walls if room.id in w.rooms for o in w.openings if o.kind.is_glazed}) > 1
                        else "It takes daylight from one side."
                    )
                ),
            }
        )
    return lines


@router.get("/{plan_id}/analysis")
async def get_analysis(
    plan_id: str, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    """Re-run the analytical metric suite for a plan."""
    plan = _load(plan_id, principal)
    reports = analyse_all(plan)
    compliance = compliance_analysis(plan)

    # How the plan is walked: the route from the front door to every room,
    # and whether each one is legal. This is the check a client makes on the
    # plan before reading a single number, so it is returned beside them.
    from aip.domain.brief import default_residence_brief
    from aip.engines.architecture.programme import evaluate as evaluate_programme

    layout = evaluate_programme(plan, default_residence_brief())
    return {
        "plan_id": plan.id,
        "layout": layout.to_dict(),
        "metrics": {
            axis: {
                "score": report.score,
                "summary": report.summary,
                "per_room": report.per_room,
                "detail": report.detail,
                "findings": [json.loads(f.model_dump_json()) for f in report.findings],
            }
            for axis, report in reports.items()
        },
        "compliance": {
            "score": compliance.score,
            "summary": compliance.summary,
            "detail": compliance.detail,
            "findings": [json.loads(f.model_dump_json()) for f in compliance.findings],
        },
    }


@router.post("/{plan_id}/interior")
async def run_interior(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    style: str | None = Query(default=None),
) -> dict[str, Any]:
    """Solve the furniture layout, palette, lighting and finishes for a plan."""
    from aip.domain.brief import ClientBrief, DesignStyle, StylePreference
    from aip.engines.interior.engine import design_interior

    plan = _load(plan_id, principal)
    brief = ClientBrief()
    chosen = style or plan.style
    try:
        brief.style = StylePreference(styles=[DesignStyle(chosen)])
    except ValueError:
        brief.style = StylePreference()

    scheme = design_interior(plan, brief)
    return json.loads(scheme.model_dump_json())


class InteriorApplyRequest(BaseModel):
    """Whole-house or per-room Interior Studio mutation."""

    scope: str = Field(default="house", max_length=80)
    theme_id: str | None = Field(default=None, max_length=80)
    colourway_id: str | None = Field(default=None, max_length=80)
    finishes: dict[str, Any] | None = None
    clear_finishes: list[str] | None = None
    apply_room_to_house: bool = False
    reset_room: bool = False
    reset_house: bool = False
    layout_preset: str | None = Field(default=None, max_length=40)
    items: list[dict[str, Any]] | None = None
    add_item: dict[str, Any] | None = None
    update_item: dict[str, Any] | None = None
    remove_item: str | None = Field(default=None, max_length=80)
    toggle_shortlist: str | None = Field(default=None, max_length=80)


class InteriorChatRequest(BaseModel):
    """Natural-language edit request for the Interior Designer AI."""

    scope: str = Field(default="house", max_length=80)
    message: str = Field(..., min_length=1, max_length=800)
    history: list[dict[str, str]] = Field(default_factory=list, max_length=12)


@router.get("/{plan_id}/interiors")
async def get_interior_studio(
    plan_id: str,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Full Interior Studio state: 24 themes, vocabulary, rooms, furniture, finishes & live BOQ."""
    from aip.engines.interior.studio import build_studio_snapshot

    plan = _load(plan_id, principal)
    return await asyncio.to_thread(build_studio_snapshot, plan)


@router.post("/{plan_id}/interiors/apply")
async def apply_interior_studio(
    plan_id: str,
    req: InteriorApplyRequest,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Apply whole-house or per-room theme, finish, colour, lighting, or furniture edits."""
    from aip.engines.interior.studio import apply_studio_patch, build_studio_snapshot

    plan = _load(plan_id, principal)
    patch = req.model_dump(exclude_none=True)
    _st, changed, notes = await asyncio.to_thread(apply_studio_patch, plan, patch)
    get_plan_store().put(principal.firm.id, plan)
    studio = await asyncio.to_thread(build_studio_snapshot, plan)
    return {"changed": changed, "notes": notes, "studio": studio}


@router.post("/{plan_id}/interiors/chat")
async def interior_studio_chat(
    plan_id: str,
    req: InteriorChatRequest,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Edit whole-house or room interiors by describing changes in plain language."""
    from aip.agents.interior_chat import edit_interior_chat
    from aip.engines.interior.studio import build_studio_snapshot

    plan = _load(plan_id, principal)
    res = await edit_interior_chat(plan, req.scope, req.message, req.history)
    get_plan_store().put(principal.firm.id, plan)
    studio = await asyncio.to_thread(build_studio_snapshot, plan)
    return {**res, "studio": studio}


@router.get("/{plan_id}/interiors/export", response_class=Response)
async def export_interior_spec(
    plan_id: str,
    principal: Principal = Depends(get_principal),
) -> Response:
    """Downloadable JSON interior specification sheet & itemised BOQ."""
    from aip.engines.interior.studio import build_studio_snapshot

    plan = _load(plan_id, principal)
    snap = await asyncio.to_thread(build_studio_snapshot, plan)
    payload = {
        "plan_id": snap["plan_id"],
        "plan_name": plan.name,
        "active_theme": snap["active_theme"]["name"],
        "whole_house_spec": snap["global_spec"],
        "totals": snap["totals"],
        "rooms": [
            {
                "room": r["label"],
                "floor": r["level_name"],
                "area_m2": r["area_m2"],
                "direction": r["direction"],
                "spec": r["spec"],
                "furniture": r["items"],
                "boq": r["boq"],
            }
            for r in snap["rooms"]
        ],
    }
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{plan_id}_interior_spec.json"',
        },
    )


@router.post("/vastu")
async def run_vastu(
    payload: VastuRequest,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Explainable Vastu assessment at any tradition/modern stance.

    Re-running at a different `tradition_weight` is cheap and instantaneous, so
    a client can move the slider and watch which rules gain or lose influence.
    """
    plan = _plan_from_payload(payload.plan, payload.plan_id, principal)
    report = analyse_vastu(plan, payload.tradition_weight)
    out = json.loads(report.model_dump_json())
    if payload.compare_to:
        # What an edit did to the Vastu: scored at the same stance, rule by rule.
        from aip.engines.vastu.engine import vastu_changes

        before = analyse_vastu(_load(payload.compare_to, principal), payload.tradition_weight)
        out["since_edit"] = vastu_changes(before, report)
    return out


@router.post("/cost")
async def run_cost(
    payload: CostRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Price a plan, optionally at a different region or specification level."""
    plan = _plan_from_payload(payload.plan, payload.plan_id, principal)

    from aip.domain.brief import Budget, ClientBrief
    from aip.engines.cost.estimator import _infer_region

    brief = ClientBrief(budget=Budget(amount=payload.budget, currency=payload.currency))
    if plan.site.locality:
        brief.site.locality = plan.site.locality
    tier_raw = payload.finish_tier or (plan.metadata or {}).get("finish_tier")
    if tier_raw:
        brief.metadata["finish_tier"] = str(tier_raw)
    region = payload.region or (_infer_region(brief) if plan.site.locality else principal.firm.region)

    try:
        tier = FinishTier(str(tier_raw).lower()) if tier_raw else FinishTier.STANDARD
    except ValueError:
        tier = FinishTier.STANDARD

    schedule = default_schedule(region=region, finish_tier=tier)
    # A firm's own tendered rates always beat the indicative schedule.
    if principal.firm.rate_overrides:
        for code, value in principal.firm.rate_overrides.items():
            existing = schedule.rates.get(code)
            if existing is not None:
                from dataclasses import replace

                schedule.rates[code] = replace(existing, rate=float(value))

    calibration = float(principal.firm.settings.get("cost_calibration", 1.0))
    estimate = estimate_cost(plan, brief, schedule=schedule, calibration_factor=calibration)
    return json.loads(estimate.model_dump_json())


# ── Blender 5.x Cycles Walkthrough & .blend Scene Exporter ──────────────

_BLENDER_JOBS: dict[str, dict[str, Any]] = {}


def _find_blender_binary() -> str | None:
    import shutil
    from pathlib import Path

    for candidate in (
        "/opt/homebrew/bin/blender",
        "/Applications/Blender.app/Contents/MacOS/Blender",
        shutil.which("blender"),
    ):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def _find_ffmpeg_binary() -> str:
    import shutil

    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe:
            return str(exe)
    except Exception:
        pass
    return shutil.which("ffmpeg") or "ffmpeg"


def _blender_script_path() -> str:
    from pathlib import Path

    # backend/aip/api/routers/plans.py -> backend/scripts/blender_walkthrough.py
    return str(Path(__file__).resolve().parents[3] / "scripts" / "blender_walkthrough.py")


def _blender_waypoints_payload(plan: FloorPlan) -> dict[str, Any]:
    """Build smooth exterior-to-interior camera waypoints & room ceiling lights."""
    pts = [v for lv in plan.levels for rm in lv.rooms for v in (rm.polygon or [])]
    if pts:
        cx = sum(v.x for v in pts) / len(pts)
        cy = sum(v.y for v in pts) / len(pts)
        min_x = min(v.x for v in pts)
        max_x = max(v.x for v in pts)
        min_y = min(v.y for v in pts)
        max_y = max(v.y for v in pts)
    else:
        cx, cy, min_x, max_x, min_y, max_y = 6.0, 6.0, 0.0, 12.0, 0.0, 12.0

    span = max(max_x - min_x, max_y - min_y, 8.0)
    waypoints: list[dict[str, Any]] = [
        # Dramatic exterior hero approach
        {
            "pos": [round(cx + span * 0.72, 3), 3.4, round(min_y - span * 0.72, 3)],
            "look": [round(cx, 3), 2.0, round(cy, 3)],
            "tag": "Exterior",
        },
        {
            "pos": [round(cx, 3), 1.75, round(min_y - 3.6, 3)],
            "look": [round(cx, 3), 1.6, round(cy, 3)],
            "tag": "Entrance",
        },
    ]

    raw_wps = camera_waypoints(plan)
    for w in raw_wps[:10]:
        p = w.get("position") or [cx, 1.65, -cy]
        lk = w.get("look_at") or [cx, 1.5, -cy]
        # camera_waypoints uses glTF [x, h, -py]; convert back to [x, h, py]
        waypoints.append(
            {
                "pos": [round(float(p[0]), 3), round(float(p[1]), 3), round(-float(p[2]), 3)],
                "look": [round(float(lk[0]), 3), round(float(lk[1]), 3), round(-float(lk[2]), 3)],
                "tag": str(w.get("room_name") or "Room"),
            }
        )

    rooms_info: list[dict[str, Any]] = []
    for lv in plan.levels:
        elev = float(lv.elevation)
        h_ceil = max(2.4, float(lv.floor_to_floor) - 0.28)
        for rm in lv.rooms:
            if rm.type.is_outdoor:
                continue
            poly = rm.polygon or []
            if not poly:
                continue
            rcx = sum(float(v.x) for v in poly) / len(poly)
            rcy = sum(float(v.y) for v in poly) / len(poly)
            rooms_info.append(
                {
                    "id": rm.id,
                    "name": rm.display_name(),
                    "area": round(float(rm.area), 2),
                    "light_pos": [round(rcx, 3), round(elev + h_ceil, 3), round(rcy, 3)],
                }
            )
    return {"waypoints": waypoints, "rooms": rooms_info}


@router.get("/{plan_id}/scene.blend", response_class=Response)
async def get_scene_blend(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    palette: str | None = Query(default=None),
    design: str | None = Query(default=None),
) -> Response:
    """Export a ready-to-render Blender 5.x Cycles .blend file with lights & camera rig."""
    import subprocess
    import tempfile
    from pathlib import Path

    blender = _find_blender_binary()
    if not blender:
        raise HTTPException(status_code=503, detail="Blender binary not available on this host.")

    plan = _load(plan_id, principal)
    glb_bytes = await asyncio.to_thread(
        export_glb,
        plan,
        include_furniture=True,
        include_ground=True,
        palette_id=palette,
        design_id=design,
        interior_mode=True,
    )
    wp_payload = _blender_waypoints_payload(plan)

    def _build_blend() -> bytes:
        with tempfile.TemporaryDirectory(prefix="atri_blend_") as td:
            td_p = Path(td)
            glb_path = td_p / "house.glb"
            wp_path = td_p / "waypoints.json"
            out_path = td_p / f"{plan_id}.blend"
            glb_path.write_bytes(glb_bytes)
            wp_path.write_text(json.dumps(wp_payload), encoding="utf-8")
            cmd = [
                blender,
                "--background",
                "--factory-startup",
                "--python",
                _blender_script_path(),
                "--",
                "--glb",
                str(glb_path),
                "--waypoints",
                str(wp_path),
                "--out-blend",
                str(out_path),
                "--no-render",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if res.returncode != 0 or not out_path.is_file():
                raise RuntimeError(res.stderr[-500:] or res.stdout[-500:] or "Blender failed")
            return out_path.read_bytes()

    try:
        blend_bytes = await asyncio.to_thread(_build_blend)
    except Exception as exc:
        logger.warning("scene.blend failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Blender export failed: {exc}") from exc

    return Response(
        content=blend_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{plan_id}.blend"'},
    )


@router.post("/{plan_id}/blender-walkthrough")
async def start_blender_walkthrough(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    frames: int = Query(default=28, ge=8, le=96),
    samples: int = Query(default=12, ge=4, le=64),
    width: int = Query(default=768, ge=384, le=1920),
    height: int = Query(default=480, ge=240, le=1080),
) -> dict[str, Any]:
    """Start a headless Blender Cycles photorealistic walkthrough render job."""
    import tempfile
    import uuid
    from pathlib import Path

    blender = _find_blender_binary()
    if not blender:
        raise HTTPException(status_code=503, detail="Blender binary not available on this host.")

    plan = _load(plan_id, principal)
    job_id = f"bl_{uuid.uuid4().hex[:10]}"
    job_dir = Path(tempfile.mkdtemp(prefix=f"atri_walk_{job_id}_"))
    glb_path = job_dir / "house.glb"
    wp_path = job_dir / "waypoints.json"
    out_mp4 = job_dir / f"{plan_id}_cycles_walkthrough.mp4"

    glb_bytes = await asyncio.to_thread(
        export_glb, plan, include_furniture=True, include_ground=True, interior_mode=True
    )
    glb_path.write_bytes(glb_bytes)
    wp_path.write_text(json.dumps(_blender_waypoints_payload(plan)), encoding="utf-8")

    job: dict[str, Any] = {
        "job_id": job_id,
        "plan_id": plan_id,
        "status": "running",
        "frame": 0,
        "total_frames": frames,
        "percent": 0,
        "mp4_path": str(out_mp4),
        "mp4_url": None,
        "error": None,
    }
    _BLENDER_JOBS[job_id] = job

    async def _run_job() -> None:
        try:
            proc = await asyncio.create_subprocess_exec(
                blender,
                "--background",
                "--factory-startup",
                "--python",
                _blender_script_path(),
                "--",
                "--glb",
                str(glb_path),
                "--waypoints",
                str(wp_path),
                "--out-mp4",
                str(out_mp4),
                "--ffmpeg",
                _find_ffmpeg_binary(),
                "--frames",
                str(frames),
                "--width",
                str(width),
                "--height",
                str(height),
                "--samples",
                str(samples),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = raw.decode("utf-8", errors="ignore").strip()
                if line.startswith("FRAME_DONE="):
                    part = line.split("=", 1)[1]
                    cur_f, tot_f = part.split("/", 1)
                    job["frame"] = int(cur_f)
                    job["total_frames"] = int(tot_f)
                    job["percent"] = min(98, round(int(cur_f) * 100 / max(1, int(tot_f))))
            stderr_b = await proc.stderr.read() if proc.stderr else b""
            rc = await proc.wait()
            if rc != 0 or not out_mp4.is_file():
                job["status"] = "failed"
                job["error"] = stderr_b.decode("utf-8", errors="ignore")[-400:] or f"exit {rc}"
            else:
                job["status"] = "done"
                job["frame"] = job["total_frames"]
                job["percent"] = 100
                job["mp4_url"] = f"/api/v1/plans/{plan_id}/blender-walkthrough/{job_id}/video.mp4"
        except Exception as exc:
            job["status"] = "failed"
            job["error"] = str(exc)

    asyncio.create_task(_run_job())
    return {
        "job_id": job_id,
        "status": "running",
        "frame": 0,
        "total_frames": frames,
        "percent": 0,
    }


@router.get("/{plan_id}/blender-walkthrough/{job_id}")
async def get_blender_walkthrough_status(
    plan_id: str,
    job_id: str,
    principal: Principal = Depends(get_principal),
) -> dict[str, Any]:
    job = _BLENDER_JOBS.get(job_id)
    if not job or job["plan_id"] != plan_id:
        raise HTTPException(status_code=404, detail="Blender render job not found.")
    return {
        "job_id": job["job_id"],
        "status": job["status"],
        "frame": job["frame"],
        "total_frames": job["total_frames"],
        "percent": job["percent"],
        "mp4_url": job["mp4_url"],
        "error": job["error"],
    }


@router.get("/{plan_id}/blender-walkthrough/{job_id}/video.mp4", response_class=Response)
async def get_blender_walkthrough_video(
    plan_id: str,
    job_id: str,
    principal: Principal = Depends(get_principal),
) -> Response:
    from pathlib import Path

    job = _BLENDER_JOBS.get(job_id)
    if not job or job["plan_id"] != plan_id or job["status"] != "done":
        raise HTTPException(status_code=404, detail="Blender walkthrough video not ready.")
    p = Path(job["mp4_path"])
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Rendered video missing.")
    return Response(
        content=p.read_bytes(),
        media_type="video/mp4",
        headers={
            "Content-Disposition": f'attachment; filename="{plan_id}_blender_cycles_walkthrough.mp4"',
        },
    )
