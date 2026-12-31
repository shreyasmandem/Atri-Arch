"""Blender 5.x headless sculpting studio for Atri Arch 3D asset library.

Run via:
    /Applications/Blender.app/Contents/MacOS/Blender --background --python \
        backend/scripts/build_blender_assets.py

Generates 26 high-detail, smooth-shaded, beveled & Catmull-Clark subdivided
architectural, landscape, and interior furniture GLB models into:
    backend/aip/engines/experience/assets/blender/<name>.glb

Coordinate convention (Blender Z-up -> glTF Y-up):
- X in [-0.5, +0.5]: width (left to right)
- Y in [-0.5, +0.5]: -Y = back wall (v=0), +Y = front facing room (v=d)
- Z in [0.0,  1.0]: height (0 = floor, 1 = top)
Material names match Atri Arch's semantic palette keys so every room theme,
custom furniture colour, and exterior finish skins the Blender meshes live.
"""

from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

OUT_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "aip", "engines", "experience", "assets", "blender")
)
os.makedirs(OUT_DIR, exist_ok=True)


# ---------------------------------------------------------------------------
# Blender scene & mesh helpers
# ---------------------------------------------------------------------------

def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if not bpy.context.scene.collection:
        col = bpy.data.collections.new("Collection")
        bpy.context.scene.collection.children.link(col)


_MAT_COLORS = {
    "joinery": (0.45, 0.30, 0.18, 1.0),
    "timber": (0.50, 0.32, 0.18, 1.0),
    "uph": (0.76, 0.72, 0.66, 1.0),
    "accent": (0.64, 0.38, 0.28, 1.0),
    "linen": (0.92, 0.90, 0.86, 1.0),
    "metal": (0.18, 0.18, 0.19, 1.0),
    "gate_steel": (0.16, 0.16, 0.17, 1.0),
    "brass": (0.78, 0.62, 0.32, 1.0),
    "ceramic": (0.94, 0.93, 0.91, 1.0),
    "counter": (0.86, 0.84, 0.80, 1.0),
    "glass": (0.70, 0.82, 0.88, 0.45),
    "screen": (0.04, 0.04, 0.05, 1.0),
    "appliance": (0.20, 0.21, 0.22, 1.0),
    "leaf": (0.22, 0.42, 0.19, 1.0),
    "leaf2": (0.30, 0.50, 0.24, 1.0),
    "trunk": (0.32, 0.22, 0.14, 1.0),
    "soil": (0.18, 0.13, 0.09, 1.0),
    "light": (1.0, 0.93, 0.78, 1.0),
    "facade_light": (1.0, 0.90, 0.72, 1.0),
    "pool_water": (0.22, 0.62, 0.74, 0.82),
}


def get_mat(name: str) -> bpy.types.Material:
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
        nt = mat.node_tree
        if nt is not None:
            bsdf = nt.nodes.get("Principled BSDF")
            if bsdf is not None:
                col = _MAT_COLORS.get(name, (0.7, 0.7, 0.7, 1.0))
                bsdf.inputs["Base Color"].default_value = col
                bsdf.inputs["Roughness"].default_value = 0.28 if name in ("brass", "metal", "ceramic", "glass") else 0.72
                if name in ("brass", "metal", "gate_steel"):
                    bsdf.inputs["Metallic"].default_value = 0.85
    return mat


def _link_obj(obj: bpy.types.Object, mat_name: str, smooth: bool = True) -> bpy.types.Object:
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(get_mat(mat_name))
    if smooth:
        for p in obj.data.polygons:
            p.use_smooth = True
    return obj


def _apply_modifiers(obj: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.convert(target="MESH")


def add_rounded_box(
    mat: str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    *,
    bevel: float = 0.025,
    segments: int = 3,
    subdiv: int = 0,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    smooth: bool = True,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new("box")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    if bevel > 0:
        max_b = min(size) * 0.44
        bw = min(bevel, max_b)
        bmesh.ops.bevel(
            bm,
            geom=list(bm.edges),
            offset=bw,
            segments=segments,
            affect="EDGES",
            clamp_overlap=True,
        )
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"box_{mat}", mesh)
    obj.location = Vector(center)
    obj.rotation_euler = Euler(rot, "XYZ")
    _link_obj(obj, mat, smooth=smooth)
    if subdiv > 0:
        mod = obj.modifiers.new("Subsurf", "SUBSURF")
        mod.levels = subdiv
        mod.render_levels = subdiv
        _apply_modifiers(obj)
        for p in obj.data.polygons:
            p.use_smooth = smooth
    return obj


def add_pillow(
    mat: str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    *,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    puff: float = 0.28,
    subdiv: int = 1,
) -> bpy.types.Object:
    """Sculpted plump subdivided pillow/cushion with pinched corners & soft crown."""
    mesh = bpy.data.meshes.new("pillow")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=1, use_grid_fill=True)
    sx, sy, sz = size
    for v in bm.verts:
        nx, ny, nz = v.co.x * 2.0, v.co.y * 2.0, v.co.z * 2.0
        r2 = min(1.0, (nx * nx + ny * ny) * 0.5)
        crown = 1.0 + puff * (1.0 - r2)
        pinch = 1.0 - 0.16 * (abs(nx) * abs(ny))
        v.co.x *= sx * (0.95 + 0.05 * (1.0 - abs(nz)))
        v.co.y *= sy * (0.95 + 0.05 * (1.0 - abs(nz)))
        v.co.z *= sz * crown * pinch
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"pillow_{mat}", mesh)
    obj.location = Vector(center)
    obj.rotation_euler = Euler(rot, "XYZ")
    _link_obj(obj, mat, smooth=True)
    eff_sub = min(subdiv, 1)
    if eff_sub > 0:
        mod = obj.modifiers.new("Subsurf", "SUBSURF")
        mod.levels = eff_sub
        mod.render_levels = eff_sub
        _apply_modifiers(obj)
        for p in obj.data.polygons:
            p.use_smooth = True
    return obj


def add_cylinder(
    mat: str,
    base: tuple[float, float, float],
    r_bottom: float,
    r_top: float,
    height: float,
    *,
    segs: int = 20,
    bevel: float = 0.0,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    smooth: bool = True,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new("cyl")
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segs,
        radius1=r_bottom,
        radius2=r_top,
        depth=height,
    )
    bmesh.ops.translate(bm, vec=Vector((0, 0, height / 2)), verts=bm.verts)
    if bevel > 0:
        cap_edges = [e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-4]
        bmesh.ops.bevel(bm, geom=cap_edges, offset=bevel, segments=2, affect="EDGES", clamp_overlap=True)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"cyl_{mat}", mesh)
    obj.location = Vector(base)
    obj.rotation_euler = Euler(rot, "XYZ")
    _link_obj(obj, mat, smooth=smooth)
    return obj


def add_lathe(
    mat: str,
    profile: list[tuple[float, float]],
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    *,
    segs: int = 24,
    cap_bottom: bool = True,
    cap_top: bool = True,
    scale_xy: tuple[float, float] = (1.0, 1.0),
) -> bpy.types.Object:
    """Revolve a 2D (radius, z) profile smoothly around Z (vases, lamps, tubs, bowls)."""
    mesh = bpy.data.meshes.new("lathe")
    bm = bmesh.new()
    rings = []
    sx, sy = scale_xy
    for rad, z in profile:
        ring = []
        for i in range(segs):
            a = 2.0 * math.pi * i / segs
            ring.append(bm.verts.new((math.cos(a) * rad * sx, math.sin(a) * rad * sy, z)))
        rings.append(ring)
    for r0, r1 in zip(rings, rings[1:]):
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    if cap_bottom and profile[0][0] > 1e-4:
        bm.faces.new(list(reversed(rings[0])))
    if cap_top and profile[-1][0] > 1e-4:
        bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"lathe_{mat}", mesh)
    obj.location = Vector(center)
    _link_obj(obj, mat, smooth=True)
    return obj


def add_tube(
    mat: str,
    points: list[tuple[float, float, float]],
    radii: float | list[float],
    *,
    segs: int = 12,
    cap: bool = True,
) -> bpy.types.Object:
    """Sweep a circular cross-section along any 3D curve (arc lamps, faucets, trunks, branches)."""
    mesh = bpy.data.meshes.new("tube")
    bm = bmesh.new()
    pts = [Vector(p) for p in points]
    r_list = [radii] * len(pts) if isinstance(radii, (int, float)) else list(radii)
    rings = []
    prev_n = None
    for idx, (pt, rad) in enumerate(zip(pts, r_list)):
        if idx == 0:
            tan = (pts[1] - pts[0]).normalized()
        elif idx == len(pts) - 1:
            tan = (pts[-1] - pts[-2]).normalized()
        else:
            tan = (pts[idx + 1] - pts[idx - 1]).normalized()
        if tan.length < 1e-6:
            tan = Vector((0, 0, 1))
        if prev_n is None:
            ref = Vector((1, 0, 0)) if abs(tan.x) < 0.85 else Vector((0, 1, 0))
            n = tan.cross(ref).normalized()
        else:
            n = (prev_n - tan * prev_n.dot(tan))
            n = n.normalized() if n.length > 1e-6 else tan.cross(Vector((0, 0, 1))).normalized()
        b = tan.cross(n).normalized()
        prev_n = n
        ring = []
        for i in range(segs):
            a = 2.0 * math.pi * i / segs
            offset = (n * math.cos(a) + b * math.sin(a)) * rad
            ring.append(bm.verts.new(pt + offset))
        rings.append(ring)
    for r0, r1 in zip(rings, rings[1:]):
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    if cap:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"tube_{mat}", mesh)
    _link_obj(obj, mat, smooth=True)
    return obj


def add_organic_foliage(
    mat: str,
    center: tuple[float, float, float],
    radii: tuple[float, float, float],
    *,
    seed: float = 1.0,
    subdiv: int = 2,
    bump: float = 0.22,
) -> bpy.types.Object:
    """Billowing, organically displaced subdivided foliage canopy (zero icosphere facets!)."""
    mesh = bpy.data.meshes.new("foliage")
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=1.0)
    rx, ry, rz = radii
    for v in bm.verts:
        p = v.co
        # Smooth multi-frequency botanical lobe displacement
        n1 = math.sin(p.x * 3.7 + seed * 1.9) * math.cos(p.y * 3.5 - seed * 1.3) * math.sin(p.z * 3.9 + seed)
        n2 = math.sin((p.x + p.y) * 6.2 + seed * 2.7) * math.cos((p.y - p.z) * 5.8 - seed * 0.7) * 0.45
        d = 1.0 + bump * (n1 + n2)
        # Softly flatten bottom of crown slightly like natural sun-seeking canopies
        z_flat = 0.85 if p.z < -0.25 else 1.0
        v.co = Vector((p.x * rx * d, p.y * ry * d, p.z * rz * d * z_flat))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"foliage_{mat}", mesh)
    obj.location = Vector(center)
    _link_obj(obj, mat, smooth=True)
    return obj


def add_leaf_blade(
    mat: str,
    origin: tuple[float, float, float],
    length: float,
    width: float,
    *,
    yaw: float = 0.0,
    pitch: float = 0.35,
    droop: float = 0.32,
    segs: int = 7,
) -> bpy.types.Object:
    """Gracefully arched, V-creased botanical leaf or palm frond."""
    mesh = bpy.data.meshes.new("leaf")
    bm = bmesh.new()
    rows = []
    for i in range(segs + 1):
        t = i / segs
        w = width * math.sin(t * math.pi) ** 0.72 * (1.0 - 0.15 * t)
        y = t * length
        z = math.sin(t * math.pi * 0.78) * length * pitch - (t ** 2.2) * length * droop
        v_l = bm.verts.new((-w / 2, y, z + w * 0.08))
        v_c = bm.verts.new((0.0, y, z - w * 0.04))
        v_r = bm.verts.new((w / 2, y, z + w * 0.08))
        rows.append((v_l, v_c, v_r))
    for r0, r1 in zip(rows, rows[1:]):
        bm.faces.new((r0[0], r0[1], r1[1], r1[0]))
        bm.faces.new((r0[1], r0[2], r1[2], r1[1]))
    # Solidify slightly by duplicating backface? Actually glTF doubleSided or thin solidify works great!
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(f"leaf_{mat}", mesh)
    obj.location = Vector(origin)
    obj.rotation_euler = Euler((0.0, 0.0, yaw), "XYZ")
    _link_obj(obj, mat, smooth=True)
    mod = obj.modifiers.new("Solid", "SOLIDIFY")
    mod.thickness = max(0.006, width * 0.04)
    _apply_modifiers(obj)
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


def export_asset(name: str, *, normalize: bool = True, normalize_xy: bool = True) -> None:
    """Normalize scene objects cleanly and export glTF 2.0 binary (.glb) with smooth normals."""
    bpy.context.view_layer.update()
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not objs:
        return
    # Compute combined world bounding box across actual transformed vertices
    mn = Vector((1e9, 1e9, 1e9))
    mx = Vector((-1e9, -1e9, -1e9))
    for o in objs:
        mw = o.matrix_world
        for v in o.data.vertices:
            wc = mw @ v.co
            mn.x = min(mn.x, wc.x)
            mn.y = min(mn.y, wc.y)
            mn.z = min(mn.z, wc.z)
            mx.x = max(mx.x, wc.x)
            mx.y = max(mx.y, wc.y)
            mx.z = max(mx.z, wc.z)

    if normalize:
        sx = max(mx.x - mn.x, 1e-4)
        sy = max(mx.y - mn.y, 1e-4)
        sz = max(mx.z - mn.z, 1e-4)
        cx = (mn.x + mx.x) / 2.0
        cy = (mn.y + mx.y) / 2.0
        scale_vec = Vector((1.0 / sx, 1.0 / sy, 1.0 / sz)) if normalize_xy else Vector((1.0 / max(sx, sy), 1.0 / max(sx, sy), 1.0 / sz))
        for o in objs:
            mesh = o.data
            mw = o.matrix_world.copy()
            for v in mesh.vertices:
                p = mw @ v.co
                v.co = Vector((
                    (p.x - cx) * scale_vec.x,
                    (p.y - cy) * scale_vec.y,
                    (p.z - mn.z) * scale_vec.z,
                ))
            o.matrix_world = Matrix.Identity(4)
            mesh.update()
        bpy.context.view_layer.update()

    # Merge objects sharing the same material so each GLB has minimal draw calls
    by_mat: dict[str, list[bpy.types.Object]] = {}
    for o in objs:
        mname = o.data.materials[0].name if o.data.materials else "joinery"
        by_mat.setdefault(mname, []).append(o)
    for mname, group in by_mat.items():
        bpy.ops.object.select_all(action="DESELECT")
        for o in group:
            o.select_set(True)
        bpy.context.view_layer.objects.active = group[0]
        if len(group) > 1:
            bpy.ops.object.join()
        group[0].name = mname

    path = os.path.join(OUT_DIR, f"{name}.glb")
    bpy.ops.export_scene.gltf(
        filepath=path,
        export_format="GLB",
        export_yup=True,
        export_normals=True,
        export_materials="EXPORT",
        export_texcoords=False,
    )
    tri_cnt = sum(len(o.data.polygons) for o in bpy.context.scene.objects if o.type == "MESH")
    sz_kb = os.path.getsize(path) / 1024.0
    print(f"  [BLENDER] {name:24s} -> {tri_cnt:4d} polys, {sz_kb:5.1f} KB")


# ---------------------------------------------------------------------------
# 1-7: EXTERIOR & LANDSCAPE ASSETS
# ---------------------------------------------------------------------------

def build_tree_tropical() -> None:
    clear_scene()
    # Gently curved tapered trunk + 3 structural limbs
    trunk_pts = [(0.0, 0.0, 0.0), (0.02, -0.01, 0.20), (-0.01, 0.02, 0.42), (0.0, 0.0, 0.60)]
    add_tube("trunk", trunk_pts, [0.065, 0.048, 0.036, 0.022], segs=10)
    branches = [
        [(0.0, 0.0, 0.42), (0.14, 0.08, 0.56), (0.24, 0.14, 0.66)],
        [(0.0, 0.0, 0.46), (-0.16, 0.10, 0.58), (-0.25, 0.16, 0.68)],
        [(0.0, 0.0, 0.44), (0.04, -0.16, 0.58), (0.06, -0.24, 0.68)],
    ]
    for br in branches:
        add_tube("trunk", br, [0.024, 0.016, 0.008], segs=7)
    # Lush overlapping sculpted foliage clouds (7 organic displaced domes)
    clusters = [
        ("leaf",  (0.0, 0.0, 0.78),   (0.34, 0.34, 0.24), 1.1),
        ("leaf2", (0.22, 0.14, 0.69), (0.26, 0.24, 0.19), 2.3),
        ("leaf",  (-0.23, 0.15, 0.70),(0.27, 0.25, 0.19), 3.7),
        ("leaf2", (0.05, -0.22, 0.69),(0.26, 0.25, 0.18), 4.9),
        ("leaf",  (-0.14, -0.16, 0.75),(0.22, 0.22, 0.17), 6.2),
        ("leaf2", (0.16, -0.08, 0.84), (0.21, 0.20, 0.16), 7.5),
        ("leaf",  (-0.04, 0.06, 0.90), (0.20, 0.20, 0.14), 8.8),
    ]
    for mat, c, r, sd in clusters:
        add_organic_foliage(mat, c, r, seed=sd, subdiv=2, bump=0.22)
    export_asset("tree_tropical", normalize=True, normalize_xy=False)


def build_tree_palm() -> None:
    clear_scene()
    # Graceful slightly arched tropical avenue palm trunk + crownshaft
    pts = [
        (0.0, 0.0, 0.0),
        (0.02, 0.01, 0.18),
        (0.05, 0.02, 0.38),
        (0.07, 0.02, 0.58),
        (0.06, 0.01, 0.76),
        (0.05, 0.0, 0.86),
    ]
    add_tube("trunk", pts, [0.070, 0.052, 0.044, 0.038, 0.034, 0.038], segs=10)
    # Green crownshaft
    add_cylinder("leaf", (0.05, 0.0, 0.82), 0.040, 0.032, 0.10, segs=10)
    # 11 sculpted arching palm fronds in two natural tiers
    for k in range(11):
        ang = k * (2.0 * math.pi / 11.0) + (0.14 if k % 2 else 0.0)
        upper = k % 2 == 0
        add_leaf_blade(
            "leaf" if upper else "leaf2",
            (0.05, 0.0, 0.89 if upper else 0.85),
            length=0.46 if upper else 0.42,
            width=0.14 if upper else 0.13,
            yaw=ang,
            pitch=0.52 if upper else 0.24,
            droop=0.48 if upper else 0.44,
            segs=7,
        )
    export_asset("tree_palm", normalize=True, normalize_xy=False)


def build_shrub_organic() -> None:
    clear_scene()
    add_organic_foliage("leaf", (0.0, 0.0, 0.48), (0.42, 0.42, 0.36), seed=2.1, subdiv=2, bump=0.24)
    add_organic_foliage("leaf2", (0.20, 0.12, 0.44), (0.30, 0.28, 0.26), seed=5.4, subdiv=2, bump=0.22)
    add_organic_foliage("leaf2", (-0.18, -0.14, 0.42), (0.28, 0.30, 0.25), seed=8.3, subdiv=2, bump=0.22)
    export_asset("shrub_organic", normalize=True, normalize_xy=False)


def build_hedge_unit() -> None:
    """Manicured, softly rounded organic architectural hedge block (tiles cleanly along walls)."""
    clear_scene()
    mesh = bpy.data.meshes.new("hedge")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((1.0, 0.55, 0.90)), verts=bm.verts)
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=0.10, segments=2, affect="EDGES", clamp_overlap=True)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=2, use_grid_fill=True)
    for v in bm.verts:
        # Organic botanical ripple on top and side faces, clean alignment at ends (|x| near 0.5)
        end_fade = max(0.0, 1.0 - max(0.0, abs(v.co.x) - 0.36) / 0.14)
        ripple = (
            math.sin(v.co.x * 16.0 + v.co.y * 11.0) * math.cos(v.co.z * 14.0) * 0.022
            + math.sin(v.co.x * 29.0 - v.co.z * 21.0) * 0.012
        )
        v.co.y += ripple * end_fade * (1.0 if v.co.y >= 0 else -1.0)
        if v.co.z > 0:
            v.co.z += ripple * 1.1
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("hedge_leaf", mesh)
    _link_obj(obj, "leaf", smooth=True)
    # Subtle lighter upper foliage tufts for visual depth
    for ux in (-0.30, 0.0, 0.30):
        add_organic_foliage("leaf2", (ux, 0.0, 0.38), (0.18, 0.19, 0.12), seed=ux * 10 + 3.0, subdiv=1, bump=0.20)
    export_asset("hedge_unit", normalize=True, normalize_xy=True)


def build_sun_lounger() -> None:
    """Luxury poolside teak & linen architectural sun lounger with contoured backrest."""
    clear_scene()
    # Teak side rails & tapered legs
    for sx in (-0.31, 0.31):
        add_rounded_box("timber", (sx, 0.0, 0.22), (0.06, 1.85, 0.07), bevel=0.015, segments=2)
        for sy in (-0.75, 0.10, 0.78):
            add_cylinder("timber", (sx, sy, 0.0), 0.022, 0.030, 0.21, segs=10)
    # Horizontal teak deck slats
    for i in range(9):
        sy = -0.78 + i * 0.195
        add_rounded_box("timber", (0.0, sy, 0.23), (0.62, 0.14, 0.025), bevel=0.008, segments=2)
    # Contoured linen cushion (flat lower section + reclined backrest)
    add_pillow("linen", (0.0, 0.32, 0.30), (0.64, 1.18, 0.10), puff=0.22, subdiv=1)
    add_pillow("linen", (0.0, -0.56, 0.49), (0.64, 0.72, 0.10), rot=(math.radians(32), 0.0, 0.0), puff=0.22, subdiv=1)
    # Rolled accent headrest bolster
    add_cylinder("accent", (-0.25, -0.78, 0.68), 0.065, 0.065, 0.50, segs=14, rot=(0.0, math.pi / 2, 0.0))
    export_asset("sun_lounger", normalize=True, normalize_xy=True)


def build_bollard_modern() -> None:
    clear_scene()
    add_cylinder("gate_steel", (0.0, 0.0, 0.0), 0.12, 0.10, 0.05, segs=16, bevel=0.008)
    add_cylinder("gate_steel", (0.0, 0.0, 0.05), 0.085, 0.085, 0.42, segs=16)
    add_cylinder("facade_light", (0.0, 0.0, 0.47), 0.078, 0.078, 0.16, segs=16)
    add_lathe("gate_steel", [(0.09, 0.63), (0.09, 0.67), (0.07, 0.69), (0.0, 0.695)], segs=16)
    export_asset("bollard_modern", normalize=True, normalize_xy=False)


def build_streetlamp_arch() -> None:
    clear_scene()
    # Sleek architectural curved pole + aerodynamic LED luminaire head
    add_cylinder("gate_steel", (0.0, 0.0, 0.0), 0.11, 0.075, 0.22, segs=12, bevel=0.01)
    pts = [
        (0.0, 0.0, 0.20),
        (0.0, 0.0, 2.85),
        (0.0, 0.05, 3.30),
        (0.0, 0.22, 3.55),
        (0.0, 0.52, 3.62),
        (0.0, 0.78, 3.60),
    ]
    add_tube("gate_steel", pts, [0.065, 0.042, 0.038, 0.034, 0.030, 0.026], segs=10)
    add_rounded_box("gate_steel", (0.0, 0.88, 3.59), (0.24, 0.44, 0.06), bevel=0.02, segments=2)
    add_rounded_box("facade_light", (0.0, 0.88, 3.555), (0.18, 0.34, 0.025), bevel=0.008, segments=2)
    export_asset("streetlamp_arch", normalize=True, normalize_xy=False)


# ---------------------------------------------------------------------------
# 8-26: LUXURY INTERIOR FURNITURE & FIXTURE ASSETS
# ---------------------------------------------------------------------------

def build_sofa_modern() -> None:
    clear_scene()
    # Tapered brass-tipped legs + beveled walnut timber plinth
    for sx in (-0.98, 0.98):
        for sy in (-0.36, 0.36):
            add_cylinder("metal", (sx, sy, 0.0), 0.018, 0.028, 0.12, segs=10)
            add_cylinder("brass", (sx, sy, 0.0), 0.019, 0.021, 0.04, segs=10)
    add_rounded_box("joinery", (0.0, 0.0, 0.15), (2.18, 0.86, 0.07), bevel=0.018, segments=2)
    # Sculpted curved upholstered back frame + beveled side armrests
    add_rounded_box("uph", (0.0, -0.34, 0.47), (2.16, 0.18, 0.58), bevel=0.055, segments=3)
    for sx in (-0.99, 0.99):
        add_rounded_box("uph", (sx, 0.04, 0.41), (0.18, 0.78, 0.46), bevel=0.055, segments=3)
    # 3 plump Catmull-Clark subdivided seat cushions & 3 slightly reclined back cushions
    for k in range(3):
        ux = -0.60 + k * 0.60
        add_pillow("uph", (ux, 0.09, 0.30), (0.58, 0.70, 0.21), puff=0.26, subdiv=2)
        add_pillow("uph", (ux, -0.20, 0.57), (0.57, 0.19, 0.39), rot=(math.radians(-11), 0.0, 0.0), puff=0.28, subdiv=2)
    # Two tilted sculpted accent throw pillows
    add_pillow("accent", (-0.74, -0.04, 0.50), (0.36, 0.14, 0.34), rot=(math.radians(-16), math.radians(14), math.radians(22)), puff=0.35, subdiv=2)
    add_pillow("accent", (0.74, -0.04, 0.50), (0.36, 0.14, 0.34), rot=(math.radians(-16), math.radians(-14), math.radians(-22)), puff=0.35, subdiv=2)
    export_asset("sofa_modern")


def build_sofa_sectional() -> None:
    clear_scene()
    # Plinth & tapered legs for main body + right-hand chaise wing
    for sx, sy in [(-1.22, -0.66), (1.22, -0.66), (-1.22, 0.05), (0.32, 0.05), (0.32, 0.72), (1.22, 0.72)]:
        add_cylinder("metal", (sx, sy, 0.0), 0.018, 0.028, 0.11, segs=10)
    add_rounded_box("joinery", (0.0, -0.32, 0.14), (2.60, 0.88, 0.07), bevel=0.018, segments=2)
    add_rounded_box("joinery", (0.80, 0.42, 0.14), (0.98, 0.74, 0.07), bevel=0.018, segments=2)
    # Upholstered outer back & arms
    add_rounded_box("uph", (0.0, -0.68, 0.46), (2.58, 0.18, 0.58), bevel=0.055, segments=3)
    add_rounded_box("uph", (-1.21, -0.28, 0.40), (0.18, 0.80, 0.46), bevel=0.055, segments=3)
    add_rounded_box("uph", (1.21, 0.04, 0.40), (0.18, 1.44, 0.46), bevel=0.055, segments=3)
    # 2 standard seat cushions + 1 deep chaise cushion
    for ux in (-0.75, -0.02):
        add_pillow("uph", (ux, -0.22, 0.29), (0.71, 0.70, 0.21), puff=0.25, subdiv=2)
        add_pillow("uph", (ux, -0.52, 0.56), (0.69, 0.19, 0.39), rot=(math.radians(-11), 0.0, 0.0), puff=0.28, subdiv=2)
    add_pillow("uph", (0.76, 0.08, 0.29), (0.78, 1.38, 0.21), puff=0.22, subdiv=2)
    add_pillow("uph", (0.76, -0.52, 0.56), (0.76, 0.19, 0.39), rot=(math.radians(-11), 0.0, 0.0), puff=0.28, subdiv=2)
    # 3 styled accent pillows
    add_pillow("accent", (-0.94, -0.36, 0.49), (0.36, 0.14, 0.34), rot=(math.radians(-15), math.radians(14), math.radians(24)), puff=0.34, subdiv=2)
    add_pillow("accent", (0.95, -0.36, 0.49), (0.36, 0.14, 0.34), rot=(math.radians(-15), math.radians(-14), math.radians(-24)), puff=0.34, subdiv=2)
    add_pillow("accent", (0.14, -0.38, 0.48), (0.34, 0.13, 0.30), rot=(math.radians(-14), 0.0, math.radians(-8)), puff=0.34, subdiv=2)
    export_asset("sofa_sectional")


def build_armchair_lounge() -> None:
    clear_scene()
    # Splayed tapered timber legs
    leg_specs = [
        ((-0.30, -0.28, 0.0), (-0.25, -0.22, 0.26)),
        ((0.30, -0.28, 0.0), (0.25, -0.22, 0.26)),
        ((-0.30, 0.28, 0.0), (-0.25, 0.22, 0.26)),
        ((0.30, 0.28, 0.0), (0.25, 0.22, 0.26)),
    ]
    for p0, p1 in leg_specs:
        add_tube("joinery", [p0, p1], [0.017, 0.028], segs=10)
    # Sculpted curved wrap-around upholstered bucket shell
    add_rounded_box("uph", (0.0, 0.0, 0.28), (0.74, 0.72, 0.10), bevel=0.04, segments=3)
    add_pillow("uph", (0.0, 0.05, 0.37), (0.58, 0.58, 0.16), puff=0.28, subdiv=2)
    add_pillow("uph", (0.0, -0.26, 0.62), (0.64, 0.15, 0.52), rot=(math.radians(-14), 0.0, 0.0), puff=0.22, subdiv=2)
    for sx in (-0.33, 0.33):
        add_rounded_box("uph", (sx, 0.0, 0.47), (0.12, 0.64, 0.34), bevel=0.048, segments=3)
    add_pillow("accent", (0.0, -0.14, 0.50), (0.40, 0.12, 0.24), rot=(math.radians(-14), 0.0, 0.0), puff=0.32, subdiv=2)
    export_asset("armchair_lounge")


def build_bed_luxury() -> None:
    clear_scene()
    # Floating recessed shadow base + beveled walnut platform bed frame
    add_rounded_box("metal", (0.0, 0.06, 0.07), (1.68, 1.92, 0.14), bevel=0.015, segments=2)
    add_rounded_box("joinery", (0.0, 0.04, 0.22), (1.92, 2.12, 0.18), bevel=0.032, segments=3)
    # Architectural winged headboard with soft vertical upholstered channel panels + brass trim
    add_rounded_box("joinery", (0.0, -1.01, 0.62), (2.18, 0.09, 1.24), bevel=0.025, segments=2)
    for k in range(5):
        ux = -0.80 + k * 0.40
        add_pillow("uph", (ux, -0.94, 0.76), (0.37, 0.09, 0.76), puff=0.25, subdiv=1)
    add_rounded_box("brass", (0.0, -0.96, 1.22), (2.16, 0.028, 0.028), bevel=0.006, segments=2)
    # Plush rounded mattress
    add_rounded_box("linen", (0.0, 0.05, 0.43), (1.80, 1.98, 0.24), bevel=0.055, segments=3)
    # Draped folded duvet with organic soft surface ripples
    mesh = bpy.data.meshes.new("duvet")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((1.88, 1.40, 0.22)), verts=bm.verts)
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=0.06, segments=2, affect="EDGES", clamp_overlap=True)
    bmesh.ops.subdivide_edges(bm, edges=list(bm.edges), cuts=3, use_grid_fill=True)
    for v in bm.verts:
        if v.co.z > 0:
            v.co.z += 0.018 * math.sin(v.co.x * 6.0 + v.co.y * 3.5) + 0.012 * math.cos(v.co.y * 8.0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    duv = bpy.data.objects.new("duvet_linen", mesh)
    duv.location = Vector((0.0, 0.34, 0.47))
    _link_obj(duv, "linen", smooth=True)
    # Tailored accent foot runner draped gently over the end of the bed
    add_rounded_box("accent", (0.0, 0.74, 0.49), (1.92, 0.48, 0.24), bevel=0.045, segments=3)
    # 2 plump sleeping pillows + 2 tilted decorative accent cushions
    for sx in (-0.44, 0.44):
        add_pillow("ceramic", (sx, -0.72, 0.64), (0.72, 0.36, 0.16), rot=(math.radians(16), 0.0, 0.0), puff=0.35, subdiv=2)
        add_pillow("accent", (sx * 0.92, -0.52, 0.65), (0.48, 0.18, 0.30), rot=(math.radians(24), 0.0, math.radians(sx * -10)), puff=0.36, subdiv=2)
    export_asset("bed_luxury")


def build_coffee_table_arch() -> None:
    clear_scene()
    # Sculpted twin fluted drum pedestals + bullnose rounded travertine/marble slab
    for sx in (-0.34, 0.34):
        add_cylinder("joinery", (sx, 0.0, 0.0), 0.16, 0.16, 0.34, segs=18, bevel=0.012)
        add_cylinder("brass", (sx, 0.0, 0.0), 0.168, 0.168, 0.025, segs=18)
    add_rounded_box("counter", (0.0, 0.0, 0.37), (1.24, 0.72, 0.06), bevel=0.028, segments=3)
    # Sculpted brass tray + lathed ceramic vase + art book stack
    add_lathe("brass", [(0.0, 0.40), (0.16, 0.40), (0.17, 0.422), (0.155, 0.422), (0.145, 0.408), (0.0, 0.408)], (-0.22, 0.02, 0.0), segs=20)
    add_lathe("ceramic", [(0.04, 0.408), (0.072, 0.46), (0.068, 0.52), (0.036, 0.58), (0.042, 0.60)], (-0.22, 0.02, 0.0), segs=18)
    add_rounded_box("accent", (0.24, -0.02, 0.42), (0.28, 0.21, 0.038), bevel=0.008, segments=2, rot=(0.0, 0.0, 0.14))
    add_rounded_box("linen", (0.23, -0.01, 0.454), (0.24, 0.18, 0.030), bevel=0.006, segments=2, rot=(0.0, 0.0, -0.06))
    export_asset("coffee_table_arch")


def build_dining_chair() -> None:
    clear_scene()
    # Sculpted mid-century curved bentwood dining chair with tapered legs & plush seat pad
    for sx, sy, tx, ty in [
        (-0.21, -0.20, -0.18, -0.17),
        (0.21, -0.20, 0.18, -0.17),
        (-0.21, 0.20, -0.18, 0.17),
        (0.21, 0.20, 0.18, 0.17),
    ]:
        add_tube("joinery", [(sx, sy, 0.0), (tx, ty, 0.44)], [0.014, 0.022], segs=8)
    # Rear upright posts sweeping up into a curved enveloping backrest
    for sx in (-0.18, 0.18):
        add_tube("joinery", [(sx, -0.17, 0.43), (sx * 1.06, -0.21, 0.64), (sx * 1.12, -0.22, 0.78)], [0.020, 0.019, 0.017], segs=8)
    # Curved crescent backrest bar (C-curve around -Y)
    back_pts = []
    for i in range(11):
        a = math.radians(-165 + i * 15)  # wraps around rear (-Y) from left arm to right arm
        back_pts.append((math.cos(a) * 0.24, -0.01 + math.sin(a) * 0.23, 0.76 - abs(math.cos(a)) * 0.08))
    add_tube("joinery", back_pts, 0.034, segs=10)
    # Softly contoured upholstered seat cushion
    add_pillow("uph", (0.0, 0.01, 0.46), (0.44, 0.44, 0.075), puff=0.24, subdiv=2)
    export_asset("dining_chair")


def build_dining_table() -> None:
    clear_scene()
    # Sculpted bevel-edge marble/wood slab on twin fluted architectural pedestal columns + ceramic bowl
    add_rounded_box("counter", (0.0, 0.0, 0.73), (1.85, 0.96, 0.055), bevel=0.024, segments=3)
    add_rounded_box("brass", (0.0, 0.0, 0.695), (1.72, 0.84, 0.018), bevel=0.005, segments=2)
    for sx in (-0.54, 0.54):
        add_lathe("joinery", [(0.24, 0.0), (0.20, 0.08), (0.14, 0.36), (0.17, 0.69)], (sx, 0.0, 0.0), segs=18, scale_xy=(0.75, 1.35))
        add_lathe("brass", [(0.25, 0.0), (0.25, 0.025), (0.23, 0.03)], (sx, 0.0, 0.0), segs=18, scale_xy=(0.75, 1.35))
    # Centerpiece sculpted ceramic fruit bowl + botanical foliage
    add_lathe("ceramic", [(0.07, 0.758), (0.16, 0.81), (0.17, 0.86), (0.15, 0.86), (0.12, 0.80), (0.0, 0.78)], (0.0, 0.0, 0.0), segs=18)
    add_organic_foliage("leaf", (0.0, 0.0, 0.89), (0.14, 0.14, 0.09), seed=3.4, subdiv=1, bump=0.25)
    export_asset("dining_table")


def build_dining_round() -> None:
    clear_scene()
    add_lathe("counter", [(0.0, 0.705), (0.62, 0.705), (0.64, 0.725), (0.64, 0.745), (0.62, 0.76), (0.0, 0.76)], segs=28)
    add_lathe("joinery", [(0.30, 0.02), (0.24, 0.10), (0.14, 0.38), (0.20, 0.705)], segs=22)
    add_cylinder("brass", (0.0, 0.0, 0.0), 0.32, 0.31, 0.025, segs=22)
    add_lathe("ceramic", [(0.05, 0.76), (0.13, 0.82), (0.11, 0.90), (0.07, 0.93)], segs=16)
    export_asset("dining_round")


def build_tv_console() -> None:
    clear_scene()
    # Vertical architectural feature panel with rounded fluted slats
    add_rounded_box("accent", (0.0, -0.22, 1.05), (2.26, 0.035, 1.88), bevel=0.01, segments=2)
    for k in range(13):
        ux = -1.04 + k * (2.08 / 12.0)
        add_cylinder("joinery", (ux, -0.195, 0.14), 0.020, 0.020, 1.82, segs=8)
    # Floating rounded-corner media credenza + stone top + warm LED under-wash
    add_rounded_box("light", (0.0, -0.12, 0.19), (1.92, 0.05, 0.025), bevel=0.008, segments=2)
    add_rounded_box("joinery", (0.0, -0.02, 0.36), (2.10, 0.42, 0.32), bevel=0.035, segments=3)
    add_rounded_box("counter", (0.0, -0.02, 0.535), (2.14, 0.44, 0.034), bevel=0.014, segments=2)
    for ux in (-0.64, 0.0, 0.64):
        add_rounded_box("brass", (ux, 0.192, 0.46), (0.44, 0.016, 0.016), bevel=0.004, segments=2)
    # Sculpted curved soundbar + slim frameless OLED + decorative lathed vase
    add_rounded_box("appliance", (0.0, -0.04, 0.585), (1.06, 0.09, 0.068), bevel=0.028, segments=3)
    add_rounded_box("metal", (0.0, -0.155, 1.24), (1.58, 0.030, 0.90), bevel=0.012, segments=2)
    add_rounded_box("screen", (0.0, -0.138, 1.24), (1.53, 0.018, 0.85), bevel=0.004, segments=2)
    add_lathe("ceramic", [(0.04, 0.552), (0.075, 0.62), (0.065, 0.72), (0.038, 0.78), (0.044, 0.80)], (0.82, 0.0, 0.0), segs=16)
    export_asset("tv_console")


def build_console_sideboard() -> None:
    clear_scene()
    for sx in (-0.66, 0.66):
        for sy in (-0.16, 0.16):
            add_cylinder("metal", (sx, sy, 0.0), 0.014, 0.020, 0.24, segs=10)
            add_cylinder("brass", (sx, sy, 0.0), 0.015, 0.016, 0.05, segs=10)
    add_rounded_box("joinery", (0.0, 0.0, 0.52), (1.50, 0.42, 0.56), bevel=0.036, segments=3)
    add_rounded_box("counter", (0.0, 0.0, 0.815), (1.54, 0.44, 0.035), bevel=0.014, segments=2)
    for ux in (-0.42, 0.42):
        add_cylinder("brass", (ux, 0.215, 0.54), 0.018, 0.018, 0.022, segs=12, rot=(math.pi / 2, 0.0, 0.0))
    # Sculpted mushroom dome table lamp + decorative ceramic vessel
    add_lathe("ceramic", [(0.07, 0.832), (0.055, 0.92), (0.04, 1.02)], (-0.46, 0.0, 0.0), segs=16)
    add_lathe("light", [(0.15, 1.01), (0.145, 1.09), (0.11, 1.15), (0.04, 1.18), (0.0, 1.185)], (-0.46, 0.0, 0.0), segs=18)
    add_lathe("accent", [(0.06, 0.832), (0.13, 0.88), (0.12, 0.91), (0.0, 0.86)], (0.38, 0.02, 0.0), segs=16)
    export_asset("console_sideboard")


def build_nightstand_modern() -> None:
    clear_scene()
    for sx in (-0.21, 0.21):
        for sy in (-0.17, 0.17):
            add_cylinder("metal", (sx, sy, 0.0), 0.012, 0.018, 0.14, segs=10)
    add_rounded_box("joinery", (0.0, 0.0, 0.34), (0.54, 0.44, 0.40), bevel=0.035, segments=3)
    add_rounded_box("brass", (0.0, 0.222, 0.44), (0.18, 0.014, 0.014), bevel=0.004, segments=2)
    add_rounded_box("brass", (0.0, 0.222, 0.26), (0.18, 0.014, 0.014), bevel=0.004, segments=2)
    # Sculpted ceramic table lamp with tapered linen shade
    add_lathe("ceramic", [(0.05, 0.54), (0.088, 0.60), (0.082, 0.68), (0.032, 0.74)], (0.0, -0.02, 0.0), segs=16)
    add_cylinder("brass", (0.0, -0.02, 0.73), 0.014, 0.014, 0.05, segs=10)
    add_lathe("light", [(0.145, 0.76), (0.115, 0.98)], (0.0, -0.02, 0.0), segs=18, cap_bottom=False, cap_top=True)
    export_asset("nightstand_modern")


def build_study_desk() -> None:
    clear_scene()
    # Sculpted tapered A-frame metal legs + rounded-edge walnut desk top + drawer unit
    for sx in (-0.64, 0.64):
        add_tube("metal", [(sx, -0.28, 0.0), (sx, -0.18, 0.72)], [0.016, 0.022], segs=8)
        add_tube("metal", [(sx, 0.28, 0.0), (sx, 0.18, 0.72)], [0.016, 0.022], segs=8)
        add_tube("metal", [(sx, -0.22, 0.18), (sx, 0.22, 0.18)], [0.012, 0.012], segs=8)
    add_rounded_box("joinery", (0.0, 0.0, 0.74), (1.44, 0.68, 0.048), bevel=0.018, segments=3)
    add_rounded_box("joinery", (-0.42, 0.0, 0.64), (0.44, 0.54, 0.16), bevel=0.018, segments=2)
    add_rounded_box("brass", (-0.42, 0.272, 0.64), (0.16, 0.012, 0.012), bevel=0.003, segments=2)
    # Curved-neck ultrawide monitor + brass desk lamp + notebooks
    add_rounded_box("metal", (0.04, -0.16, 0.775), (0.20, 0.14, 0.018), bevel=0.006, segments=2)
    add_tube("metal", [(0.04, -0.18, 0.78), (0.04, -0.20, 0.96)], [0.020, 0.018], segs=8)
    add_rounded_box("screen", (0.04, -0.14, 1.00), (0.64, 0.024, 0.36), bevel=0.008, segments=2)
    # Articulated brass desk lamp
    add_cylinder("brass", (-0.52, -0.16, 0.764), 0.075, 0.065, 0.025, segs=14)
    add_tube("brass", [(-0.52, -0.16, 0.78), (-0.56, -0.18, 1.04), (-0.44, -0.10, 1.14)], [0.010, 0.010, 0.010], segs=8)
    add_lathe("light", [(0.095, 1.06), (0.07, 1.13), (0.02, 1.155)], (-0.42, -0.09, 0.0), segs=16)
    add_rounded_box("accent", (0.48, -0.06, 0.79), (0.22, 0.16, 0.042), bevel=0.008, segments=2, rot=(0.0, 0.0, -0.15))
    export_asset("study_desk")


def build_bathtub_freestanding() -> None:
    clear_scene()
    # Silky-smooth sculpted organic oval freestanding soaking tub (hollow interior + smooth rolled rim!)
    prof = [
        (0.32, 0.0),
        (0.38, 0.14),
        (0.45, 0.36),
        (0.49, 0.56),
        (0.485, 0.60),
        (0.445, 0.60),
        (0.42, 0.52),
        (0.37, 0.24),
        (0.30, 0.08),
        (0.0, 0.075),
    ]
    add_lathe("ceramic", prof, (0.0, 0.0, 0.0), segs=32, cap_bottom=True, cap_top=False, scale_xy=(1.75, 0.90))
    # Shimmering pool water disc inside the tub
    add_lathe("pool_water", [(0.0, 0.46), (0.41, 0.46), (0.41, 0.48), (0.0, 0.48)], (0.0, 0.0, 0.0), segs=28, scale_xy=(1.72, 0.87))
    # Floor-mounted graceful gooseneck brass tub mixer
    add_cylinder("brass", (0.76, -0.34, 0.0), 0.055, 0.045, 0.03, segs=14)
    add_tube(
        "brass",
        [(0.76, -0.34, 0.02), (0.76, -0.34, 0.76), (0.74, -0.30, 0.86), (0.64, -0.20, 0.88), (0.58, -0.14, 0.78)],
        [0.020, 0.018, 0.017, 0.016, 0.015],
        segs=10,
    )
    export_asset("bathtub_freestanding")


def build_toilet_modern() -> None:
    clear_scene()
    # Sculpted rimless porcelain WC: clean concealed cistern wall box + brass dual-flush plate + smooth egg bowl
    add_rounded_box("ceramic", (0.0, -0.28, 0.44), (0.42, 0.14, 0.88), bevel=0.025, segments=2)
    add_rounded_box("brass", (0.0, -0.205, 0.70), (0.22, 0.016, 0.13), bevel=0.005, segments=2)
    # Sculpted porcelain pedestal + ovoid bowl
    add_lathe("ceramic", [(0.11, 0.0), (0.12, 0.14), (0.19, 0.28), (0.20, 0.40), (0.18, 0.42), (0.0, 0.36)], (0.0, 0.06, 0.0), segs=24, scale_xy=(0.95, 1.32))
    # Soft curved toilet seat & closed lid
    add_lathe("linen", [(0.0, 0.415), (0.185, 0.415), (0.19, 0.44), (0.17, 0.455), (0.0, 0.458)], (0.0, 0.07, 0.0), segs=24, scale_xy=(0.94, 1.28))
    export_asset("toilet_modern")


def build_vanity_basin() -> None:
    clear_scene()
    # Floating fluted timber vanity + beveled marble slab + lathed porcelain vessel bowl + gooseneck brass tap + pill backlit mirror
    add_rounded_box("joinery", (0.0, -0.02, 0.56), (0.94, 0.46, 0.44), bevel=0.028, segments=3)
    for k in range(9):
        ux = -0.38 + k * 0.095
        add_cylinder("joinery", (ux, 0.21, 0.38), 0.018, 0.018, 0.36, segs=8)
    add_rounded_box("counter", (0.0, -0.01, 0.80), (0.98, 0.49, 0.044), bevel=0.016, segments=2)
    # Sculpted ceramic vessel sink bowl
    add_lathe(
        "ceramic",
        [(0.12, 0.822), (0.20, 0.88), (0.22, 0.96), (0.205, 0.965), (0.185, 0.89), (0.11, 0.84), (0.0, 0.838)],
        (0.0, 0.03, 0.0),
        segs=24,
        scale_xy=(1.22, 0.95),
    )
    # Curved gooseneck brass mixer tap
    add_tube(
        "brass",
        [(0.0, -0.17, 0.822), (0.0, -0.17, 1.03), (0.0, -0.14, 1.11), (0.0, -0.04, 1.12), (0.0, -0.01, 1.05)],
        [0.016, 0.014, 0.013, 0.012, 0.011],
        segs=10,
    )
    # Backlit rounded pill-shape architectural mirror
    add_rounded_box("light", (0.0, -0.235, 1.50), (0.74, 0.022, 0.84), bevel=0.22, segments=4)
    add_rounded_box("brass", (0.0, -0.222, 1.50), (0.70, 0.024, 0.80), bevel=0.20, segments=4)
    add_rounded_box("glass", (0.0, -0.208, 1.50), (0.65, 0.016, 0.75), bevel=0.18, segments=4)
    export_asset("vanity_basin")


def build_plant_fiddle() -> None:
    clear_scene()
    # Brass tripod stand + ribbed ceramic planter + branching stem + 14 sculpted broad undulating fiddle-leaf blades!
    for k in range(3):
        a = k * 2.0 * math.pi / 3.0
        add_tube("brass", [(math.cos(a) * 0.17, math.sin(a) * 0.17, 0.0), (math.cos(a) * 0.15, math.sin(a) * 0.15, 0.24)], 0.010, segs=8)
    add_lathe("ceramic", [(0.11, 0.06), (0.175, 0.14), (0.185, 0.36), (0.165, 0.38), (0.155, 0.34)], (0.0, 0.0, 0.0), segs=20)
    add_cylinder("soil", (0.0, 0.0, 0.33), 0.155, 0.155, 0.025, segs=16)
    # Organic curved branching trunk
    add_tube("trunk", [(0.0, 0.0, 0.34), (0.02, -0.01, 0.65), (-0.01, 0.02, 1.02)], [0.022, 0.016, 0.010], segs=8)
    add_tube("trunk", [(0.01, 0.0, 0.62), (0.12, 0.08, 0.86)], [0.014, 0.008], segs=7)
    add_tube("trunk", [(0.0, 0.01, 0.74), (-0.11, -0.07, 0.96)], [0.013, 0.008], segs=7)
    # 14 sculptural arching fiddle-leaf blades arranged spirally up the branches
    leaf_specs = [
        ((0.02, 0.0, 0.56), 0.28, 0.18, 0.4, 0.30, 0.26),
        ((0.01, -0.01, 0.64), 0.30, 0.19, 2.5, 0.34, 0.28),
        ((0.0, 0.01, 0.72), 0.31, 0.20, 4.6, 0.38, 0.26),
        ((0.10, 0.06, 0.80), 0.27, 0.17, 1.1, 0.35, 0.24),
        ((0.12, 0.08, 0.86), 0.26, 0.17, 5.4, 0.44, 0.20),
        ((-0.09, -0.06, 0.88), 0.28, 0.18, 3.2, 0.38, 0.24),
        ((-0.11, -0.07, 0.96), 0.26, 0.16, 1.9, 0.48, 0.18),
        ((-0.01, 0.02, 0.92), 0.27, 0.18, 0.1, 0.45, 0.22),
        ((0.0, 0.01, 0.98), 0.26, 0.17, 2.2, 0.52, 0.18),
        ((-0.01, 0.02, 1.02), 0.24, 0.16, 4.1, 0.58, 0.15),
        ((0.06, 0.04, 0.74), 0.25, 0.16, 5.9, 0.28, 0.28),
        ((-0.06, 0.05, 0.82), 0.26, 0.17, 2.9, 0.36, 0.24),
    ]
    for idx, (orig, ln, wd, yaw, pitch, droop) in enumerate(leaf_specs):
        add_leaf_blade("leaf" if idx % 2 == 0 else "leaf2", orig, ln, wd, yaw=yaw, pitch=pitch, droop=droop, segs=5)
    export_asset("plant_fiddle", normalize=True, normalize_xy=False)


def build_pendant_chandelier() -> None:
    clear_scene()
    # Sculpted modern brass Sputnik / multi-globe opal glass chandelier (hanging from Z=1.0 down to Z=0.0)
    add_cylinder("brass", (0.0, 0.0, 0.95), 0.10, 0.12, 0.05, segs=16)
    add_cylinder("brass", (0.0, 0.0, 0.28), 0.014, 0.014, 0.68, segs=10)
    add_lathe("brass", [(0.0, 0.24), (0.045, 0.27), (0.045, 0.31), (0.0, 0.33)], segs=14)
    for k in range(6):
        a = k * (2.0 * math.pi / 6.0)
        z_arm = 0.26 + (k % 2) * 0.07
        r_arm = 0.42
        add_tube(
            "brass",
            [(0.0, 0.0, 0.29), (math.cos(a) * r_arm * 0.6, math.sin(a) * r_arm * 0.6, z_arm - 0.04), (math.cos(a) * r_arm, math.sin(a) * r_arm, z_arm)],
            0.009,
            segs=8,
        )
        # Silky-smooth opal glass light sphere
        add_organic_foliage("light", (math.cos(a) * r_arm, math.sin(a) * r_arm, z_arm + 0.05), (0.085, 0.085, 0.085), seed=k, subdiv=2, bump=0.0)
    export_asset("pendant_chandelier", normalize=True, normalize_xy=False)


def build_floor_lamp_arc() -> None:
    clear_scene()
    # Cylindrical travertine/marble plinth + graceful sweeping parabolic brushed brass arc + dome shade
    add_cylinder("counter", (0.0, -0.22, 0.0), 0.18, 0.175, 0.14, segs=20, bevel=0.015)
    pts = [
        (0.0, -0.22, 0.13),
        (0.0, -0.22, 1.15),
        (0.0, -0.14, 1.56),
        (0.0, 0.05, 1.82),
        (0.0, 0.30, 1.90),
        (0.0, 0.46, 1.82),
    ]
    add_tube("brass", pts, [0.016, 0.014, 0.013, 0.012, 0.011, 0.010], segs=10)
    # Sculpted hemisphere dome shade (brass outer dome + warm luminous inner diffuser)
    add_lathe("brass", [(0.19, 1.66), (0.18, 1.74), (0.13, 1.81), (0.04, 1.84), (0.0, 1.845)], (0.0, 0.46, 0.0), segs=22)
    add_organic_foliage("light", (0.0, 0.46, 1.67), (0.14, 0.14, 0.08), seed=1.0, subdiv=2, bump=0.0)
    export_asset("floor_lamp_arc", normalize=True, normalize_xy=False)


def build_mandir_arch() -> None:
    clear_scene()
    # Architectural carved home puja mandir with stepped shikhara canopy, backlit sanctum & brass bell
    add_rounded_box("joinery", (0.0, 0.0, 0.36), (0.92, 0.48, 0.72), bevel=0.025, segments=2)
    add_rounded_box("brass", (0.0, 0.242, 0.56), (0.28, 0.016, 0.016), bevel=0.004, segments=2)
    add_rounded_box("counter", (0.0, 0.0, 0.74), (0.98, 0.54, 0.045), bevel=0.014, segments=2)
    # Backlit lotus-glow sanctum panel + slender fluted side pillars
    add_rounded_box("light", (0.0, -0.20, 1.24), (0.74, 0.03, 0.92), bevel=0.01, segments=2)
    for sx in (-0.40, 0.40):
        add_cylinder("joinery", (sx, 0.18, 0.76), 0.036, 0.030, 0.94, segs=12)
        add_cylinder("brass", (sx, 0.18, 0.76), 0.042, 0.042, 0.035, segs=12)
        add_cylinder("brass", (sx, 0.18, 1.66), 0.042, 0.042, 0.035, segs=12)
    # Stepped carved cornice & shikhara crest + hanging brass bell + diya
    add_rounded_box("joinery", (0.0, 0.0, 1.74), (1.02, 0.56, 0.08), bevel=0.02, segments=2)
    add_rounded_box("joinery", (0.0, 0.0, 1.83), (0.76, 0.44, 0.09), bevel=0.022, segments=2)
    add_lathe("brass", [(0.08, 1.875), (0.11, 1.94), (0.04, 2.02), (0.012, 2.08)], (0.0, 0.0, 0.0), segs=16)
    add_cylinder("brass", (0.0, 0.08, 1.54), 0.005, 0.005, 0.18, segs=8)
    add_lathe("brass", [(0.05, 1.48), (0.04, 1.52), (0.022, 1.55)], (0.0, 0.08, 0.0), segs=14)
    add_lathe("brass", [(0.06, 0.765), (0.08, 0.80), (0.02, 0.82)], (0.0, 0.12, 0.0), segs=14)
    export_asset("mandir_arch")


def build_fridge_modern() -> None:
    clear_scene()
    add_rounded_box("appliance", (0.0, -0.02, 0.92), (0.86, 0.70, 1.84), bevel=0.026, segments=3)
    # French-door upper split + lower freezer drawer seams & recessed brushed-metal handles
    add_rounded_box("metal", (-0.04, 0.34, 1.24), (0.022, 0.032, 0.64), bevel=0.006, segments=2)
    add_rounded_box("metal", (0.04, 0.34, 1.24), (0.022, 0.032, 0.64), bevel=0.006, segments=2)
    add_rounded_box("metal", (0.0, 0.34, 0.52), (0.58, 0.030, 0.022), bevel=0.006, segments=2)
    export_asset("fridge_modern")


def build_bar_stool() -> None:
    clear_scene()
    for k in range(4):
        a = k * math.pi / 2 + math.pi / 4
        add_tube("metal", [(math.cos(a) * 0.21, math.sin(a) * 0.21, 0.0), (math.cos(a) * 0.16, math.sin(a) * 0.16, 0.66)], [0.012, 0.015], segs=8)
    # Footrest ring
    ring_pts = [(math.cos(i * 2 * math.pi / 16) * 0.19, math.sin(i * 2 * math.pi / 16) * 0.19, 0.24) for i in range(17)]
    add_tube("brass", ring_pts, 0.009, segs=8, cap=False)
    add_pillow("uph", (0.0, 0.0, 0.70), (0.38, 0.38, 0.085), puff=0.25, subdiv=1)
    add_pillow("uph", (0.0, -0.17, 0.84), (0.36, 0.08, 0.22), rot=(math.radians(-10), 0.0, 0.0), puff=0.20, subdiv=1)
    export_asset("bar_stool")


def build_task_chair() -> None:
    clear_scene()
    # 5-star swivel base + pneumatic cylinder + sculpted ergonomic seat & curved mesh/upholstered backrest + armrests
    for k in range(5):
        a = k * (2.0 * math.pi / 5.0)
        add_tube("metal", [(0.0, 0.0, 0.10), (math.cos(a) * 0.28, math.sin(a) * 0.28, 0.045)], [0.018, 0.012], segs=8)
        add_cylinder("metal", (math.cos(a) * 0.28, math.sin(a) * 0.28, 0.0), 0.022, 0.022, 0.045, segs=8)
    add_cylinder("metal", (0.0, 0.0, 0.10), 0.028, 0.024, 0.34, segs=12)
    add_pillow("uph", (0.0, 0.02, 0.47), (0.48, 0.46, 0.085), puff=0.24, subdiv=1)
    add_tube("metal", [(0.0, -0.12, 0.44), (0.0, -0.24, 0.50), (0.0, -0.25, 0.76)], [0.020, 0.018, 0.015], segs=8)
    add_pillow("uph", (0.0, -0.22, 0.76), (0.46, 0.075, 0.48), rot=(math.radians(-8), 0.0, 0.0), puff=0.20, subdiv=1)
    for sx in (-0.25, 0.25):
        add_tube("metal", [(sx * 0.86, 0.0, 0.45), (sx, 0.0, 0.62), (sx, 0.08, 0.63)], [0.013, 0.013, 0.015], segs=8)
    export_asset("task_chair")


def build_faucet_gooseneck() -> None:
    clear_scene()
    add_cylinder("brass", (0.0, 0.0, 0.0), 0.032, 0.026, 0.03, segs=14)
    add_tube(
        "brass",
        [(0.0, 0.0, 0.02), (0.0, 0.0, 0.24), (0.0, 0.03, 0.33), (0.0, 0.13, 0.35), (0.0, 0.19, 0.27)],
        [0.015, 0.013, 0.012, 0.011, 0.010],
        segs=10,
    )
    add_tube("brass", [(0.022, 0.0, 0.07), (0.085, 0.03, 0.09)], [0.008, 0.007], segs=8)
    export_asset("faucet_gooseneck", normalize=True, normalize_xy=False)


def build_courtyard_tree() -> None:
    """Sculpted multi-stem indoor courtyard tree in an architectural stone & pebble planter."""
    clear_scene()
    # Low stone architectural planter border + river-pebble soil bed
    add_rounded_box("stone", (0.0, 0.0, 0.09), (0.92, 0.92, 0.18), bevel=0.02, segments=2)
    add_rounded_box("soil", (0.0, 0.0, 0.16), (0.80, 0.80, 0.04), bevel=0.01, segments=1)
    # 3 graceful curved multi-stems rising toward double-height atrium light
    stems = [
        [(0.0, 0.0, 0.16), (-0.04, 0.03, 0.42), (-0.09, 0.07, 0.70), (-0.12, 0.10, 0.86)],
        [(0.04, -0.02, 0.16), (0.09, -0.05, 0.45), (0.14, -0.04, 0.72), (0.16, -0.02, 0.88)],
        [(-0.03, -0.05, 0.16), (-0.01, -0.09, 0.44), (0.02, -0.11, 0.68), (0.04, -0.12, 0.82)],
    ]
    for st in stems:
        add_tube("trunk", st, [0.034, 0.024, 0.016, 0.010], segs=8)
    # Airy layered indoor ficus/olive foliage clouds + lower planter fern cluster
    for mat, c, r, sd in [
        ("leaf",  (-0.12, 0.10, 0.87), (0.24, 0.22, 0.17), 1.4),
        ("leaf2", (0.16, -0.02, 0.89), (0.25, 0.23, 0.18), 2.7),
        ("leaf",  (0.03, -0.10, 0.82), (0.22, 0.22, 0.16), 4.1),
        ("leaf2", (0.02, 0.04, 0.94),  (0.20, 0.19, 0.14), 5.6),
        ("leaf",  (-0.18, -0.14, 0.27),(0.16, 0.16, 0.11), 7.2),
        ("leaf2", (0.20, 0.14, 0.26),  (0.15, 0.15, 0.10), 8.4),
    ]:
        add_organic_foliage(mat, c, r, seed=sd, subdiv=2, bump=0.22)
    export_asset("courtyard_tree", normalize=True, normalize_xy=False)


def build_pendant_woven() -> None:
    """Warm architectural woven-rattan dome pendant lamp with brass stem & glowing bulb."""
    clear_scene()
    add_cylinder("brass", (0.0, 0.0, 0.95), 0.06, 0.06, 0.04, segs=14)
    add_cylinder("brass", (0.0, 0.0, 0.34), 0.009, 0.009, 0.62, segs=8)
    add_lathe("timber", [(0.05, 0.36), (0.16, 0.32), (0.26, 0.22), (0.29, 0.08), (0.26, 0.02)], segs=22)
    add_organic_foliage("facade_light", (0.0, 0.0, 0.14), (0.07, 0.07, 0.08), seed=1.0, subdiv=2, bump=0.0)
    export_asset("pendant_woven", normalize=True, normalize_xy=False)


def build_wall_art_frame() -> None:
    """Oak-framed architectural botanical artwork."""
    clear_scene()
    add_rounded_box("timber", (0.0, 0.0, 0.50), (0.96, 0.05, 0.96), bevel=0.01, segments=2)
    add_rounded_box("linen", (0.0, -0.022, 0.50), (0.86, 0.018, 0.86), bevel=0.004, segments=1)
    add_rounded_box("accent", (0.0, -0.032, 0.50), (0.64, 0.008, 0.64), bevel=0.003, segments=1)
    export_asset("wall_art_frame", normalize=True, normalize_xy=True)


def build_timber_louver_screen() -> None:
    """Vertical teak louver privacy screen (for balconies & stair voids)."""
    clear_scene()
    add_rounded_box("timber", (0.0, 0.0, 0.02), (1.0, 0.07, 0.04), bevel=0.008, segments=1)
    add_rounded_box("timber", (0.0, 0.0, 0.98), (1.0, 0.07, 0.04), bevel=0.008, segments=1)
    for i in range(9):
        sx = -0.44 + i * 0.11
        add_rounded_box("timber", (sx, 0.0, 0.50), (0.038, 0.065, 0.92), bevel=0.006, segments=1)
    export_asset("timber_louver_screen", normalize=True, normalize_xy=True)


def build_wardrobe_luxe() -> None:
    """Full-height bespoke architectural wardrobe with shadow-gap doors & long brass pulls."""
    clear_scene()
    # Recessed dark metal toe-kick plinth + beveled carcass + crown cap
    add_rounded_box("metal", (0.0, -0.02, 0.038), (1.74, 0.52, 0.076), bevel=0.008, segments=2)
    add_rounded_box("joinery", (0.0, -0.025, 1.08), (1.80, 0.55, 2.02), bevel=0.014, segments=2)
    add_rounded_box("joinery", (0.0, 0.0, 2.11), (1.82, 0.60, 0.042), bevel=0.010, segments=2)
    # 3 crisp beveled full-height door leaves with thin dark shadow reveals + slim brass handles
    for k in range(3):
        ux = -0.59 + k * 0.59
        add_rounded_box("joinery", (ux, 0.275, 1.08), (0.574, 0.034, 1.98), bevel=0.009, segments=2)
        # Subtle recessed architectural frame groove
        add_rounded_box("timber", (ux, 0.289, 1.08), (0.49, 0.008, 1.84), bevel=0.004, segments=1)
        pull_x = ux + (0.22 if k != 1 else -0.22)
        add_rounded_box("brass", (pull_x, 0.305, 1.02), (0.018, 0.026, 0.56), bevel=0.006, segments=2)
        for z_pin in (0.80, 1.24):
            add_cylinder("brass", (pull_x, 0.292, z_pin), 0.007, 0.007, 0.018, segs=8, rot=(math.pi / 2, 0.0, 0.0))
    export_asset("wardrobe_luxe")


def build_wardrobe_glass() -> None:
    """Luxury bronze-framed smoked-glass boutique wardrobe with backlit shelves & hanging rail."""
    clear_scene()
    add_rounded_box("metal", (0.0, -0.02, 0.038), (1.76, 0.54, 0.076), bevel=0.008, segments=2)
    # Back, sides & top carcass in dark warm timber
    add_rounded_box("joinery", (0.0, -0.27, 1.08), (1.80, 0.04, 2.02), bevel=0.008, segments=1)
    for sx in (-0.88, 0.88):
        add_rounded_box("joinery", (sx, -0.01, 1.08), (0.04, 0.56, 2.02), bevel=0.008, segments=1)
    add_rounded_box("joinery", (0.0, 0.0, 2.10), (1.82, 0.60, 0.048), bevel=0.010, segments=2)
    add_rounded_box("joinery", (0.0, -0.02, 1.08), (0.032, 0.52, 1.98), bevel=0.006, segments=1)
    # Right bay: illuminated shelving + neatly folded linen stacks
    for sh_z in (0.48, 0.86, 1.24, 1.62):
        add_rounded_box("joinery", (0.44, -0.03, sh_z), (0.84, 0.48, 0.030), bevel=0.006, segments=2)
        add_rounded_box("light", (0.44, -0.21, sh_z - 0.020), (0.76, 0.022, 0.012), bevel=0.003, segments=1)
        if sh_z < 1.50:
            add_pillow("linen", (0.26, -0.02, sh_z + 0.065), (0.28, 0.30, 0.09), puff=0.14, subdiv=1)
            add_pillow("uph", (0.62, -0.02, sh_z + 0.055), (0.26, 0.28, 0.075), puff=0.14, subdiv=1)
    # Left bay: brass hanging rail + sleek lower drawers
    add_rounded_box("joinery", (-0.44, -0.03, 0.34), (0.84, 0.48, 0.50), bevel=0.008, segments=2)
    add_rounded_box("brass", (-0.44, 0.215, 0.48), (0.24, 0.016, 0.016), bevel=0.004, segments=2)
    add_rounded_box("brass", (-0.44, 0.215, 0.24), (0.24, 0.016, 0.016), bevel=0.004, segments=2)
    add_cylinder("brass", (-0.84, -0.02, 1.72), 0.014, 0.014, 0.80, segs=12, rot=(0.0, math.pi / 2, 0.0))
    add_rounded_box("light", (-0.84, -0.20, 1.15), (0.018, 0.018, 1.68), bevel=0.003, segments=1)
    add_rounded_box("light", (0.84, -0.20, 1.15), (0.018, 0.018, 1.68), bevel=0.003, segments=1)
    # Smoked glass double doors with slender dark-metal perimeter mullions & long brass pulls
    for sx in (-0.445, 0.445):
        add_rounded_box("glass", (sx, 0.272, 1.08), (0.84, 0.014, 1.92), bevel=0.003, segments=1)
        add_rounded_box("metal", (sx - 0.425, 0.275, 1.08), (0.026, 0.028, 1.98), bevel=0.004, segments=1)
        add_rounded_box("metal", (sx + 0.425, 0.275, 1.08), (0.026, 0.028, 1.98), bevel=0.004, segments=1)
        add_rounded_box("metal", (sx, 0.275, 0.10), (0.87, 0.028, 0.026), bevel=0.004, segments=1)
        add_rounded_box("metal", (sx, 0.275, 2.06), (0.87, 0.028, 0.026), bevel=0.004, segments=1)
    for px in (-0.06, 0.06):
        add_rounded_box("brass", (px, 0.302, 1.05), (0.016, 0.024, 0.54), bevel=0.005, segments=2)
    export_asset("wardrobe_glass")


def build_bookshelf_arch() -> None:
    """Architectural timber & brass open display bookcase with books & sculpted ceramic vessels."""
    clear_scene()
    # Slender metal side ladders + beveled timber shelves + warm back spine
    add_rounded_box("joinery", (0.0, -0.155, 0.98), (1.16, 0.022, 1.92), bevel=0.006, segments=1)
    for sx in (-0.58, 0.58):
        for sy in (-0.14, 0.14):
            add_cylinder("metal", (sx, sy, 0.0), 0.015, 0.015, 1.98, segs=10)
    shelf_zs = [0.10, 0.48, 0.86, 1.24, 1.62, 1.96]
    for idx, sz in enumerate(shelf_zs):
        add_rounded_box("joinery", (0.0, 0.0, sz), (1.20, 0.34, 0.032), bevel=0.008, segments=2)
        if idx < len(shelf_zs) - 1:
            # Styled architectural books & lathe-turned ceramics alternating across tiers
            bx_base = -0.34 if idx % 2 == 0 else 0.18
            for bi, (bw, bh, bm) in enumerate([(0.042, 0.24, "accent"), (0.036, 0.21, "linen"), (0.048, 0.26, "uph"), (0.034, 0.19, "timber")]):
                add_rounded_box(bm, (bx_base + bi * 0.046, 0.01, sz + 0.016 + bh / 2), (bw, 0.20, bh), bevel=0.005, segments=1)
            vx = 0.26 if idx % 2 == 0 else -0.28
            add_lathe(
                "ceramic" if idx % 2 == 0 else "brass",
                [(0.045, sz + 0.016), (0.075, sz + 0.09), (0.068, sz + 0.17), (0.032, sz + 0.22), (0.038, sz + 0.25)],
                (vx, 0.02, 0.0),
                segs=16,
            )
    export_asset("bookshelf_arch")


def build_dresser_mirror() -> None:
    """Floating walnut vanity dresser with brass legs, beveled drawers & backlit pill mirror."""
    clear_scene()
    # Tapered brass legs + floating beveled console body + dual drawer fronts + pulls
    for sx in (-0.46, 0.46):
        for sy in (-0.17, 0.17):
            add_tube("brass", [(sx * 1.04, sy * 1.04, 0.0), (sx, sy, 0.56)], [0.012, 0.016], segs=10)
    add_rounded_box("joinery", (0.0, 0.0, 0.67), (1.06, 0.44, 0.22), bevel=0.016, segments=2)
    add_rounded_box("counter", (0.0, 0.0, 0.79), (1.08, 0.46, 0.028), bevel=0.009, segments=2)
    for sx in (-0.255, 0.255):
        add_rounded_box("joinery", (sx, 0.222, 0.67), (0.48, 0.022, 0.175), bevel=0.007, segments=2)
        add_rounded_box("brass", (sx, 0.240, 0.67), (0.14, 0.018, 0.016), bevel=0.004, segments=2)
    # Styled tray & ceramic bottle on counter
    add_rounded_box("brass", (0.28, 0.02, 0.812), (0.24, 0.16, 0.014), bevel=0.004, segments=2)
    add_lathe("ceramic", [(0.032, 0.818), (0.048, 0.87), (0.038, 0.94), (0.018, 0.98)], (-0.30, -0.02, 0.0), segs=14)
    # Backlit brushed-brass rounded pill mirror mounted above vanity
    add_rounded_box("light", (0.0, -0.215, 1.38), (0.74, 0.018, 0.88), bevel=0.22, segments=4)
    add_rounded_box("brass", (0.0, -0.200, 1.38), (0.70, 0.024, 0.84), bevel=0.20, segments=4)
    add_rounded_box("glass", (0.0, -0.186, 1.38), (0.65, 0.014, 0.79), bevel=0.18, segments=4)
    export_asset("dresser_mirror")


def build_shower_enclosure() -> None:
    """Spa walk-in glass shower enclosure with stone curb, brass rain-shower column & lit niche."""
    clear_scene()
    # Honed stone shower tray + recessed linear brass drain
    add_rounded_box("counter", (0.0, 0.0, 0.032), (0.94, 0.94, 0.064), bevel=0.012, segments=2)
    add_rounded_box("brass", (0.0, -0.34, 0.065), (0.66, 0.06, 0.008), bevel=0.002, segments=1)
    # Frameless tempered-glass front screen + dark anodized top rail & wall channels + brass pull
    add_rounded_box("glass", (0.0, 0.44, 1.09), (0.90, 0.016, 2.04), bevel=0.003, segments=1)
    add_rounded_box("metal", (0.0, 0.44, 2.11), (0.94, 0.032, 0.032), bevel=0.006, segments=2)
    for sx in (-0.455, 0.455):
        add_rounded_box("metal", (sx, 0.44, 1.09), (0.024, 0.028, 2.06), bevel=0.004, segments=1)
    add_tube("metal", [(0.0, -0.45, 2.11), (0.0, 0.44, 2.11)], 0.011, segs=10)
    add_rounded_box("brass", (0.30, 0.465, 1.04), (0.018, 0.044, 0.34), bevel=0.005, segments=2)
    # Thermostatic brass rainfall shower riser column + slim disc showerhead + mixer dials
    add_rounded_box("brass", (0.0, -0.42, 1.06), (0.24, 0.055, 0.055), bevel=0.014, segments=2)
    add_tube(
        "brass",
        [(0.0, -0.42, 1.08), (0.0, -0.42, 2.02), (0.0, -0.36, 2.08), (0.0, -0.14, 2.08), (0.0, -0.14, 2.03)],
        [0.014, 0.014, 0.013, 0.013, 0.013],
        segs=10,
    )
    add_cylinder("brass", (0.0, -0.14, 2.01), 0.14, 0.135, 0.022, segs=22, bevel=0.006)
    # Recessed warm backlit stone shampoo niche on back wall
    add_rounded_box("light", (-0.28, -0.445, 1.24), (0.32, 0.022, 0.24), bevel=0.008, segments=1)
    add_lathe("ceramic", [(0.024, 1.13), (0.028, 1.22), (0.012, 1.27)], (-0.33, -0.42, 0.0), segs=10)
    add_lathe("accent", [(0.022, 1.13), (0.025, 1.20), (0.011, 1.24)], (-0.24, -0.42, 0.0), segs=10)
    export_asset("shower_enclosure")


def build_kitchen_chimney() -> None:
    """Architectural matte-black & brushed-steel wall-mounted kitchen hood with warm task bar."""
    clear_scene()
    # Sleek tapered flue + beveled angled canopy + glass baffle strip + warm under-hood LED
    add_rounded_box("appliance", (0.0, -0.10, 0.56), (0.28, 0.26, 0.58), bevel=0.012, segments=2)
    add_rounded_box("appliance", (0.0, 0.0, 0.11), (0.76, 0.48, 0.11), bevel=0.014, segments=2)
    add_rounded_box("glass", (0.0, 0.16, 0.21), (0.74, 0.24, 0.18), bevel=0.010, segments=2, rot=(math.radians(-26), 0.0, 0.0))
    add_rounded_box("metal", (0.0, 0.02, 0.052), (0.64, 0.36, 0.014), bevel=0.004, segments=1)
    add_rounded_box("light", (0.0, -0.14, 0.050), (0.58, 0.036, 0.012), bevel=0.003, segments=1)
    export_asset("kitchen_chimney")


def build_kitchen_hob() -> None:
    """Flush black tempered-glass 4-burner hob with brass crowns & cast-iron grates."""
    clear_scene()
    add_rounded_box("screen", (0.0, 0.0, 0.014), (0.64, 0.50, 0.022), bevel=0.006, segments=2)
    for bx in (-0.16, 0.16):
        for by in (-0.09, 0.11):
            r_b = 0.068 if (bx < 0 and by < 0) else 0.054
            add_cylinder("brass", (bx, by, 0.024), r_b, r_b * 0.92, 0.016, segs=18)
            add_cylinder("metal", (bx, by, 0.040), r_b * 0.85, r_b * 0.78, 0.008, segs=18)
            # Cross cast-iron pan grate
            add_rounded_box("metal", (bx, by, 0.034), (r_b * 2.4, 0.014, 0.018), bevel=0.003, segments=1)
            add_rounded_box("metal", (bx, by, 0.034), (0.014, r_b * 2.4, 0.018), bevel=0.003, segments=1)
    # 4 brushed-brass rotary control knobs along front edge
    for k in range(4):
        kx = -0.18 + k * 0.12
        add_cylinder("brass", (kx, 0.21, 0.024), 0.018, 0.016, 0.020, segs=12)
    export_asset("kitchen_hob")


def build_washer_modern() -> None:
    """Modern front-loading architectural washer with beveled cabinet & smoked glass drum door."""
    clear_scene()
    add_rounded_box("ceramic", (0.0, 0.0, 0.43), (0.60, 0.58, 0.84), bevel=0.018, segments=3)
    # Dark control fascia + brushed rotary cycle dial + recessed detergent drawer
    add_rounded_box("appliance", (0.0, 0.285, 0.77), (0.56, 0.020, 0.11), bevel=0.006, segments=2)
    add_cylinder("metal", (0.0, 0.295, 0.77), 0.034, 0.032, 0.024, segs=18, rot=(math.pi / 2, 0.0, 0.0))
    add_rounded_box("light", (0.16, 0.297, 0.77), (0.09, 0.008, 0.032), bevel=0.003, segments=1)
    # Circular metallic porthole ring & smoked-glass drum window
    add_cylinder("metal", (0.0, 0.278, 0.41), 0.21, 0.20, 0.042, segs=26, rot=(math.pi / 2, 0.0, 0.0))
    add_cylinder("glass", (0.0, 0.292, 0.41), 0.165, 0.155, 0.030, segs=24, rot=(math.pi / 2, 0.0, 0.0))
    add_cylinder("appliance", (0.0, 0.255, 0.41), 0.15, 0.15, 0.04, segs=22, rot=(math.pi / 2, 0.0, 0.0))
    export_asset("washer_modern")


def build_ac_split() -> None:
    """Sleek curved-edge architectural wall-mounted split AC with recessed air-vane slot."""
    clear_scene()
    add_rounded_box("ceramic", (0.0, -0.01, 0.15), (0.94, 0.21, 0.27), bevel=0.034, segments=4)
    # Dark recessed horizontal intake/outlet vane & thin metallic accent trim
    add_rounded_box("appliance", (0.0, 0.092, 0.072), (0.82, 0.028, 0.042), bevel=0.006, segments=2)
    add_rounded_box("metal", (0.0, 0.098, 0.145), (0.86, 0.010, 0.008), bevel=0.002, segments=1)
    add_rounded_box("light", (0.34, 0.098, 0.19), (0.045, 0.008, 0.012), bevel=0.002, segments=1)
    export_asset("ac_split")


def build_crockery_luxe() -> None:
    """Dining crockery display cabinet: fluted-glass upper vitrine with backlit vessels over sideboard."""
    clear_scene()
    # Lower beveled sideboard cabinet (0.0 -> 0.84 m)
    add_rounded_box("metal", (0.0, -0.01, 0.055), (1.16, 0.40, 0.11), bevel=0.008, segments=2)
    add_rounded_box("joinery", (0.0, -0.01, 0.47), (1.22, 0.45, 0.72), bevel=0.014, segments=2)
    add_rounded_box("counter", (0.0, 0.0, 0.845), (1.26, 0.47, 0.034), bevel=0.010, segments=2)
    for sx in (-0.295, 0.295):
        add_rounded_box("joinery", (sx, 0.222, 0.47), (0.57, 0.024, 0.66), bevel=0.007, segments=2)
        add_rounded_box("brass", (sx + (0.20 if sx < 0 else -0.20), 0.242, 0.56), (0.016, 0.022, 0.22), bevel=0.004, segments=2)
    # Upper glass-fronted backlit vitrine (0.86 -> 1.92 m)
    add_rounded_box("joinery", (0.0, -0.19, 1.39), (1.20, 0.035, 1.04), bevel=0.006, segments=1)
    for sx in (-0.585, 0.585):
        add_rounded_box("joinery", (sx, -0.02, 1.39), (0.035, 0.36, 1.04), bevel=0.006, segments=1)
    add_rounded_box("joinery", (0.0, -0.02, 1.91), (1.24, 0.40, 0.042), bevel=0.010, segments=2)
    for sh_z in (1.18, 1.54):
        add_rounded_box("joinery", (0.0, -0.03, sh_z), (1.14, 0.32, 0.026), bevel=0.005, segments=1)
        add_rounded_box("light", (0.0, -0.14, sh_z - 0.018), (1.06, 0.018, 0.012), bevel=0.003, segments=1)
        for vx in (-0.34, 0.0, 0.34):
            add_lathe(
                "ceramic" if vx != 0.0 else "brass",
                [(0.048, sh_z + 0.014), (0.072, sh_z + 0.08), (0.054, sh_z + 0.16), (0.038, sh_z + 0.21)],
                (vx, -0.02, 0.0),
                segs=14,
            )
    add_rounded_box("light", (0.0, -0.14, 1.875), (1.08, 0.020, 0.012), bevel=0.003, segments=1)
    # Bronze-framed twin glass vitrine doors
    for sx in (-0.295, 0.295):
        add_rounded_box("glass", (sx, 0.162, 1.39), (0.54, 0.014, 0.96), bevel=0.003, segments=1)
        add_rounded_box("metal", (sx - 0.275, 0.165, 1.39), (0.022, 0.024, 1.02), bevel=0.004, segments=1)
        add_rounded_box("metal", (sx + 0.275, 0.165, 1.39), (0.022, 0.024, 1.02), bevel=0.004, segments=1)
        add_rounded_box("brass", (sx + (0.21 if sx < 0 else -0.21), 0.184, 1.24), (0.014, 0.020, 0.24), bevel=0.004, segments=2)
    export_asset("crockery_luxe")


def build_all() -> None:
    builders = [
        build_tree_tropical,
        build_tree_palm,
        build_shrub_organic,
        build_hedge_unit,
        build_sun_lounger,
        build_bollard_modern,
        build_streetlamp_arch,
        build_sofa_modern,
        build_sofa_sectional,
        build_armchair_lounge,
        build_bed_luxury,
        build_coffee_table_arch,
        build_dining_chair,
        build_dining_table,
        build_dining_round,
        build_tv_console,
        build_console_sideboard,
        build_nightstand_modern,
        build_study_desk,
        build_bathtub_freestanding,
        build_toilet_modern,
        build_vanity_basin,
        build_plant_fiddle,
        build_pendant_chandelier,
        build_floor_lamp_arc,
        build_mandir_arch,
        build_fridge_modern,
        build_bar_stool,
        build_task_chair,
        build_faucet_gooseneck,
        build_courtyard_tree,
        build_pendant_woven,
        build_wall_art_frame,
        build_timber_louver_screen,
        build_wardrobe_luxe,
        build_wardrobe_glass,
        build_bookshelf_arch,
        build_dresser_mirror,
        build_shower_enclosure,
        build_kitchen_chimney,
        build_kitchen_hob,
        build_washer_modern,
        build_ac_split,
        build_crockery_luxe,
    ]
    print(f"Building {len(builders)} Blender 3D ArchViz assets -> {OUT_DIR}")
    only = set(sys.argv[sys.argv.index("--") + 1 :]) if "--" in sys.argv else set()
    for fn in builders:
        if only and fn.__name__.replace("build_", "") not in only:
            continue
        fn()
    print("DONE: All Blender assets exported successfully.")


if __name__ == "__main__":
    build_all()
