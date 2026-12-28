"""Export a private, self-contained, two-view rig-plan editor from Blender.

Public entry point: write_landmarks(meshes, output, plan=None).
The only companion file is ../assets/landmarks.html. No network access,
operator calls, scene edits, external renderers, or third-party packages.
"""
from base64 import b64encode
import json
from pathlib import Path

import bpy
import numpy as np


def _encoded(values):
    return b64encode(np.ascontiguousarray(values)).decode("ascii")


def _read(items, key, dimension, dtype=np.float32):
    values = np.empty((len(items), dimension), dtype=dtype)
    items.foreach_get(key, values.reshape(-1))
    return values


def _rgb(mesh):
    """Approximate base colors only. Never read or bake external textures."""
    count = len(mesh.vertices)
    attr = getattr(getattr(mesh, "color_attributes", None), "active_color", None)
    if attr and attr.domain in {"POINT", "CORNER"} and len(attr.data):
        try:
            colors = _read(attr.data, "color_srgb", 4)[:, :3]
        except (TypeError, RuntimeError, AttributeError):
            colors = np.clip(_read(attr.data, "color", 4)[:, :3], 0, 1) ** (1 / 2.2)
        if attr.domain == "CORNER":
            # Retain sharp seams without duplicating the topology. Choose
            # one incident face per vertex, consistently in loop order.
            ids = _read(mesh.loops, "vertex_index", 1, np.int32).reshape(-1)
            per_vertex = np.full((count, 3), .76, dtype=np.float32)
            per_vertex[ids] = colors
            colors = per_vertex
        return np.rint(np.clip(np.nan_to_num(colors), 0, 1) * 255).astype(np.uint8)
    palette = []
    neutral = (156, 179, 201)
    for mat in mesh.materials:
        if not mat:
            palette.append(neutral)
            continue
        color = mat.diffuse_color
        if mat.node_tree:
            shader = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            socket = shader.inputs.get("Base Color") if shader else None
            if socket and not socket.is_linked:
                surface = socket.default_value
                if tuple(round(c, 4) for c in surface[:3]) != (.8, .8, .8):
                    color = surface
        rgb = np.asarray(tuple(color)[:3], dtype=np.float32)
        palette.append(np.rint(np.clip(np.nan_to_num(rgb), 0, 1) ** (1 / 2.2) * 255))
    colors = np.empty((count, 3), dtype=np.uint8)
    colors[:] = palette[0] if palette else neutral
    if len(palette) > 1 and len(mesh.loops):
        ids = _read(mesh.loops, "vertex_index", 1, np.int32).reshape(-1)
        indices = _read(mesh.polygons, "material_index", 1, np.int32).reshape(-1)
        sizes = _read(mesh.polygons, "loop_total", 1, np.int32).reshape(-1)
        colors[ids] = np.asarray(palette, dtype=np.uint8)[np.repeat(np.clip(indices, 0, len(palette)-1), sizes)]
    return colors


def _geometry(obj, depsgraph):
    evaluated = obj.evaluated_get(depsgraph)
    matrix = np.asarray(evaluated.matrix_world, dtype=np.float64)
    if not np.isfinite(matrix).all():
        raise ValueError(f"Non-finite world transform on {obj.name!r}")
    mesh = evaluated.to_mesh()
    try:
        result = {"name": obj.name, "count": 0}
        if mesh is None or not len(mesh.vertices):
            point = matrix[:3, 3].tolist()
            return dict(result, lo=point, hi=point)
        verts = _read(mesh.vertices, "co", 3)
        transform = matrix[:3, :3]
        coords = verts @ transform.T + matrix[:3, 3]
        if not np.isfinite(coords).all():
            raise ValueError(f"Non-finite coordinates on {obj.name!r}")
        low, high = coords.min(axis=0), coords.max(axis=0)
        span = np.where(high > low, high - low, 1.)
        positions = np.rint((coords - low) * (65535 / span)).clip(0, 65535).astype("<u2")
        normals = _read(mesh.vertices, "normal", 3) @ np.linalg.pinv(transform)
        normals /= np.maximum(1e-16, np.linalg.norm(normals, axis=1, keepdims=True))
        # Interleave 6-byte positions, 3-byte signed normals and 3-byte sRGB.
        count = len(verts)
        packed = np.empty((count, 12), dtype=np.uint8)
        packed[:, :6] = positions.view(np.uint8).reshape(count, 6)
        packed[:, 6:9] = np.rint(np.nan_to_num(normals) * 127).clip(-127, 127).astype(np.int8).view(np.uint8)
        packed[:, 9:12] = _rgb(mesh)
        mesh.calc_loop_triangles()
        faces = _read(mesh.loop_triangles, "vertices", 3, np.int32)
        return dict(result, count=count, lo=low.tolist(), hi=high.tolist(),
                    data=_encoded(packed), tris=_encoded(faces.astype("<u2" if count <= 65536 else "<u4")))
    finally:
        evaluated.to_mesh_clear()


def write_landmarks(meshes, output, plan=None):
    """Write and return an HTML path. Coordinates use Blender world units.

    +Z is up, -Y faces front, +X is the character's left (.L). Geometry
    is quantized for display only. Rig coordinates retain their precision.
    """
    objects = list(meshes)
    if not objects or any(getattr(obj, "type", None) != "MESH" for obj in objects):
        raise ValueError("Pass at least one Blender mesh object")
    if len({obj.name for obj in objects}) != len(objects):
        raise ValueError("Object names must be unique to assign skinning candidates")
    if plan is not None and not isinstance(plan, dict):
        raise TypeError("plan must be a rig-plan/1 dictionary or None")
    template = Path(__file__).resolve().parent.parent / "assets" / "landmarks.html"
    html = template.read_text(encoding="utf-8")
    token = "__LANDMARK_PAYLOAD__"
    if html.count(token) != 1:
        raise RuntimeError("Expected one data marker in landmarks.html")
    graphs = bpy.context.evaluated_depsgraph_get()
    parts = [_geometry(obj, graphs) for obj in objects]
    visible = [p for p in parts if p["count"]]
    if not visible:
        raise ValueError("No mesh vertices to project")
    low = np.min([part["lo"] for part in visible], axis=0)
    high = np.max([part["hi"] for part in visible], axis=0)
    if max(high - low) <= 0:
        raise ValueError("All mesh vertices coincide")
    payload = dict(lo=low.tolist(), hi=high.tolist(), objects=parts, plan=plan)
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # Embedded JSON is inert even when names contain script, markup or RTL text.
    for literal, escaped in (("&", r"\u0026"), ("<", r"\u003c"), (">", r"\u003e"),
                             ("\u2028", r"\u2028"), ("\u2029", r"\u2029")):
        raw = raw.replace(literal, escaped)
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as page:
        page.write(html.replace(token, raw))
    return path
