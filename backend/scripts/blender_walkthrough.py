#!/usr/bin/env python3
"""Headless Blender 5.3.1 Cycles Architectural Walkthrough & .blend Exporter.

Imports an AtriArch-generated house .glb, upgrades PBR shaders and architectural
lighting (golden-hour Nishita sun + warm 2700K ceiling area lights per room),
rigs a smooth 24mm cinema camera along the room walkthrough waypoints, exports a
ready-to-open .blend file, and optionally renders a denoised Cycles MP4.

Run via:
  /opt/homebrew/bin/blender --background --factory-startup \
      --python backend/scripts/blender_walkthrough.py -- \
      --glb /path/to/house.glb --waypoints /path/to/waypoints.json \
      --out-blend /path/to/house.blend --out-mp4 /path/to/walkthrough.mp4 \
      --frames 30 --width 768 --height 480 --samples 14
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import bpy
from mathutils import Vector


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    p = argparse.ArgumentParser()
    p.add_argument("--glb", required=True)
    p.add_argument("--waypoints", required=True)
    p.add_argument("--out-blend", default="")
    p.add_argument("--out-mp4", default="")
    p.add_argument("--ffmpeg", default="")
    p.add_argument("--frames", type=int, default=30)
    p.add_argument("--width", type=int, default=768)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--samples", type=int, default=14)
    p.add_argument("--no-render", action="store_true")
    return p.parse_args(argv)


def _catmull_rom(pts: list[Vector], t: float) -> Vector:
    n = len(pts)
    if n == 0:
        return Vector((0.0, 0.0, 1.6))
    if n == 1:
        return pts[0].copy()
    t = max(0.0, min(1.0, t))
    s = t * (n - 1)
    i = min(n - 2, int(math.floor(s)))
    u = s - i
    p0 = pts[max(0, i - 1)]
    p1 = pts[i]
    p2 = pts[min(n - 1, i + 1)]
    p3 = pts[min(n - 1, i + 2)]
    u2 = u * u
    u3 = u2 * u
    return 0.5 * (
        (2.0 * p1)
        + (-p0 + p2) * u
        + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
        + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3
    )


def _to_blender_pos(plan_xyz: list[float]) -> Vector:
    """Convert AtriArch plan/walkthrough [x, h, py] -> Blender Z-up [x, py, h].

    AtriArch gltf.py exports (x, h, -py) in glTF Y-up; Blender's glTF importer
    maps glTF (gx, gy, gz) -> Blender (gx, -gz, gy) = (x, py, h).
    """
    x, h, py = float(plan_xyz[0]), float(plan_xyz[1]), float(plan_xyz[2])
    return Vector((x, py, h))


def _setup_cycles(scene: bpy.types.Scene, width: int, height: int, samples: int) -> None:
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = max(4, samples)
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.03
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    try:
        scene.cycles.denoising_use_gpu = False
    except Exception:
        pass
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transmission_bounces = 4
    scene.cycles.transparent_max_bounces = 4
    scene.cycles.sample_clamp_indirect = 8.0
    scene.render.use_persistent_data = True
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        scene.view_settings.view_transform = "Filmic"
    scene.view_settings.exposure = 0.25


def _setup_world_and_sun(scene: bpy.types.Scene, center: Vector) -> None:
    world = bpy.data.worlds.new("AtriArchSky")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.76, 0.84, 0.94, 1.0)
    bg.inputs["Strength"].default_value = 0.85
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # Warm golden-hour architectural sun
    sun_data = bpy.data.lights.new("AtriSun", type="SUN")
    sun_data.energy = 3.2
    sun_data.color = (1.0, 0.92, 0.80)
    sun_data.angle = math.radians(1.8)
    sun_obj = bpy.data.objects.new("AtriSun", sun_data)
    scene.collection.objects.link(sun_obj)
    sun_obj.location = center + Vector((14.0, -14.0, 18.0))
    direction = center - sun_obj.location
    sun_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _add_room_lights(scene: bpy.types.Scene, rooms: list[dict]) -> None:
    for i, rm in enumerate(rooms[:28]):
        pos = rm.get("light_pos")
        if not pos or len(pos) != 3:
            continue
        loc = _to_blender_pos(pos)
        area_m2 = float(rm.get("area", 14.0))
        ld = bpy.data.lights.new(f"RoomLight_{i:02d}", type="AREA")
        ld.shape = "RECTANGLE"
        ld.size = max(0.7, min(1.8, math.sqrt(max(4.0, area_m2)) * 0.32))
        ld.size_y = ld.size
        ld.energy = max(45.0, min(160.0, area_m2 * 7.5))
        ld.color = (1.0, 0.89, 0.74)  # warm 2900K architectural interior light
        lo = bpy.data.objects.new(f"RoomLight_{i:02d}", ld)
        scene.collection.objects.link(lo)
        lo.location = loc
        lo.rotation_euler = (0.0, 0.0, 0.0)


def _enhance_materials() -> None:
    for mat in bpy.data.materials:
        if not mat.use_nodes or not mat.node_tree:
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            continue
        name = mat.name.lower()
        if "glass" in name or "glaz" in name or "window" in name:
            if "Roughness" in bsdf.inputs:
                bsdf.inputs["Roughness"].default_value = 0.05
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = 0.24
        elif "wood" in name or "teak" in name or "floor" in name or "marble" in name:
            if "Roughness" in bsdf.inputs:
                cur = float(bsdf.inputs["Roughness"].default_value)
                bsdf.inputs["Roughness"].default_value = max(0.18, min(0.45, cur))


def _build_camera_rig(scene: bpy.types.Scene, waypoints: list[dict], total_frames: int) -> None:
    eye_pts = [_to_blender_pos(w["pos"]) for w in waypoints]
    look_pts = [_to_blender_pos(w["look"]) for w in waypoints]

    cam_data = bpy.data.cameras.new("WalkthroughCamera")
    cam_data.lens = 22.0
    cam_data.sensor_width = 36.0
    cam_data.clip_start = 0.08
    cam_data.clip_end = 300.0
    cam_obj = bpy.data.objects.new("WalkthroughCamera", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    scene.frame_start = 1
    scene.frame_end = max(2, total_frames)

    for f in range(1, scene.frame_end + 1):
        t = (f - 1) / max(1, scene.frame_end - 1)
        pos = _catmull_rom(eye_pts, t)
        tgt = _catmull_rom(look_pts, t)
        if (tgt - pos).length < 0.05:
            tgt = pos + Vector((0.0, 1.0, 0.0))
        cam_obj.location = pos
        cam_obj.rotation_euler = (tgt - pos).to_track_quat("-Z", "Y").to_euler()
        cam_obj.keyframe_insert(data_path="location", frame=f)
        cam_obj.keyframe_insert(data_path="rotation_euler", frame=f)


def main() -> None:
    args = _parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # Import AtriArch GLB
    bpy.ops.import_scene.gltf(filepath=str(Path(args.glb).resolve()))

    wp_payload = json.loads(Path(args.waypoints).read_text(encoding="utf-8"))
    waypoints = wp_payload.get("waypoints") or []
    rooms = wp_payload.get("rooms") or []

    # Compute scene center for sun rig
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if meshes:
        min_v = Vector((1e9, 1e9, 1e9))
        max_v = Vector((-1e9, -1e9, -1e9))
        for obj in meshes:
            for c in obj.bound_box:
                wc = obj.matrix_world @ Vector(c)
                min_v.x = min(min_v.x, wc.x)
                min_v.y = min(min_v.y, wc.y)
                min_v.z = min(min_v.z, wc.z)
                max_v.x = max(max_v.x, wc.x)
                max_v.y = max(max_v.y, wc.y)
                max_v.z = max(max_v.z, wc.z)
        center = (min_v + max_v) * 0.5
    else:
        center = Vector((6.0, 6.0, 2.0))

    if not waypoints:
        waypoints = [
            {"pos": [center.x, 1.65, center.y - 9.0], "look": [center.x, 1.5, center.y]},
            {"pos": [center.x, 1.65, center.y - 2.0], "look": [center.x, 1.5, center.y + 3.0]},
        ]

    _setup_cycles(scene, args.width, args.height, args.samples)
    _setup_world_and_sun(scene, center)
    _add_room_lights(scene, rooms)
    _enhance_materials()
    _build_camera_rig(scene, waypoints, args.frames)

    if args.out_blend:
        out_blend = Path(args.out_blend).resolve()
        out_blend.parent.mkdir(parents=True, exist_ok=True)
        try:
            bpy.ops.file.pack_all()
        except Exception:
            pass
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))
        print(f"BLEND_SAVED={out_blend}", flush=True)

    if args.no_render or not args.out_mp4:
        return

    out_mp4 = Path(args.out_mp4).resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="atri_cycles_") as tmpdir:
        total = scene.frame_end
        for f in range(1, total + 1):
            scene.frame_set(f)
            scene.render.filepath = os.path.join(tmpdir, f"frame_{f:04d}.png")
            bpy.ops.render.render(write_still=True)
            print(f"FRAME_DONE={f}/{total}", flush=True)

        ffmpeg_bin = args.ffmpeg or "ffmpeg"
        # Render smooth 24fps H.264 video from Cycles keyframes (6fps -> 24fps smooth)
        in_fps = max(4, min(10, round(total / 6.0)))
        cmd = [
            ffmpeg_bin,
            "-y",
            "-framerate",
            str(in_fps),
            "-i",
            os.path.join(tmpdir, "frame_%04d.png"),
            "-vf",
            "minterpolate=fps=24:mi_mode=blend,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "19",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {res.stderr[-600:]}")
        print(f"MP4_SAVED={out_mp4}", flush=True)


if __name__ == "__main__":
    main()
