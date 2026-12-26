"""Render a silky-smooth 30fps progressive building-assembly cinema hero video for Atri Arch homepage.

Uses 4 pixel-locked editorial twilight Neo-Palladian villa frames to animate the entire residence
literally constructing itself from empty blueprint site to fully illuminated architectural masterpiece:
  Act 1 (0.0–2.2s):  Site & golden CAD foundation blueprint pulsing on the dark limestone plinth
  Act 2 (2.2–6.0s):  Ground floor classical travertine arcade + golden upper wireframe rise smoothly
                     from the plinth behind a glowing champagne-gold architectural laser scan-beam
                     (mirrored symmetrically downward in the reflecting pool!)
  Act 3 (6.0–9.6s):  Upper storey, Ionic capitals, turned balustrades & triangular pediment solidify
                     upward from luminous golden CAD wireframe into carved Roman travertine stone
  Act 4 (9.6–12.6s): Warm 2700K architectural lighting ignition sweeps center-out from the grand
                     portico crystal chandelier across every fluted column, arched window & pool cove
  Act 5 (12.6–16.0s):Full illuminated masterpiece hero reveal with animated liquid water ripples,
                     then an elegant architectural wireframe dissolve sweeps cleanly back to Act 1!
"""

from __future__ import annotations

import math
import subprocess
import time
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageFilter

ROOT = Path("/Users/charith/antigravity/atri-arch/source-repo")
BRAIN = Path("/Users/charith/.gemini/antigravity/brain/71bfe0e5-9e2c-46d5-bb3a-e9900e0e8508")
OUT_MP4 = ROOT / "frontend" / "demo" / "hero-classical.mp4"
OUT_POSTER = ROOT / "frontend" / "demo" / "hero-classical-poster.jpg"

STAGE_PATHS = [
    BRAIN / "palladian_villa_stage1_blueprint_plinth_1798292981331.jpg",   # 0: Blueprint site & plinth
    BRAIN / "hero_palladian_villa_stage2_1798292980910.jpg",             # 1: Ground built + upper gold wireframe
    BRAIN / "stage3_palladian_villa_unlit_twilight_1798292981479.jpg",   # 2: Full unlit limestone shell
    BRAIN / "hero_palladian_villa_twilight_1798292194449.jpg",           # 3: Full 2700K illuminated masterpiece
]

W, H = 960, 1200
FPS = 30
TOTAL_SEC = 16.0
TOTAL_FRAMES = int(TOTAL_SEC * FPS)  # 480 frames

HORIZON_Y = 0.728


def ramp_up(a: float, b: float, x):
    """Smoothstep from 0 (x <= a) to 1 (x >= b), requiring a < b."""
    t = np.clip((x - a) / max(1e-6, b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def ramp_down(a: float, b: float, x):
    """Smoothstep from 1 (x <= a) to 0 (x >= b), requiring a < b."""
    return 1.0 - ramp_up(a, b, x)


def load_stage(path: Path, target_w: int, target_h: int) -> np.ndarray:
    im = Image.open(path).convert("RGB").resize((target_w, target_h), Image.Resampling.LANCZOS)
    return np.asarray(im, dtype=np.float32) / 255.0


def extract_golden_wireframe(img: np.ndarray) -> np.ndarray:
    """Extract crisp architectural Sobel edges tinted in luxury 2700K drafting gold."""
    gray = 0.299 * img[..., 0] + 0.587 * img[..., 1] + 0.114 * img[..., 2]
    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)
    gx[:, 1:-1] = (gray[:, 2:] - gray[:, :-2]) * 0.5
    gy[1:-1, :] = (gray[2:, :] - gray[:-2, :]) * 0.5
    mag = np.sqrt(gx * gx + gy * gy)
    edges = np.clip((mag - 0.025) * 8.5, 0.0, 1.0)
    blur = np.asarray(
        Image.fromarray((edges * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius=4)),
        dtype=np.float32,
    ) / 255.0
    combined = np.clip(edges * 0.9 + blur * 0.85, 0.0, 1.0)
    return np.stack([combined * 1.00, combined * 0.82, combined * 0.50], axis=-1)


def extract_warm_bloom(img: np.ndarray) -> np.ndarray:
    r, b = img[..., 0], img[..., 2]
    warm = np.clip((r - 0.52) * 2.2, 0.0, 1.0) * np.clip((r - b - 0.08) * 3.0, 0.0, 1.0)
    src = np.clip(img * warm[..., None] * 1.65, 0.0, 1.0)
    blur = Image.fromarray((src * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius=18))
    return np.asarray(blur, dtype=np.float32) / 255.0


def lock_stage_sky(stage: np.ndarray, ref_sky: np.ndarray, ref_lit: np.ndarray) -> np.ndarray:
    """Lock the twilight sky pixels of `stage` strictly to `ref_sky` using the building silhouette mask,
    eliminating any horizontal sky seam or blue color shift between construction stages."""
    sh, sw = stage.shape[:2]
    yy = np.linspace(0.0, 1.0, sh, dtype=np.float32)[:, None]
    # Where the finished villa (`ref_lit`) differs from the empty site (`ref_sky`) is the exact villa silhouette!
    diff = np.linalg.norm(ref_lit - ref_sky, axis=-1)
    # Only apply sky-lock strictly above the horizon/trees (y < 0.70) where diff is small (pure sky)
    is_bldg = np.clip((diff - 0.045) / 0.065, 0.0, 1.0)
    # Also protect the cypress trees & horizon silhouette below y=0.52 by keeping dark silhouettes intact
    bldg_u8 = (is_bldg * 255).astype(np.uint8)
    bldg_soft = np.asarray(
        Image.fromarray(bldg_u8).filter(ImageFilter.GaussianBlur(radius=5)),
        dtype=np.float32,
    ) / 255.0
    above_plinth = ramp_down(0.68, 0.72, yy)
    sky_replace = (1.0 - np.clip(bldg_soft * 1.35, 0.0, 1.0)) * above_plinth
    return stage * (1.0 - sky_replace[..., None]) + ref_sky * sky_replace[..., None]


def make_scrim() -> np.ndarray:
    yy = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    top_fade = np.clip((0.40 - yy) / 0.40, 0.0, 1.0) ** 1.75 * 0.40
    bot_fade = np.clip((yy - 0.88) / 0.12, 0.0, 1.0) ** 1.5 * 0.30
    rad = np.sqrt(((xx - 0.5) * 1.15) ** 2 + ((yy - 0.52) * 1.05) ** 2)
    vig = np.clip((rad - 0.44) / 0.45, 0.0, 1.0) ** 2.0 * 0.22
    return np.clip(1.0 - (top_fade + bot_fade + vig), 0.44, 1.0)[..., None]


def sample_frame(arr: np.ndarray, sx: np.ndarray, sy: np.ndarray) -> np.ndarray:
    sh, sw = arr.shape[:2]
    x0 = np.floor(sx).astype(np.int32)
    y0 = np.floor(sy).astype(np.int32)
    x1 = np.minimum(x0 + 1, sw - 1)
    y1 = np.minimum(y0 + 1, sh - 1)
    fx = (sx - x0)[..., None]
    fy = (sy - y0)[..., None]
    return (arr[y0, x0] * (1 - fx) + arr[y0, x1] * fx) * (1 - fy) + (arr[y1, x0] * (1 - fx) + arr[y1, x1] * fx) * fy


def main():
    t0 = time.time()
    sw, sh = int(W * 1.14), int(H * 1.14)
    print(f"Loading 4 pixel-locked construction stages at {sw}x{sh}...", flush=True)
    s0, s1, s2_raw, s3 = [load_stage(p, sw, sh) for p in STAGE_PATHS]

    # Lock sky identically across all stages -> 100% silky motionless twilight sky, ZERO horizontal seams!
    s2 = lock_stage_sky(s2_raw, s0, s3)
    s1 = lock_stage_sky(s1, s0, s3)
    s3 = lock_stage_sky(s3, s0, s3)

    # Precompute a softly pre-lit limestone architectural shell (rich twilight stone before golden ignition!)
    shell_mid = np.clip(s2 * 0.72 + s3 * 0.28, 0.0, 1.0)

    wire_gold = extract_golden_wireframe(s3)
    bloom_lit = extract_warm_bloom(s3)
    scrim = make_scrim()

    sy_norm = np.linspace(0.0, 1.0, sh, dtype=np.float32)[:, None]
    sx_norm = np.linspace(0.0, 1.0, sw, dtype=np.float32)[None, :]
    # Distance from waterline (0.0 at plinth edge, ~0.125 top of ground floor, ~0.30 pediment apex, mirrored in pool!)
    elev_mirror = np.abs(sy_norm - HORIZON_Y)
    # Exact building + reflection vertical mask so lighting waves NEVER bleed into the clean twilight sky!
    bldg_and_pool_mask = ramp_up(0.41, 0.45, sy_norm)
    # Center-out radial distance from grand portico chandelier for Act 4 lighting ignition
    dist_center = np.sqrt(((sx_norm - 0.50) * 1.15) ** 2 + ((sy_norm - 0.66) * 0.70) ** 2)
    # Horizontal span of the villa so laser elevation scanline frames cleanly across the facade
    w_span = ramp_up(0.03, 0.11, sx_norm) * ramp_down(0.89, 0.97, sx_norm)

    grid_x = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :].repeat(H, axis=0)
    grid_y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None].repeat(W, axis=1)

    # Save crisp editorial poster (finished lit masterpiece)
    OUT_POSTER.parent.mkdir(parents=True, exist_ok=True)
    poster_img = Image.fromarray(
        (np.clip(sample_frame(s3 + bloom_lit * 0.20, grid_x * (sw - 1), grid_y * (sh - 1)) * scrim, 0.0, 1.0) * 255).astype(np.uint8)
    )
    poster_img.save(OUT_POSTER, quality=92, optimize=True)
    print(f"Saved poster: {OUT_POSTER} ({OUT_POSTER.stat().st_size // 1024} KB)", flush=True)

    rng = np.random.default_rng(777)
    motes = [
        (float(rng.uniform(0.10, 0.90)), float(rng.uniform(0.46, 0.90)),
         float(rng.uniform(1.6, 3.5)), float(rng.uniform(0.05, 0.13)),
         float(rng.uniform(0.0, 2 * math.pi)), float(rng.uniform(0.008, 0.018)))
        for _ in range(18)
    ]

    ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg_bin, "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-c:v", "libx264", "-preset", "slow", "-crf", "19",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(OUT_MP4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    gold_rgb = np.array([1.0, 0.84, 0.52], dtype=np.float32)

    for fi in range(TOTAL_FRAMES):
        t = fi / FPS
        cyc = 2.0 * math.pi * (t / TOTAL_SEC)

        # ── 1. Compose Progressive Building-Assembly Stage in Source Space ──
        if t < 2.2:
            # ACT 1 (0.0 – 2.2s): Empty dark plinth with glowing golden CAD blueprint lines & column beams.
            # In the final 0.8s, delicate golden architectural elevation lines trace upward from the plinth!
            u = t / 2.2
            sketch_h = ramp_up(0.45, 1.0, u) * 0.14
            # Reveal wireframe strictly BELOW sketch_h (elev_mirror <= sketch_h)
            sketch_mask = ramp_down(sketch_h - 0.025, sketch_h + 0.025, elev_mirror) * ramp_up(0.0, 0.015, elev_mirror) * bldg_and_pool_mask
            comp = s0 + wire_gold * (sketch_mask[..., None] * 0.35 * ramp_up(0.45, 0.95, u))

        elif t < 6.0:
            # ACT 2 (2.2 – 6.0s): Ground floor travertine arcade + golden wireframe upper storey rise
            # cleanly UPWARD from the plinth (elev_mirror = 0.0 -> 0.32), mirrored in the reflecting pool!
            u = (t - 2.2) / 3.8
            e = u * u * (3.0 - 2.0 * u)
            scan_h = e * 0.33
            # 1 BELOW scan_h (already built), 0 ABOVE scan_h (still twilight sky)
            reveal = ramp_down(scan_h - 0.024, scan_h + 0.024, elev_mirror)
            # Glowing champagne-gold laser beam riding the rising build line
            fade_beam = ramp_up(0.0, 0.08, u) * ramp_down(0.86, 1.0, u)
            band = np.exp(-((elev_mirror - scan_h) / 0.0085) ** 2) * w_span * fade_beam
            # Crisp golden CAD wireframe tracing slightly ahead of the rising travertine
            ahead = np.exp(-((elev_mirror - (scan_h + 0.028)) / 0.036) ** 2) * fade_beam * bldg_and_pool_mask
            comp = s0 * (1.0 - reveal[..., None]) + s1 * reveal[..., None]
            comp = comp + wire_gold * (ahead[..., None] * 0.55) + band[..., None] * gold_rgb * 0.55

        elif t < 9.6:
            # ACT 3 (6.0 – 9.6s): Hold the iconic wireframe-pediment Stage 2 for 0.5s, then sweep a
            # golden elevation scanline upward across the upper storey & pediment (0.10 -> 0.32),
            # solidifying golden CAD wireframe directly into carved Roman travertine stone!
            u = (t - 6.0) / 3.6
            p = ramp_up(0.14, 0.96, u)
            scan_h = 0.10 + p * 0.23
            # Upper region that has solidified: above ground cornice (elev > 0.095) AND below scan_h
            solid_upper = ramp_down(scan_h - 0.024, scan_h + 0.024, elev_mirror) * ramp_up(0.088, 0.112, elev_mirror)
            # Smoothly settle the ground storey from Stage 2 glow into unified pre-ignition shell_mid
            ground_settle = ramp_down(0.09, 0.12, elev_mirror) * ramp_up(0.35, 0.95, u)
            blend_to_shell = np.clip(solid_upper + ground_settle, 0.0, 1.0)
            comp = s1 * (1.0 - blend_to_shell[..., None]) + shell_mid * blend_to_shell[..., None]
            # Luminous golden scanline + wireframe sparkle as pediment solidifies into travertine
            fade_beam = ramp_up(0.14, 0.24, u) * ramp_down(0.88, 1.0, u)
            band = np.exp(-((elev_mirror - scan_h) / 0.008) ** 2) * w_span * fade_beam
            spark = np.exp(-((elev_mirror - scan_h) / 0.028) ** 2) * fade_beam * bldg_and_pool_mask
            comp = comp + wire_gold * (spark[..., None] * 0.58) + band[..., None] * gold_rgb * 0.52

        elif t < 12.6:
            # ACT 4 (9.6 – 12.6s): Warm 2700K architectural lighting ignition sweeps center-out from
            # the central crystal chandelier across columns, arched windows, lanterns & turquoise pool!
            u = (t - 9.6) / 3.0
            e = u * u * (3.0 - 2.0 * u)
            wave_r = e * 0.95
            # 1 INSIDE wave_r (lit), 0 OUTSIDE wave_r (still unlit twilight shell), strictly masked off sky
            lit_mask = (ramp_down(wave_r - 0.14, wave_r + 0.14, dist_center) * bldg_and_pool_mask)[..., None]
            flash = math.sin(e * math.pi) * 0.14
            comp = shell_mid * (1.0 - lit_mask) + s3 * lit_mask + bloom_lit * (lit_mask * (0.20 + flash))

        else:
            # ACT 5 (12.6 – 16.0s): Full blazing classical masterpiece over shimmering mirror pool,
            # followed by a graceful downward golden blueprint dissolve back to Stage 1 in the last 1.4s!
            breath = 0.18 + 0.08 * math.sin(cyc * 4.0)
            comp = s3 + bloom_lit * breath
            if t >= 14.6:
                u = (t - 14.6) / 1.4
                e = u * u * (3.0 - 2.0 * u)
                # Downward golden architectural scanline dissolving back to empty blueprint plinth (s0)
                scan_h = (1.0 - e) * 0.33
                keep_bldg = ramp_down(scan_h - 0.032, scan_h + 0.032, elev_mirror)
                band = np.exp(-((elev_mirror - scan_h) / 0.011) ** 2) * w_span * math.sin(e * math.pi)
                wire_flash = math.sin(e * math.pi) * 0.55 * bldg_and_pool_mask
                comp = comp * keep_bldg[..., None] + s0 * (1.0 - keep_bldg[..., None])
                comp = comp + wire_gold * wire_flash[..., None] + band[..., None] * gold_rgb * 0.45

        comp = np.clip(comp, 0.0, 1.0)

        # ── 2. Smooth Continuous Cyclic Cinema Dolly Camera + Real Liquid Water Ripples ──
        zoom = 1.02 + 0.055 * (0.5 - 0.5 * math.cos(cyc))
        crop_w = sw / zoom
        crop_h = sh / zoom
        cx = sw * (0.50 + 0.007 * math.sin(cyc))
        cy = sh * (0.50 + 0.010 * (0.5 - 0.5 * math.cos(cyc)))

        sx = (cx - crop_w * 0.5) + grid_x * crop_w
        sy = (cy - crop_h * 0.5) + grid_y * crop_h

        # Animated liquid ripples strictly inside the reflecting pool below waterline
        wy0 = HORIZON_Y + 0.006
        wmask = np.clip((grid_y - wy0) / 0.035, 0.0, 1.0)
        depth_t = np.clip((grid_y - wy0) / max(0.05, 1.0 - wy0), 0.0, 1.0)
        wmask = wmask * (0.30 + 0.70 * depth_t)

        phase_y = (grid_y - wy0) * (95.0 - 42.0 * depth_t)
        phase_x = grid_x * 16.0
        wave_x = (
            np.sin(phase_y - cyc * 6.0 + np.sin(phase_x) * 1.3) * 0.65
            + np.sin(phase_y * 1.9 + cyc * 10.0 - phase_x * 1.6) * 0.35
        )
        wave_y = np.cos(phase_y * 1.3 - cyc * 6.0 + phase_x * 0.9) * 0.40
        sx = np.clip(sx + wave_x * 2.1 * wmask, 0.0, sw - 1.001)
        sy = np.clip(sy + wave_y * 1.1 * wmask, 0.0, sh - 1.001)

        frame = sample_frame(comp, sx, sy)
        shimmer_strength = 0.05 + 0.10 * float(ramp_up(2.5, 12.5, t))
        frame = frame + np.clip(wave_x, 0.0, 1.0)[..., None] * wmask[..., None] * shimmer_strength * 0.22

        # Editorial dark top scrim & subtle cinema edge vignette
        frame = frame * scrim

        # Whisper-soft cyclic golden bokeh motes around the illuminated architecture
        for mx0, my0, rad, opa, ph, amp_m in motes:
            mx = (mx0 + math.sin(cyc + ph) * amp_m) * W
            my = (my0 + math.cos(cyc + ph * 1.3) * amp_m * 0.7) * H
            twinkle = opa * (0.45 + 0.55 * math.sin(cyc * 2.0 + ph))
            xa, xb = max(0, int(mx - rad * 2.5)), min(W, int(mx + rad * 2.5) + 1)
            ya, yb = max(0, int(my - rad * 2.5)), min(H, int(my + rad * 2.5) + 1)
            if xb > xa and yb > ya:
                dy = np.arange(ya, yb, dtype=np.float32)[:, None] - my
                dx = np.arange(xa, xb, dtype=np.float32)[None, :] - mx
                spot = np.exp(-(dx * dx + dy * dy) / (2.0 * rad * rad)) * twinkle
                frame[ya:yb, xa:xb, 0] += spot * 1.00
                frame[ya:yb, xa:xb, 1] += spot * 0.82
                frame[ya:yb, xa:xb, 2] += spot * 0.48

        rgb = (np.clip(frame, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
        proc.stdin.write(rgb.tobytes())
        if (fi + 1) % 96 == 0:
            print(f"Encoded {fi + 1}/{TOTAL_FRAMES} frames ({time.time() - t0:.1f}s)", flush=True)

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="ignore")
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed ({rc}): {err[-600:]}")
    mb = OUT_MP4.stat().st_size / (1024 * 1024)
    print(f"BUILD_HERO_VIDEO_DONE path={OUT_MP4} size={mb:.2f}MB elapsed={time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
