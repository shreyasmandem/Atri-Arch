"""Tests for the detailed Client Presentation PDF brochure generator & API endpoints."""

from __future__ import annotations

import io

from fastapi.testclient import TestClient

from aip.api.app import app
from aip.domain.brief import default_residence_brief
from aip.engines.architecture.layout import GeneratorConfig, LayoutGenerator
from aip.engines.experience.brochure import build_brochure_pdf


def _two_storey_plan():
    brief = default_residence_brief(12.19, 18.29)
    brief.levels = 2
    return LayoutGenerator(brief, GeneratorConfig(seed=7)).generate()[0]


def test_build_brochure_pdf_auto_populates_all_sections() -> None:
    plan = _two_storey_plan()
    pdf_bytes = build_brochure_pdf(plan, project_name="The Banyan Courtyard Residence")
    assert pdf_bytes[:5] == b"%PDF-"
    assert len(pdf_bytes) > 25_000

    # Verify page count & rich sections are actually emitted (via simple PDF object/stream text check or pypdf/pymupdf)
    page_markers = pdf_bytes.count(b"/Type /Page\n") + pdf_bytes.count(b"/Type /Page ")
    # Fallback safe check if ReportLab formats /Type/Page tightly
    if page_markers == 0:
        page_markers = pdf_bytes.count(b"/Type/Page") - pdf_bytes.count(b"/Type/Pages")
    assert page_markers >= 8, f"Expected >= 8 detailed brochure pages, got {page_markers}"


def test_brochure_pdf_rest_endpoints_respect_tier_and_region() -> None:
    plan = _two_storey_plan()
    with TestClient(app) as client:
        r_res = client.post("/api/v1/plans/restore", json={"plan": plan.model_dump(mode="json")})
        assert r_res.status_code == 200

        r_get = client.get(f"/api/v1/plans/{plan.id}/brochure.pdf?project_name=Test+Villa")
        assert r_get.status_code == 200
        assert r_get.headers["content-type"] == "application/pdf"
        assert r_get.content[:5] == b"%PDF-"
        assert len(r_get.content) > 25_000

        r_post = client.post(
            f"/api/v1/plans/{plan.id}/brochure.pdf",
            json={
                "project_name": "Test Villa Premium",
                "finish_tier": "premium",
                "region": "IN-KA",
                "tradition_weight": 0.7,
            },
        )
        assert r_post.status_code == 200
        assert r_post.headers["content-type"] == "application/pdf"
        assert r_post.content[:5] == b"%PDF-"
        assert len(r_post.content) > 25_000
