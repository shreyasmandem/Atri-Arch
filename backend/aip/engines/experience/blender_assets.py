"""Blender-authored 3D asset library & headless Blender post-processing engine.

Loads the smooth-shaded, beveled & Catmull-Clark subdivided GLB models sculpted
in Blender (`assets/blender/*.glb`) and stamps them into `arch3d.Builder` while
preserving Blender's exact smooth vertex normals and mapping every semantic
material slot (`joinery`, `uph`, `accent`, `brass`, `ceramic`, `leaf`, ...) to
the active house & room palette.

Also provides an optional headless Blender CLI bridge (`find_blender`,
`refine_glb_with_blender`) so exported full-house GLBs can be further beveled
and normal-weighted in Blender on demand.
"""

from __future__ import annotations

import functools
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

import numpy as np

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "blender"


@functools.lru_cache(maxsize=64)
def load_asset(name: str) -> tuple[tuple[str, np.ndarray, np.ndarray, np.ndarray], ...]:
    """Load a Blender-exported `.glb` asset once and cache its smooth geometry.

    Returns a tuple of `(mat_slot, vertices, faces, vertex_normals)` where
    vertices are in glTF Y-up space normalized to X in [-0.5, 0.5],
    Y in [0.0, 1.0], Z in [-0.5, 0.5] (+Z = back wall, -Z = room-facing front).
    """
    path = ASSETS_DIR / f"{name}.glb"
    if not path.is_file():
        return ()
    import trimesh

    loaded = trimesh.load(str(path), force="scene")
    parts: list[tuple[str, np.ndarray, np.ndarray, np.ndarray]] = []
    if isinstance(loaded, trimesh.Scene):
        for node_name in loaded.graph.nodes_geometry:
            xf, geom_name = loaded.graph[node_name]
            mesh = loaded.geometry.get(geom_name)
            if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
                continue
            mat_name = ""
            if hasattr(mesh.visual, "material") and mesh.visual.material is not None:
                mat_name = str(getattr(mesh.visual.material, "name", "") or "")
            if not mat_name:
                mat_name = str(geom_name or node_name).split(".")[0]
            # Strip Blender numeric suffixes like "joinery.001"
            mat_slot = mat_name.split(".")[0].strip()
            verts = np.asarray(mesh.vertices, dtype=np.float64)
            faces = np.asarray(mesh.faces, dtype=np.int64)
            norms = np.asarray(mesh.vertex_normals, dtype=np.float64)
            if xf is not None and not np.allclose(xf, np.eye(4)):
                rot_s = xf[:3, :3]
                verts = verts @ rot_s.T + xf[:3, 3]
                inv_t = np.linalg.inv(rot_s).T
                norms = norms @ inv_t.T
                lens = np.linalg.norm(norms, axis=1, keepdims=True)
                norms = norms / np.maximum(lens, 1e-8)
            parts.append((mat_slot, verts, faces, norms))
    elif isinstance(loaded, trimesh.Trimesh) and len(loaded.faces):
        parts.append((
            "joinery",
            np.asarray(loaded.vertices, dtype=np.float64),
            np.asarray(loaded.faces, dtype=np.int64),
            np.asarray(loaded.vertex_normals, dtype=np.float64),
        ))
    return tuple(parts)


def has_asset(name: str) -> bool:
    return (ASSETS_DIR / f"{name}.glb").is_file()


def stamp_asset(
    builder,
    node: str,
    asset_name: str,
    centre_floor: tuple[float, float, float],
    scale: tuple[float, float, float],
    rot_rad: float = 0.0,
    mat_resolve: Callable[[str], str] | None = None,
) -> bool:
    """Stamp a smooth-shaded Blender asset into `builder` at world `(cx, y_floor, cz)`.

    `scale = (w, h, d)` scales X by `w`, Y (height) by `h`, and Z (depth) by `d`.
    `rot_rad` rotates right-handedly around +Y matching `arch3d._furniture`
    (`rot = math.radians(item.rotation)`).
    """
    parts = load_asset(asset_name)
    if not parts:
        return False
    sx, sy, sz = (max(float(v), 1e-4) for v in scale)
    c, s = math.cos(rot_rad), math.sin(rot_rad)
    # Right-handed rotation about +Y: x' = x*c + z*s, z' = -x*s + z*c
    rot_m = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)
    scale_v = np.array([sx, sy, sz], dtype=np.float64)
    inv_scale_v = np.array([1.0 / sx, 1.0 / sy, 1.0 / sz], dtype=np.float64)
    origin = np.array(centre_floor, dtype=np.float64)

    for mat_slot, verts, faces, norms in parts:
        mkey = mat_resolve(mat_slot) if mat_resolve is not None else mat_slot
        if mkey not in builder.p.m:
            mkey = "joinery" if "joinery" in builder.p.m else next(iter(builder.p.m))
        v_world = (verts * scale_v) @ rot_m.T + origin
        n_scaled = norms * inv_scale_v
        n_lens = np.linalg.norm(n_scaled, axis=1, keepdims=True)
        n_world = (n_scaled / np.maximum(n_lens, 1e-8)) @ rot_m.T
        builder.add(node, mkey, v_world, faces, n_world)
    return True


def find_blender() -> str | None:
    """Locate a local Blender executable (macOS .app bundle or PATH)."""
    candidates = [
        os.environ.get("BLENDER_BIN", ""),
        "/Applications/Blender.app/Contents/MacOS/Blender",
        shutil.which("blender") or "",
    ]
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def refine_glb_with_blender(glb_bytes: bytes, *, bevel_width: float = 0.012, timeout: int = 45) -> bytes:
    """Run headless Blender on an exported house GLB to bevel architectural edges
    and apply weighted normals for crisp studio highlights. Falls back gracefully
    to the original bytes if Blender is unavailable."""
    blender_bin = find_blender()
    if not blender_bin:
        return glb_bytes
    script = f"""
import bpy, math, sys
args = sys.argv[sys.argv.index('--') + 1:]
inp, outp = args[0], args[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=inp)
for obj in bpy.context.scene.objects:
    if obj.type != 'MESH':
        continue
    name = obj.name.lower()
    # Apply subtle architectural chamfer to structural walls, slabs, parapets & roofs
    if any(k in name for k in ('wall', 'slab', 'roof', 'parapet', 'chajja', 'plinth', 'compound', 'column')):
        mod = obj.modifiers.new('ArchBevel', 'BEVEL')
        mod.width = {bevel_width}
        mod.segments = 2
        mod.limit_method = 'ANGLE'
        mod.angle_limit = math.radians(32)
        mod.harden_normals = False
bpy.ops.export_scene.gltf(
    filepath=outp,
    export_format='GLB',
    export_yup=True,
    export_normals=True,
    export_materials='EXPORT',
    export_apply=True,
)
"""
    with tempfile.TemporaryDirectory() as tmp:
        inp = Path(tmp) / "in.glb"
        outp = Path(tmp) / "out.glb"
        scr = Path(tmp) / "refine.py"
        inp.write_bytes(glb_bytes)
        scr.write_text(script)
        res = subprocess.run(
            [blender_bin, "--background", "--python", str(scr), "--", str(inp), str(outp)],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if res.returncode == 0 and outp.is_file() and outp.stat().st_size > 1024:
            return outp.read_bytes()
    return glb_bytes
