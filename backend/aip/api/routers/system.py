"""Health, capability discovery and onboarding status."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from aip.api.schemas import HealthResponse
from aip.api.security import Principal, get_principal
from aip.core.config import get_settings
from aip.core.llm import get_router as get_llm_router
from aip.core.providers import provider_setup_report

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    from aip import __version__
    from aip.rag.corpus import corpus_summary

    settings = get_settings()
    llm = get_llm_router()
    # A provider whose key was refused is configured but not usable.
    configured = [p for p in settings.configured_providers() if p not in llm.breaker.parked()]
    return HealthResponse(
        status="ok",
        version=__version__,
        environment=settings.environment,
        providers_configured=configured,
        # 'ollama' alone means local inference only, which works but is slower
        # and weaker than the hosted free tiers.
        degraded_mode=configured in ([], ["ollama"]),
        corpus=corpus_summary(),
        total_model_cost_usd=llm.ledger.total_cost_usd,
    )


@router.get("/providers")
async def providers() -> dict[str, Any]:
    """Which free model providers are configured, and how to enable the rest.

    Powers the onboarding screen. Every provider listed has a genuine free tier;
    the platform runs with none of them configured, better with one, and best
    with several, because the critic ensemble draws its independence from having
    several different model families available.
    """
    settings = get_settings()
    report = provider_setup_report(settings)
    configured = [row for row in report if row["configured"]]
    return {
        "configured_count": len(configured),
        "total_count": len(report),
        "ensemble_diversity": min(1.0, len(configured) / 4),
        "recommendation": _recommendation(len(configured)),
        "providers": report,
    }


def _recommendation(count: int) -> str:
    if count == 0:
        return (
            "No provider is configured. Every analytical capability - geometry, "
            "daylight, ventilation, code compliance, Vastu reasoning and cost - "
            "works fully without one. Add a free key to enable generated "
            "commentary and the judgement-based critics."
        )
    if count == 1:
        return (
            "One provider configured. The pipeline works, but the critic "
            "ensemble is drawing every judgement from a single model family, so "
            "its members make correlated mistakes. Add a second free provider to "
            "get genuinely independent opinions."
        )
    if count < 4:
        return (
            f"{count} providers configured. Ensemble diversity is reasonable. "
            f"Adding more raises resilience to any one free tier being exhausted."
        )
    return (
        f"{count} providers configured. Full ensemble diversity and strong "
        f"failover; the platform will stay available even if several free tiers "
        f"are rate-limited at once."
    )


@router.get("/capabilities")
async def capabilities(principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    """Machine-readable description of what this deployment can do."""
    from aip.agents.critics import committee_charter
    from aip.engines.vastu.knowledge import corpus_statistics

    settings = get_settings()
    has_generative = bool(settings.configured_providers())
    return {
        "phases": {
            "architecture": {
                "available": True,
                "features": [
                    "floorplan generation", "elevations", "sections", "roof layout",
                    "column grid", "stair design", "daylight optimisation",
                    "ventilation optimisation", "privacy analysis",
                    "accessibility checking", "circulation analysis",
                ],
            },
            "interior": {
                "available": True,
                "features": [
                    "furniture placement", "furniture schedule", "palette generation",
                    "material selection", "lighting design", "room redesign brief",
                ],
                "note": (
                    "Photorealistic renders require an image provider; layout, "
                    "specification and costing are computed locally."
                ),
            },
            "vastu": {
                "available": True,
                "features": [
                    "explainable rule evaluation", "traditional/modern reconciliation",
                    "counterfactual remedies", "conflict resolution", "provenance citations",
                ],
                "corpus": corpus_statistics(),
            },
            "cost": {
                "available": True,
                "features": [
                    "quantity takeoff", "bill of quantities", "Monte Carlo risk simulation",
                    "cash flow forecast", "delay probability", "firm-specific calibration",
                ],
            },
            "experience": {
                "available": True,
                "features": [
                    "3D model (GLB)", "OBJ export", "WebXR VR walkthrough",
                    "AR placement", "voice narration script", "budget simulation",
                ],
            },
        },
        "committee": committee_charter(),
        "generative_critics_active": has_generative,
        "zero_cost": True,
        "scope": principal.scope,
    }


@router.get("/vastu/calibration")
async def vastu_calibration_status() -> dict[str, Any]:
    """Inspect the Vastu weight calibration subsystem status and rule cards."""
    from aip.engines.vastu.calibration import cards_from_corpus
    cards = cards_from_corpus()
    return {
        "status": "active",
        "calibrated_rules_count": len(cards),
        "trainable_parameter": "rule_weight_w_r",
        "frozen_invariants": ["modern_validity", "provenance", "stance_t"],
        "cards": [
            {
                "rule_id": c.rule_id,
                "provenance": c.provenance,
                "modern_validity": c.modern_validity,
                "prior_weight": c.prior_weight,
            }
            for c in cards
        ],
    }


_TTS_CACHE_DIR = Path("var/tts_cache")
_VOICE_RE = re.compile(r"^[a-z]{2}-[A-Z]{2}-[A-Za-z0-9]+Neural$")
_RATE_RE = re.compile(r"^[+-]\d{1,2}%$")


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1200)
    voice: str = Field(default="en-US-AvaNeural")
    rate: str = Field(default="+0%")


@router.post("/tts")
async def synthesize_tts(req: TTSRequest) -> Response:
    """Synthesize crisp neural voiceover using the Subplot voice (en-US-AvaNeural via edge-tts).

    Cached by SHA-256 on disk in var/tts_cache/ so repeated room narrations return instantly.
    """
    text = " ".join(req.text.strip().split())
    if not text:
        raise HTTPException(status_code=400, detail="Empty narration text")
    voice = req.voice if _VOICE_RE.match(req.voice) else "en-US-AvaNeural"
    rate = req.rate if _RATE_RE.match(req.rate) else "+0%"

    _TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = sha256(f"{voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:24]
    cache_path = _TTS_CACHE_DIR / f"{key}.mp3"

    if not cache_path.exists() or cache_path.stat().st_size == 0:
        try:
            import edge_tts

            tmp_path = _TTS_CACHE_DIR / f"{key}.tmp.mp3"
            comm = edge_tts.Communicate(text, voice=voice, rate=rate)
            await comm.save(str(tmp_path))
            tmp_path.replace(cache_path)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"TTS synthesis failed: {exc}") from exc

    return Response(
        content=cache_path.read_bytes(),
        media_type="audio/mpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.post("/video/remux-mp4")
async def remux_walkthrough_mp4(file: UploadFile = File(...)) -> Response:
    """Remux browser-recorded WebM walkthrough + AvaNeural audio into a crisp H.264/AAC MP4."""
    raw = await file.read()
    if not raw or len(raw) > 120 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Invalid walkthrough recording size.")
    import shutil
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        try:
            import imageio_ffmpeg

            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"ffmpeg unavailable: {exc}") from exc

    with tempfile.TemporaryDirectory(prefix="atri_vid_") as td:
        in_path = Path(td) / "input.webm"
        out_path = Path(td) / "walkthrough.mp4"
        in_path.write_bytes(raw)
        cmd = [
            ffmpeg_bin, "-y",
            "-i", str(in_path),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0 or not out_path.exists():
            raise HTTPException(status_code=500, detail=f"MP4 encode failed: {proc.stderr[-300:]}")
        mp4_bytes = out_path.read_bytes()

    return Response(
        content=mp4_bytes,
        media_type="video/mp4",
        headers={"Content-Disposition": 'attachment; filename="atri-arch-walkthrough.mp4"'},
    )
