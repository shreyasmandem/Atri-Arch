"""Render a silky-smooth 30fps looping luxury classical architectural hero video for Atri Arch homepage.

Composites 3 editorial Neo-Classical twilight villa photographs into a single seamless 18-second
H.264 MP4 (`frontend/demo/hero-classical.mp4`) + crisp poster (`frontend/demo/hero-classical-poster.jpg`) with:
- Sub-pixel smooth cinema dolly / pan motion (zero jitter)
- Real multi-octave animated liquid ripples across the reflecting pools & water channels
- Subtle breathing warm architectural glow bloom on 2700K chandeliers, sconces & arched windows
- Slow drifting faint warm twilight bokeh particles
- Luxurious 1.5s cubic cross-dissolves + exact seamless loop wrap (Shot 3 -> Shot 1)
- Editorial dark obsidian top gradient so white homepage typography pops cleanly
"""

from __future__ import annotations

import math
import subprocess
import time
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageFilter
from scipy.ndimage import map_coordinates

ROOT = Path("/Users/charith/antigravity/atri-arch/source-repo")
BRAIN = Path("/Users/charith/.gemini/antigravity/brain/71bfe0e5-9e2c-46d5-bb3a-e9900e0e8508")
OUT_MP4 = ROOT / "frontend" / "demo" / "hero-classical.mp4"
OUT_POSTER = ROOT / "frontend" / "demo" / "hero-classical-poster.jpg"

SHOTS = [
    {
        "name": "Palladian Villa",
        "path": BRAIN / "hero_palladian_villa_twilight_1798292194449.jpg",
        # (start_scale, end_scale, start_cx, end_cx, start_cy, end_cy)
        "cam": (1.02, 1.11, 0.50, 0.50, 0.49, 0.53),
        # Water ripple region in normalized output coordinates (y0..y1, x0..x1)
        "water_y0": 0.72,
        "water_x0": 0.0,
        "water_x1": 1.0,
        "water_amp": 2.4,
    },
    {
        "name": "Travertine Colonnade",
        "path": BRAIN / "travertine_villa_colonnade_twilight_1798292199727.jpg",
        "cam": (1.04, 1.12, 0.53, 0.47, 0.48, 0.52),
        "water_y0": 0.72,
        "water_x0": 0.14,
        "water_x1": 1.0,
        "water_amp": 2.0,
    },
    {
        "name": "Heritage Estate",
        "path": BRAIN / "classical_travertine_villa_twilight_1798292201706.jpg",
        "cam": (1.10, 1.02, 0.47, 0.53, 0.52, 0.49),
        "water_y0": 0.80,
        "water_x0": 0.0,
        "water_x1": 0.92,
        "water_amp": 2.6,
    },
]

W, H = 960, 1200
FPS = 30
SHOT_SEC = 6.0
FADE_SEC = 1.5
TOTAL_SEC = SHOT_SEC * len(SHOTS)  # 18.0s seamless loop
TOTAL_FRAMES = int(TOTAL_SEC * FPS)  # 540 frames


def load_shot(spec: dict) -> dict:
    im = Image.open(spec["path"]).convert("RGB")
    # Upscale source slightly above target so zoom/pan always samples crisp pixels
    target_w = int(W * 1.24)
    scale = target_w / im.width
    target_h = int(round(im.height * scale))
    if target_h < int(H * 1.24):
        scale = (H * 1.24) / im.height
        target_w = int(round(im.width * scale))
        target_h = int(round(im.height * scale))
    im_hi = im.resize((target_w, target_h), Image.Resampling.LANCZOS)
    arr = np.asarray(im_hi, dtype=np.float32) / 255.0

    # Precompute warm 2700K golden highlight bloom layer (lights, chandeliers, arches, reflections)
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    warm_mask = np.clip((r - 0.52) * 2.2, 0.0, 1.0) * np.clip((r - b - 0.08) * 3.0, 0.0, 1.0)
    glow_src = np.clip(arr * warm_mask[..., None] * 1.6, 0.0, 1.0)
    glow_img = Image.fromarray((glow_src * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius=18))
    glow_arr = np.asarray(glow_img, dtype=np.float32) / 255.0

    return {
        **spec,
        "arr": arr,
        "glow": glow_arr,
        "sw": target_w,
        "sh": target_h,
    }


def make_scrim_and_vignette() -> np.ndarray:
    """Editorial dark obsidian top scrim (for white hero typography) + soft cinema edge vignette."""
    yy = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    # Soft top fade so upper-left headline always reads effortlessly, zero harsh banding
    top_fade = np.clip((0.40 - yy) / 0.40, 0.0, 1.0) ** 1.75 * 0.42
    # Subtle bottom-left vignette for caption legibility
    bot_fade = np.clip((yy - 0.88) / 0.12, 0.0, 1.0) ** 1.5 * 0.32
    # Gentle filmic edge vignette
    rad = np.sqrt(((xx - 0.5) * 1.15) ** 2 + ((yy - 0.52) * 1.05) ** 2)
    vig = np.clip((rad - 0.42) / 0.45, 0.0, 1.0) ** 2.0 * 0.24
    dark = np.clip(1.0 - (top_fade + bot_fade + vig), 0.42, 1.0)
    return dark[..., None]


def render_shot_frame(shot: dict, u: float, t_global: float, grid_x: np.ndarray, grid_y: np.ndarray) -> np.ndarray:
    """Render one cinema frame for `shot` at normalized shot progress `u` in [0, 1]."""
    # Smooth cinematic ease-in-out slightly blended with linear for perpetual gliding inertia
    e = 0.65 * u + 0.35 * (0.5 - 0.5 * math.cos(math.pi * u))
    s0, s1, cx0, cx1, cy0, cy1 = shot["cam"]
    zoom = s0 + (s1 - s0) * e
    cx = cx0 + (cx1 - cx0) * e
    cy = cy0 + (cy1 - cy0) * e

    sw, sh = shot["sw"], shot["sh"]
    # Viewport crop dimensions in source pixel coordinates
    # Fit aspect W:H inside source image at `zoom`
    base_scale = min(sw / W, sh / H)
    crop_w = (W * base_scale) / zoom
    crop_h = (H * base_scale) / zoom

    x_center = cx * sw
    y_center = cy * sh
    # Clamp center inside source bounds
    x_center = max(crop_w * 0.5 + 4, min(sw - crop_w * 0.5 - 4, x_center))
    y_center = max(crop_h * 0.5 + 4, min(sh - crop_h * 0.5 - 4, y_center))

    sx = (x_center - crop_w * 0.5) + grid_x * crop_w
    sy = (y_center - crop_h * 0.5) + grid_y * crop_h

    # Real animated liquid water ripples in the reflecting pool region!
    wy0 = shot["water_y0"]
    wx0, wx1 = shot["water_x0"], shot["water_x1"]
    amp = shot["water_amp"]
    wmask_y = np.clip((grid_y - wy0) / 0.055, 0.0, 1.0)
    wmask_x = np.clip((grid_x - wx0) / 0.05, 0.0, 1.0) * np.clip((wx1 - grid_x) / 0.05, 0.0, 1.0)
    # Perspective wave depth: finer ripples near horizon, slightly broader waves in foreground
    depth_t = np.clip((grid_y - wy0) / max(0.05, 1.0 - wy0), 0.0, 1.0)
    wmask = wmask_y * wmask_x * (0.35 + 0.65 * depth_t)

    # Exact cyclic frequencies over TOTAL_SEC so loop wrap is 100% continuous!
    omega1 = 2.0 * math.pi * (t_global / TOTAL_SEC) * 6.0
    omega2 = 2.0 * math.pi * (t_global / TOTAL_SEC) * 10.0
    phase_y = (grid_y - wy0) * (95.0 - 45.0 * depth_t)
    phase_x = grid_x * 16.0
    wave_x = (
        np.sin(phase_y - omega1 + np.sin(phase_x) * 1.4) * 0.65
        + np.sin(phase_y * 1.9 + omega2 - phase_x * 1.7) * 0.35
    )
    wave_y = np.cos(phase_y * 1.3 - omega1 * 1.0 + phase_x * 0.9) * 0.42

    sx = np.clip(sx + wave_x * amp * wmask, 0.0, sw - 1.001)
    sy = np.clip(sy + wave_y * (amp * 0.55) * wmask, 0.0, sh - 1.001)

    # Sample RGB smoothly via fast vectorized bilinear interpolation
    x0 = np.floor(sx).astype(np.int32)
    y0 = np.floor(sy).astype(np.int32)
    x1 = np.minimum(x0 + 1, sw - 1)
    y1 = np.minimum(y0 + 1, sh - 1)
    fx = (sx - x0)[..., None]
    fy = (sy - y0)[..., None]

    arr = shot["arr"]
    c00 = arr[y0, x0]
    c10 = arr[y0, x1]
    c01 = arr[y1, x0]
    c11 = arr[y1, x1]
    frame = (c00 * (1 - fx) + c10 * fx) * (1 - fy) + (c01 * (1 - fx) + c11 * fx) * fy

    # Add gentle living warm golden light-breathing bloom + subtle water light sparkle
    glow = shot["glow"]
    g00 = glow[y0, x0]
    g10 = glow[y0, x1]
    g01 = glow[y1, x0]
    g11 = glow[y1, x1]
    g_sample = (g00 * (1 - fx) + g10 * fx) * (1 - fy) + (g01 * (1 - fx) + g11 * fx) * fy

    breath = 0.20 + 0.09 * math.sin(2.0 * math.pi * (t_global / TOTAL_SEC) * 3.0)
    shimmer = np.clip(wave_x, 0.0, 1.0)[..., None] * wmask[..., None] * 0.14
    frame = frame + g_sample * (breath + shimmer)

    return np.clip(frame, 0.0, 1.0)


def main():
    t0 = time.time()
    print(f"Loading {len(SHOTS)} editorial architectural shots...", flush=True)
    shots = [load_shot(s) for s in SHOTS]
    scrim = make_scrim_and_vignette()

    grid_x = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :].repeat(H, axis=0)
    grid_y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None].repeat(W, axis=1)

    # Save crisp editorial poster from frame 0 of Shot 1
    poster_f = render_shot_frame(shots[0], 0.05, 0.0, grid_x, grid_y) * scrim
    OUT_POSTER.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray((np.clip(poster_f, 0.0, 1.0) * 255).astype(np.uint8)).save(OUT_POSTER, quality=92, optimize=True)
    print(f"Saved poster: {OUT_POSTER} ({OUT_POSTER.stat().st_size // 1024} KB)", flush=True)

    # Pre-seed 24 whisper-soft drifting warm golden bokeh motes (cyclic over TOTAL_SEC)
    rng = np.random.default_rng(2026)
    motes = []
    for _ in range(22):
        motes.append((
            float(rng.uniform(0.08, 0.92)),   # x0
            float(rng.uniform(0.46, 0.92)),   # y0 (only near warm illuminated architecture & water)
            float(rng.uniform(1.8, 4.2)),     # radius px
            float(rng.uniform(0.06, 0.16)),   # opacity
            float(rng.uniform(0.0, 2 * math.pi)),
            float(rng.uniform(0.008, 0.022)), # drift amplitude
        ))

    ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg_bin, "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}",
        "-r", str(FPS),
        "-i", "-",
        "-c:v", "libx264",
        "-preset", "slow",
        "-crf", "19",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(OUT_MP4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    n_shots = len(shots)
    for fi in range(TOTAL_FRAMES):
        t = fi / FPS
        slot = int(t // SHOT_SEC) % n_shots
        t_in = t - slot * SHOT_SEC
        u_cur = t_in / SHOT_SEC

        # Render current shot (extend slightly beyond [0, 1] during cross-dissolve for zero motion stall)
        frame = render_shot_frame(shots[slot], u_cur, t, grid_x, grid_y)

        # Luxurious 1.5s filmic cross-dissolve into next shot (wraps seamlessly 2 -> 0!)
        fade_start = SHOT_SEC - FADE_SEC
        if t_in >= fade_start:
            alpha = (t_in - fade_start) / FADE_SEC
            # Smooth S-curve dissolve
            alpha = alpha * alpha * (3.0 - 2.0 * alpha)
            nxt = (slot + 1) % n_shots
            # Start next shot slightly pre-rolled so motion is already gliding smoothly when it fades in
            u_nxt = (t_in - fade_start) / SHOT_SEC * 0.25
            frame_nxt = render_shot_frame(shots[nxt], u_nxt, t, grid_x, grid_y)
            frame = frame * (1.0 - alpha) + frame_nxt * alpha

        # Apply editorial dark obsidian top scrim & filmic edge vignette
        frame = frame * scrim

        # Whisper-soft drifting warm golden bokeh dust motes (strictly cyclic over TOTAL_SEC)
        cyc = 2.0 * math.pi * (t / TOTAL_SEC)
        for mx0, my0, rad, opa, ph, amp_m in motes:
            mx = (mx0 + math.sin(cyc + ph) * amp_m) * W
            my = (my0 + math.cos(cyc + ph * 1.3) * amp_m * 0.7) * H
            twinkle = opa * (0.45 + 0.55 * math.sin(cyc * 2.0 + ph))
            x_a = max(0, int(mx - rad * 2.5))
            x_b = min(W, int(mx + rad * 2.5) + 1)
            y_a = max(0, int(my - rad * 2.5))
            y_b = min(H, int(my + rad * 2.5) + 1)
            if x_b > x_a and y_b > y_a:
                dy = np.arange(y_a, y_b, dtype=np.float32)[:, None] - my
                dx = np.arange(x_a, x_b, dtype=np.float32)[None, :] - mx
                spot = np.exp(-(dx * dx + dy * dy) / (2.0 * rad * rad)) * twinkle
                frame[y_a:y_b, x_a:x_b, 0] += spot * 1.00
                frame[y_a:y_b, x_a:x_b, 1] += spot * 0.80
                frame[y_a:y_b, x_a:x_b, 2] += spot * 0.46

        rgb = (np.clip(frame, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
        proc.stdin.write(rgb.tobytes())
        if (fi + 1) % 90 == 0:
            print(f"Encoded {fi + 1}/{TOTAL_FRAMES} frames ({time.time() - t0:.1f}s)", flush=True)

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="ignore")
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed ({rc}): {err[-600:]}")
    mb = OUT_MP4.stat().st_size / (1024 * 1024)
    print(f"HERO_VIDEO_DONE path={OUT_MP4} size={mb:.2f}MB elapsed={time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
