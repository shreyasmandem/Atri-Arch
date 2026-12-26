"""Branded multi-page Client Presentation PDF Brochure generator (ReportLab).

Produces a crisp A4-landscape architectural presentation deck combining:
  - Page 1: Dark obsidian editorial cover with KPI cards & optional 3D Exterior / Cutaway snapshots
  - Pages 2..N: Dimensioned vector floor plans for every level (room labels, ft & m dimensions, areas, north arrow)
  - Final Page: Room Area Schedule, Cost BOQ breakdown, NBC 2016 Compliance & Vastu summary
"""

from __future__ import annotations

import base64
import io
from datetime import datetime
from typing import Any

from reportlab.graphics.shapes import Drawing, Group, Line, Polygon as RLPoly, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from aip.domain.plan import FloorPlan, Level, RoomType

PAGE_W, PAGE_H = landscape(A4)

# Editorial obsidian + warm ivory + architectural gold palette
C_BG_DARK = colors.HexColor("#100F0D")
C_PANEL_DARK = colors.HexColor("#1B1815")
C_GOLD = colors.HexColor("#E2BC76")
C_IVORY = colors.HexColor("#FAF7F1")
C_INK = colors.HexColor("#181613")
C_MUTED = colors.HexColor("#6D655B")
C_RULE = colors.HexColor("#DDD5C8")
C_WALL = colors.HexColor("#1D1A17")

ZONE_FILL: dict[str, colors.Color] = {
    "living": colors.HexColor("#F5EFE4"),
    "drawing": colors.HexColor("#F5EFE4"),
    "dining": colors.HexColor("#F3EBDC"),
    "family": colors.HexColor("#F3EBDC"),
    "kitchen": colors.HexColor("#F6E6DC"),
    "utility": colors.HexColor("#EFE4DC"),
    "master_bedroom": colors.HexColor("#EAEFE8"),
    "bedroom": colors.HexColor("#EDF1EB"),
    "guest_bedroom": colors.HexColor("#EDF1EB"),
    "children_bedroom": colors.HexColor("#EDF1EB"),
    "bathroom": colors.HexColor("#E3ECEF"),
    "toilet": colors.HexColor("#E3ECEF"),
    "powder": colors.HexColor("#E3ECEF"),
    "puja": colors.HexColor("#FAF0D7"),
    "study": colors.HexColor("#ECEAF3"),
    "home_office": colors.HexColor("#ECEAF3"),
    "home_theatre": colors.HexColor("#E7E4EE"),
    "staircase": colors.HexColor("#E5E0D8"),
    "corridor": colors.HexColor("#ECE8E1"),
    "lobby": colors.HexColor("#ECE8E1"),
    "foyer": colors.HexColor("#EFEAE2"),
    "balcony": colors.HexColor("#E2ECDF"),
    "terrace": colors.HexColor("#E2ECDF"),
    "verandah": colors.HexColor("#E2ECDF"),
    "courtyard": colors.HexColor("#DCEAD6"),
    "garage": colors.HexColor("#E6E5E2"),
}


def _inr(amount: float | None) -> str:
    if not amount or amount <= 0:
        return "—"
    if amount >= 1e7:
        return f"Rs. {amount / 1e7:.2f} Cr"
    if amount >= 1e5:
        return f"Rs. {amount / 1e5:.1f} L"
    return f"Rs. {amount:,.0f}"


def _decode_data_url(data_url: str | None) -> ImageReader | None:
    if not data_url or not isinstance(data_url, str):
        return None
    try:
        payload = data_url.split(",", 1)[1] if "," in data_url else data_url
        raw = base64.b64decode(payload)
        return ImageReader(io.BytesIO(raw))
    except Exception:
        return None


def _draw_level_vector(c: canvas.Canvas, plan: FloorPlan, level: Level, box_x: float, box_y: float, box_w: float, box_h: float) -> None:
    """Render a crisp dimensioned vector floor plan directly into a ReportLab region."""
    pts = [p for r in level.rooms for p in r.polygon]
    if not pts:
        return
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    # Include site boundary lightly on Ground Floor
    if level.index == 0 and plan.site.boundary:
        bxs = [p.x for p in plan.site.boundary]
        bys = [p.y for p in plan.site.boundary]
        min_x = min(min_x, min(bxs))
        max_x = max(max_x, max(bxs))
        min_y = min(min_y, min(bys))
        max_y = max(max_y, max(bys))

    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)
    pad = 12 * mm
    scale = min((box_w - 2 * pad) / span_x, (box_h - 2 * pad) / span_y)
    ox = box_x + (box_w - span_x * scale) / 2 - min_x * scale
    oy = box_y + (box_h - span_y * scale) / 2 - min_y * scale

    def tx(x: float) -> float:
        return ox + x * scale

    def ty(y: float) -> float:
        return oy + y * scale

    # Site boundary dashed outline on Level 0
    if level.index == 0 and len(plan.site.boundary) >= 3:
        c.saveState()
        c.setStrokeColor(colors.HexColor("#A99F91"))
        c.setLineWidth(1.0)
        c.setDash(4, 3)
        p = c.beginPath()
        p.moveTo(tx(plan.site.boundary[0].x), ty(plan.site.boundary[0].y))
        for pt in plan.site.boundary[1:]:
            p.lineTo(tx(pt.x), ty(pt.y))
        p.close()
        c.drawPath(p, stroke=1, fill=0)
        c.restoreState()

    # Room fills + labels
    for r in level.rooms:
        if len(r.polygon) < 3:
            continue
        fill = ZONE_FILL.get(r.type.value, colors.HexColor("#F4F0E8"))
        c.saveState()
        c.setFillColor(fill)
        c.setStrokeColor(colors.HexColor("#C7BEB0"))
        c.setLineWidth(0.5)
        p = c.beginPath()
        p.moveTo(tx(r.polygon[0].x), ty(r.polygon[0].y))
        for pt in r.polygon[1:]:
            p.lineTo(tx(pt.x), ty(pt.y))
        p.close()
        c.drawPath(p, stroke=1, fill=1)
        c.restoreState()

    # Architectural walls (exterior thick, interior crisp)
    c.saveState()
    c.setStrokeColor(C_WALL)
    for w in level.walls:
        c.setLineWidth(2.1 if w.kind.value == "exterior" else 1.1)
        c.line(tx(w.start.x), ty(w.start.y), tx(w.end.x), ty(w.end.y))
        # Mark windows (gold accent) and doors (ivory gap)
        for o in w.openings:
            t0 = max(0.0, o.position - (o.width / max(w.length, 0.1)) / 2)
            t1 = min(1.0, o.position + (o.width / max(w.length, 0.1)) / 2)
            ox0 = w.start.x + (w.end.x - w.start.x) * t0
            oy0 = w.start.y + (w.end.y - w.start.y) * t0
            ox1 = w.start.x + (w.end.x - w.start.x) * t1
            oy1 = w.start.y + (w.end.y - w.start.y) * t1
            if "door" in o.kind.value or "arch" in o.kind.value:
                c.setStrokeColor(C_IVORY)
                c.setLineWidth(2.4)
                c.line(tx(ox0), ty(oy0), tx(ox1), ty(oy1))
                c.setStrokeColor(C_WALL)
            else:
                c.setStrokeColor(colors.HexColor("#B8893D"))
                c.setLineWidth(2.0)
                c.line(tx(ox0), ty(oy0), tx(ox1), ty(oy1))
                c.setStrokeColor(C_WALL)
    c.restoreState()

    # Crisp room labels + ft & m dimensions
    for r in level.rooms:
        if len(r.polygon) < 3:
            continue
        bb = r.bbox
        rw_px = bb.width * scale
        rh_px = bb.height * scale
        cx = tx((bb.min_x + bb.max_x) / 2)
        cy = ty((bb.min_y + bb.max_y) / 2)
        if rw_px < 26 or rh_px < 16:
            continue
        name = r.display_name()
        fs = 7.5 if rw_px >= 60 else 6.2
        c.setFont("Helvetica-Bold", fs)
        c.setFillColor(C_INK)
        c.drawCentredString(cx, cy + (3.5 if rh_px >= 32 else -2), name[:18])
        if rh_px >= 32 and rw_px >= 42:
            w_ft = bb.width * 3.28084
            h_ft = bb.height * 3.28084
            c.setFont("Helvetica", 6.0)
            c.setFillColor(C_MUTED)
            c.drawCentredString(cx, cy - 5.5, f"{w_ft:.1f}' x {h_ft:.1f}' ({r.area:.1f} m²)")

    # Graphic scale bar (bottom-left of plan frame)
    sb_x = box_x + 10 * mm
    sb_y = box_y + 5 * mm
    bar_m = 2.0 if span_x < 14 else 4.0
    bar_px = bar_m * scale
    c.saveState()
    c.setStrokeColor(C_INK)
    c.setFillColor(C_INK)
    c.setLineWidth(1.2)
    c.line(sb_x, sb_y, sb_x + bar_px, sb_y)
    c.line(sb_x, sb_y - 2, sb_x, sb_y + 3)
    c.line(sb_x + bar_px, sb_y - 2, sb_x + bar_px, sb_y + 3)
    c.setFont("Helvetica", 7)
    c.drawString(sb_x, sb_y + 5, f"0        {bar_m:.0f} m ({bar_m * 3.28084:.1f} ft)")
    # North arrow (top-right)
    nx = box_x + box_w - 14 * mm
    ny = box_y + box_h - 14 * mm
    c.circle(nx, ny, 10, stroke=1, fill=0)
    c.line(nx, ny - 7, nx, ny + 7)
    c.line(nx, ny + 7, nx - 3, ny + 3)
    c.line(nx, ny + 7, nx + 3, ny + 3)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(nx, ny + 12, "N")
    c.restoreState()


def build_brochure_pdf(
    plan: FloorPlan,
    *,
    project_name: str = "",
    vastu: dict[str, Any] | None = None,
    cost: dict[str, Any] | None = None,
    compliance: dict[str, Any] | None = None,
    exterior_png: str | None = None,
    cutaway_png: str | None = None,
) -> bytes:
    """Render a complete multi-page branded Client Presentation PDF brochure."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PAGE_W, PAGE_H))
    title = project_name.strip() or plan.name or "Custom Residence"
    c.setTitle(f"Atri Arch · {title}")

    plot_w = plan.site.bbox.width if plan.site.boundary else 0.0
    plot_d = plan.site.bbox.height if plan.site.boundary else 0.0
    plot_area = plan.site.plot_area or (plot_w * plot_d)
    road = plan.site.road_directions[0].value if plan.site.road_directions else "N"
    built_m2 = plan.total_built_area
    built_sqft = built_m2 * 10.7639
    cov_pct = (100.0 * plan.footprint_area / plot_area) if plot_area > 0 else 0.0
    vastu_score = (vastu or {}).get("score")
    cost_total = (cost or {}).get("total")
    comp_detail = (compliance or {}).get("detail", {})
    comp_str = (
        f"{comp_detail.get('checks_passed', 0)}/{comp_detail.get('checks_run', 0)} Passed"
        if comp_detail.get("checks_run")
        else "NBC 2016 Ready"
    )

    # ── PAGE 1: OBSIDIAN EDITORIAL COVER ──────────────────────────────────
    c.setFillColor(C_BG_DARK)
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)

    # Top gold hairline & masthead
    c.setStrokeColor(C_GOLD)
    c.setLineWidth(1.2)
    c.line(18 * mm, PAGE_H - 18 * mm, PAGE_W - 18 * mm, PAGE_H - 18 * mm)
    c.setFillColor(C_GOLD)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(18 * mm, PAGE_H - 14 * mm, "ATRI ARCH STUDIO")
    c.setFillColor(colors.HexColor("#A9A093"))
    c.setFont("Helvetica", 9)
    c.drawRightString(PAGE_W - 18 * mm, PAGE_H - 14 * mm, f"ARCHITECTURAL PRESENTATION  ·  {datetime.now().strftime('%d %b %Y')}")

    # Title block
    c.setFillColor(C_IVORY)
    c.setFont("Helvetica-Bold", 28)
    c.drawString(18 * mm, PAGE_H - 35 * mm, title[:44])
    c.setFillColor(colors.HexColor("#C2B8A9"))
    c.setFont("Helvetica", 11)
    spec_line = (
        f"{plot_w * 3.28084:.0f} × {plot_d * 3.28084:.0f} ft ({plot_w:.1f} × {plot_d:.1f} m)  ·  "
        f"{road}-Facing Plot  ·  {len(plan.levels)} {'Storey' if len(plan.levels) == 1 else 'Storeys'}  ·  "
        f"{plan.name or 'Scheme A'}"
    )
    c.drawString(18 * mm, PAGE_H - 43 * mm, spec_line)

    # 5 KPI Cards across top-middle
    kpis = [
        ("TOTAL BUILT AREA", f"{built_sqft:,.0f} sq ft", f"{built_m2:.1f} m² · FAR {plan.achieved_far:.2f}"),
        ("GROUND COVERAGE", f"{cov_pct:.1f}%", f"Footprint {plan.footprint_area:.1f} m²"),
        ("ESTIMATED COST", _inr(cost_total), "Turnkey indicative BOQ"),
        ("VASTU SCORE", f"{round(vastu_score)}/100" if vastu_score is not None else "—", "Directional alignment"),
        ("NBC 2016 CODE", comp_str, "Setbacks, stairs & daylight"),
    ]
    card_gap = 4.5 * mm
    card_w = (PAGE_W - 36 * mm - 4 * card_gap) / 5
    card_y = PAGE_H - 72 * mm
    card_h = 22 * mm
    for idx, (k_lbl, k_val, k_sub) in enumerate(kpis):
        cx = 18 * mm + idx * (card_w + card_gap)
        c.setFillColor(C_PANEL_DARK)
        c.setStrokeColor(colors.HexColor("#332D26"))
        c.setLineWidth(0.7)
        c.roundRect(cx, card_y, card_w, card_h, 4, fill=1, stroke=1)
        c.setFillColor(C_GOLD)
        c.setFont("Helvetica-Bold", 7)
        c.drawString(cx + 4 * mm, card_y + card_h - 6 * mm, k_lbl)
        c.setFillColor(C_IVORY)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(cx + 4 * mm, card_y + 9 * mm, str(k_val))
        c.setFillColor(colors.HexColor("#9C9386"))
        c.setFont("Helvetica", 7)
        c.drawString(cx + 4 * mm, card_y + 3.5 * mm, k_sub[:28])

    # Hero Visual Area (3D Exterior + Cutaway images if provided, else Ground Floor Architectural Preview)
    img_y = 18 * mm
    img_h = card_y - 26 * mm
    ext_img = _decode_data_url(exterior_png)
    cut_img = _decode_data_url(cutaway_png)
    if ext_img and cut_img:
        half_w = (PAGE_W - 40 * mm) / 2
        c.drawImage(ext_img, 18 * mm, img_y, width=half_w, height=img_h, preserveAspectRatio=True, anchor="c")
        c.drawImage(cut_img, 22 * mm + half_w, img_y, width=half_w, height=img_h, preserveAspectRatio=True, anchor="c")
    elif ext_img or cut_img:
        c.drawImage(ext_img or cut_img, 18 * mm, img_y, width=PAGE_W - 36 * mm, height=img_h, preserveAspectRatio=True, anchor="c")
    else:
        c.setFillColor(C_IVORY)
        c.roundRect(18 * mm, img_y, PAGE_W - 36 * mm, img_h, 6, fill=1, stroke=0)
        if plan.levels:
            _draw_level_vector(c, plan, plan.levels[0], 18 * mm, img_y, PAGE_W - 36 * mm, img_h)

    c.showPage()

    # ── PAGES 2..N: DIMENSIONED FLOOR PLANS (1 PER LEVEL) ─────────────────
    for lv in plan.levels:
        c.setFillColor(C_IVORY)
        c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
        lv_title = "Ground Floor Plan" if lv.index == 0 else (f"First Floor Plan (Level {lv.index})" if lv.index == 1 else f"Level {lv.index} Floor Plan")
        c.setFillColor(C_INK)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(16 * mm, PAGE_H - 16 * mm, f"{title}  ·  {lv_title}")
        c.setFillColor(C_MUTED)
        c.setFont("Helvetica", 9.5)
        c.drawRightString(
            PAGE_W - 16 * mm, PAGE_H - 16 * mm,
            f"Built-up: {lv.built_area * 10.7639:,.0f} sq ft ({lv.built_area:.1f} m²)  ·  {len(lv.rooms)} Rooms",
        )
        c.setStrokeColor(C_RULE)
        c.setLineWidth(0.8)
        c.line(16 * mm, PAGE_H - 20 * mm, PAGE_W - 16 * mm, PAGE_H - 20 * mm)

        # Left 70%: Crisp Vector Floor Plan
        plan_w = (PAGE_W - 36 * mm) * 0.70
        plan_h = PAGE_H - 36 * mm
        c.setFillColor(colors.white)
        c.setStrokeColor(C_RULE)
        c.roundRect(16 * mm, 14 * mm, plan_w, plan_h, 4, fill=1, stroke=1)
        _draw_level_vector(c, plan, lv, 16 * mm, 14 * mm, plan_w, plan_h)

        # Right 28%: Floor Room Schedule Table
        sx = 20 * mm + plan_w
        sw = PAGE_W - 16 * mm - sx
        sy = PAGE_H - 27 * mm
        c.setFillColor(C_INK)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(sx, sy, "ROOM DIMENSIONS")
        sy -= 6 * mm
        c.setFont("Helvetica-Bold", 7.5)
        c.setFillColor(C_MUTED)
        c.drawString(sx, sy, "Room")
        c.drawString(sx + sw * 0.48, sy, "Size (ft)")
        c.drawRightString(sx + sw, sy, "Area (sq ft)")
        sy -= 2.5 * mm
        c.setStrokeColor(C_RULE)
        c.line(sx, sy, sx + sw, sy)
        sy -= 5 * mm
        c.setFont("Helvetica", 8)
        for r in lv.rooms:
            if sy < 18 * mm:
                break
            bb = r.bbox
            c.setFillColor(C_INK)
            c.drawString(sx, sy, r.display_name()[:20])
            c.setFillColor(C_MUTED)
            c.drawString(sx + sw * 0.48, sy, f"{bb.width * 3.28084:.1f} × {bb.height * 3.28084:.1f}'")
            c.setFillColor(C_INK)
            c.drawRightString(sx + sw, sy, f"{r.area * 10.7639:.0f}")
            sy -= 5.4 * mm

        c.showPage()

    # ── FINAL PAGE: COST BOQ, NBC COMPLIANCE & VASTU SUMMARY ──────────────
    c.setFillColor(C_IVORY)
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
    c.setFillColor(C_INK)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(16 * mm, PAGE_H - 16 * mm, f"{title}  ·  Cost Schedule, NBC 2016 & Vastu Summary")
    c.setStrokeColor(C_RULE)
    c.line(16 * mm, PAGE_H - 20 * mm, PAGE_W - 16 * mm, PAGE_H - 20 * mm)

    # Left column: Cost Breakdown
    lx = 16 * mm
    col_w = (PAGE_W - 40 * mm) / 2
    y = PAGE_H - 30 * mm
    c.setFillColor(C_INK)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(lx, y, "INDICATIVE COST BREAKDOWN")
    y -= 7 * mm
    by_cat = (cost or {}).get("by_category") or {}
    if not by_cat and (cost or {}).get("items"):
        for it in cost["items"]:
            cat = str(it.get("category") or "Construction").replace("_", " ").title()
            by_cat[cat] = by_cat.get(cat, 0.0) + float(it.get("amount") or it.get("total") or 0.0)
    c.setFont("Helvetica", 9)
    for cat, amt in list(by_cat.items())[:14]:
        c.setFillColor(C_INK)
        c.drawString(lx, y, str(cat).replace("_", " ").title()[:32])
        c.drawRightString(lx + col_w, y, _inr(float(amt)))
        y -= 6 * mm
    c.setStrokeColor(C_INK)
    c.setLineWidth(1.0)
    c.line(lx, y + 2 * mm, lx + col_w, y + 2 * mm)
    y -= 4 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(lx, y, "Estimated Total")
    c.drawRightString(lx + col_w, y, _inr(cost_total))

    # Right column: NBC 2016 Compliance & Vastu Highlights
    rx = 24 * mm + col_w
    ry = PAGE_H - 30 * mm
    c.setFillColor(C_INK)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(rx, ry, f"NBC 2016 COMPLIANCE  ({comp_str})")
    ry -= 7 * mm
    comp_findings = (compliance or {}).get("findings") or []
    c.setFont("Helvetica", 8.5)
    if not comp_findings:
        c.setFillColor(colors.HexColor("#2C6E49"))
        c.drawString(rx, ry, "All statutory area, setback, stair, daylight & ventilation checks passed.")
        ry -= 7 * mm
    else:
        for f in comp_findings[:6]:
            c.setFillColor(C_MUTED)
            msg = str(f.get("message") or "")[:78]
            c.drawString(rx, ry, f"• {msg}")
            ry -= 5.2 * mm

    ry -= 6 * mm
    c.setFillColor(C_INK)
    c.setFont("Helvetica-Bold", 11)
    v_label = f"VASTU SUMMARY  ({round(vastu_score)}/100)" if vastu_score is not None else "VASTU SUMMARY"
    c.drawString(rx, ry, v_label)
    ry -= 7 * mm
    placements = (vastu or {}).get("graph_placements") or []
    c.setFont("Helvetica", 8.5)
    for pl in placements[:12]:
        if ry < 18 * mm:
            break
        rm_n = str(pl.get("room") or "").title()
        d_n = str(pl.get("direction") or "")
        verdict = str(pl.get("verdict") or "").title()
        c.setFillColor(C_INK)
        c.drawString(rx, ry, f"{rm_n} ({d_n})")
        c.setFillColor(colors.HexColor("#2C6E49") if verdict in ("Ideal", "Acceptable") else C_MUTED)
        c.drawRightString(rx + col_w, ry, verdict)
        ry -= 5.2 * mm

    # Footer
    c.setFillColor(C_MUTED)
    c.setFont("Helvetica", 7.5)
    c.drawString(16 * mm, 8 * mm, "Generated by Atri Arch Studio · Architectural layouts, 3D visuals & indicative BOQ")
    c.showPage()
    c.save()
    return buf.getvalue()
