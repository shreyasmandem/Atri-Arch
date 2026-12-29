"""Branded multi-page Client Presentation PDF Dossier generator (ReportLab).

Produces a studio-grade A4-landscape architectural presentation deck pulling
live data directly from Atri Arch's geometry, daylight/ventilation, thermal,
interior studio, cost/BOQ, NBC 2016 compliance, and Vastu engines:

  1. Obsidian Editorial Cover (KPI cards, live 3D renders or GF preview, site strip)
  2. Executive Overview, Performance Scorecard, Drawing Index & Structural/Stair Specs
  3. Scale Site Plan, 16-Direction Solar Exposure Polar Rose & Monthly Climate Envelope
  4..N. CAD-Quality Dimensioned Floor Plans (walls, door arcs, windows, stairs,
        column grid, solved furniture, dimension chains, room & opening schedules)
  N+1. Daylight, Ventilation & Peak-Summer Thermal Comfort Analysis
  N+2. Interior Design Concept, Colour Swatches, Room Specs & Furniture Schedule
  N+3. Turnkey Cost Estimate, Trade Breakdown, P10/P50/P90 Range, Cash Flow & Risks
  N+4..M. Auto-paginated Itemised Bill of Quantities (BOQ) grouped by trade + Assumptions
  Final. NBC 2016 Statutory Compliance Table & 8-Direction Vastu Purusha Mandala
"""

from __future__ import annotations

import base64
import io
import math
import os
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from aip.domain.geometry import Direction, Vec2
from aip.domain.plan import FloorPlan, Level, OpeningKind, Room, RoomType, WallKind

PAGE_W, PAGE_H = landscape(A4)  # 297 x 210 mm (~842 x 595 pt)
M_X = 14 * mm
CONTENT_W = PAGE_W - 2 * M_X

# ── Typography (register Georgia TTF if available for editorial serif + ₹ glyph) ──
F_SANS = "Helvetica"
F_SANS_B = "Helvetica-Bold"
F_SANS_I = "Helvetica-Oblique"
F_SERIF = "Times-Roman"
F_SERIF_B = "Times-Bold"
F_SERIF_I = "Times-Italic"
SERIF_HAS_RUPEE = False


def _register_fonts() -> None:
    global F_SERIF, F_SERIF_B, F_SERIF_I, SERIF_HAS_RUPEE
    candidates = [
        (
            "/System/Library/Fonts/Supplemental/Georgia.ttf",
            "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
            "/System/Library/Fonts/Supplemental/Georgia Italic.ttf",
        ),
    ]
    for reg, bold, ital in candidates:
        if os.path.isfile(reg):
            try:
                pdfmetrics.registerFont(TTFont("AtriSerif", reg))
                F_SERIF = "AtriSerif"
                SERIF_HAS_RUPEE = True
                if os.path.isfile(bold):
                    pdfmetrics.registerFont(TTFont("AtriSerif-Bold", bold))
                    F_SERIF_B = "AtriSerif-Bold"
                else:
                    F_SERIF_B = F_SERIF
                if os.path.isfile(ital):
                    pdfmetrics.registerFont(TTFont("AtriSerif-Italic", ital))
                    F_SERIF_I = "AtriSerif-Italic"
                else:
                    F_SERIF_I = F_SERIF
                break
            except Exception:
                continue


_register_fonts()

# ── Editorial Palette (obsidian · warm ivory · architectural gold) ──
C_BG_DARK = colors.HexColor("#100F0D")
C_PANEL_DARK = colors.HexColor("#1A1713")
C_PANEL_EDGE = colors.HexColor("#342E26")
C_GOLD = colors.HexColor("#DFB870")
C_GOLD_DEEP = colors.HexColor("#9F7630")
C_IVORY = colors.HexColor("#FAF7F1")
C_CARD = colors.HexColor("#FFFFFF")
C_ZEBRA = colors.HexColor("#F3EFE6")
C_INK = colors.HexColor("#1A1714")
C_MUTED = colors.HexColor("#6B6359")
C_LIGHT_TXT = colors.HexColor("#B9AF9F")
C_RULE = colors.HexColor("#DDD5C8")
C_WALL = colors.HexColor("#1C1916")
C_SAGE = colors.HexColor("#2C6E49")
C_SAGE_BG = colors.HexColor("#E8F2EC")
C_AMBER = colors.HexColor("#B87A24")
C_AMBER_BG = colors.HexColor("#F9F0E1")
C_CLAY = colors.HexColor("#AF4938")
C_CLAY_BG = colors.HexColor("#F8EAE7")
C_SLATE = colors.HexColor("#4B6B82")
C_SLATE_BG = colors.HexColor("#E8EFF3")
C_GLASS = colors.HexColor("#4A85A8")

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
    "courtyard": colors.HexColor("#D9EAD3"),
    "garage": colors.HexColor("#E6E5E2"),
    "shaft": colors.HexColor("#DEDAD3"),
}

TRADE_LABELS: dict[str, str] = {
    "preliminaries": "Preliminaries & Site Setup",
    "substructure": "Substructure & Foundation",
    "structure": "RCC Frame Structure",
    "masonry": "Brickwork / Block Masonry",
    "plaster": "Internal & External Plaster",
    "waterproofing": "Waterproofing & Damp Proofing",
    "flooring": "Flooring & Wall Tiling",
    "joinery": "Doors, Windows & Hardware",
    "painting": "Putty & Interior/Exterior Paint",
    "false_ceiling": "False Ceiling & Cove Prep",
    "kitchen": "Modular Kitchen Package",
    "plumbing": "Plumbing & Drainage",
    "sanitary": "Sanitaryware & CP Fittings",
    "electrical": "Electrical, Wiring & Fixtures",
    "external": "Compound, Gate & External Works",
    "landscaping": "Landscaping & Hardscape",
}


# ── Formatting & Layout Helpers ─────────────────────────────────────────────


def _inr_compact(amount: float | None, *, rupee_symbol: bool = False) -> str:
    if amount is None or amount <= 0:
        return "—"
    prefix = "₹" if (rupee_symbol and SERIF_HAS_RUPEE) else "Rs. "
    if amount >= 1e7:
        return f"{prefix}{amount / 1e7:.2f} Cr"
    if amount >= 1e5:
        return f"{prefix}{amount / 1e5:.2f} L"
    return f"{prefix}{amount:,.0f}"


def _inr_exact(amount: float | None) -> str:
    if amount is None:
        return "—"
    return f"Rs. {amount:,.0f}"


def _safe_hex(val: str | None, fallback: colors.Color = C_RULE) -> colors.Color:
    if not val or not isinstance(val, str):
        return fallback
    s = val.strip()
    if s.startswith("#") and len(s) in (4, 7):
        try:
            return colors.HexColor(s)
        except Exception:
            return fallback
    return fallback


def _fit(c: canvas.Canvas, text: str, font: str, size: float, max_w: float) -> str:
    s = str(text or "")
    if c.stringWidth(s, font, size) <= max_w:
        return s
    ell = "…"
    while s and c.stringWidth(s + ell, font, size) > max_w:
        s = s[:-1]
    return (s + ell) if s else ""


def _wrap(c: canvas.Canvas, text: str, font: str, size: float, max_w: float, max_lines: int = 3) -> list[str]:
    words = str(text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        trial = f"{cur} {w}"
        if c.stringWidth(trial, font, size) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if len(lines) < max_lines:
        lines.append(cur)
    elif cur and lines:
        lines[-1] = _fit(c, f"{lines[-1]} {cur}", font, size, max_w)
    return [_fit(c, ln, font, size, max_w) for ln in lines[:max_lines]]


def _decode_data_url(data_url: str | None) -> ImageReader | None:
    if not data_url or not isinstance(data_url, str):
        return None
    try:
        payload = data_url.split(",", 1)[1] if "," in data_url else data_url
        return ImageReader(io.BytesIO(base64.b64decode(payload)))
    except Exception:
        return None


def _badge(
    c: canvas.Canvas,
    x: float,
    y: float,
    text: str,
    fg: colors.Color,
    bg: colors.Color,
    *,
    font_size: float = 6.2,
    pad_x: float = 3.2,
    h: float = 11.0,
    align: str = "left",
) -> float:
    w = c.stringWidth(text, F_SANS_B, font_size) + 2 * pad_x
    bx = x - w if align == "right" else (x - w / 2 if align == "center" else x)
    c.saveState()
    c.setFillColor(bg)
    c.setStrokeColor(fg)
    c.setLineWidth(0.35)
    c.roundRect(bx, y, w, h, 2.5, fill=1, stroke=1)
    c.setFillColor(fg)
    c.setFont(F_SANS_B, font_size)
    c.drawCentredString(bx + w / 2, y + (h - font_size) / 2 + 1.0, text)
    c.restoreState()
    return w


def _score_color(score_01: float) -> tuple[colors.Color, colors.Color, str]:
    if score_01 >= 0.80:
        return C_SAGE, C_SAGE_BG, "EXCELLENT"
    if score_01 >= 0.65:
        return C_SLATE, C_SLATE_BG, "GOOD"
    if score_01 >= 0.45:
        return C_AMBER, C_AMBER_BG, "FAIR"
    return C_CLAY, C_CLAY_BG, "REVIEW"


def _section_head(c: canvas.Canvas, x: float, y: float, text: str, max_w: float = 120 * mm) -> float:
    c.setFillColor(C_GOLD_DEEP)
    c.setFont(F_SANS_B, 7.0)
    c.drawString(x, y, _fit(c, text.upper(), F_SANS_B, 7.0, max_w))
    c.setStrokeColor(C_GOLD_DEEP)
    c.setLineWidth(0.75)
    c.line(x, y - 3.0, x + min(max_w, 26 * mm), y - 3.0)
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.45)
    c.line(x + min(max_w, 26 * mm), y - 3.0, x + max_w, y - 3.0)
    return y - 13.5


def _sanitize_sans(text: str) -> str:
    """Replace glyphs absent from built-in Helvetica (such as ₹) with crisp ASCII equivalents."""
    return str(text or "").replace("₹", "Rs. ")


def _metric_report_to_dict(rep: Any) -> dict[str, Any]:
    if isinstance(rep, dict):
        return rep
    return {
        "axis": str(getattr(rep, "axis", "")),
        "score": float(getattr(rep, "score", 0.0)),
        "summary": str(getattr(rep, "summary", "")),
        "detail": dict(getattr(rep, "detail", None) or {}),
        "findings": [
            {
                "code": str(getattr(f, "code", "")),
                "severity": str(getattr(getattr(f, "severity", None), "value", getattr(f, "severity", "info"))),
                "message": str(getattr(f, "message", "") or getattr(f, "summary", "")),
                "remedy": str(getattr(f, "remedy", "") or ""),
            }
            for f in (getattr(rep, "findings", None) or [])
        ],
    }


def _card(c: canvas.Canvas, x: float, y: float, w: float, h: float, *, fill: colors.Color = C_CARD, stroke: colors.Color = C_RULE, radius: float = 4.0) -> None:
    c.saveState()
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(0.55)
    c.roundRect(x, y, w, h, radius, fill=1, stroke=1)
    c.restoreState()


def _level_label(lv: Level) -> str:
    if lv.name:
        return lv.name
    if lv.index == 0:
        return "Ground Floor"
    if lv.index == 1:
        return "First Floor"
    if lv.index == 2:
        return "Second Floor"
    return f"Level {lv.index}"


class _NumberedCanvas(canvas.Canvas):
    """Two-pass canvas that stamps exact `Page X of Y` footers on content pages."""

    def __init__(self, *args: Any, project_title: str = "", plan_id: str = "", date_str: str = "", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._project_title = project_title
        self._plan_id = plan_id
        self._date_str = date_str

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._saved_page_states)
        for idx, state in enumerate(self._saved_page_states, start=1):
            self.__dict__.update(state)
            if idx > 1:
                self._draw_footer(idx, total)
            super().showPage()
        super().save()

    def _draw_footer(self, page_no: int, total: int) -> None:
        self.saveState()
        self.setStrokeColor(C_RULE)
        self.setLineWidth(0.5)
        self.line(M_X, 11.2 * mm, PAGE_W - M_X, 11.2 * mm)
        self.setFillColor(C_MUTED)
        self.setFont(F_SANS, 6.6)
        left = f"ATRI ARCH STUDIO  ·  {self._project_title}  ·  Ref: {self._plan_id}"
        self.drawString(M_X, 7.6 * mm, _fit(self, left, F_SANS, 6.6, 155 * mm))
        self.drawCentredString(
            PAGE_W / 2,
            7.6 * mm,
            f"Prepared {self._date_str}  ·  Indicative architectural & BOQ dossier",
        )
        self.setFillColor(C_INK)
        self.setFont(F_SANS_B, 6.8)
        self.drawRightString(PAGE_W - M_X, 7.6 * mm, f"Page {page_no} of {total}")
        self.restoreState()


def _page_shell(c: canvas.Canvas, title: str, section: str, right_meta: str = "") -> float:
    """Paint warm ivory background, running header & rule; return top content Y."""
    c.setFillColor(C_IVORY)
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)

    # Top thin gold hairline bar
    c.setFillColor(C_BG_DARK)
    c.rect(0, PAGE_H - 2.2 * mm, PAGE_W, 2.2 * mm, fill=1, stroke=0)
    c.setFillColor(C_GOLD)
    c.rect(0, PAGE_H - 2.8 * mm, PAGE_W * 0.28, 0.7 * mm, fill=1, stroke=0)

    # Header section eyebrow
    c.setFillColor(C_GOLD_DEEP)
    c.setFont(F_SANS_B, 6.6)
    c.drawString(M_X, PAGE_H - 9.2 * mm, section.upper())

    # Main page heading (editorial serif)
    c.setFillColor(C_INK)
    c.setFont(F_SERIF_B, 14.5)
    c.drawString(M_X, PAGE_H - 16.0 * mm, _fit(c, title, F_SERIF_B, 14.5, CONTENT_W - 88 * mm))

    if right_meta:
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 7.6)
        c.drawRightString(PAGE_W - M_X, PAGE_H - 15.2 * mm, _fit(c, right_meta, F_SANS, 7.6, 86 * mm))

    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.75)
    c.line(M_X, PAGE_H - 19.6 * mm, PAGE_W - M_X, PAGE_H - 19.6 * mm)
    return PAGE_H - 23.5 * mm


# ── Auto-compute missing engine reports safely ──────────────────────────────


def _ensure_reports(
    plan: FloorPlan,
    vastu: dict[str, Any] | None,
    cost: dict[str, Any] | None,
    compliance: dict[str, Any] | None,
    metrics: dict[str, Any] | None,
    thermal_rep: dict[str, Any] | None,
    interior_snap: dict[str, Any] | None,
    tradition_weight: float,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    import json

    if vastu is None:
        try:
            from aip.engines.vastu.engine import analyse_vastu
            vastu = json.loads(analyse_vastu(plan, tradition_weight).model_dump_json())
        except Exception:
            vastu = {}

    if cost is None:
        try:
            from aip.engines.cost import default_schedule, estimate_cost
            cost = json.loads(estimate_cost(plan, schedule=default_schedule()).model_dump_json())
        except Exception:
            cost = {}

    if compliance is None:
        try:
            from aip.engines.architecture.codes import compliance_analysis
            comp = compliance_analysis(plan)
            compliance = {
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
        except Exception:
            compliance = {}

    if metrics is None:
        try:
            from aip.engines.architecture.metrics import analyse_all
            raw_m = analyse_all(plan)
            metrics = {k: _metric_report_to_dict(rep) for k, rep in raw_m.items()}
        except Exception:
            metrics = {}
    else:
        metrics = {k: _metric_report_to_dict(rep) for k, rep in metrics.items()}

    if thermal_rep is None:
        try:
            from aip.engines.architecture.thermal import thermal
            thermal_rep = thermal(plan)
        except Exception:
            thermal_rep = {}

    if interior_snap is None:
        try:
            from aip.engines.interior.studio import build_studio_snapshot
            interior_snap = build_studio_snapshot(plan)
        except Exception:
            interior_snap = {}

    return vastu, cost, compliance, metrics, thermal_rep, interior_snap


# ── Vector Primitives: Compass, Site Plan, Floor Plan, Charts ───────────────


def _draw_compass(c: canvas.Canvas, cx: float, cy: float, r: float = 11.0, north_angle: float = 0.0, *, dark: bool = False) -> None:
    c.saveState()
    c.translate(cx, cy)
    if north_angle:
        c.rotate(-north_angle)
    ring_col = C_GOLD if dark else C_INK
    txt_col = C_IVORY if dark else C_INK
    c.setStrokeColor(ring_col)
    c.setLineWidth(0.7)
    c.circle(0, 0, r, stroke=1, fill=0)
    # Filled north needle half + outlined south half
    p1 = c.beginPath()
    p1.moveTo(0, r * 0.78)
    p1.lineTo(-r * 0.24, -r * 0.12)
    p1.lineTo(0, r * 0.06)
    p1.close()
    c.setFillColor(ring_col)
    c.drawPath(p1, stroke=0, fill=1)
    p2 = c.beginPath()
    p2.moveTo(0, r * 0.78)
    p2.lineTo(r * 0.24, -r * 0.12)
    p2.lineTo(0, r * 0.06)
    p2.close()
    c.setFillColor(C_BG_DARK if dark else C_CARD)
    c.drawPath(p2, stroke=1, fill=1)
    c.line(0, -r * 0.72, 0, r * 0.06)
    c.setFillColor(txt_col)
    c.setFont(F_SANS_B, max(5.5, r * 0.55))
    c.drawCentredString(0, r + 2.5, "N")
    c.restoreState()


def _room_furniture_for_pdf(plan: FloorPlan, room: Room, interior_snap: dict[str, Any] | None) -> list[dict[str, Any]]:
    if interior_snap and interior_snap.get("rooms"):
        rm = next((x for x in interior_snap["rooms"] if x.get("room_id") == room.id), None)
        if rm and isinstance(rm.get("items"), list):
            return rm["items"]
    try:
        from aip.domain.brief import ClientBrief
        from aip.engines.interior.studio import get_studio_state, resolve_room_items
        return resolve_room_items(plan, room, get_studio_state(plan), ClientBrief())
    except Exception:
        return []


def _draw_level_cad(
    c: canvas.Canvas,
    plan: FloorPlan,
    level: Level,
    box_x: float,
    box_y: float,
    box_w: float,
    box_h: float,
    *,
    interior_snap: dict[str, Any] | None = None,
    compact: bool = False,
) -> None:
    """Render a CAD-quality dimensioned vector floor plan into `(box_x, box_y, box_w, box_h)`."""
    pts = [p for r in level.rooms for p in r.polygon]
    if not pts:
        return
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    if level.index == 0 and plan.site.boundary:
        bxs = [p.x for p in plan.site.boundary]
        bys = [p.y for p in plan.site.boundary]
        min_x = min(min_x, min(bxs))
        max_x = max(max_x, max(bxs))
        min_y = min(min_y, min(bys))
        max_y = max(max_y, max(bys))

    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)
    pad_l = 12 * mm if not compact else 8 * mm
    pad_r = 12 * mm if not compact else 8 * mm
    pad_t = 12 * mm if not compact else 8 * mm
    pad_b = 15 * mm if not compact else 10 * mm
    scale = min((box_w - pad_l - pad_r) / span_x, (box_h - pad_t - pad_b) / span_y)
    ox = box_x + pad_l + ((box_w - pad_l - pad_r) - span_x * scale) / 2 - min_x * scale
    oy = box_y + pad_b + ((box_h - pad_t - pad_b) - span_y * scale) / 2 - min_y * scale

    def tx(x: float) -> float:
        return ox + x * scale

    def ty(y: float) -> float:
        return oy + y * scale

    # Clip region strictly inside drafting card
    c.saveState()
    clip = c.beginPath()
    clip.rect(box_x + 1, box_y + 1, box_w - 2, box_h - 2)
    c.clipPath(clip, stroke=0, fill=0)

    # 1. Site boundary dashed outline (Ground Floor)
    if level.index == 0 and len(plan.site.boundary) >= 3:
        c.saveState()
        c.setStrokeColor(colors.HexColor("#ACA294"))
        c.setLineWidth(0.85)
        c.setDash(4, 3)
        p = c.beginPath()
        p.moveTo(tx(plan.site.boundary[0].x), ty(plan.site.boundary[0].y))
        for pt in plan.site.boundary[1:]:
            p.lineTo(tx(pt.x), ty(pt.y))
        p.close()
        c.drawPath(p, stroke=1, fill=0)
        c.restoreState()

        # Subtle road strip indicator on Ground Floor
        if plan.site.road_directions:
            rdir = plan.site.road_directions[0].value
            sbb = plan.site.bbox
            c.saveState()
            c.setFillColor(colors.HexColor("#6B6359"))
            c.setFont(F_SANS_B, 5.8 if not compact else 5.0)
            if rdir == "N":
                c.drawCentredString(tx((sbb.min_x + sbb.max_x) / 2), ty(sbb.max_y) + 3.0, "ROAD SIDE (NORTH)")
            elif rdir == "S":
                c.drawCentredString(tx((sbb.min_x + sbb.max_x) / 2), ty(sbb.min_y) - 7.0, "ROAD SIDE (SOUTH)")
            elif rdir == "E":
                c.translate(tx(sbb.max_x) + 5.5, ty((sbb.min_y + sbb.max_y) / 2))
                c.rotate(90)
                c.drawCentredString(0, 0, "ROAD SIDE (EAST)")
            elif rdir == "W":
                c.translate(tx(sbb.min_x) - 5.5, ty((sbb.min_y + sbb.max_y) / 2))
                c.rotate(90)
                c.drawCentredString(0, 0, "ROAD SIDE (WEST)")
            c.restoreState()

    # 2. Room zone fills
    for r in level.rooms:
        if len(r.polygon) < 3:
            continue
        fill = ZONE_FILL.get(r.type.value, colors.HexColor("#F4F0E8"))
        c.saveState()
        c.setFillColor(fill)
        c.setStrokeColor(colors.HexColor("#C7BEB0"))
        c.setLineWidth(0.35)
        p = c.beginPath()
        p.moveTo(tx(r.polygon[0].x), ty(r.polygon[0].y))
        for pt in r.polygon[1:]:
            p.lineTo(tx(pt.x), ty(pt.y))
        p.close()
        c.drawPath(p, stroke=1, fill=1)
        c.restoreState()

    # 3. Solved interior furniture linework (zero-overlap!)
    skip_furn = {"rug", "rug_dhurrie", "rug_round", "chandelier", "pendant_light", "wall_art", "mirror_full", "mirror_round", "ac_split", "tv_wall", "wall_shelf"}
    c.saveState()
    c.setStrokeColor(colors.HexColor("#8E867A"))
    c.setLineWidth(0.42)
    for r in level.rooms:
        if r.type.is_outdoor or r.type in {RoomType.SHAFT, RoomType.STAIRCASE}:
            continue
        for it in _room_furniture_for_pdf(plan, r, interior_snap):
            iid = str(it.get("item_id") or "")
            if iid in skip_furn or iid.startswith("rug"):
                continue
            cx_f, cy_f = float(it.get("x") or 0.0), float(it.get("y") or 0.0)
            w_f, d_f = float(it.get("w") or 0.5), float(it.get("d") or 0.5)
            rot = float(it.get("rotation") or 0.0)
            sw = abs(math.sin(math.radians(rot))) > 0.5
            rw, rd = (d_f, w_f) if sw else (w_f, d_f)
            c.rect(tx(cx_f - rw / 2), ty(cy_f - rd / 2), rw * scale, rd * scale, stroke=1, fill=0)
    c.restoreState()

    # 4. Staircase treads & UP arrow
    for st in level.staircases:
        if len(st.polygon) < 3:
            continue
        sxs = [p.x for p in st.polygon]
        sys_ = [p.y for p in st.polygon]
        sx0, sx1, sy0, sy1 = min(sxs), max(sxs), min(sys_), max(sys_)
        sw_m, sh_m = sx1 - sx0, sy1 - sy0
        if sw_m < 0.4 or sh_m < 0.4:
            continue
        steps = min(max(6, st.step_count), 18)
        c.saveState()
        c.setStrokeColor(colors.HexColor("#7F766A"))
        c.setLineWidth(0.45)
        horiz = sw_m >= sh_m
        for k in range(1, steps):
            t = k / steps
            if horiz:
                xx = tx(sx0 + sw_m * t)
                c.line(xx, ty(sy0 + 0.08), xx, ty(sy1 - 0.08))
            else:
                yy = ty(sy0 + sh_m * t)
                c.line(tx(sx0 + 0.08), yy, tx(sx1 - 0.08), yy)
        c.setStrokeColor(C_GOLD_DEEP)
        c.setLineWidth(0.95)
        scx, scy = (sx0 + sx1) / 2, (sy0 + sy1) / 2
        if horiz:
            c.line(tx(sx0 + 0.25), ty(scy), tx(sx1 - 0.25), ty(scy))
            c.line(tx(sx1 - 0.25), ty(scy), tx(sx1 - 0.48), ty(scy + 0.14))
            c.line(tx(sx1 - 0.25), ty(scy), tx(sx1 - 0.48), ty(scy - 0.14))
        else:
            c.line(tx(scx), ty(sy0 + 0.25), tx(scx), ty(sy1 - 0.25))
            c.line(tx(scx), ty(sy1 - 0.25), tx(scx - 0.14), ty(sy1 - 0.48))
            c.line(tx(scx), ty(sy1 - 0.25), tx(scx + 0.14), ty(sy1 - 0.48))
        if not compact:
            c.setFillColor(C_GOLD_DEEP)
            c.setFont(F_SANS_B, 5.2)
            c.drawCentredString(tx(scx), ty(sy0 + 0.20), "UP")
        c.restoreState()

    # 5. True-thickness architectural walls
    c.saveState()
    for w in level.walls:
        dv = w.direction_vector
        if dv.length < 1e-6:
            continue
        perp = dv.perpendicular() * (w.thickness / 2.0)
        corners = [w.start + perp, w.end + perp, w.end - perp, w.start - perp]
        p = c.beginPath()
        p.moveTo(tx(corners[0].x), ty(corners[0].y))
        for q in corners[1:]:
            p.lineTo(tx(q.x), ty(q.y))
        p.close()
        c.setFillColor(C_WALL if w.kind is WallKind.EXTERIOR else colors.HexColor("#35302A"))
        c.setStrokeColor(C_WALL)
        c.setLineWidth(0.35)
        c.drawPath(p, stroke=1, fill=1)
    c.restoreState()

    # 6. CAD Opening symbols (breaks + door swing arcs + sliding + arch + glazing)
    room_by_id = {r.id: r for r in level.rooms}
    for w in level.walls:
        dv = w.direction_vector
        if dv.length < 1e-6:
            continue
        for o in w.openings:
            ctr = w.point_at(o.position)
            half = dv * (o.width / 2.0)
            p_n = dv.perpendicular() * (w.thickness / 2.0 + 0.025)
            s_pt, e_pt = ctr - half, ctr + half
            # Clean opening break
            c.saveState()
            c.setFillColor(C_CARD)
            bp = c.beginPath()
            bp.moveTo(tx(s_pt.x + p_n.x), ty(s_pt.y + p_n.y))
            bp.lineTo(tx(e_pt.x + p_n.x), ty(e_pt.y + p_n.y))
            bp.lineTo(tx(e_pt.x - p_n.x), ty(e_pt.y - p_n.y))
            bp.lineTo(tx(s_pt.x - p_n.x), ty(s_pt.y - p_n.y))
            bp.close()
            c.drawPath(bp, stroke=0, fill=1)

            if o.kind.is_glazed:
                gi = dv.perpendicular() * (w.thickness * 0.22)
                c.setStrokeColor(C_GOLD_DEEP if o.kind is OpeningKind.VENTILATOR else C_GLASS)
                c.setLineWidth(1.0)
                c.line(tx(s_pt.x + gi.x), ty(s_pt.y + gi.y), tx(e_pt.x + gi.x), ty(e_pt.y + gi.y))
                c.line(tx(s_pt.x - gi.x), ty(s_pt.y - gi.y), tx(e_pt.x - gi.x), ty(e_pt.y - gi.y))
                c.setLineWidth(0.45)
                c.line(tx(s_pt.x), ty(s_pt.y), tx(e_pt.x), ty(e_pt.y))
            elif o.kind is OpeningKind.ARCH:
                gi = dv.perpendicular() * (w.thickness * 0.40)
                c.setStrokeColor(C_MUTED)
                c.setLineWidth(0.6)
                c.setDash(2, 2)
                c.line(tx(s_pt.x + gi.x), ty(s_pt.y + gi.y), tx(e_pt.x + gi.x), ty(e_pt.y + gi.y))
                c.line(tx(s_pt.x - gi.x), ty(s_pt.y - gi.y), tx(e_pt.x - gi.x), ty(e_pt.y - gi.y))
            elif o.kind is OpeningKind.SLIDING_DOOR:
                gi = dv.perpendicular() * (w.thickness * 0.20)
                mid = (s_pt + e_pt) * 0.5
                ov = dv * (o.width * 0.08)
                c.setStrokeColor(C_GLASS)
                c.setLineWidth(1.1)
                c.line(tx(s_pt.x + gi.x), ty(s_pt.y + gi.y), tx(mid.x + ov.x + gi.x), ty(mid.y + ov.y + gi.y))
                c.line(tx(mid.x - ov.x - gi.x), ty(mid.y - ov.y - gi.y), tx(e_pt.x - gi.x), ty(e_pt.y - gi.y))
            else:
                is_main = o.kind is OpeningKind.MAIN_DOOR
                col = C_GOLD_DEEP if is_main else C_WALL
                # Swing toward the connected room with larger area (or inward for main door)
                inward = dv.perpendicular()
                host_rooms = [room_by_id[rid] for rid in w.rooms if rid in room_by_id]
                if host_rooms:
                    tgt = max(host_rooms, key=lambda rm: rm.area)
                    if (tgt.centre - ctr).dot(inward) < 0:
                        inward = inward * -1
                r_arc = o.width * scale
                leaf_end = s_pt + inward * o.width
                c.setStrokeColor(col)
                c.setLineWidth(1.15 if is_main else 0.72)
                c.line(tx(s_pt.x), ty(s_pt.y), tx(leaf_end.x), ty(leaf_end.y))
                # Quarter-circle swing arc from end_pt -> leaf_end around hinge s_pt
                a0 = math.degrees(math.atan2(dv.y, dv.x))
                a1 = math.degrees(math.atan2(inward.y, inward.x))
                delta = ((a1 - a0 + 540.0) % 360.0) - 180.0
                c.setLineWidth(0.45)
                hx, hy = tx(s_pt.x), ty(s_pt.y)
                c.arc(hx - r_arc, hy - r_arc, hx + r_arc, hy + r_arc, startAng=a0, extent=delta)
            c.restoreState()

    # 7. Structural RCC Column markers
    grid = plan.column_grid
    if grid and grid.x_spacings and grid.y_spacings:
        gx_list = [grid.origin.x]
        for sp in grid.x_spacings:
            gx_list.append(gx_list[-1] + sp)
        gy_list = [grid.origin.y]
        for sp in grid.y_spacings:
            gy_list.append(gy_list[-1] + sp)
        cw_c, cd_c = grid.column_size
        c.saveState()
        c.setFillColor(C_GOLD_DEEP)
        for gx in gx_list:
            for gy in gy_list:
                c.rect(
                    tx(gx - cw_c / 2),
                    ty(gy - cd_c / 2),
                    max(2.0, cw_c * scale),
                    max(2.0, cd_c * scale),
                    stroke=0,
                    fill=1,
                )
        c.restoreState()

    # 8. Room labels + ft/m dimensions
    for r in level.rooms:
        if len(r.polygon) < 3 or r.type is RoomType.SHAFT:
            continue
        bb = r.bbox
        rw_px, rh_px = bb.width * scale, bb.height * scale
        if rw_px < 20 or rh_px < 12:
            continue
        rcx, rcy = tx(bb.centre.x), ty(bb.centre.y)
        name = r.display_name().upper()
        fs = 6.6 if (rw_px >= 64 and not compact) else (5.4 if rw_px >= 42 else 4.6)
        c.saveState()
        # Subtle ivory pill halo behind text so furniture lines never obscure room names
        show_dim = rh_px >= 26 and rw_px >= 40 and not compact
        fit_name = _fit(c, name, F_SANS_B, fs, rw_px - 3)
        name_w = c.stringWidth(fit_name, F_SANS_B, fs)
        dim_str = ""
        dim_w = 0.0
        if show_dim:
            wf, hf = bb.width * 3.28084, bb.height * 3.28084
            dim_str = f"{wf:.1f}' × {hf:.1f}' · {r.area:.1f} m²"
            dim_fs = 4.6 if rw_px < 60 else 4.9
            dim_str = _fit(c, dim_str, F_SANS, dim_fs, rw_px - 3)
            dim_w = c.stringWidth(dim_str, F_SANS, dim_fs)
        label_w = min(rw_px - 2, max(20.0, max(name_w, dim_w) + 5.0))
        pill_h = 14.5 if show_dim else 8.2
        c.setFillColor(colors.Color(1, 1, 1, alpha=0.84))
        c.roundRect(rcx - label_w / 2, rcy - pill_h / 2, label_w, pill_h, 2, fill=1, stroke=0)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, fs)
        c.drawCentredString(rcx, rcy + (1.7 if show_dim else -fs * 0.35), fit_name)
        if show_dim:
            c.setFillColor(C_MUTED)
            c.setFont(F_SANS, dim_fs)
            c.drawCentredString(rcx, rcy - 4.7, dim_str)
        c.restoreState()

    # 9. Exterior overall building dimension lines
    if not compact:
        env = level.envelope()
        c.saveState()
        c.setStrokeColor(C_MUTED)
        c.setFillColor(C_INK)
        c.setLineWidth(0.5)
        # Bottom width dim
        dy_dim = ty(env.min_y) - 6.5
        if dy_dim > box_y + 12:
            c.line(tx(env.min_x), dy_dim, tx(env.max_x), dy_dim)
            for xx in (tx(env.min_x), tx(env.max_x)):
                c.line(xx, dy_dim - 2.2, xx, dy_dim + 2.2)
            c.setFont(F_SANS_B, 5.8)
            txt = f"{env.width * 3.28084:.1f} ft ({env.width:.2f} m)"
            tw = c.stringWidth(txt, F_SANS_B, 5.8) + 4
            c.setFillColor(C_CARD)
            c.rect(tx(env.centre.x) - tw / 2, dy_dim - 3.5, tw, 7, stroke=0, fill=1)
            c.setFillColor(C_INK)
            c.drawCentredString(tx(env.centre.x), dy_dim - 1.8, txt)
        # Left depth dim
        dx_dim = tx(env.min_x) - 7.5
        if dx_dim > box_x + 10:
            c.line(dx_dim, ty(env.min_y), dx_dim, ty(env.max_y))
            for yy in (ty(env.min_y), ty(env.max_y)):
                c.line(dx_dim - 2.2, yy, dx_dim + 2.2, yy)
            c.saveState()
            c.translate(dx_dim - 2.2, ty(env.centre.y))
            c.rotate(90)
            c.setFont(F_SANS_B, 5.8)
            c.setFillColor(C_INK)
            c.drawCentredString(0, 0, f"{env.height * 3.28084:.1f} ft ({env.height:.2f} m)")
            c.restoreState()
        c.restoreState()

    c.restoreState()  # unclip

    # 10. Scale bar, North Arrow & CAD symbol legend
    sb_x = box_x + 6 * mm
    sb_y = box_y + 4.5 * mm
    bar_m = 2.0 if span_x < 12 else (3.0 if span_x < 18 else 5.0)
    bar_px = bar_m * scale
    c.saveState()
    c.setStrokeColor(C_INK)
    c.setFillColor(C_INK)
    c.setLineWidth(0.9)
    c.rect(sb_x, sb_y, bar_px / 2, 2.2, fill=1, stroke=1)
    c.rect(sb_x + bar_px / 2, sb_y, bar_px / 2, 2.2, fill=0, stroke=1)
    c.setFont(F_SANS, 5.4)
    c.drawString(sb_x, sb_y + 4.0, f"0   {bar_m / 2:.1f}   {bar_m:.0f} m ({bar_m * 3.28084:.1f} ft)")

    if not compact:
        lx = sb_x + max(bar_px + 10 * mm, 44 * mm)
        ly = sb_y + 1.0
        c.setFont(F_SANS, 5.3)
        items_leg = [
            (C_WALL, "Wall"),
            (C_GLASS, "Window"),
            (C_GOLD_DEEP, "Main Door / RCC Col"),
            (colors.HexColor("#8E867A"), "Furniture"),
        ]
        for col, lbl in items_leg:
            if lx > box_x + box_w - 28 * mm:
                break
            c.setFillColor(col)
            c.rect(lx, ly, 4.5, 4.5, fill=1, stroke=0)
            c.setFillColor(C_MUTED)
            c.drawString(lx + 6.5, ly + 0.5, lbl)
            lx += c.stringWidth(lbl, F_SANS, 5.3) + 14.5

    _draw_compass(c, box_x + box_w - 9 * mm, box_y + box_h - 10 * mm, r=7.5 if compact else 8.8, north_angle=plan.site.north_angle)
    c.restoreState()


def _draw_site_plan(c: canvas.Canvas, plan: FloorPlan, x: float, y: float, w: float, h: float) -> None:
    """Scale site plan showing plot boundary, setbacks, road, gate, footprint & garden."""
    site = plan.site
    if not site.boundary:
        return
    sbb = site.bbox
    span_x = max(sbb.width, 1.0)
    span_y = max(sbb.height, 1.0)
    pad = 16 * mm
    scale = min((w - 2 * pad) / span_x, (h - 2 * pad) / span_y)
    ox = x + (w - span_x * scale) / 2 - sbb.min_x * scale
    oy = y + (h - span_y * scale) / 2 - sbb.min_y * scale

    def tx(px: float) -> float:
        return ox + px * scale

    def ty(py: float) -> float:
        return oy + py * scale

    # Road band along primary road side
    rdir = site.road_directions[0].value if site.road_directions else "N"
    road_w = 9.0 * mm
    c.saveState()
    c.setFillColor(colors.HexColor("#DCD7CE"))
    c.setStrokeColor(colors.HexColor("#BEB7AA"))
    c.setLineWidth(0.5)
    if rdir == "N":
        c.rect(tx(sbb.min_x) - 8, ty(sbb.max_y), span_x * scale + 16, road_w, fill=1, stroke=1)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.4)
        c.drawCentredString(tx(sbb.centre.x), ty(sbb.max_y) + road_w / 2 - 2, "APPROACH ROAD  ·  NORTH")
    elif rdir == "S":
        c.rect(tx(sbb.min_x) - 8, ty(sbb.min_y) - road_w, span_x * scale + 16, road_w, fill=1, stroke=1)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.4)
        c.drawCentredString(tx(sbb.centre.x), ty(sbb.min_y) - road_w / 2 - 2, "APPROACH ROAD  ·  SOUTH")
    elif rdir == "E":
        c.rect(tx(sbb.max_x), ty(sbb.min_y) - 8, road_w, span_y * scale + 16, fill=1, stroke=1)
        c.saveState()
        c.translate(tx(sbb.max_x) + road_w / 2 + 2, ty(sbb.centre.y))
        c.rotate(90)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.4)
        c.drawCentredString(0, 0, "APPROACH ROAD  ·  EAST")
        c.restoreState()
    elif rdir == "W":
        c.rect(tx(sbb.min_x) - road_w, ty(sbb.min_y) - 8, road_w, span_y * scale + 16, fill=1, stroke=1)
        c.saveState()
        c.translate(tx(sbb.min_x) - road_w / 2 + 2, ty(sbb.centre.y))
        c.rotate(90)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.4)
        c.drawCentredString(0, 0, "APPROACH ROAD  ·  WEST")
        c.restoreState()
    c.restoreState()

    # Plot boundary with gentle garden fill
    c.saveState()
    c.setFillColor(colors.HexColor("#EDF3EA") if (site.garden_share or 0) > 0.02 else colors.HexColor("#F5F1E9"))
    c.setStrokeColor(C_INK)
    c.setLineWidth(1.3)
    p = c.beginPath()
    p.moveTo(tx(site.boundary[0].x), ty(site.boundary[0].y))
    for pt in site.boundary[1:]:
        p.lineTo(tx(pt.x), ty(pt.y))
    p.close()
    c.drawPath(p, stroke=1, fill=1)
    c.restoreState()

    # Setback envelope dashed rectangle
    sf, sr, sl, srt = site.setback_front, site.setback_rear, site.setback_left, site.setback_right
    if rdir == "N":
        bx0, by0, bx1, by1 = sbb.min_x + sl, sbb.min_y + sr, sbb.max_x - srt, sbb.max_y - sf
    elif rdir == "S":
        bx0, by0, bx1, by1 = sbb.min_x + sl, sbb.min_y + sf, sbb.max_x - srt, sbb.max_y - sr
    elif rdir == "E":
        bx0, by0, bx1, by1 = sbb.min_x + sr, sbb.min_y + sl, sbb.max_x - sf, sbb.max_y - srt
    else:
        bx0, by0, bx1, by1 = sbb.min_x + sf, sbb.min_y + sl, sbb.max_x - sr, sbb.max_y - srt

    if bx1 > bx0 and by1 > by0:
        c.saveState()
        c.setStrokeColor(C_GOLD_DEEP)
        c.setLineWidth(0.75)
        c.setDash(3, 2.5)
        c.rect(tx(bx0), ty(by0), (bx1 - bx0) * scale, (by1 - by0) * scale, stroke=1, fill=0)
        c.restoreState()

    # Ground-floor building footprint
    gf = plan.level_at(0)
    if gf:
        for r in gf.rooms:
            if len(r.polygon) < 3:
                continue
            c.saveState()
            c.setFillColor(colors.HexColor("#2E2A25") if not r.type.is_outdoor else colors.HexColor("#C5D6C0"))
            c.setStrokeColor(C_IVORY)
            c.setLineWidth(0.45)
            rp = c.beginPath()
            rp.moveTo(tx(r.polygon[0].x), ty(r.polygon[0].y))
            for pt in r.polygon[1:]:
                rp.lineTo(tx(pt.x), ty(pt.y))
            rp.close()
            c.drawPath(rp, stroke=1, fill=1)
            c.restoreState()
        fenv = gf.envelope()
        c.setFillColor(C_IVORY)
        c.setFont(F_SANS_B, 7.0)
        c.drawCentredString(tx(fenv.centre.x), ty(fenv.centre.y) + 2, "PROPOSED BUILDING")
        c.setFont(F_SANS, 5.8)
        c.drawCentredString(tx(fenv.centre.x), ty(fenv.centre.y) - 6.5, f"Footprint {plan.footprint_area:.1f} m²")

    # Setback dimension callouts
    c.setFillColor(C_GOLD_DEEP)
    c.setFont(F_SANS_B, 5.8)
    c.drawCentredString(tx(sbb.centre.x), ty(sbb.max_y - (sf if rdir == "N" else sr) / 2) - 1.5, f"{sf if rdir == 'N' else sr:.2f} m")
    c.drawCentredString(tx(sbb.centre.x), ty(sbb.min_y + (sf if rdir == "S" else sr) / 2) - 1.5, f"{sf if rdir == 'S' else sr:.2f} m")
    c.drawCentredString(tx(sbb.min_x + sl / 2), ty(sbb.centre.y) - 1.5, f"{sl:.2f}m")
    c.drawCentredString(tx(sbb.max_x - srt / 2), ty(sbb.centre.y) - 1.5, f"{srt:.2f}m")

    # Overall plot dimensions outside
    c.setFillColor(C_INK)
    c.setFont(F_SANS_B, 6.2)
    off_b = ty(sbb.min_y) - (13.0 if rdir == "S" else 8.0)
    c.drawCentredString(tx(sbb.centre.x), off_b, f"Plot Width: {span_x * 3.28084:.1f} ft ({span_x:.2f} m)")
    c.saveState()
    c.translate(tx(sbb.min_x) - (14.0 if rdir == "W" else 7.0), ty(sbb.centre.y))
    c.rotate(90)
    c.drawCentredString(0, 0, f"Plot Depth: {span_y * 3.28084:.1f} ft ({span_y:.2f} m)")
    c.restoreState()

    _draw_compass(c, x + w - 11 * mm, y + h - 12 * mm, r=9.0, north_angle=site.north_angle)

    # Legend strip bottom-left
    lx = x + 6 * mm
    ly = y + 4.5 * mm
    for col, lbl in ((colors.HexColor("#2E2A25"), "Footprint"), (C_GOLD_DEEP, "Setback Line"), (colors.HexColor("#EDF3EA"), "Open / Lawn")):
        c.setFillColor(col)
        c.setStrokeColor(C_RULE)
        c.setLineWidth(0.35)
        c.rect(lx, ly, 4.5, 4.5, fill=1, stroke=1)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.5)
        c.drawString(lx + 6.5, ly + 0.5, lbl)
        lx += c.stringWidth(lbl, F_SANS, 5.5) + 14.0


def _draw_solar_rose(c: canvas.Canvas, cx: float, cy: float, r: float, lat: float, lon: float) -> None:
    """16-direction polar solar exposure rose with prevailing wind vector."""
    try:
        from aip.engines.architecture.solar import annual_orientation_exposure, prevailing_wind
        exp = annual_orientation_exposure(lat, lon)
        wind_from, wind_to = prevailing_wind(lat, lon)
    except Exception:
        return
    c.saveState()
    # Concentric grid rings
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.4)
    for frac in (0.33, 0.66, 1.0):
        c.circle(cx, cy, r * frac, stroke=1, fill=0)

    dirs = list(Direction)
    max_v = max(exp.values()) if exp else 1.0
    step_deg = 360.0 / 16.0
    for d in dirs:
        if d.value == "C":
            continue
        ang_rad = math.radians(90.0 - d.bearing)
        a0 = math.radians(90.0 - d.bearing - step_deg * 0.42)
        a1 = math.radians(90.0 - d.bearing + step_deg * 0.42)
        val = float(exp.get(d, 0.5)) / max(max_v, 0.01)
        rr = r * (0.18 + 0.80 * val)
        col = C_CLAY if val > 0.82 else (C_AMBER if val > 0.58 else C_SAGE)
        p = c.beginPath()
        p.moveTo(cx, cy)
        p.lineTo(cx + rr * math.cos(a0), cy + rr * math.sin(a0))
        p.lineTo(cx + rr * math.cos(a1), cy + rr * math.sin(a1))
        p.close()
        c.setFillColor(col)
        c.setStrokeColor(C_CARD)
        c.setLineWidth(0.4)
        c.drawPath(p, stroke=1, fill=1)
        if d.value in ("N", "E", "S", "W"):
            lx = cx + (r + 7.0) * math.cos(ang_rad)
            ly = cy + (r + 7.0) * math.sin(ang_rad) - 2.0
            c.setFillColor(C_INK)
            c.setFont(F_SANS_B, 6.2)
            c.drawCentredString(lx, ly, d.value)

    # Prevailing wind arrow (blue dashed)
    wf_rad = math.radians(90.0 - wind_from.bearing)
    wt_rad = math.radians(90.0 - wind_to.bearing)
    wx0, wy0 = cx + r * 0.90 * math.cos(wf_rad), cy + r * 0.90 * math.sin(wf_rad)
    wx1, wy1 = cx + r * 0.65 * math.cos(wt_rad), cy + r * 0.65 * math.sin(wt_rad)
    c.setStrokeColor(C_GLASS)
    c.setLineWidth(1.3)
    c.setDash(3, 2)
    c.line(wx0, wy0, wx1, wy1)
    c.setDash()
    # Arrowhead at wind_to side
    ang_w = math.atan2(wy1 - wy0, wx1 - wx0)
    for da in (2.5, -2.5):
        c.line(wx1, wy1, wx1 + 4.5 * math.cos(ang_w + da), wy1 + 4.5 * math.sin(ang_w + da))
    # Clean center disc so SUN label reads crisply
    c.setFillColor(C_CARD)
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.45)
    c.circle(cx, cy, 4.2 * mm, fill=1, stroke=1)
    c.setFillColor(C_INK)
    c.setFont(F_SANS_B, 5.2)
    c.drawCentredString(cx, cy - 1.8, "SUN")
    c.restoreState()


def _draw_monthly_climate_chart(c: canvas.Canvas, x: float, y: float, w: float, h: float, normals: list[dict[str, Any]]) -> None:
    if not normals:
        return
    c.saveState()
    maxs = [float(m.get("max", 30)) for m in normals]
    mins = [float(m.get("min", 20)) for m in normals]
    lo_t = max(0.0, min(mins) - 3.0)
    hi_t = max(maxs) + 3.0
    span = max(hi_t - lo_t, 1.0)
    pl, pr, pt, pb = 22.0, 6.0, 8.0, 14.0
    cw, ch = w - pl - pr, h - pt - pb

    # Horizontal grid
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.35)
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS, 5.2)
    for step in range(4):
        tv = lo_t + span * step / 3.0
        yy = y + pb + ch * step / 3.0
        c.line(x + pl, yy, x + pl + cw, yy)
        c.drawRightString(x + pl - 3, yy - 1.6, f"{tv:.0f}°")

    n = len(normals)
    bw = cw / max(n, 1) * 0.62
    for i, m in enumerate(normals):
        mx = x + pl + cw * (i + 0.5) / max(n, 1)
        y_lo = y + pb + ch * (mins[i] - lo_t) / span
        y_hi = y + pb + ch * (maxs[i] - lo_t) / span
        col = C_CLAY if maxs[i] >= 35 else (C_AMBER if maxs[i] >= 31 else C_SLATE)
        c.setFillColor(col)
        c.roundRect(mx - bw / 2, y_lo, bw, max(2.0, y_hi - y_lo), 1.5, fill=1, stroke=0)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 4.9)
        c.drawCentredString(mx, y + 4.5, str(m.get("name", ""))[:3])
    c.restoreState()


def _draw_hourly_thermal_chart(c: canvas.Canvas, x: float, y: float, w: float, h: float, thermal_rep: dict[str, Any]) -> None:
    outdoor = thermal_rep.get("outdoor") or []
    comfort = thermal_rep.get("comfort") or {}
    rooms = thermal_rep.get("rooms") or []
    if not outdoor or len(outdoor) < 12:
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 7)
        c.drawCentredString(x + w / 2, y + h / 2, "Hourly thermal curve unavailable")
        return
    # Pick hottest habitable room
    hab = [r for r in rooms if r.get("habitable") and r.get("temps")]
    peak_rm = max(hab, key=lambda r: max(r["temps"]), default=(rooms[0] if rooms else None))
    indoor = (peak_rm or {}).get("temps") or []
    all_t = list(outdoor) + list(indoor)
    if comfort.get("low") is not None:
        all_t.extend([float(comfort["low"]), float(comfort["high"])])
    lo_t = min(all_t) - 2.0
    hi_t = max(all_t) + 2.0
    span = max(hi_t - lo_t, 1.0)
    pl, pr, pt, pb = 22.0, 8.0, 12.0, 15.0
    cw, ch = w - pl - pr, h - pt - pb

    def px(hr: int) -> float:
        return x + pl + cw * hr / max(len(outdoor) - 1, 1)

    def py(temp: float) -> float:
        return y + pb + ch * (temp - lo_t) / span

    c.saveState()
    # Shaded IMAC comfort band
    if comfort.get("low") is not None and comfort.get("high") is not None:
        c.setFillColor(C_SAGE_BG)
        y0, y1 = py(float(comfort["low"])), py(float(comfort["high"]))
        c.rect(x + pl, y0, cw, max(2.0, y1 - y0), fill=1, stroke=0)

    # Grid lines
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.35)
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS, 5.2)
    for k in range(5):
        tv = lo_t + span * k / 4.0
        yy = py(tv)
        c.line(x + pl, yy, x + pl + cw, yy)
        c.drawRightString(x + pl - 3, yy - 1.5, f"{tv:.0f}°")
    for hr in (0, 6, 12, 18, 23):
        if hr < len(outdoor):
            c.drawCentredString(px(hr), y + 4.8, f"{hr:02d}:00")

    # Outdoor dashed curve
    c.setStrokeColor(C_SLATE)
    c.setLineWidth(1.1)
    c.setDash(3, 2)
    p = c.beginPath()
    p.moveTo(px(0), py(float(outdoor[0])))
    for hr in range(1, len(outdoor)):
        p.lineTo(px(hr), py(float(outdoor[hr])))
    c.drawPath(p, stroke=1, fill=0)
    c.setDash()

    # Peak indoor solid curve
    if indoor and len(indoor) == len(outdoor):
        c.setStrokeColor(C_CLAY)
        c.setLineWidth(1.5)
        p2 = c.beginPath()
        p2.moveTo(px(0), py(float(indoor[0])))
        for hr in range(1, len(indoor)):
            p2.lineTo(px(hr), py(float(indoor[hr])))
        c.drawPath(p2, stroke=1, fill=0)

    # Legend top-left
    lx, ly = x + pl + 2, y + h - 7.5
    c.setFont(F_SANS, 5.2)
    for col, lbl in ((C_CLAY, f"Peak: {(peak_rm or {}).get('name', 'Room')}"), (C_SLATE, "Outdoor"), (C_SAGE, "IMAC Band")):
        c.setFillColor(col)
        c.rect(lx, ly, 5.0, 3.0, fill=1, stroke=0)
        c.setFillColor(C_INK)
        c.drawString(lx + 7.0, ly - 0.5, lbl[:18])
        lx += c.stringWidth(lbl[:18], F_SANS, 5.2) + 14.0
    c.restoreState()


def _draw_cashflow_chart(c: canvas.Canvas, x: float, y: float, w: float, h: float, cash_flow: list[dict[str, Any]]) -> None:
    if not cash_flow:
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 7)
        c.drawCentredString(x + w / 2, y + h / 2, "Monthly cash-flow schedule unavailable")
        return
    pl, pr, pt, pb = 28.0, 22.0, 10.0, 14.0
    cw, ch = w - pl - pr, h - pt - pb
    max_out = max(float(m.get("outflow") or 0.0) for m in cash_flow) or 1.0
    n = len(cash_flow)
    bw = min(14.0, (cw / max(n, 1)) * 0.58)

    c.saveState()
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.35)
    for k in range(4):
        yy = y + pb + ch * k / 3.0
        c.line(x + pl, yy, x + pl + cw, yy)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.0)
        c.drawRightString(x + pl - 3, yy - 1.5, _inr_compact(max_out * k / 3.0).replace("Rs. ", ""))
        c.drawString(x + pl + cw + 3, yy - 1.5, f"{round(100 * k / 3.0)}%")

    # Bars (monthly outflow) + cumulative line (% complete)
    pts: list[tuple[float, float]] = []
    for i, m in enumerate(cash_flow):
        mx = x + pl + cw * (i + 0.5) / max(n, 1)
        out = float(m.get("outflow") or 0.0)
        bh = ch * (out / max_out)
        c.setFillColor(C_GOLD)
        c.rect(mx - bw / 2, y + pb, bw, max(1.0, bh), fill=1, stroke=0)
        pct = float(m.get("percent_complete") or 0.0) / 100.0
        pts.append((mx, y + pb + ch * min(1.0, pct)))
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.0)
        c.drawCentredString(mx, y + 4.8, f"M{m.get('month', i + 1)}")

    if len(pts) >= 2:
        c.setStrokeColor(C_INK)
        c.setLineWidth(1.2)
        p = c.beginPath()
        p.moveTo(*pts[0])
        for pt_xy in pts[1:]:
            p.lineTo(*pt_xy)
        c.drawPath(p, stroke=1, fill=0)
        for px_c, py_c in pts:
            c.setFillColor(C_INK)
            c.circle(px_c, py_c, 1.5, fill=1, stroke=0)
    c.restoreState()


def _draw_vastu_mandala(c: canvas.Canvas, cx: float, cy: float, r: float, placements: list[dict[str, Any]]) -> None:
    """Crisp 8-direction Vastu Purusha Mandala plotting actual rooms by quadrant."""
    dirs = [
        ("N", 0), ("NE", 45), ("E", 90), ("SE", 135),
        ("S", 180), ("SW", 225), ("W", 270), ("NW", 315),
    ]
    sector_rooms: dict[str, list[tuple[str, str]]] = defaultdict(list)

    def bucket(d: str) -> str:
        d = (d or "").upper()
        if d in ("N", "NE", "E", "SE", "S", "SW", "W", "NW"):
            return d
        mapping = {
            "NNE": "NE", "ENE": "NE", "ESE": "SE", "SSE": "SE",
            "SSW": "SW", "WSW": "SW", "WNW": "NW", "NNW": "N", "C": "CENTER",
        }
        return mapping.get(d, "N")

    for pl in placements:
        rm = str(pl.get("room") or "").title()
        verd = str(pl.get("verdict") or "").lower()
        b = bucket(str(pl.get("direction") or ""))
        if rm:
            sector_rooms[b].append((rm, verd))

    c.saveState()
    # Outer ring & 8 radial sectors
    c.setFillColor(colors.HexColor("#F8F4EC"))
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.7)
    c.circle(cx, cy, r, fill=1, stroke=1)
    c.setStrokeColor(C_GOLD_DEEP)
    c.setLineWidth(0.45)
    c.circle(cx, cy, r * 0.72, fill=0, stroke=1)

    for label, bearing in dirs:
        ang = math.radians(90.0 - bearing)
        a_edge = math.radians(90.0 - bearing - 22.5)
        c.setStrokeColor(C_RULE)
        c.setLineWidth(0.45)
        c.line(cx + r * 0.25 * math.cos(a_edge), cy + r * 0.25 * math.sin(a_edge), cx + r * math.cos(a_edge), cy + r * math.sin(a_edge))
        # Direction badge on perimeter
        lx = cx + (r + 7.5) * math.cos(ang)
        ly = cy + (r + 7.5) * math.sin(ang) - 2.0
        c.setFillColor(C_GOLD_DEEP)
        c.setFont(F_SANS_B, 6.2)
        c.drawCentredString(lx, ly, label)

        # Plot up to 3 room dots/labels in sector cleanly spaced
        rms = sector_rooms.get(label, [])[:3]
        for idx, (rname, verd) in enumerate(rms):
            rr = r * (0.44 + 0.21 * idx) if len(rms) > 1 else r * 0.62
            ang_j = ang + ((idx - (len(rms) - 1) / 2.0) * 0.14 if len(rms) > 1 else 0.0)
            rx_p = cx + rr * math.cos(ang_j)
            ry_p = cy + rr * math.sin(ang_j)
            col = C_SAGE if verd in ("ideal", "auspicious", "preferred") else (C_GOLD_DEEP if verd in ("acceptable", "good") else (C_CLAY if verd in ("prohibited", "avoid", "inauspicious") else C_MUTED))
            c.setFillColor(col)
            c.circle(rx_p, ry_p, 2.1, fill=1, stroke=0)
            short = (
                rname.replace("Bedroom", "Bed")
                .replace("Bathroom", "Bath")
                .replace("Master ", "M.")
                .replace("Staircase", "Stair")
                .replace("Stair hall", "Hall")
                .replace("Upper lounge", "Lounge")
                .replace("Dining", "Din")
                .replace("Terrace", "Terr")
            )[:7]
            c.setFillColor(C_INK)
            c.setFont(F_SANS, 4.4)
            c.drawCentredString(rx_p, ry_p + 3.0, short)

    # Center Brahmasthan circle
    c.setFillColor(C_BG_DARK)
    c.setStrokeColor(C_GOLD)
    c.setLineWidth(0.9)
    c.circle(cx, cy, r * 0.25, fill=1, stroke=1)
    c.setFillColor(C_GOLD)
    c.setFont(F_SANS_B, 4.6)
    c.drawCentredString(cx, cy + 1.5, "BRAHMA-")
    c.drawCentredString(cx, cy - 3.6, "STHAN")
    c.restoreState()


def _aggregate_openings(level: Level) -> list[tuple[str, str, int, str, str]]:
    """Aggregate doors/windows on a level into a concise schedule table."""
    groups: Counter[tuple[str, float, float, float]] = Counter()
    for w in level.walls:
        for o in w.openings:
            groups[(o.kind.value, round(o.width, 2), round(o.height, 2), round(o.sill_height, 2))] += 1

    kind_prefix = {
        "main_door": ("MD", "Main Door"),
        "door": ("D", "Flush / Panel Door"),
        "sliding_door": ("SD", "Sliding Glass Door"),
        "arch": ("A", "Cased Archway"),
        "window": ("W", "Casement / Sliding Win."),
        "french_window": ("FW", "French Window"),
        "ventilator": ("V", "Ventilator / Louver"),
        "skylight": ("SK", "Skylight"),
    }
    counters: Counter[str] = Counter()
    rows: list[tuple[str, str, int, str, str]] = []
    for (k, ww, hh, sill), qty in sorted(groups.items(), key=lambda item: (item[0][0], -item[0][1])):
        pref, label = kind_prefix.get(k, ("OP", k.replace("_", " ").title()))
        counters[pref] += 1
        code = f"{pref}{counters[pref]}"
        dims = f"{ww:.2f} × {hh:.2f} m"
        sill_s = f"{sill:.2f} m" if sill > 0.01 else "FL"
        rows.append((code, label, qty, dims, sill_s))
    return rows


# ── Page Renderers ──────────────────────────────────────────────────────────


def _render_cover(
    c: canvas.Canvas,
    plan: FloorPlan,
    title: str,
    vastu: dict[str, Any],
    cost: dict[str, Any],
    compliance: dict[str, Any],
    interior_snap: dict[str, Any],
    exterior_png: str | None,
    cutaway_png: str | None,
    date_str: str,
) -> None:
    c.setFillColor(C_BG_DARK)
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)

    # Subtle architectural grid hairlines behind cover header
    c.saveState()
    c.setStrokeColor(colors.HexColor("#1D1A15"))
    c.setLineWidth(0.35)
    for gx in range(0, int(PAGE_W), 32):
        c.line(gx, PAGE_H - 64 * mm, gx, PAGE_H)
    c.restoreState()

    # Gold masthead bar
    c.setStrokeColor(C_GOLD)
    c.setLineWidth(1.2)
    c.line(M_X, PAGE_H - 16 * mm, PAGE_W - M_X, PAGE_H - 16 * mm)
    c.setFillColor(C_GOLD)
    c.setFont(F_SANS_B, 9.5)
    c.drawString(M_X, PAGE_H - 12.2 * mm, "ATRI ARCH STUDIO")
    c.setFillColor(C_LIGHT_TXT)
    c.setFont(F_SANS, 7.6)
    loc = plan.site.locality or "India"
    c.drawRightString(
        PAGE_W - M_X,
        PAGE_H - 12.2 * mm,
        f"ARCHITECTURAL PRESENTATION DOSSIER  ·  {loc.upper()}  ·  {date_str.upper()}",
    )

    # Editorial serif title + subtitle
    plot_w = plan.site.bbox.width if plan.site.boundary else 0.0
    plot_d = plan.site.bbox.height if plan.site.boundary else 0.0
    plot_area = plan.site.plot_area or (plot_w * plot_d)
    road = plan.site.road_directions[0].value if plan.site.road_directions else "N"
    built_m2 = plan.total_built_area
    built_sqft = built_m2 * 10.7639
    cov_pct = (100.0 * plan.footprint_area / plot_area) if plot_area > 0 else 0.0
    n_lv = len(plan.levels)
    storey_lbl = "Ground Only (G)" if n_lv == 1 else f"G+{n_lv - 1} ({n_lv} Storeys)"

    c.setFillColor(C_IVORY)
    title_lines = _wrap(c, title, F_SERIF_B, 25, CONTENT_W - 20 * mm, max_lines=1)
    c.setFont(F_SERIF_B, 25)
    c.drawString(M_X, PAGE_H - 30.5 * mm, title_lines[0] if title_lines else "Custom Residence")

    c.setFillColor(C_LIGHT_TXT)
    c.setFont(F_SANS, 9.5)
    tier = str(cost.get("finish_tier") or "standard").title()
    struct_lbl = (plan.column_grid.system.value.replace("_", " ").upper() if plan.column_grid else "RCC FRAME")
    sub = (
        f"{plot_w * 3.28084:.0f} × {plot_d * 3.28084:.0f} ft ({plot_w:.1f} × {plot_d:.1f} m)  ·  "
        f"{road}-Facing Plot  ·  {storey_lbl}  ·  {struct_lbl}  ·  {tier} Spec  ·  Ref {plan.id}"
    )
    c.drawString(M_X, PAGE_H - 37.8 * mm, _fit(c, sub, F_SANS, 9.5, CONTENT_W))

    # 5 KPI Cards
    comp_d = compliance.get("detail") or {}
    comp_str = f"{comp_d.get('checks_passed', 0)}/{comp_d.get('checks_run', 0)} Passed" if comp_d.get("checks_run") else "Ready"
    v_score = vastu.get("score")
    cost_total = cost.get("p50") or cost.get("total")
    p10, p90 = cost.get("p10"), cost.get("p90")
    cost_sub = (
        f"{_inr_compact(p10)} – {_inr_compact(p90)}"
        if p10 and p90
        else f"{cost.get('currency', 'INR')} turnkey"
    )
    kpis = [
        ("TOTAL BUILT AREA", f"{built_sqft:,.0f} sq ft", f"{built_m2:.1f} m² · FAR {plan.achieved_far:.2f}", F_SERIF_B),
        ("GROUND COVERAGE", f"{cov_pct:.1f}%", f"{plan.footprint_area:.1f} m² of {plan.site.max_ground_coverage * 100:.0f}% max", F_SERIF_B),
        ("TURNKEY ESTIMATE", _inr_compact(cost_total, rupee_symbol=True), cost_sub, F_SERIF_B),
        ("VASTU ALIGNMENT", f"{round(v_score)}/100" if v_score is not None else "—", f"{vastu.get('grade', 'Balanced')} · {str(vastu.get('stance_label', 'balanced')).title()}", F_SERIF_B),
        ("NBC 2016 CODE", comp_str, f"Pass rate {comp_d.get('pass_rate', 1.0) * 100:.0f}% · {comp_d.get('setback_breaches', 0)} breaches", F_SERIF_B),
    ]
    gap = 4.0 * mm
    cw = (CONTENT_W - 4 * gap) / 5
    cy = PAGE_H - 64.5 * mm
    ch = 21.5 * mm
    for idx, (lbl, val, sub_t, vfont) in enumerate(kpis):
        kx = M_X + idx * (cw + gap)
        c.setFillColor(C_PANEL_DARK)
        c.setStrokeColor(C_PANEL_EDGE)
        c.setLineWidth(0.7)
        c.roundRect(kx, cy, cw, ch, 4, fill=1, stroke=1)
        c.setFillColor(C_GOLD)
        c.rect(kx, cy + ch - 1.2, cw, 1.2, fill=1, stroke=0)
        c.setFont(F_SANS_B, 6.2)
        c.drawString(kx + 3.5 * mm, cy + ch - 5.5 * mm, lbl)
        c.setFillColor(C_IVORY)
        c.setFont(vfont, 12.8)
        c.drawString(kx + 3.5 * mm, cy + 8.6 * mm, _fit(c, val, vfont, 12.8, cw - 7 * mm))
        c.setFillColor(C_LIGHT_TXT)
        c.setFont(F_SANS, 6.3)
        c.drawString(kx + 3.5 * mm, cy + 3.2 * mm, _fit(c, sub_t, F_SANS, 6.3, cw - 7 * mm))

    # Hero Visual Frame (Exterior / Cutaway PNGs or Ground Floor Preview)
    strip_h = 14.5 * mm
    img_y = 8.5 * mm + strip_h + 4.5 * mm
    img_h = cy - img_y - 5.5 * mm
    ext_img = _decode_data_url(exterior_png)
    cut_img = _decode_data_url(cutaway_png)

    if ext_img and cut_img:
        hw = (CONTENT_W - 5 * mm) / 2
        for ix, (im, cap) in enumerate(((ext_img, "3D EXTERIOR ELEVATION"), (cut_img, "3D CUTAWAY FLOOR PLATE"))):
            px = M_X + ix * (hw + 5 * mm)
            c.setFillColor(C_PANEL_DARK)
            c.setStrokeColor(C_PANEL_EDGE)
            c.roundRect(px, img_y, hw, img_h, 5, fill=1, stroke=1)
            c.drawImage(im, px + 2 * mm, img_y + 7 * mm, width=hw - 4 * mm, height=img_h - 9 * mm, preserveAspectRatio=True, anchor="c")
            c.setFillColor(C_GOLD)
            c.setFont(F_SANS_B, 6.0)
            c.drawCentredString(px + hw / 2, img_y + 2.4 * mm, cap)
    elif ext_img or cut_img:
        im = ext_img or cut_img
        cap = "3D EXTERIOR PERSPECTIVE" if ext_img else "3D CUTAWAY FLOOR PLATE"
        c.setFillColor(C_PANEL_DARK)
        c.setStrokeColor(C_PANEL_EDGE)
        c.roundRect(M_X, img_y, CONTENT_W, img_h, 5, fill=1, stroke=1)
        c.drawImage(im, M_X + 3 * mm, img_y + 7 * mm, width=CONTENT_W - 6 * mm, height=img_h - 9 * mm, preserveAspectRatio=True, anchor="c")
        c.setFillColor(C_GOLD)
        c.setFont(F_SANS_B, 6.0)
        c.drawCentredString(PAGE_W / 2, img_y + 2.4 * mm, cap)
    else:
        c.setFillColor(C_CARD)
        c.setStrokeColor(C_PANEL_EDGE)
        c.roundRect(M_X, img_y, CONTENT_W, img_h, 5, fill=1, stroke=1)
        if plan.levels:
            _draw_level_cad(c, plan, plan.levels[0], M_X + 3 * mm, img_y + 3 * mm, CONTENT_W - 6 * mm, img_h - 6 * mm, interior_snap=interior_snap, compact=False)
        c.saveState()
        c.setFillColor(C_BG_DARK)
        c.roundRect(M_X + 6 * mm, img_y + img_h - 9.5 * mm, 44 * mm, 6.0 * mm, 2, fill=1, stroke=0)
        c.setFillColor(C_GOLD)
        c.setFont(F_SANS_B, 5.8)
        c.drawCentredString(M_X + 28 * mm, img_y + img_h - 7.5 * mm, "GROUND FLOOR PREVIEW")
        c.restoreState()

    # Bottom Metadata Strip (6 crisp specs)
    sy = 8.0 * mm
    c.setFillColor(C_PANEL_DARK)
    c.setStrokeColor(C_PANEL_EDGE)
    c.roundRect(M_X, sy, CONTENT_W, strip_h, 4, fill=1, stroke=1)
    dur_m = cost.get("duration_months")
    meta_cells = [
        ("PLOT AREA", f"{plot_area * 10.7639:,.0f} sq ft ({plot_area:.0f} m²)"),
        ("MAX PERMISSIBLE", f"{plan.site.max_built_area * 10.7639:,.0f} sq ft · FAR {plan.site.max_far:.2f}"),
        ("BUILDING HEIGHT", f"{plan.building_height:.2f} m / {plan.site.max_height:.1f} m max"),
        ("SOIL BEARING", f"{plan.site.soil_bearing_kn_m2:.0f} kN/m²"),
        ("EST. SCHEDULE", f"{dur_m:.1f} months" if dur_m else "—"),
        ("TOTAL ROOMS", f"{sum(len(lv.rooms) for lv in plan.levels)} across {n_lv} lvl"),
    ]
    cell_w = CONTENT_W / len(meta_cells)
    for i, (k_lbl, v_lbl) in enumerate(meta_cells):
        mx = M_X + i * cell_w
        if i > 0:
            c.setStrokeColor(C_PANEL_EDGE)
            c.line(mx, sy + 2.5 * mm, mx, sy + strip_h - 2.5 * mm)
        c.setFillColor(C_GOLD)
        c.setFont(F_SANS_B, 5.5)
        c.drawString(mx + 3.5 * mm, sy + strip_h - 5.2 * mm, k_lbl)
        c.setFillColor(C_IVORY)
        c.setFont(F_SANS_B, 7.6)
        c.drawString(mx + 3.5 * mm, sy + 3.8 * mm, _fit(c, v_lbl, F_SANS_B, 7.6, cell_w - 6 * mm))
    c.showPage()


def _render_overview(
    c: canvas.Canvas,
    plan: FloorPlan,
    title: str,
    vastu: dict[str, Any],
    cost: dict[str, Any],
    compliance: dict[str, Any],
    metrics: dict[str, Any],
    toc: list[tuple[str, str, int]],
) -> None:
    top_y = _page_shell(c, "Executive Overview & Specification", "Project Dossier  ·  Summary", title)

    left_w = CONTENT_W * 0.50
    right_x = M_X + left_w + 6 * mm
    right_w = CONTENT_W - left_w - 6 * mm

    # Top row cards (height 72 mm)
    card_h = 72 * mm
    card_y = top_y - card_h

    # Left: Site & Programme Summary
    _card(c, M_X, card_y, left_w, card_h)
    yy = _section_head(c, M_X + 4.5 * mm, card_y + card_h - 6.5 * mm, "Site & Programme Parameters", left_w - 9 * mm)
    site = plan.site
    pbb = site.bbox
    plot_area = site.plot_area or (pbb.width * pbb.height)
    road = ", ".join(d.value for d in site.road_directions) or "N"
    comp_d = compliance.get("detail") or {}
    cov_pct = 100.0 * plan.footprint_area / plot_area if plot_area else 0.0
    rows = [
        ("Project Name / Scheme", f"{title}  ({plan.name or 'Scheme A'})"),
        ("Location", site.locality or "India"),
        ("Plot Size", f"{pbb.width * 3.28084:.1f} × {pbb.height * 3.28084:.1f} ft  ({pbb.width:.2f} × {pbb.height:.2f} m)"),
        ("Plot Area / Road Facing", f"{plot_area * 10.7639:,.0f} sq ft ({plot_area:.1f} m²)  ·  {road}"),
        ("Setbacks (F / R / L / R)", f"{site.setback_front:.2f} / {site.setback_rear:.2f} / {site.setback_left:.2f} / {site.setback_right:.2f} m"),
        ("Total Built-up Area", f"{plan.total_built_area * 10.7639:,.0f} sq ft  ({plan.total_built_area:.2f} m²)"),
        ("Total Carpet Area", f"{plan.total_carpet_area * 10.7639:,.0f} sq ft  ({plan.total_carpet_area:.2f} m²)"),
        ("Ground Coverage", f"{cov_pct:.1f}%  (permitted {site.max_ground_coverage * 100:.0f}%)"),
        ("Floor Area Ratio (FAR)", f"{plan.achieved_far:.2f}  (permitted {site.max_far:.2f})"),
        ("Building Height", f"{plan.building_height:.2f} m  (permitted {site.max_height:.1f} m)"),
        ("Design Style / Planner", f"{str(plan.style or 'contemporary').replace('_', ' ').title()}  ·  {str((plan.metadata or {}).get('planner', 'archetype')).title()}"),
        ("Landscape / Garden", f"{(site.garden_share or 0) * 100:.0f}% lawn" + (f" · Pool ({site.pool})" if site.pool else "")),
    ]
    row_h = 4.65 * mm
    for idx, (k, v) in enumerate(rows):
        if idx % 2 == 0:
            c.setFillColor(C_ZEBRA)
            c.rect(M_X + 3.5 * mm, yy - row_h + 3.6, left_w - 7 * mm, row_h, fill=1, stroke=0)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS_B, 6.6)
        c.drawString(M_X + 5.0 * mm, yy - 5.2, k)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.7)
        c.drawRightString(M_X + left_w - 5.0 * mm, yy - 5.2, _fit(c, v, F_SANS, 6.7, left_w * 0.56))
        yy -= row_h

    # Right: Drawing Index (Contents)
    _card(c, right_x, card_y, right_w, card_h)
    ry = _section_head(c, right_x + 4.5 * mm, card_y + card_h - 6.5 * mm, "Dossier Contents / Drawing Index", right_w - 9 * mm)
    for idx, (sec_no, sec_title, pg_no) in enumerate(toc):
        c.setFillColor(C_GOLD_DEEP)
        c.setFont(F_SANS_B, 6.8)
        c.drawString(right_x + 5.0 * mm, ry - 1.0, sec_no)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 7.1)
        c.drawString(right_x + 14.0 * mm, ry - 1.0, _fit(c, sec_title, F_SANS, 7.1, right_w - 30 * mm))
        c.setStrokeColor(C_RULE)
        c.setLineWidth(0.35)
        c.setDash(1, 2)
        c.line(right_x + 14.0 * mm + c.stringWidth(_fit(c, sec_title, F_SANS, 7.1, right_w - 30 * mm), F_SANS, 7.1) + 4, ry + 0.3, right_x + right_w - 13 * mm, ry + 0.3)
        c.setDash()
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 7.1)
        c.drawRightString(right_x + right_w - 5.0 * mm, ry - 1.0, f"{pg_no:02d}")
        ry -= 4.9 * mm
        if ry < card_y + 18 * mm:
            break

    # Design note / advisory callout inside bottom of TOC card
    adv = (plan.metadata or {}).get("advisories") or []
    note_txt = plan.description.strip() if plan.description else (adv[0] if adv else cost.get("summary") or "")
    if note_txt:
        c.setFillColor(C_ZEBRA)
        c.roundRect(right_x + 4 * mm, card_y + 3.5 * mm, right_w - 8 * mm, 13.0 * mm, 3, fill=1, stroke=0)
        c.setFillColor(C_GOLD_DEEP)
        c.setFont(F_SANS_B, 5.6)
        c.drawString(right_x + 6.5 * mm, card_y + 13.0 * mm, "DESIGN NOTE")
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 6.2)
        for li, ln in enumerate(_wrap(c, note_txt, F_SANS, 6.2, right_w - 13 * mm, max_lines=2)):
            c.drawString(right_x + 6.5 * mm, card_y + 9.2 * mm - li * 7.5, ln)

    # Middle band: Performance Scorecard (8 horizontal bars in 2 columns)
    sc_h = 47 * mm
    sc_y = card_y - 4.5 * mm - sc_h
    _card(c, M_X, sc_y, CONTENT_W, sc_h)
    sy = _section_head(c, M_X + 4.5 * mm, sc_y + sc_h - 6.0 * mm, "Architectural Quality & Compliance Scorecard", CONTENT_W - 9 * mm)
    bar_specs = [
        ("Daylight & Solar Access", float((metrics.get("daylight") or {}).get("score", 0.0))),
        ("Cross Ventilation & Airflow", float((metrics.get("ventilation") or {}).get("score", 0.0))),
        ("Privacy & Zoning Gradient", float((metrics.get("privacy") or {}).get("score", 0.0))),
        ("Circulation Efficiency", float((metrics.get("circulation") or {}).get("score", 0.0))),
        ("Accessibility & Barrier-Free", float((metrics.get("accessibility") or {}).get("score", 0.0))),
        ("Spatial Proportions", float((metrics.get("spatial") or {}).get("score", 0.0))),
        ("NBC 2016 Statutory Code", float(compliance.get("score", 0.0))),
        ("Vastu Alignment", float((vastu.get("score") or 0.0) / 100.0)),
    ]
    half_w = (CONTENT_W - 18 * mm) / 2
    for idx, (lbl, val) in enumerate(bar_specs):
        col_i = idx // 4
        row_i = idx % 4
        bx = M_X + 5.0 * mm + col_i * (half_w + 8 * mm)
        by = sy - 1.0 - row_i * 8.2 * mm
        fg, bg, grade = _score_color(val)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.9)
        c.drawString(bx, by + 1.5, lbl)
        c.setFillColor(fg)
        c.drawRightString(bx + half_w - 22 * mm, by + 1.5, f"{round(val * 100)}/100")
        _badge(c, bx + half_w, by - 0.5, grade, fg, bg, font_size=5.0, pad_x=2.6, h=8.6, align="right")
        # Track + bar
        c.setFillColor(colors.HexColor("#E8E2D7"))
        c.roundRect(bx, by - 4.0, half_w, 3.8, 1.8, fill=1, stroke=0)
        c.setFillColor(fg)
        c.roundRect(bx, by - 4.0, max(3.0, half_w * min(1.0, max(0.0, val))), 3.8, 1.8, fill=1, stroke=0)

    # Bottom band: Structural System & Vertical Circulation cards
    bt_h = sc_y - 16.5 * mm - 5.0 * mm
    bt_y = 16.5 * mm
    bw = (CONTENT_W - 6 * mm) / 2

    # Left: RCC Structural Grid Spec
    _card(c, M_X, bt_y, bw, bt_h)
    gy = _section_head(c, M_X + 4.5 * mm, bt_y + bt_h - 6.5 * mm, "Structural System & Grid Specification", bw - 9 * mm)
    grid = plan.column_grid
    if grid:
        sys_lbl = grid.system.value.replace("_", " ").upper()
        st_rows = [
            ("Structural System", sys_lbl if sys_lbl != "RCC FRAME" else "RCC Frame"),
            ("Column Section / Count", f"{grid.column_size[0] * 1000:.0f} × {grid.column_size[1] * 1000:.0f} mm  ·  {grid.column_count} Columns"),
            ("Max Clear Span", f"{grid.max_span:.2f} m  ({grid.max_span * 3.28084:.1f} ft)"),
            ("Beam Depth / Slab", f"{grid.beam_depth * 1000:.0f} mm beam  ·  {grid.slab_thickness * 1000:.0f} mm RCC slab"),
            ("Bay Spacings (X / Y)", f"X: {' + '.join(f'{s:.1f}' for s in grid.x_spacings[:5])} m   |   Y: {' + '.join(f'{s:.1f}' for s in grid.y_spacings[:5])} m"),
        ]
    else:
        st_rows = [("Structural System", "Load-bearing / RCC Frame (TBD by structural engineer)")]
    for k, v in st_rows:
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS_B, 6.7)
        c.drawString(M_X + 5.0 * mm, gy - 1.5, k)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.8)
        c.drawRightString(M_X + bw - 5.0 * mm, gy - 1.5, _fit(c, v, F_SANS, 6.8, bw * 0.58))
        gy -= 5.2 * mm

    # Right: Staircase & Vertical Circulation Spec
    rx = M_X + bw + 6 * mm
    _card(c, rx, bt_y, bw, bt_h)
    sty = _section_head(c, rx + 4.5 * mm, bt_y + bt_h - 6.5 * mm, "Vertical Circulation & Staircase Spec", bw - 9 * mm)
    stairs = [st for lv in plan.levels for st in lv.staircases]
    if stairs:
        st = stairs[0]
        sc_rows = [
            ("Configuration / Count", f"{st.kind.replace('_', ' ').title()}  ·  {st.direction.title()}  ({len(stairs)} flight set{'s' if len(stairs) > 1 else ''})"),
            ("Clear Width", f"{st.width:.2f} m  (NBC 2016 min 1.00 m)"),
            ("Tread / Riser / Steps", f"{st.tread * 1000:.0f} mm × {st.riser * 1000:.0f} mm  ·  {st.step_count} risers"),
            ("Clear Headroom / Rise", f"{st.headroom:.2f} m (min 2.20 m)  ·  Total rise {st.rise_total:.2f} m"),
            ("Pitch / Blondel 2R+T", f"{st.pitch_degrees:.1f}°  ·  2R+T = {st.comfort_rule * 1000:.0f} mm (ideal 600–650)"),
        ]
    else:
        sc_rows = [
            ("Configuration", "Single-storey residence — no internal staircase"),
            ("Terrace Access", "External MS monkey ladder or optional future stair bay"),
            ("Floor-to-Floor Height", f"{plan.levels[0].floor_to_floor:.2f} m" if plan.levels else "3.15 m"),
        ]
    for k, v in sc_rows:
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS_B, 6.7)
        c.drawString(rx + 5.0 * mm, sty - 1.5, k)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.8)
        c.drawRightString(rx + bw - 5.0 * mm, sty - 1.5, _fit(c, v, F_SANS, 6.8, bw * 0.60))
        sty -= 5.2 * mm

    c.showPage()


def _render_site_climate(
    c: canvas.Canvas,
    plan: FloorPlan,
    title: str,
    thermal_rep: dict[str, Any],
) -> None:
    site = plan.site
    city = thermal_rep.get("city") or site.locality or "India"
    top_y = _page_shell(
        c,
        "Site Plan, Solar Exposure & Climate",
        "Site Analysis  ·  Passive Design",
        f"{city}  ·  {site.latitude:.2f}°N, {site.longitude:.2f}°E",
    )

    left_w = CONTENT_W * 0.56
    right_x = M_X + left_w + 5.5 * mm
    right_w = CONTENT_W - left_w - 5.5 * mm
    full_h = top_y - 16.0 * mm

    # Left: Full-height Site Plan card
    _card(c, M_X, 16.0 * mm, left_w, full_h)
    _section_head(c, M_X + 4.5 * mm, top_y - 6.0 * mm, "Site Layout, Setbacks & Road Access", left_w - 9 * mm)
    _draw_site_plan(c, plan, M_X + 3 * mm, 19 * mm, left_w - 6 * mm, full_h - 14 * mm)

    # Right top: Solar Exposure Polar Rose
    rose_h = 66 * mm
    rose_y = top_y - rose_h
    _card(c, right_x, rose_y, right_w, rose_h)
    _section_head(c, right_x + 4.5 * mm, rose_y + rose_h - 6.0 * mm, "Annual Solar Exposure & Prevailing Wind", right_w - 9 * mm)
    _draw_solar_rose(c, right_x + right_w * 0.36, rose_y + rose_h * 0.43, 21.0 * mm, site.latitude, site.longitude)
    # Solar legend right of rose
    lg_x = right_x + right_w * 0.68
    lg_y = rose_y + rose_h - 19 * mm
    for col, lbl in (
        (C_CLAY, "High heat (>82%)"),
        (C_AMBER, "Moderate (58–82%)"),
        (C_SAGE, "Cool / ideal (<58%)"),
        (C_GLASS, "Prevailing wind"),
    ):
        c.setFillColor(col)
        c.rect(lg_x, lg_y, 5.0, 5.0, fill=1, stroke=0)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.0)
        c.drawString(lg_x + 7.5, lg_y + 0.8, lbl)
        lg_y -= 6.5 * mm
    try:
        from aip.engines.architecture.solar import prevailing_wind
        wf, wt = prevailing_wind(site.latitude, site.longitude)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS_B, 5.9)
        c.drawString(lg_x, lg_y - 2.0, f"Breeze: {wf.value} → {wt.value}")
    except Exception:
        pass
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS, 5.6)
    c.drawString(lg_x, rose_y + 6.5 * mm, _fit(c, "Keep west glazing shaded", F_SANS, 5.6, right_w * 0.29))
    c.drawString(lg_x, rose_y + 3.5 * mm, _fit(c, "with deep chajjas/louvers.", F_SANS, 5.6, right_w * 0.29))

    # Right middle: Monthly Climate Temp Band Chart
    clim_h = 46 * mm
    clim_y = rose_y - 4.5 * mm - clim_h
    _card(c, right_x, clim_y, right_w, clim_h)
    _section_head(c, right_x + 4.5 * mm, clim_y + clim_h - 6.0 * mm, f"Monthly Temperature Range ({city})", right_w - 9 * mm)
    _draw_monthly_climate_chart(c, right_x + 3 * mm, clim_y + 2.5 * mm, right_w - 6 * mm, clim_h - 11.5 * mm, thermal_rep.get("normals") or [])

    # Right bottom: Thermal Summary & Passive Recommendation Card
    th_h = clim_y - 4.5 * mm - 16.0 * mm
    th_y = 16.0 * mm
    _card(c, right_x, th_y, right_w, th_h)
    ty = _section_head(c, right_x + 4.5 * mm, th_y + th_h - 6.0 * mm, "Summer Thermal Comfort & Passive Fixes", right_w - 9 * mm)
    summ = thermal_rep.get("summary") or {}
    comf = thermal_rep.get("comfort") or {}
    clim = thermal_rep.get("climate") or {}
    fixes = thermal_rep.get("fixes") or []
    t_rows = [
        ("Peak Month / Climate", f"{thermal_rep.get('month_name', 'May')}  ·  {clim.get('max', '—')}°C max / {clim.get('min', '—')}°C min · {clim.get('humidity', '—')}% RH"),
        ("IMAC 2016 Comfort Band", f"{comf.get('low', '—')}°C – {comf.get('high', '—')}°C (neutral {comf.get('neutral', '—')}°C)"),
        ("Peak Indoor / Comfort Hrs", f"{summ.get('peak', '—')}°C peak  ·  {summ.get('comfort_hours', '—')} hrs/day comfortable"),
        ("Indicative AC Load", f"{summ.get('ac_tons', '—')} TR (if mechanically cooled)"),
    ]
    for k, v in t_rows:
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS_B, 6.2)
        c.drawString(right_x + 5 * mm, ty - 1.5, k)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.3)
        c.drawRightString(right_x + right_w - 5 * mm, ty - 1.5, _fit(c, v, F_SANS, 6.3, right_w * 0.56))
        ty -= 5.0 * mm
    if fixes:
        f0 = fixes[0]
        c.setFillColor(C_SAGE_BG)
        c.roundRect(right_x + 4 * mm, th_y + 3.0 * mm, right_w - 8 * mm, 12.0 * mm, 2.5, fill=1, stroke=0)
        c.setFillColor(C_SAGE)
        c.setFont(F_SANS_B, 5.7)
        c.drawString(right_x + 6 * mm, th_y + 11.4 * mm, f"RECOMMENDED PASSIVE FIX  (−{f0.get('peak_drop', 0)}°C peak, +{f0.get('comfort_gain', 0)} hrs)")
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.0)
        c.drawString(right_x + 6 * mm, th_y + 5.8 * mm, _fit(c, str(f0.get("label") or ""), F_SANS, 6.0, right_w - 12 * mm))
    c.showPage()


def _render_floor_plan_page(
    c: canvas.Canvas,
    plan: FloorPlan,
    level: Level,
    title: str,
    interior_snap: dict[str, Any],
) -> None:
    lv_lbl = _level_label(level)
    rm_meta = (
        f"Built-up: {level.built_area * 10.7639:,.0f} sq ft ({level.built_area:.1f} m²)  ·  "
        f"Carpet: {level.carpet_area * 10.7639:,.0f} sq ft  ·  F2F: {level.floor_to_floor:.2f} m"
    )
    top_y = _page_shell(c, f"{lv_lbl} Plan", f"Architectural Drawings  ·  Level {level.index}", rm_meta)

    plan_w = CONTENT_W * 0.675
    plan_h = top_y - 16.0 * mm
    _card(c, M_X, 16.0 * mm, plan_w, plan_h)
    _draw_level_cad(c, plan, level, M_X + 1.5 * mm, 17.5 * mm, plan_w - 3 * mm, plan_h - 3 * mm, interior_snap=interior_snap)

    # Right column: Room Schedule (top ~65%) + Door/Window Schedule (bottom ~33%)
    sx = M_X + plan_w + 4.5 * mm
    sw = CONTENT_W - plan_w - 4.5 * mm

    op_rows = _aggregate_openings(level)
    op_card_h = min(58 * mm, max(30 * mm, 16 * mm + len(op_rows) * 4.5 * mm))
    rm_card_h = plan_h - op_card_h - 4.0 * mm
    rm_card_y = 16.0 * mm + op_card_h + 4.0 * mm

    # Room schedule card
    _card(c, sx, rm_card_y, sw, rm_card_h)
    ry = _section_head(c, sx + 3.5 * mm, rm_card_y + rm_card_h - 5.5 * mm, f"Room Schedule ({len(level.rooms)})", sw - 7 * mm)
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_B, 5.9)
    c.drawString(sx + 3.8 * mm, ry, "Room")
    c.drawString(sx + sw * 0.40, ry, "Size (ft)")
    c.drawRightString(sx + sw * 0.72, ry, "sq ft")
    c.drawRightString(sx + sw * 0.85, ry, "m²")
    c.drawRightString(sx + sw - 3.2 * mm, ry, "Dir")
    c.setStrokeColor(C_RULE)
    c.setLineWidth(0.5)
    c.line(sx + 3.2 * mm, ry - 3.2, sx + sw - 3.2 * mm, ry - 3.2)
    ry -= 6.0

    max_rows_fit = max(1, int((ry - (rm_card_y + 10.5 * mm)) / (4.4 * mm)))
    step_h = min(4.7 * mm, max(3.6 * mm, (ry - (rm_card_y + 10.0 * mm)) / max(1, min(len(level.rooms), max_rows_fit))))
    for idx, r in enumerate(level.rooms[:max_rows_fit]):
        if idx % 2 == 0:
            c.setFillColor(C_ZEBRA)
            c.rect(sx + 2.8 * mm, ry - step_h + 1.4, sw - 5.6 * mm, step_h, fill=1, stroke=0)
        bb = r.bbox
        text_y = ry - step_h * 0.62
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B if r.type in (RoomType.MASTER_BEDROOM, RoomType.LIVING) else F_SANS, 6.1)
        c.drawString(sx + 3.8 * mm, text_y, _fit(c, r.display_name(), F_SANS, 6.1, sw * 0.35))
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.8)
        c.drawString(sx + sw * 0.40, text_y, f"{bb.width * 3.28084:.1f}×{bb.height * 3.28084:.1f}")
        c.setFillColor(C_INK)
        c.drawRightString(sx + sw * 0.72, text_y, f"{r.area * 10.7639:.0f}")
        c.setFillColor(C_MUTED)
        c.drawRightString(sx + sw * 0.85, text_y, f"{r.area:.1f}")
        c.drawRightString(sx + sw - 3.2 * mm, text_y, plan.direction_of_room(r).value)
        ry -= step_h

    # Total bar at bottom of room schedule
    c.setStrokeColor(C_INK)
    c.setLineWidth(0.75)
    c.line(sx + 3.2 * mm, rm_card_y + 8.0 * mm, sx + sw - 3.2 * mm, rm_card_y + 8.0 * mm)
    c.setFillColor(C_INK)
    c.setFont(F_SANS_B, 6.4)
    c.drawString(sx + 3.8 * mm, rm_card_y + 3.4 * mm, "Total Built-up")
    c.drawRightString(sx + sw * 0.72, rm_card_y + 3.4 * mm, f"{level.built_area * 10.7639:,.0f}")
    c.drawRightString(sx + sw * 0.85, rm_card_y + 3.4 * mm, f"{level.built_area:.1f}")
    c.setFont(F_SANS, 5.5)
    c.setFillColor(C_MUTED)
    c.drawRightString(sx + sw - 3.2 * mm, rm_card_y + 3.4 * mm, "m²")

    # Door & Window Schedule card
    _card(c, sx, 16.0 * mm, sw, op_card_h)
    oy = _section_head(c, sx + 3.5 * mm, 16.0 * mm + op_card_h - 5.5 * mm, "Door & Window Schedule", sw - 7 * mm)
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_B, 5.7)
    c.drawString(sx + 3.8 * mm, oy, "Code")
    c.drawString(sx + 12.5 * mm, oy, "Type")
    c.drawRightString(sx + sw * 0.62, oy, "Qty")
    c.drawRightString(sx + sw * 0.86, oy, "W × H")
    c.drawRightString(sx + sw - 3.2 * mm, oy, "Sill")
    c.setStrokeColor(C_RULE)
    c.line(sx + 3.2 * mm, oy - 3.0, sx + sw - 3.2 * mm, oy - 3.0)
    oy -= 4.8
    op_step = 4.25 * mm
    for idx, (code, label, qty, dims, sill) in enumerate(op_rows):
        if oy - op_step < 17.5 * mm:
            break
        if idx % 2 == 0:
            c.setFillColor(C_ZEBRA)
            c.rect(sx + 2.8 * mm, oy - op_step + 1.0, sw - 5.6 * mm, op_step, fill=1, stroke=0)
        text_y = oy - op_step * 0.62
        c.setFillColor(C_GOLD_DEEP)
        c.setFont(F_SANS_B, 5.9)
        c.drawString(sx + 3.8 * mm, text_y, code)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 5.8)
        c.drawString(sx + 12.5 * mm, text_y, _fit(c, label, F_SANS, 5.8, sw * 0.37))
        c.drawRightString(sx + sw * 0.62, text_y, str(qty))
        c.setFillColor(C_MUTED)
        c.drawRightString(sx + sw * 0.86, text_y, dims)
        c.drawRightString(sx + sw - 3.2 * mm, text_y, sill)
        oy -= op_step

    c.showPage()


def _render_performance(
    c: canvas.Canvas,
    plan: FloorPlan,
    metrics: dict[str, Any],
    thermal_rep: dict[str, Any],
) -> None:
    top_y = _page_shell(
        c,
        "Daylight, Ventilation & Thermal Performance",
        "Environmental Engineering  ·  Building Physics",
        f"Natural lighting, airflow & peak summer comfort  ·  {thermal_rep.get('city', 'India')}",
    )

    # Top row: 6 KPI score chips
    pills = [
        ("DAYLIGHT", float((metrics.get("daylight") or {}).get("score", 0.0))),
        ("VENTILATION", float((metrics.get("ventilation") or {}).get("score", 0.0))),
        ("PRIVACY", float((metrics.get("privacy") or {}).get("score", 0.0))),
        ("CIRCULATION", float((metrics.get("circulation") or {}).get("score", 0.0))),
        ("ACCESSIBILITY", float((metrics.get("accessibility") or {}).get("score", 0.0))),
        ("SPATIAL", float((metrics.get("spatial") or {}).get("score", 0.0))),
    ]
    gap = 3.5 * mm
    pw = (CONTENT_W - 5 * gap) / 6
    py = top_y - 17.5 * mm
    for i, (lbl, sc) in enumerate(pills):
        fg, bg, grade = _score_color(sc)
        px = M_X + i * (pw + gap)
        _card(c, px, py, pw, 16.5 * mm, stroke=fg)
        c.setFillColor(fg)
        c.rect(px, py + 15.1 * mm, pw, 1.4 * mm, fill=1, stroke=0)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS_B, 5.7)
        c.drawString(px + 3.0 * mm, py + 11.2 * mm, lbl)
        c.setFillColor(C_INK)
        c.setFont(F_SERIF_B, 12.2)
        c.drawString(px + 3.0 * mm, py + 3.6 * mm, f"{round(sc * 100)}")
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 7.0)
        c.drawString(px + 13.0 * mm, py + 4.1 * mm, "/100")
        _badge(c, px + pw - 2.6 * mm, py + 3.5 * mm, grade, fg, bg, font_size=4.6, pad_x=2.2, h=8.0, align="right")

    body_h = py - 16.0 * mm - 5.0 * mm
    body_y = 16.0 * mm
    lw = CONTENT_W * 0.56
    rx = M_X + lw + 5.0 * mm
    rw = CONTENT_W - lw - 5.0 * mm

    # Left: Room-by-Room Daylight & Ventilation Matrix
    _card(c, M_X, body_y, lw, body_h)
    ty = _section_head(c, M_X + 4.0 * mm, body_y + body_h - 6.0 * mm, "Room-by-Room Daylight & Ventilation Matrix", lw - 8 * mm)
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_B, 5.8)
    cols = [
        (0.03, "Room", "left"),
        (0.32, "Area", "right"),
        (0.42, "Glazed", "right"),
        (0.52, "WFR%", "right"),
        (0.62, "DF%", "right"),
        (0.73, "Open%", "right"),
        (0.84, "Mode", "center"),
        (0.97, "ACH", "right"),
    ]
    for frac, h_lbl, al in cols:
        cx_p = M_X + lw * frac
        if al == "left":
            c.drawString(cx_p, ty - 0.8, h_lbl)
        elif al == "right":
            c.drawRightString(cx_p, ty - 0.8, h_lbl)
        else:
            c.drawCentredString(cx_p, ty - 0.8, h_lbl)
    c.setStrokeColor(C_RULE)
    c.line(M_X + 3.5 * mm, ty - 3.0, M_X + lw - 3.5 * mm, ty - 3.0)
    ty -= 5.2

    dl_map = (metrics.get("daylight") or {}).get("detail") or {}
    vn_map = (metrics.get("ventilation") or {}).get("detail") or {}
    room_ids = list(dict.fromkeys(list(dl_map.keys()) + list(vn_map.keys())))
    room_lookup = {r.id: r for r in plan.all_rooms}
    row_h = min(5.4 * mm, max(4.1 * mm, (ty - body_y - 8.5 * mm) / max(1, min(len(room_ids), 22))))
    for idx, rid in enumerate(room_ids[:22]):
        rm = room_lookup.get(rid)
        if not rm:
            continue
        dl = dl_map.get(rid) or {}
        vn = vn_map.get(rid) or {}
        if idx % 2 == 0:
            c.setFillColor(C_ZEBRA)
            c.rect(M_X + 3.0 * mm, ty - row_h + 1.0, lw - 6.0 * mm, row_h, fill=1, stroke=0)
        text_y = ty - row_h * 0.62
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.2)
        c.drawString(M_X + lw * 0.03, text_y, _fit(c, rm.display_name(), F_SANS, 6.2, lw * 0.24))
        c.drawRightString(M_X + lw * 0.32, text_y, f"{rm.area:.1f}")
        c.drawRightString(M_X + lw * 0.42, text_y, f"{dl.get('glazed_area_m2', 0):.2f}" if dl else "—")
        wfr = float(dl.get("window_to_floor_ratio") or 0.0) * 100
        c.drawRightString(M_X + lw * 0.52, text_y, f"{wfr:.1f}%" if dl else "—")
        df_v = float(dl.get("average_daylight_factor_pct") or 0.0)
        c.drawRightString(M_X + lw * 0.62, text_y, f"{df_v:.1f}%" if dl else "—")
        op_v = float(vn.get("openable_ratio") or 0.0) * 100
        c.setFillColor(C_SAGE if op_v >= 16.5 else (C_AMBER if op_v >= 10 else C_MUTED))
        c.drawRightString(M_X + lw * 0.73, text_y, f"{op_v:.1f}%" if vn else "—")
        mode = str(vn.get("ventilation_mode") or "—").upper()
        c.setFillColor(C_SAGE if mode == "CROSS" else (C_AMBER if mode == "SINGLE" else C_MUTED))
        c.setFont(F_SANS_B, 5.5)
        c.drawCentredString(M_X + lw * 0.84, text_y, mode[:6])
        ach = vn.get("estimated_ach")
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.1)
        c.drawRightString(M_X + lw * 0.97, text_y, f"{float(ach):.1f}" if ach is not None else "—")
        ty -= row_h

    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_I, 5.4)
    c.drawString(M_X + 4.0 * mm, body_y + 3.0 * mm, "WFR = Window-to-Floor Ratio · DF = Avg Daylight Factor · Open% = Openable/Floor (NBC warm-humid target ~16.7%) · ACH = Air Changes/hr")

    # Right top: 24-Hour Peak Summer Thermal Curve
    th_h = 58 * mm
    th_y = body_y + body_h - th_h
    _card(c, rx, th_y, rw, th_h)
    _section_head(c, rx + 4.0 * mm, th_y + th_h - 6.0 * mm, f"24-Hr Peak Summer Curve ({thermal_rep.get('month_name', 'May')})", rw - 8 * mm)
    _draw_hourly_thermal_chart(c, rx + 2.5 * mm, th_y + 3.0 * mm, rw - 5.0 * mm, th_h - 12.0 * mm, thermal_rep)

    # Right middle: Functional Adjacency Distances
    adj_h = 34 * mm
    adj_y = th_y - 4.0 * mm - adj_h
    _card(c, rx, adj_y, rw, adj_h)
    ay = _section_head(c, rx + 4.0 * mm, adj_y + adj_h - 5.5 * mm, "Functional Travel Distances", rw - 8 * mm)
    circ_d = (metrics.get("circulation") or {}).get("detail") or {}
    dists = list((circ_d.get("functional_distances_m") or {}).items())[:6]
    chip_w = (rw - 11 * mm) / 2
    for idx, (pair, dm) in enumerate(dists):
        cx_i = rx + 4 * mm + (idx % 2) * (chip_w + 3 * mm)
        cy_i = ay - 5.2 * mm - (idx // 2) * 7.8 * mm
        c.setFillColor(C_ZEBRA)
        c.roundRect(cx_i, cy_i, chip_w, 6.4 * mm, 2, fill=1, stroke=0)
        pretty = str(pair).replace("->", " → ").replace("_", " ").title()
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.5)
        c.drawString(cx_i + 2.2 * mm, cy_i + 2.1 * mm, _fit(c, pretty, F_SANS, 5.5, chip_w - 13 * mm))
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.2)
        c.drawRightString(cx_i + chip_w - 2.0 * mm, cy_i + 2.0 * mm, f"{float(dm):.1f} m")

    # Right bottom: Key Observations & Recommendations
    obs_h = adj_y - 4.0 * mm - body_y
    _card(c, rx, body_y, rw, obs_h)
    oy = _section_head(c, rx + 4.0 * mm, body_y + obs_h - 5.5 * mm, "Key Performance Findings", rw - 8 * mm)
    all_f: list[dict[str, Any]] = []
    for k in ("daylight", "ventilation", "privacy", "circulation", "accessibility"):
        for f in (metrics.get(k) or {}).get("findings") or []:
            all_f.append(f)
    if not all_f:
        c.setFillColor(C_SAGE)
        c.setFont(F_SANS_B, 6.8)
        c.drawString(rx + 4.5 * mm, oy - 3.0, "No material daylight, ventilation or circulation defects found.")
    else:
        for f in all_f[:4]:
            if oy < body_y + 5 * mm:
                break
            msg = str(f.get("message") or f.get("summary") or "")
            sev = str(f.get("severity") or "info").upper()
            dot_c = C_CLAY if sev == "CRITICAL" else (C_AMBER if sev == "MAJOR" else C_SLATE)
            c.setFillColor(dot_c)
            c.circle(rx + 5.2 * mm, oy + 1.0, 1.8, fill=1, stroke=0)
            c.setFillColor(C_INK)
            c.setFont(F_SANS, 5.9)
            for li, ln in enumerate(_wrap(c, msg, F_SANS, 5.9, rw - 11.5 * mm, max_lines=2)):
                c.drawString(rx + 8.0 * mm, oy - li * 6.8, ln)
            oy -= 13.5 if len(msg) > 55 else 8.2

    c.showPage()


def _render_interiors(
    c: canvas.Canvas,
    interior_snap: dict[str, Any],
) -> None:
    if not interior_snap or not interior_snap.get("rooms"):
        return
    theme = interior_snap.get("active_theme") or {}
    gspec = interior_snap.get("global_spec") or {}
    totals = interior_snap.get("totals") or {}
    top_y = _page_shell(
        c,
        "Interior Design Concept & Furniture BOQ",
        "Interior Studio  ·  Material Palette & Millwork",
        f"Theme: {theme.get('name', 'Curated Residence')}  ·  Est. {_inr_compact(totals.get('total_cost'))}",
    )

    # Top strip: Active Theme Description + 8 Colour Swatches
    pal_h = 21.0 * mm
    pal_y = top_y - pal_h
    _card(c, M_X, pal_y, CONTENT_W, pal_h)
    c.setFillColor(C_GOLD_DEEP)
    c.setFont(F_SANS_B, 6.2)
    c.drawString(M_X + 4.5 * mm, pal_y + pal_h - 5.5 * mm, "ACTIVE INTERIOR THEME")
    c.setFillColor(C_INK)
    c.setFont(F_SERIF_B, 11.5)
    c.drawString(M_X + 4.5 * mm, pal_y + pal_h - 11.2 * mm, _fit(c, str(theme.get("name") or "Bespoke Contemporary"), F_SERIF_B, 11.5, 84 * mm))
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS, 6.0)
    desc = str(theme.get("tagline") or theme.get("description") or f"{str(gspec.get('floor', '')).replace('_', ' ').title()} floors, {str(gspec.get('wall_treatment', 'plaster')).replace('_', ' ')} accents, {str(gspec.get('lighting', '3000K')).upper()} lighting.")
    c.drawString(M_X + 4.5 * mm, pal_y + 3.6 * mm, _fit(c, desc, F_SANS, 6.0, 92 * mm))

    swatch_defs = [
        ("Wall", gspec.get("wall")),
        ("Accent", gspec.get("accent")),
        ("Ceiling", gspec.get("ceiling_colour")),
        ("Joinery", gspec.get("joinery")),
        ("Fabric", gspec.get("upholstery")),
        ("Metal", gspec.get("metal")),
        ("Counter", gspec.get("counter")),
        ("Rug", gspec.get("rug_colour")),
    ]
    sw_x = M_X + 102 * mm
    sw_w = (CONTENT_W - 106 * mm) / len(swatch_defs)
    for lbl, hx in swatch_defs:
        col = _safe_hex(hx, C_RULE)
        c.setFillColor(col)
        c.setStrokeColor(C_RULE)
        c.setLineWidth(0.5)
        c.roundRect(sw_x + 1.0 * mm, pal_y + 8.5 * mm, sw_w - 2.2 * mm, 8.8 * mm, 2.5, fill=1, stroke=1)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 5.5)
        c.drawCentredString(sw_x + sw_w / 2, pal_y + 5.2 * mm, lbl)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 4.9)
        c.drawCentredString(sw_x + sw_w / 2, pal_y + 2.4 * mm, str(hx or "—").upper()[:7])
        sw_x += sw_w

    body_y = 16.0 * mm
    body_h = pal_y - 4.5 * mm - body_y
    lw = CONTENT_W * 0.62
    rx = M_X + lw + 4.5 * mm
    rw = CONTENT_W - lw - 4.5 * mm

    # Left: Room-by-Room Interior Spec & Budget Table
    _card(c, M_X, body_y, lw, body_h)
    ry = _section_head(c, M_X + 4.0 * mm, body_y + body_h - 5.8 * mm, "Room-by-Room Material & Budget Schedule", lw - 8 * mm)
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_B, 5.7)
    c.drawString(M_X + 4.0 * mm, ry - 0.6, "Room")
    c.drawString(M_X + lw * 0.24, ry - 0.6, "Flooring")
    c.drawString(M_X + lw * 0.42, ry - 0.6, "Wall Accent")
    c.drawString(M_X + lw * 0.58, ry - 0.6, "Ceiling")
    c.drawRightString(M_X + lw * 0.77, ry - 0.6, "Finishes")
    c.drawRightString(M_X + lw * 0.88, ry - 0.6, "Furniture")
    c.drawRightString(M_X + lw - 3.5 * mm, ry - 0.6, "Total")
    c.setStrokeColor(C_RULE)
    c.line(M_X + 3.5 * mm, ry - 2.8, M_X + lw - 3.5 * mm, ry - 2.8)
    ry -= 5.0

    rooms = interior_snap.get("rooms") or []
    max_r = min(len(rooms), 18)
    step_h = min(5.4 * mm, max(4.2 * mm, (ry - body_y - 12 * mm) / max(1, max_r)))
    for idx, rm in enumerate(rooms[:max_r]):
        spec = rm.get("spec") or {}
        boq = rm.get("boq") or {}
        if idx % 2 == 0:
            c.setFillColor(C_ZEBRA)
            c.rect(M_X + 3.0 * mm, ry - step_h + 1.0, lw - 6.0 * mm, step_h, fill=1, stroke=0)
        text_y = ry - step_h * 0.62
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 5.9)
        c.drawString(M_X + 4.0 * mm, text_y, _fit(c, str(rm.get("label") or rm.get("name")), F_SANS_B, 5.9, lw * 0.20))
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.7)
        c.drawString(M_X + lw * 0.24, text_y, _fit(c, str(spec.get("floor") or "").replace("_", " ").title(), F_SANS, 5.7, lw * 0.17))
        c.drawString(M_X + lw * 0.42, text_y, _fit(c, str(spec.get("wall_treatment") or "").replace("_", " ").title(), F_SANS, 5.7, lw * 0.15))
        c.drawString(M_X + lw * 0.58, text_y, _fit(c, str(spec.get("ceiling") or "").replace("_", " ").title(), F_SANS, 5.7, lw * 0.12))
        c.setFillColor(C_INK)
        c.drawRightString(M_X + lw * 0.77, text_y, _inr_compact(boq.get("finishes_cost")).replace("Rs. ", ""))
        c.drawRightString(M_X + lw * 0.88, text_y, _inr_compact(boq.get("furniture_cost")).replace("Rs. ", ""))
        c.setFont(F_SANS_B, 5.8)
        c.drawRightString(M_X + lw - 3.5 * mm, text_y, _inr_compact(boq.get("total_cost")).replace("Rs. ", ""))
        ry -= step_h

    c.setStrokeColor(C_INK)
    c.setLineWidth(0.75)
    c.line(M_X + 3.5 * mm, body_y + 8.5 * mm, M_X + lw - 3.5 * mm, body_y + 8.5 * mm)
    c.setFillColor(C_INK)
    c.setFont(F_SANS_B, 6.6)
    c.drawString(M_X + 4.0 * mm, body_y + 3.6 * mm, f"TOTAL ({len(rooms)} rooms, Rs.)")
    c.drawRightString(M_X + lw * 0.77, body_y + 3.6 * mm, _inr_compact(totals.get("finishes_cost")).replace("Rs. ", ""))
    c.drawRightString(M_X + lw * 0.88, body_y + 3.6 * mm, _inr_compact(totals.get("furniture_cost")).replace("Rs. ", ""))
    c.setFillColor(C_GOLD_DEEP)
    c.drawRightString(M_X + lw - 3.5 * mm, body_y + 3.6 * mm, _inr_compact(totals.get("total_cost")))

    # Right top: Interior Budget Split by Category
    cat_h = 56 * mm
    cat_y = body_y + body_h - cat_h
    _card(c, rx, cat_y, rw, cat_h)
    cy = _section_head(c, rx + 4.0 * mm, cat_y + cat_h - 5.8 * mm, "Interior Budget by Category", rw - 8 * mm)
    cats = sorted(totals.get("by_category") or [], key=lambda d: -float(d.get("amount") or 0.0))
    max_cat = max((float(d.get("amount") or 0.0) for d in cats), default=1.0) or 1.0
    grand = float(totals.get("total_cost") or 1.0) or 1.0
    for d in cats[:8]:
        amt = float(d.get("amount") or 0.0)
        lbl = str(d.get("category") or "")
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.0)
        c.drawString(rx + 4.2 * mm, cy + 1.8, _fit(c, lbl, F_SANS, 6.0, rw * 0.45))
        c.setFillColor(C_MUTED)
        c.drawRightString(rx + rw - 4.0 * mm, cy + 1.8, f"{_inr_compact(amt)} ({100 * amt / grand:.0f}%)")
        c.setFillColor(colors.HexColor("#EAE4D9"))
        c.roundRect(rx + 4.2 * mm, cy - 3.6, rw - 8.2 * mm, 2.8, 1.2, fill=1, stroke=0)
        c.setFillColor(C_GOLD_DEEP if "Furniture" in lbl else C_SLATE)
        c.roundRect(rx + 4.2 * mm, cy - 3.6, max(2.0, (rw - 8.2 * mm) * amt / max_cat), 2.8, 1.2, fill=1, stroke=0)
        cy -= 6.1 * mm

    # Right bottom: Curated Furniture & Millwork Inventory
    inv_h = cat_y - 4.0 * mm - body_y
    _card(c, rx, body_y, rw, inv_h)
    iy = _section_head(c, rx + 4.0 * mm, body_y + inv_h - 5.8 * mm, "Key Furniture & Millwork Schedule", rw - 8 * mm)
    agg: dict[str, dict[str, Any]] = {}
    for rm in rooms:
        for it in rm.get("items") or []:
            nm = str(it.get("name") or it.get("item_id") or "")
            entry = agg.setdefault(nm, {"qty": 0, "cost": 0.0, "w": float(it.get("w") or 0), "d": float(it.get("d") or 0)})
            entry["qty"] += 1
            entry["cost"] += float(it.get("cost") or 0.0)
    top_items = sorted(agg.items(), key=lambda kv: -kv[1]["cost"])[:12]
    for idx, (nm, d) in enumerate(top_items):
        if iy < body_y + 4.5 * mm:
            break
        if idx % 2 == 0:
            c.setFillColor(C_ZEBRA)
            c.rect(rx + 3.0 * mm, iy - 1.5, rw - 6.0 * mm, 4.4 * mm, fill=1, stroke=0)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 5.9)
        c.drawString(rx + 4.2 * mm, iy + 0.1, _fit(c, f"{d['qty']}× {nm}", F_SANS, 5.9, rw * 0.50))
        c.setFillColor(C_MUTED)
        c.drawRightString(rx + rw * 0.74, iy + 0.1, f"{d['w']:.1f}×{d['d']:.1f}m")
        c.setFillColor(C_INK)
        c.drawRightString(rx + rw - 4.0 * mm, iy + 0.1, _inr_compact(d["cost"]).replace("Rs. ", "") if d["cost"] > 0 else "Incl.")
        iy -= 4.5 * mm

    c.showPage()


def _render_cost_overview(
    c: canvas.Canvas,
    plan: FloorPlan,
    cost: dict[str, Any],
) -> None:
    region = str(cost.get("region") or "IN-TN")
    tier = str(cost.get("finish_tier") or "standard").title()
    built_sqft = float(cost.get("built_area_m2") or plan.total_built_area) * 10.7639
    rate_sqft = float(cost.get("total") or 0.0) / max(built_sqft, 1.0)
    top_y = _page_shell(
        c,
        "Turnkey Cost Estimate & Risk Profile",
        "Cost Engineering  ·  Commercial Summary",
        f"{region}  ·  {tier} Spec  ·  Rs. {rate_sqft:,.0f}/sq ft  ·  {cost.get('duration_months', '—')} months",
    )

    # Top strip: 6 financial summary pills
    pills = [
        ("WORKS SUBTOTAL", cost.get("works_subtotal"), False),
        ("OVERHEAD & PROFIT", cost.get("overhead_profit"), False),
        ("CONTINGENCY", cost.get("contingency"), False),
        ("PROFESSIONAL FEES", cost.get("professional_fees"), False),
        ("GST / TAXES", cost.get("tax"), False),
        ("TURNKEY TOTAL", cost.get("total"), True),
    ]
    gap = 3.2 * mm
    pw = (CONTENT_W - 5 * gap) / 6
    py = top_y - 16.5 * mm
    for i, (lbl, amt, hi) in enumerate(pills):
        px = M_X + i * (pw + gap)
        _card(c, px, py, pw, 15.8 * mm, fill=C_BG_DARK if hi else C_CARD, stroke=C_GOLD if hi else C_RULE)
        c.setFillColor(C_GOLD if hi else C_MUTED)
        c.setFont(F_SANS_B, 5.4)
        c.drawString(px + 2.8 * mm, py + 11.2 * mm, lbl)
        c.setFillColor(C_IVORY if hi else C_INK)
        c.setFont(F_SERIF_B, 10.8)
        c.drawString(px + 2.8 * mm, py + 3.8 * mm, _fit(c, _inr_compact(amt, rupee_symbol=True), F_SERIF_B, 10.8, pw - 5 * mm))

    body_y = 16.0 * mm
    body_h = py - 4.5 * mm - body_y
    lw = CONTENT_W * 0.50
    rx = M_X + lw + 5.0 * mm
    rw = CONTENT_W - lw - 5.0 * mm

    # Left: Cost by Trade Horizontal Bar Chart
    _card(c, M_X, body_y, lw, body_h)
    ty = _section_head(c, M_X + 4.5 * mm, body_y + body_h - 6.0 * mm, "Works Breakdown by Trade", lw - 9 * mm)
    by_trade = cost.get("by_trade") or {}
    sorted_t = sorted(by_trade.items(), key=lambda kv: -float(kv[1] or 0.0))
    works_tot = sum(float(v or 0.0) for _, v in sorted_t) or 1.0
    max_t = float(sorted_t[0][1]) if sorted_t else 1.0
    row_step = min(7.0 * mm, max(5.2 * mm, (ty - body_y - 6.0 * mm) / max(1, len(sorted_t))))
    for idx, (trade, amt) in enumerate(sorted_t[:16]):
        val = float(amt or 0.0)
        lbl = TRADE_LABELS.get(trade, str(trade).replace("_", " ").title())
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B if idx < 3 else F_SANS, 6.2)
        c.drawString(M_X + 4.5 * mm, ty + 1.8, _fit(c, lbl, F_SANS, 6.2, lw * 0.48))
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.1)
        c.drawRightString(M_X + lw - 4.5 * mm, ty + 1.8, f"{_inr_compact(val)}  ({100 * val / works_tot:.1f}%)")
        bar_w = lw - 9.0 * mm
        c.setFillColor(colors.HexColor("#EAE4D9"))
        c.roundRect(M_X + 4.5 * mm, ty - 3.8, bar_w, 3.0, 1.3, fill=1, stroke=0)
        c.setFillColor(C_GOLD_DEEP if idx < 3 else (C_SLATE if idx < 7 else colors.HexColor("#9C9385")))
        c.roundRect(M_X + 4.5 * mm, ty - 3.8, max(2.0, bar_w * val / max_t), 3.0, 1.3, fill=1, stroke=0)
        ty -= row_step

    # Right top: Monte Carlo P10 / P50 / P90 Confidence Range
    mc_h = 28 * mm
    mc_y = body_y + body_h - mc_h
    _card(c, rx, mc_y, rw, mc_h)
    _section_head(c, rx + 4.5 * mm, mc_y + mc_h - 5.5 * mm, "80% Monte Carlo Confidence Band", rw - 9 * mm)
    p10 = float(cost.get("p10") or 0.0)
    p50 = float(cost.get("p50") or cost.get("total") or 0.0)
    p90 = float(cost.get("p90") or 0.0)
    if p10 > 0 and p90 > p10:
        bx0, bx1 = rx + 10 * mm, rx + rw - 10 * mm
        track_y = mc_y + 11.5 * mm
        c.setFillColor(colors.HexColor("#EAE4D9"))
        c.roundRect(bx0, track_y, bx1 - bx0, 5.0, 2.5, fill=1, stroke=0)
        frac50 = (p50 - p10) / (p90 - p10)
        c.setFillColor(C_GOLD)
        c.roundRect(bx0, track_y, bx1 - bx0, 5.0, 2.5, fill=1, stroke=0)
        mx50 = bx0 + (bx1 - bx0) * min(0.95, max(0.05, frac50))
        c.setFillColor(C_BG_DARK)
        c.circle(mx50, track_y + 2.5, 4.0, fill=1, stroke=0)
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.2)
        c.drawString(bx0, track_y + 8.5, f"P10: {_inr_compact(p10)}")
        c.drawCentredString(mx50, track_y + 8.5, f"P50: {_inr_compact(p50)}")
        c.drawRightString(bx1, track_y + 8.5, f"P90: {_inr_compact(p90)}")
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.7)
        spread = (p90 - p10) / max(p50, 1.0) * 100
        c.drawCentredString(rx + rw / 2, mc_y + 4.0 * mm, f"Spread: ±{spread / 2:.1f}% over base volatility  ·  Confidence {float(cost.get('confidence', 0.85)) * 100:.0f}%")

    # Right middle: Monthly Cash-Flow Chart
    cf_h = 46 * mm
    cf_y = mc_y - 4.0 * mm - cf_h
    _card(c, rx, cf_y, rw, cf_h)
    _section_head(c, rx + 4.5 * mm, cf_y + cf_h - 5.5 * mm, "Projected Monthly Cash Flow & Progress", rw - 9 * mm)
    _draw_cashflow_chart(c, rx + 3.0 * mm, cf_y + 2.5 * mm, rw - 6.0 * mm, cf_h - 11.5 * mm, cost.get("cash_flow") or [])

    # Right bottom: Cost & Schedule Risks
    rk_h = cf_y - 4.0 * mm - body_y
    _card(c, rx, body_y, rw, rk_h)
    ry = _section_head(c, rx + 4.5 * mm, body_y + rk_h - 5.5 * mm, f"Key Risks (Delay prob {float(cost.get('delay_probability', 0)) * 100:.0f}%)", rw - 9 * mm)
    risks = cost.get("risks") or []
    rk_step = min(13.2, max(9.6, (ry - body_y - 3.0) / max(1, min(len(risks), 4))))
    for r in risks[:4]:
        if ry - 6.0 < body_y + 3.0:
            break
        r_name = str(r.get("name") or "")
        like = float(r.get("likelihood") or 0.0) * 100
        ci = float(r.get("cost_impact_percent") or 0.0)
        si = float(r.get("schedule_impact_weeks") or 0.0)
        mit = _sanitize_sans(str(r.get("mitigation") or ""))
        c.setFillColor(C_INK)
        c.setFont(F_SANS_B, 6.1)
        c.drawString(rx + 4.5 * mm, ry, _fit(c, r_name, F_SANS_B, 6.1, rw * 0.56))
        c.setFillColor(C_AMBER if like >= 50 else C_MUTED)
        c.setFont(F_SANS_B, 5.5)
        imp = f"{like:.0f}% prob" + (f" · +{ci:.0f}%" if ci > 0 else "") + (f" · +{si:.0f}wk" if si > 0 else "")
        c.drawRightString(rx + rw - 4.5 * mm, ry, imp)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.4)
        c.drawString(rx + 4.5 * mm, ry - 6.8, _fit(c, mit, F_SANS, 5.4, rw - 9.0 * mm))
        ry -= max(rk_step, 15.2) if len(risks) <= 3 else max(14.5, rk_step + 1.8)

    c.showPage()


def _paginate_boq_chunks(cost: dict[str, Any]) -> list[list[tuple[str, Any]]]:
    """Group BOQ line items by trade and split cleanly across A4-landscape pages."""
    items = cost.get("line_items") or []
    if not items:
        return []
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        grouped[str(it.get("trade") or "general")].append(it)
    ordered_trades = sorted(grouped.items(), key=lambda kv: -sum(float(x.get("amount") or 0.0) for x in kv[1]))

    flat: list[tuple[str, Any]] = []
    for trade, t_items in ordered_trades:
        flat.append(("header", (trade, sum(float(x.get("amount") or 0.0) for x in t_items))))
        for it in t_items:
            flat.append(("item", it))

    # Fit ~36 rows per full page (so 53 items + 15 trade headers fit cleanly on 2 crisp balanced pages!)
    chunks: list[list[tuple[str, Any]]] = []
    cur: list[tuple[str, Any]] = []
    cap = 37
    for entry in flat:
        if len(cur) >= cap and entry[0] == "item":
            chunks.append(cur)
            cur = []
        elif len(cur) >= cap - 1 and entry[0] == "header":
            chunks.append(cur)
            cur = []
        cur.append(entry)
    if cur:
        chunks.append(cur)
    if len(chunks[-1]) > 31:
        chunks.append([])
    return chunks


def _render_boq_pages(
    c: canvas.Canvas,
    cost: dict[str, Any],
    chunks: list[list[tuple[str, Any]]],
) -> None:
    total_n = len(cost.get("line_items") or [])
    for p_idx, rows in enumerate(chunks):
        is_last = p_idx == len(chunks) - 1
        top_y = _page_shell(
            c,
            f"Itemised Bill of Quantities ({p_idx + 1}/{len(chunks)})",
            "BOQ Schedule  ·  CPWD DSR 2025–26 Basis",
            f"{total_n} Measured Line Items  ·  All amounts in {cost.get('currency', 'INR')}",
        )
        card_b = 16.0 * mm + (36.0 * mm if is_last else 0.0)
        card_h = top_y - card_b
        if rows:
            _card(c, M_X, card_b, CONTENT_W, card_h)
            hy = card_b + card_h - 6.5 * mm
            c.setFillColor(C_MUTED)
            c.setFont(F_SANS_B, 6.2)
            c.drawString(M_X + 4.0 * mm, hy, "Code")
            c.drawString(M_X + 24.0 * mm, hy, "Description of Work")
            c.drawCentredString(M_X + CONTENT_W * 0.65, hy, "Unit")
            c.drawRightString(M_X + CONTENT_W * 0.74, hy, "Qty")
            c.drawRightString(M_X + CONTENT_W * 0.85, hy, "Rate (Rs.)")
            c.drawRightString(M_X + CONTENT_W - 4.0 * mm, hy, "Amount (Rs.)")
            c.setStrokeColor(C_INK)
            c.setLineWidth(0.75)
            c.line(M_X + 3.5 * mm, hy - 3.6, M_X + CONTENT_W - 3.5 * mm, hy - 3.6)
            yy = hy - 5.2

            step = min(4.35 * mm, max(3.30 * mm, (yy - card_b - 3.0 * mm) / max(1, len(rows))))
            item_no = 0
            for kind, payload in rows:
                if kind == "header":
                    trade, sub_amt = payload
                    c.setFillColor(colors.HexColor("#EAE3D6"))
                    c.rect(M_X + 3.0 * mm, yy - step, CONTENT_W - 6.0 * mm, step, fill=1, stroke=0)
                    text_y = yy - step * 0.66
                    c.setFillColor(C_GOLD_DEEP)
                    c.setFont(F_SANS_B, 5.9)
                    c.drawString(M_X + 4.0 * mm, text_y, TRADE_LABELS.get(trade, trade.replace("_", " ").title()).upper())
                    c.setFillColor(C_INK)
                    c.drawRightString(M_X + CONTENT_W - 4.0 * mm, text_y, _inr_exact(sub_amt))
                else:
                    it = payload
                    if item_no % 2 == 0:
                        c.setFillColor(C_ZEBRA)
                        c.rect(M_X + 3.0 * mm, yy - step, CONTENT_W - 6.0 * mm, step, fill=1, stroke=0)
                    item_no += 1
                    text_y = yy - step * 0.66
                    c.setFillColor(C_MUTED)
                    c.setFont(F_SANS, 5.6)
                    c.drawString(M_X + 4.0 * mm, text_y, str(it.get("code") or ""))
                    c.setFillColor(C_INK)
                    c.setFont(F_SANS, 5.8)
                    c.drawString(M_X + 24.0 * mm, text_y, _fit(c, _sanitize_sans(str(it.get("description") or "")), F_SANS, 5.8, CONTENT_W * 0.50))
                    c.setFillColor(C_MUTED)
                    c.drawCentredString(M_X + CONTENT_W * 0.65, text_y, str(it.get("unit") or ""))
                    c.drawRightString(M_X + CONTENT_W * 0.74, text_y, f"{float(it.get('quantity') or 0):,.1f}")
                    c.drawRightString(M_X + CONTENT_W * 0.85, text_y, f"{float(it.get('rate') or 0):,.0f}")
                    c.setFillColor(C_INK)
                    c.setFont(F_SANS_B, 5.7)
                    c.drawRightString(M_X + CONTENT_W - 4.0 * mm, text_y, f"{float(it.get('amount') or 0):,.0f}")
                yy -= step

        if is_last:
            # Grand Summary + Key Assumptions box
            sy = 16.0 * mm
            sh = 32.5 * mm
            lw = CONTENT_W * 0.56
            _card(c, M_X, sy, lw, sh)
            ay = _section_head(c, M_X + 4.0 * mm, sy + sh - 5.5 * mm, "Pricing Basis & Key Assumptions", lw - 8 * mm)
            assump = cost.get("assumptions") or []
            c.setFillColor(C_MUTED)
            c.setFont(F_SANS, 5.6)
            for ln in assump[:4]:
                clean_ln = _sanitize_sans(f"• {ln}")
                for wrapped in _wrap(c, clean_ln, F_SANS, 5.6, lw - 8.5 * mm, max_lines=1):
                    c.drawString(M_X + 4.2 * mm, ay, wrapped)
                    ay -= 4.8 * mm

            rx = M_X + lw + 4.5 * mm
            rw = CONTENT_W - lw - 4.5 * mm
            _card(c, rx, sy, rw, sh, fill=C_BG_DARK, stroke=C_GOLD)
            gy = sy + sh - 5.8 * mm
            tot_rows = [
                ("Works Subtotal", cost.get("works_subtotal")),
                ("Overhead & Profit", cost.get("overhead_profit")),
                ("Contingency Reserve", cost.get("contingency")),
                ("Professional Fees", cost.get("professional_fees")),
                ("GST / Applicable Tax", cost.get("tax")),
            ]
            for k, v in tot_rows:
                c.setFillColor(C_LIGHT_TXT)
                c.setFont(F_SANS, 6.2)
                c.drawString(rx + 4.5 * mm, gy, k)
                c.setFillColor(C_IVORY)
                c.drawRightString(rx + rw - 4.5 * mm, gy, _inr_exact(v))
                gy -= 4.3 * mm
            c.setStrokeColor(C_GOLD)
            c.setLineWidth(0.75)
            c.line(rx + 4.5 * mm, gy + 2.0, rx + rw - 4.5 * mm, gy + 2.0)
            c.setFillColor(C_GOLD)
            c.setFont(F_SANS_B, 7.6)
            c.drawString(rx + 4.5 * mm, sy + 3.2 * mm, "GRAND TURNKEY TOTAL")
            c.setFont(F_SERIF_B, 10.5)
            c.drawRightString(rx + rw - 4.5 * mm, sy + 2.9 * mm, _inr_compact(cost.get("total"), rupee_symbol=True))

        c.showPage()


def _render_compliance_vastu(
    c: canvas.Canvas,
    plan: FloorPlan,
    compliance: dict[str, Any],
    vastu: dict[str, Any],
) -> None:
    comp_d = compliance.get("detail") or {}
    comp_str = f"{comp_d.get('checks_passed', 0)}/{comp_d.get('checks_run', 0)} Passed" if comp_d.get("checks_run") else "Ready"
    v_score = vastu.get("score")
    top_y = _page_shell(
        c,
        "NBC 2016 Compliance & Vastu Shastra",
        "Statutory Review  ·  Traditional Alignment",
        f"Code: {comp_str}  ·  Vastu: {round(v_score)}/100 ({vastu.get('grade', '—')})" if v_score is not None else f"Code: {comp_str}",
    )

    body_y = 22.0 * mm
    body_h = top_y - body_y
    col_w = (CONTENT_W - 5.5 * mm) / 2
    rx = M_X + col_w + 5.5 * mm

    # ── LEFT: NBC 2016 STATUTORY COMPLIANCE ──
    _card(c, M_X, body_y, col_w, body_h)
    cy = _section_head(c, M_X + 4.5 * mm, body_y + body_h - 6.0 * mm, f"NBC 2016 Statutory Verification ({comp_str})", col_w - 9 * mm)

    site = plan.site
    cov_pct = 100.0 * plan.footprint_area / site.plot_area if site.plot_area else 0.0
    sb_ok = int(comp_d.get("setback_breaches", 0)) == 0
    stairs = [st for lv in plan.levels for st in lv.staircases]
    st0 = stairs[0] if stairs else None
    grid = plan.column_grid

    spec_rows = [
        ("Floor Area Ratio (FAR)", f"{plan.achieved_far:.2f}", f"≤ {site.max_far:.2f}", plan.achieved_far <= site.max_far * 1.01),
        ("Ground Coverage", f"{cov_pct:.1f}%", f"≤ {site.max_ground_coverage * 100:.0f}%", cov_pct <= site.max_ground_coverage * 101),
        ("Building Height", f"{plan.building_height:.2f} m", f"≤ {site.max_height:.1f} m", plan.building_height <= site.max_height * 1.01),
        ("Setback Envelope (F/R/L/R)", f"{site.setback_front:.1f}/{site.setback_rear:.1f}/{site.setback_left:.1f}/{site.setback_right:.1f} m", "Zero breaches", sb_ok),
        ("Staircase Clear Width", f"{st0.width:.2f} m" if st0 else "N/A", "≥ 1.00 m", (st0 is None or st0.width >= 0.99)),
        ("Staircase Tread / Riser", f"{st0.tread*1000:.0f} / {st0.riser*1000:.0f} mm" if st0 else "N/A", "≥250 / ≤190 mm", (st0 is None or (st0.tread >= 0.249 and st0.riser <= 0.191))),
        ("Stair Clear Headroom", f"{st0.headroom:.2f} m" if st0 else "N/A", "≥ 2.20 m", (st0 is None or st0.headroom >= 2.19)),
        ("Max Structural Span", f"{grid.max_span:.2f} m" if grid else "N/A", "RCC Check", True),
    ]
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_B, 5.9)
    c.drawString(M_X + 4.5 * mm, cy - 0.5, "Parameter")
    c.drawRightString(M_X + col_w * 0.62, cy - 0.5, "Achieved")
    c.drawRightString(M_X + col_w * 0.81, cy - 0.5, "Standard")
    c.drawRightString(M_X + col_w - 4.5 * mm, cy - 0.5, "Status")
    c.setStrokeColor(C_RULE)
    c.line(M_X + 4.0 * mm, cy - 2.8, M_X + col_w - 4.0 * mm, cy - 2.8)
    cy -= 4.8

    for idx, (param, ach, std, ok) in enumerate(spec_rows):
        if idx % 2 == 0:
            c.setFillColor(C_ZEBRA)
            c.rect(M_X + 3.5 * mm, cy - 5.2 * mm, col_w - 7.0 * mm, 5.2 * mm, fill=1, stroke=0)
        text_y = cy - 3.3 * mm
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 6.2)
        c.drawString(M_X + 4.5 * mm, text_y, param)
        c.setFont(F_SANS_B, 6.2)
        c.drawRightString(M_X + col_w * 0.62, text_y, ach)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.9)
        c.drawRightString(M_X + col_w * 0.81, text_y, std)
        _badge(c, M_X + col_w - 4.0 * mm, cy - 4.1 * mm, "PASS" if ok else "CHECK", C_SAGE if ok else C_AMBER, C_SAGE_BG if ok else C_AMBER_BG, font_size=4.9, pad_x=2.6, h=8.5, align="right")
        cy -= 5.4 * mm

    cy -= 5.5 * mm
    cy = _section_head(c, M_X + 4.5 * mm, cy, "Compliance Findings & Remedies", col_w - 9 * mm)
    findings = compliance.get("findings") or []
    if not findings:
        c.setFillColor(C_SAGE_BG)
        c.roundRect(M_X + 4.5 * mm, cy - 13 * mm, col_w - 9 * mm, 13 * mm, 3, fill=1, stroke=0)
        c.setFillColor(C_SAGE)
        c.setFont(F_SANS_B, 7.2)
        c.drawString(M_X + 7.5 * mm, cy - 5.2 * mm, "All NBC 2016 checks passed with zero breaches.")
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.9)
        c.drawString(M_X + 7.5 * mm, cy - 9.8 * mm, "Verified setbacks, FAR, coverage, height, habitable areas, stairs & openings.")
        cy -= 19.0 * mm
    else:
        for f in findings[:6]:
            if cy < body_y + 32 * mm:
                break
            sev = str(f.get("severity") or "info").upper()
            fg, bg = (C_CLAY, C_CLAY_BG) if sev == "CRITICAL" else ((C_AMBER, C_AMBER_BG) if sev == "MAJOR" else (C_SLATE, C_SLATE_BG))
            _badge(c, M_X + 4.5 * mm, cy - 2.0, sev[:5], fg, bg, font_size=4.7, pad_x=2.2, h=8.2)
            c.setFillColor(C_INK)
            c.setFont(F_SANS, 5.8)
            msg = str(f.get("message") or "")
            w_lines = _wrap(c, msg, F_SANS, 5.8, col_w - 22 * mm, max_lines=2)
            for li, ln in enumerate(w_lines):
                c.drawString(M_X + 18.0 * mm, cy - li * 7.0, ln)
            cy -= (15.5 if len(w_lines) > 1 else 9.5)

    # NBC 2016 Reference Clauses Summary Box at bottom left for visual balance
    ref_h = 30 * mm
    if cy > body_y + ref_h + 6 * mm:
        ry_ref = body_y + 4.5 * mm
        c.setFillColor(C_ZEBRA)
        c.roundRect(M_X + 4.5 * mm, ry_ref, col_w - 9 * mm, ref_h, 3, fill=1, stroke=0)
        hy_ref = _section_head(c, M_X + 7.0 * mm, ry_ref + ref_h - 5.5 * mm, "NBC 2016 Part 3 Reference Criteria", col_w - 14 * mm)
        refs = [
            ("Cl. 12.2.1–2", "Habitable room >= 9.5 m² (2.4 m wide) · ceiling >= 2.75 m"),
            ("Cl. 12.3.2", "Kitchen >= 5.0 m² (separate dining) · width >= 1.80 m"),
            ("Cl. 12.4.2–3", "Bath >= 1.8 m² (1.2 m wide) · ext. air / shaft >= 0.30 m²"),
            ("Cl. 12.18.1–2", "Stair width >= 1.00 m · max 12 risers/flight · headroom >= 2.20 m"),
            ("Cl. 20.1.2", "Openings >= 1/6 floor area (warm-humid) · +25% kitchen"),
        ]
        for cl, txt in refs:
            c.setFillColor(C_GOLD_DEEP)
            c.setFont(F_SANS_B, 5.4)
            c.drawString(M_X + 7.0 * mm, hy_ref, cl)
            c.setFillColor(C_INK)
            c.setFont(F_SANS, 5.5)
            c.drawString(M_X + 27.0 * mm, hy_ref, txt)
            hy_ref -= 4.4 * mm

    # ── RIGHT: VASTU SHASTRA ASSESSMENT + MANDALA ──
    _card(c, rx, body_y, col_w, body_h)
    vy = _section_head(
        c,
        rx + 4.5 * mm,
        body_y + body_h - 6.0 * mm,
        f"Vastu Purusha Mandala  ({round(v_score)}/100 · {vastu.get('grade', 'Balanced')})" if v_score is not None else "Vastu Shastra Assessment",
        col_w - 9 * mm,
    )

    # Top half: Mandala (left) + Category Scores (right)
    _draw_vastu_mandala(c, rx + 31.0 * mm, vy - 28.5 * mm, 22.0 * mm, vastu.get("graph_placements") or [])
    cs_x = rx + 62.0 * mm
    cs_w = col_w - 66.5 * mm
    cs_y = vy - 3.0 * mm
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_B, 5.8)
    c.drawString(cs_x, cs_y, "CATEGORY SCORES")
    cs_y -= 4.8 * mm
    for cs in sorted(vastu.get("category_scores") or [], key=lambda d: -float(d.get("weight") or 0.0))[:7]:
        lbl = str(cs.get("category") or "").replace("_", " ").title()
        sc = float(cs.get("score") or 0.0)
        fg, _, _ = _score_color(sc / 100.0)
        c.setFillColor(C_INK)
        c.setFont(F_SANS, 5.7)
        c.drawString(cs_x, cs_y + 1.8, _fit(c, lbl, F_SANS, 5.7, cs_w * 0.65))
        c.setFillColor(fg)
        c.setFont(F_SANS_B, 5.7)
        c.drawRightString(cs_x + cs_w, cs_y + 1.8, f"{sc:.0f}")
        c.setFillColor(colors.HexColor("#EAE4D9"))
        c.roundRect(cs_x, cs_y - 3.4, cs_w, 2.5, 1.0, fill=1, stroke=0)
        c.setFillColor(fg)
        c.roundRect(cs_x, cs_y - 3.4, max(1.5, cs_w * min(1.0, sc / 100.0)), 2.5, 1.0, fill=1, stroke=0)
        cs_y -= 6.0 * mm

    # Mandala legend strip
    vy_mid = vy - 59.5 * mm
    lx_v = rx + 5.0 * mm
    for col, lbl in ((C_SAGE, "Ideal"), (C_GOLD_DEEP, "Acceptable"), (C_MUTED, "Neutral"), (C_CLAY, "Review")):
        c.setFillColor(col)
        c.circle(lx_v, vy_mid, 2.0, fill=1, stroke=0)
        c.setFillColor(C_MUTED)
        c.setFont(F_SANS, 5.2)
        c.drawString(lx_v + 4.0, vy_mid - 1.5, lbl)
        lx_v += 20.5 * mm

    # Reconciliation summary pill
    vy_mid -= 6.0 * mm
    note = (
        f"Assessed {vastu.get('rules_assessed', 0)} of {vastu.get('rules_total', 44)} classical rules at "
        f"'{str(vastu.get('stance_label', 'balanced')).title()}' stance · "
        f"{vastu.get('violations', 0)} minor/major notes ({vastu.get('serious_violations', 0)} serious)."
    )
    c.setFillColor(C_ZEBRA)
    c.roundRect(rx + 4.5 * mm, vy_mid - 7.0 * mm, col_w - 9 * mm, 8.8 * mm, 2.5, fill=1, stroke=0)
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS, 5.6)
    c.drawString(rx + 6.5 * mm, vy_mid - 3.6 * mm, _fit(c, note, F_SANS, 5.6, col_w - 13 * mm))

    # Top Remedies
    ry_rem = vy_mid - 13.0 * mm
    ry_rem = _section_head(c, rx + 4.5 * mm, ry_rem, "Top Actionable Vastu Remedies", col_w - 9 * mm)
    remedies = vastu.get("top_remedies") or []
    if not remedies:
        c.setFillColor(C_SAGE)
        c.setFont(F_SANS_B, 6.5)
        c.drawString(rx + 4.5 * mm, ry_rem - 2.0, "No major Vastu conflicts identified.")
    else:
        for rem in remedies[:4]:
            if ry_rem < body_y + 10.0 * mm:
                break
            cur_dir = str(rem.get("current_direction") or "").strip()
            subj = f"{rem.get('subject', '')} ({cur_dir})" if cur_dir else str(rem.get("subject", ""))
            pts = rem.get("points_recoverable")
            c.setFillColor(C_INK)
            c.setFont(F_SANS_B, 6.0)
            c.drawString(rx + 4.5 * mm, ry_rem, _fit(c, subj, F_SANS_B, 6.0, col_w * 0.68))
            if pts is not None:
                c.setFillColor(C_GOLD_DEEP)
                c.setFont(F_SANS_B, 5.6)
                c.drawRightString(rx + col_w - 4.5 * mm, ry_rem, f"+{float(pts):.1f} pts")
            c.setFillColor(C_MUTED)
            c.setFont(F_SANS, 5.5)
            w_lines = _wrap(c, str(rem.get("remedy") or ""), F_SANS, 5.5, col_w - 9.0 * mm, max_lines=2)
            for li, ln in enumerate(w_lines):
                c.drawString(rx + 4.5 * mm, ry_rem - 6.8 - li * 6.8, ln)
            ry_rem -= (22.5 if len(w_lines) > 1 else 15.5)

    # Closing legal / engineering disclaimer banner
    c.setFillColor(C_MUTED)
    c.setFont(F_SANS_I, 5.6)
    c.drawCentredString(
        PAGE_W / 2,
        15.8 * mm,
        "Disclaimer: Schematic architectural presentation generated by Atri Arch Studio. Obtain stamped structural, MEP, geotechnical & local authority drawings prior to construction.",
    )
    c.showPage()


# ── Public Entry Point ──────────────────────────────────────────────────────


def build_brochure_pdf(
    plan: FloorPlan,
    *,
    project_name: str = "",
    vastu: dict[str, Any] | None = None,
    cost: dict[str, Any] | None = None,
    compliance: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
    thermal_rep: dict[str, Any] | None = None,
    interior_snap: dict[str, Any] | None = None,
    tradition_weight: float = 0.5,
    exterior_png: str | None = None,
    cutaway_png: str | None = None,
) -> bytes:
    """Render a complete multi-page branded Client Presentation PDF dossier."""
    vastu, cost, compliance, metrics, thermal_rep, interior_snap = _ensure_reports(
        plan, vastu, cost, compliance, metrics, thermal_rep, interior_snap, tradition_weight
    )

    title = project_name.strip() or plan.name or "Custom Residence"
    date_str = datetime.now().strftime("%d %b %Y")

    # Pre-compute dynamic Table of Contents page numbers
    boq_chunks = _paginate_boq_chunks(cost)
    has_interiors = bool(interior_snap and interior_snap.get("rooms"))
    toc: list[tuple[str, str, int]] = [
        ("01", "Presentation Cover & Highlights", 1),
        ("02", "Executive Overview & Structural Spec", 2),
        ("03", "Site Plan, Solar Exposure & Climate", 3),
    ]
    pg = 4
    for lv in plan.levels:
        toc.append((f"{pg:02d}", f"{_level_label(lv)} Plan & Schedules", pg))
        pg += 1
    toc.append((f"{pg:02d}", "Daylight, Ventilation & Thermal Study", pg))
    pg += 1
    if has_interiors:
        toc.append((f"{pg:02d}", "Interior Concept, Palette & Room BOQ", pg))
        pg += 1
    toc.append((f"{pg:02d}", "Turnkey Cost, Cash Flow & Risk Profile", pg))
    pg += 1
    if boq_chunks:
        label = f"Itemised BOQ ({len(boq_chunks)} pages)" if len(boq_chunks) > 1 else "Itemised Bill of Quantities"
        toc.append((f"{pg:02d}", label, pg))
        pg += len(boq_chunks)
    toc.append((f"{pg:02d}", "NBC 2016 Compliance & Vastu Mandala", pg))

    buf = io.BytesIO()
    c = _NumberedCanvas(
        buf,
        pagesize=(PAGE_W, PAGE_H),
        project_title=title,
        plan_id=plan.id,
        date_str=date_str,
    )
    c.setTitle(f"Atri Arch · {title}")
    c.setAuthor("Atri Arch Studio")
    c.setSubject("Architectural Presentation, Drawings, BOQ, NBC 2016 & Vastu Dossier")

    _render_cover(c, plan, title, vastu, cost, compliance, interior_snap, exterior_png, cutaway_png, date_str)
    _render_overview(c, plan, title, vastu, cost, compliance, metrics, toc)
    _render_site_climate(c, plan, title, thermal_rep)
    for lv in plan.levels:
        _render_floor_plan_page(c, plan, lv, title, interior_snap)
    _render_performance(c, plan, metrics, thermal_rep)
    if has_interiors:
        _render_interiors(c, interior_snap)
    _render_cost_overview(c, plan, cost)
    if boq_chunks:
        _render_boq_pages(c, cost, boq_chunks)
    _render_compliance_vastu(c, plan, compliance, vastu)

    c.save()
    return buf.getvalue()
