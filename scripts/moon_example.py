"""月灯水母。运行 python3 moon_example.py --out ./moon-build。
脚本在技能外另加 --studio ../character-rig-fx/scripts/studio.py。仅需要 Python、Blender 和角色制作室。
采用 Z 向上、面朝 −Y，造型单位按 0.25 米换算。"""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from struct import unpack_from, pack

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve()

PREVIEW = {
    "schema": "character-preview/1",
    "title": "月灯水母",
    "clip": "MoonDrift",
    "aliases": {"MoonDrift": "月下漂浮"},
    "weightBone": "Fin3_03.L",
    "fps": 30,
    "view": {"direction": [0.145, 0.062, 1], "target": [0, 0.253, 0], "ground": -0.078, "zoom": 1.026},
    "wake": {
        "seconds": 0.855,
        "velocity": [-0.013, 0.058, -0.079],
        "loop": True,
        "sources": [
            {"node": "Wake1.L", "local": [0, 0, 0], "width": 0.0054, "color": "#9D86FF"},
            {"node": "Wake1.R", "local": [0, 0, 0], "width": 0.0054, "color": "#9D86FF"},
            {"node": "Wake3.L", "local": [0, 0, 0], "width": 0.0067, "color": "#53F8FF"},
            {"node": "Wake3.R", "local": [0, 0, 0], "width": 0.0067, "color": "#53F8FF"},
        ],
    },
}

POSE = {
    "schema": "pose-test/1",
    "step_seconds": 0.6,
    "stretch_limit": 1.4,
    "steps": [
        {"bone": "Fin1_02.L", "axis": "X", "degrees": 25},
        {"bone": "Fin2_03.R", "axis": "Z", "degrees": -22},
        {"bone": "Fin3_04.L", "axis": "X", "degrees": 28},
        {"bone": "Fin4_03.L", "axis": "Z", "degrees": 24},
        {"bone": "Fin1_06.R", "axis": "X", "degrees": 32},
    ],
}

PROBE = {
    "schema": "motion-probe/1",
    "armature": "Moonlantern",
    "track": "MoonDrift",
    "sample_hz": 60,
    "probes": ["Float", "Bell", "Wake1.L", "Wake1.R", "Wake3.L", "Wake3.R"],
    "min_path": {"Float": 0.12, "Wake1.L": 0.16, "Wake1.R": 0.16, "Wake3.L": 0.16, "Wake3.R": 0.16},
    "loop_tolerance": 1e-05,
    "stretch": {"limit": 1.22},
    "floor": {"z": -0.005, "tolerance": 0.0001},
}


def publish_glb(root):
    """仅针对月灯水母，把单位变换骨架下的蒙皮网格移到场景根。"""
    data = (root / "Moon-raw.glb").read_bytes()
    length = unpack_from("<I", data, 12)[0]
    g = json.loads(data[20 : 20 + length])
    assert len(g["scenes"]) == 1
    top = g["scenes"][0]["nodes"]
    assert len(top) == 1
    i = top[0]
    parent = g["nodes"][i]
    assert set(parent) == {"name", "children"} and parent["name"] == "Moonlantern"
    assert all(c["target"]["node"] != i for a in g["animations"] for c in a["channels"])
    for child in list(parent["children"]):
        n = g["nodes"][child]
        if "skin" in n and "mesh" in n:
            assert set(n) == {"name", "skin", "mesh"}
            parent["children"].remove(child)
            top.append(child)
    assert len(top) == 27 and len(parent["children"]) == 1
    payload = json.dumps(g, ensure_ascii=False, separators=(",", ":")).encode()
    payload += b" " * ((-len(payload)) % 4)
    body = pack("<I4s", len(payload), b"JSON") + payload + data[20 + length :]
    with (root / "Moon.glb").open("xb") as output:
        output.write(pack("<4sII", b"glTF", 2, 12 + len(body)) + body)


def build():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--studio", type=Path, default=HERE.with_name("studio.py"))
    p.add_argument("--config", type=Path, help="可选的预览 JSON，覆盖内置月灯水母配置")
    a = p.parse_args()
    dest = a.out.expanduser().resolve()
    tool = a.studio.expanduser().resolve(strict=True)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        p.error("请指定空目录，之前的文件会保留")
    dest.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(tool.parent))
    from studio import run

    def invoke(script, *args):
        subprocess.run([sys.executable, "-B", str(script), *map(str, args)], check=True)

    def job(verb, source, output, *args):
        invoke(tool, verb, dest / source, "--out", dest / output, *args)

    cfg = json.loads(a.config.read_text(encoding="utf-8-sig")) if a.config else PREVIEW
    for key, data in [("preview", cfg), ("pose", POSE), ("probe", PROBE)]:
        with (dest / (key + ".json")).open("x", encoding="utf8") as f:
            print(json.dumps(data, ensure_ascii=False, indent=2), file=f)
    run(HERE, "sculpt", dest)
    static = "Moon-static.blend"
    rig = ["--plan", dest / "Moon.rig.json"]
    job("inspect", static, "static.json")
    job("landmarks", static, "landmarks.html", *rig)
    job("check-plan", static, "check.json", *rig)
    job("bind", static, "Moon-bound.blend", *rig, "--method", "envelope", "--smooth", "2")
    job("pose-test", "Moon-bound.blend", "bend.blend", "--plan", dest / "pose.json")
    stress = json.loads((dest / "bend.pose.json").read_text(encoding="utf8"))
    if any(
        m["edges_over_limit"] or m["nonfinite_vertices"] or not m["same_topology"]
        for row in stress["steps"]
        for m in row["meshes"].values()
    ):
        raise ValueError("试弯未通过，查看 bend.pose.json")
    run(HERE, "animate", dest)
    job("inspect", "Moon.blend", "scan.json")
    job("motion-scan", "Moon.blend", "motion.json", "--plan", dest / "probe.json")
    job("export", "Moon.blend", "Moon-raw.glb", "--mode", "nla", "--influences", "4")
    publish_glb(dest)
    invoke(
        tool.with_name("audit_glb.py"),
        dest / "Moon.glb",
        "--require-skin",
        "--require-motion",
        "--max-influences",
        "4",
        "--json",
        dest / "audit.json",
    )
    report = json.loads((dest / "audit.json").read_text(encoding="utf8"))
    clips = report["stats"]["animations"]
    if not any(
        c["name"] == "MoonDrift" and c["moving_channels"] >= 60 and abs(c["duration_s"] - 4) < 1e-5
        for c in clips
    ):
        raise ValueError("导出了错误的漂浮片段或丢失运动通道")
    job("review", "Moon.glb", "plain.html")
    run(HERE, "verify", dest)
    job("review", "Moon.glb", "Moon.html", "--config", dest / "preview.json")
    print("月灯水母已完成", dest / "Moon.html")


# 下列函数在 Blender 的独立后台进程中调用。
from math import sin, cos, pi, tau, sqrt, exp, radians

if "bpy" in sys.modules:
    import bpy
    import bmesh
    from mathutils import Vector as V, Euler
k = 0.25
FPS, N = 30, 120


def save_json(name, x):
    (out / name).write_text(json.dumps(x, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


def xyz(p):
    return list(V(p) * k)


def mix(a, b, w):
    w = min(1, max(0, w))
    return tuple(x + (y - x) * w for x, y in zip(a, b))


def rgb(s):
    return tuple((((int(s[i : i + 2], 16) / 255) + 0.055) / 1.055) ** 2.4 for i in (0, 2, 4))


navy, ink, royal, grape, orchid, sky, aqua, frost, milk, rose, salmon, mango, gold, pearl = map(
    rgb,
    "111345 0B0930 3542B1 7051D9 C193FA 43B3FA 6EFDFF CCFFFF FFF8E5 FF8AAB FF8866 FF9A2F FFCD52 FFF8AC".split(),
)


def material(name, rough, emit=None, strength=0.0, op=1.0):
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    tree = m.node_tree
    node = tree.nodes.get("Principled BSDF")
    v = tree.nodes.new("ShaderNodeVertexColor")
    v.layer_name = "Pigment"
    v.location = (-340, 300)
    tree.links.new(v.outputs["Color"], node.inputs["Base Color"])
    node.inputs["Roughness"].default_value = rough
    if emit:
        node.inputs["Emission Color"].default_value = (*emit, 1.0)
        node.inputs["Emission Strength"].default_value = strength
    if op < 1:
        node.inputs["Alpha"].default_value = op
        m.surface_render_method = "BLENDED"
        m.use_backface_culling = True
        m.show_transparent_back = False
    m.diffuse_color = (*(emit if emit else royal), op)
    return m


class Mesh:
    def __init__(self):
        self.pts = []
        self.col = []
        self.faces = []

    def vert(self, p, c):
        self.pts.append(xyz(p))
        self.col.extend((*c, 1.0))
        return len(self.pts) - 1

    def loft(self, n, r, fn, closed=False):
        rings = []
        for i in range(n if closed else n + 1):
            rings.append(
                [self.vert(*fn(i / n, tau * j / r)) for j in range(r if closed or i not in (0, n) else 1)]
            )
        for a, b in zip(rings, rings[1:] + ([rings[0]] if closed else [])):
            for j in range(r):
                h = (j + 1) % r
                if len(a) == 1:
                    f = (a[0], b[j], b[h])
                elif len(b) == 1:
                    f = (a[j], b[0], a[h])
                else:
                    f = (a[j], b[j], b[h], a[h])
                self.faces.append(f)

    def ball(self, center, r, color, n=8, m=14, rot=0):
        center = V(center)
        orient = Euler((0, 0, rot)).to_matrix()

        def func(u, a):
            q = V((sin(pi * u) * cos(a), sin(pi * u) * sin(a), cos(pi * u)))
            c = color(q) if callable(color) else color
            return center + orient @ V((r[0] * q.x, r[1] * q.y, r[2] * q.z)), c

        self.loft(n, m, func)

    def put(self, name, mat):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.pts, [], self.faces)
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        assert all(e.is_manifold for e in bm.edges), name
        bm.to_mesh(mesh)
        bm.free()
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        layer = mesh.color_attributes.new(name="Pigment", type="BYTE_COLOR", domain="POINT")
        layer.data.foreach_set("color", self.col)
        mesh.materials.append(mat)
        mesh.update()
        o = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(o)
        return o


# 前短后长，绕伞帽布置成四对触须
arms = [(i, s, "L" if s == 1 else "R") for i in range(4) for s in (1, -1)]
length = (0.767, 0.494, 0.930, 0.546)


def spine(i, s, u):
    a = radians((22, 66, 111, 156)[i])
    d = sin(pi * u * 0.82)
    w = sin(2.18 * pi * u + (0.0, 0.3, 1.2, 0.2)[i]) - 0.3 * u
    rr = (0.187, 0.247, 0.242, 0.162)[i] + (0.183, 0.233, 0.256, 0.112)[i] * d
    x = sin(a) * rr + (0.029, 0.062, 0.046, 0.034)[i] * w + (0.095, 0.101, 0.190, -0.012)[i] * u
    y = -cos(a) * rr + 0.056 * sin(tau * u - 1.27 * i) * u
    z = (1.017, 1.085, 1.080, 1.044)[i] - length[i] * u
    return V((s * x, y, z))


def tag(i, l):
    return f"Tendril{i + 1}.{l}"


def segment(i, j, l):
    return f"Fin{i + 1}_{j + 1:02}.{l}"


def last(i, l):
    return f"Wake{i + 1}.{l}"


def star(i, l, b):
    return f"Mote{i + 1}_{b + 1}.{l}"


def count(i):
    return 6 if i % 2 == 0 else 4


def socket(s):
    return V((0.146 * s, -0.391, 1.098))


def plan():
    bones = []
    groups = {}

    def bone(n, parent, h, t, r=0.06, d=True):
        bones.append(dict(name=n, parent=parent, head=xyz(h), tail=xyz(t), radius=k * r, deform=d))
        return n

    root = bone("Float", None, (0, 0, 1.2), (0, 0, 1.42), 0.25)
    bell = bone("Bell", root, (0, 0, 1.28), (0, 0, 1.91), 0.45)
    groups.update(Cap=[bell], Tide=[bell], Moon=[bell], Pearls=[bell], Heart=[root], Smile=[root])
    for s, l in [(1, "L"), (-1, "R")]:
        eye = bone("Blink." + l, root, socket(s), socket(s) + V((0, 0, 0.06)), 0.03)
        groups["Amber." + l] = [eye]
        groups["Lid." + l] = [eye]
    for i, s, l in arms:
        p = root
        c = count(i)
        keys = []
        for j in range(c):
            p = bone(
                segment(i, j, l), p, spine(i, s, j / c), spine(i, s, (j + 1) / c), 0.078 if c > 5 else 0.069
            )
            keys.append(p)
        groups[tag(i, l)] = keys
        if c > 5:
            tip = spine(i, s, 1)
            bone(last(i, l), p, tip, tip + V((0, 0, -0.048)), 0.01, False)
            for b in (0, 1):
                home = tip + V((s * (0.039 + 0.045 * b), 0.017 - 0.048 * b, 0.047 + 0.05 * b))
                m = bone(star(i, l, b), p, home, home + V((0, 0, 0.027)), 0.01)
                groups[m + "Light"] = [m]
    return {"schema": "rig-plan/1", "name": "Moonlantern", "bones": bones, "bindings": groups}


R, H, Z = 0.654, 0.61, 1.303


def dome(rho, a):
    r = R * sin(rho) * (1 + 0.022 * cos(10 * a) * sin(rho) ** 8)
    h = Z + H * cos(rho) + 0.033 * cos(10 * a) * sin(rho) ** 10
    return V((r * sin(a), -r * cos(a), h))


def surface(x, z, offset=0.0, sign=1):
    rho = math.acos(max(-1, min(1, (z - Z) / H)))
    a = math.asin(max(-1, min(1, x / max(R * sin(rho), 0.005))))
    if sign < 0:
        a = pi - a
    v = dome(rho, a)
    return v + V((v.x, v.y, v.z - Z)).normalized() * offset


def cap(skin, tide, moon, pearls):
    # 关闭形体的下侧，透明伞面保留一层可见表皮。
    def bell(u, a):
        if u <= 0.8:
            rho = u / 0.8 * 1.598
            p = dome(rho, a)
            c = mix(aqua, sky, u * 3.9)
            c = mix(c, royal, (u - 0.154) * 2.85)
            c = mix(c, grape, (u - 0.48) * 4.9)
            c = mix(c, orchid, (u - 0.69) * 9.0)
            c = mix(c, sky, 0.18 * (0.5 + 0.5 * cos(10 * a)) ** 5 * sin(rho) ** 2)
            c = mix(c, frost, 0.56 * exp(-(((u - 0.739 - 0.012 * cos(10 * a)) / 0.016) ** 2)))
            c = mix(c, frost, 0.76 * exp(-(((u - 0.799) / 0.018) ** 2)))
            return p, c
        v = (u - 0.8) / 0.2
        p = dome(1.598, a)
        p.x *= 1 - v
        p.y *= 1 - v
        p.z += (1.338 - p.z) * sin(pi * v * 0.5) - 0.052 * sin(pi * v)
        return p, mix(orchid, navy, 1.7 * v)

    skin.loft(45, 80, bell)

    def trim(u, a):
        q = tau * u
        o = dome(1.598, q)
        r = 0.019 * (1 - 0.18 * cos(q * 10))
        return o + V((r * cos(a) * sin(q), -r * cos(a) * cos(q), r * sin(a))), mix(
            aqua, orchid, 0.45 + 0.45 * cos(10 * q)
        )

    tide.loft(100, 8, trim, True)

    # 圆月缺口由不同半径的两条弧决定，沿伞面铺成有厚度的金色浮雕。
    def crescent(u, a):
        b = 2 * u - 1
        top = 0.32
        d = 0.57
        ro = (pi / 2 + math.asin(top)) * b
        ri = sqrt(1 - top * top + (top - d) ** 2)
        th = (pi / 2 + math.asin((top - d) / ri)) * b
        q = 0.5 + 0.5 * cos(a)
        x = 0.150 * ((1 - q) * sin(ro) + q * ri * sin(th))
        z = 0.150 * (-(1 - q) * cos(ro) + q * (d - ri * cos(th)))
        phi = 0.64
        p = surface(
            cos(phi) * x + sin(phi) * z - 0.008,
            1.644 - sin(phi) * x + cos(phi) * z,
            0.011 + 0.016 * sin(a) * sin(pi * u) ** 0.63,
        )
        return p, mix(mango, pearl, 0.5 + 0.46 * sin(a))

    moon.loft(36, 12, crescent)

    def twinkle(mesh, x, z, r, c, sign=1, spark=True):
        def func(u, a):
            t = sin(pi * u) * r / (1 + (1.4 * abs(sin(2 * a)) ** 1.35 if spark else 0))
            p = surface(x + 0.78 * t * cos(a), z + t * sin(a), 0.008 + 0.009 * cos(pi * u), sign)
            return p, c

        mesh.loft(6, 16 if spark else 8, func)

    for x, z, r in [
        (0.041, 1.688, 0.045),
        (0.123, 1.743, 0.017),
        (-0.217, 1.605, 0.027),
        (0.274, 1.507, 0.019),
        (-0.324, 1.477, 0.017),
    ]:
        twinkle(moon, x, z, r, pearl)
    for s in (1, -1):
        for j, (x, z, r) in enumerate(
            [
                (0.251, 1.714, 0.027),
                (0.352, 1.601, 0.049),
                (0.418, 1.52, 0.012),
                (0.174, 1.465, 0.018),
                (0.454, 1.58, 0.024),
                (0.097, 1.805, 0.013),
            ]
        ):
            twinkle(pearls, s * x, z + 0.016 * s, r * (0.91 + 0.13 * s), frost, 1, j in (1, 3))
    for j in range(7):
        twinkle(
            pearls,
            (j - 3) * 0.12,
            1.628 + 0.092 * sin(j * 1.54),
            0.024 if j % 2 else 0.039,
            aqua,
            -1,
            j % 2 == 0,
        )
    for j in range(10):
        a = tau * (j + 0.5) / 10
        p = dome(1.598, a)
        pearls.ball(p + V((0, 0, -0.012)), (0.028, 0.028, 0.032), frost, 6, 10)
        p = dome(1.424, a)
        pearls.ball(p, (0.014, 0.014, 0.014), frost, 5, 8)


def face(heart, mouth, lit, deep):
    def core(u, a):
        x, y, z = sin(pi * u) * cos(a), sin(pi * u) * sin(a), cos(pi * u)
        c = mix(mix(ink, royal, (z + 0.72) * 0.55), grape, (-z - 0.54) * 1.56)
        c = mix(c, sky, (z - 0.36) * 1.46)
        return (0.466 * x, 0.434 * y, 1.217 + z * (0.354 if z < 0 else 0.463)), c

    heart.loft(30, 52, core)
    for s, l in ((1, "L"), (-1, "R")):
        lid, eye = Mesh(), Mesh()
        pos = socket(s)

        def pad(mesh, x, z, rx, rz, off, dep, shade, rows=12, cols=20):
            def point(u, a):
                dx = rx * sin(pi * u) * cos(a)
                dz = rz * sin(pi * u) * sin(a)
                px = x + dx
                pz = z + dz
                py = -0.434 * sqrt(max(0.0001, 1 - (px / 0.466) ** 2 - ((pz - 1.217) / 0.354) ** 2))
                return (px, py - off - dep * cos(pi * u), pz), shade(dz / rz) if callable(shade) else shade

            mesh.loft(rows, cols, point)

        pad(lid, pos.x, pos.z, 0.056, 0.079, 0.001, 0.012, ink)
        pad(eye, pos.x, pos.z, 0.037, 0.059, 0.012, 0.009, lambda z: mix(mango, pearl, 0.38 - 0.47 * z))
        pad(eye, pos.x - 0.009, pos.z + 0.023, 0.011, 0.014, 0.021, 0.006, milk, 6, 10)
        eye.put("Amber." + l, lit)
        lid.put("Lid." + l, deep)
        pad(heart, 0.254 * s, 1.061, 0.041, 0.015, 0.004, 0.005, rose, 7, 14)

    def smile(u, a):
        x = 0.046 * (2 * u - 1)
        z = 1.046 + 0.019 * (2 * u - 1) ** 2
        y = -0.434 * sqrt(1 - (x / 0.466) ** 2 - ((z - 1.217) / 0.354) ** 2)
        r = 0.0057 * sin(pi * u) ** 0.25
        return (x, y - 0.006 + r * cos(a), z + r * sin(a)), pearl

    mouth.loft(14, 8, smile)


def filaments(soft, spark):
    for i, s, l in arms:
        arm = Mesh()

        def strand(u, a):
            p = spine(i, s, u)
            t = (spine(i, s, u + 0.001) - spine(i, s, u - 0.001)).normalized()
            right = t.cross(V((0, 1, 0))).normalized()
            side = t.cross(right)
            width = (0.016 + 0.044 * (1 - u) ** 1.80 + 0.020 * exp(-(((u - 0.927) / 0.057) ** 2))) * (
                1.15 if i % 2 else 1.0
            )
            width *= min(1.0, (16 * min(u, 1 - u)) ** 0.46)
            c = mix(royal, orchid if i % 2 else sky, u * 1.35)
            c = mix(c, grape, 0.50 * (1 + cos(a + 0.70 + 4.2 * u)) * 0.56)
            c = mix(c, frost, 0.68 * max(0, cos(a + 6 * u)) ** 10)
            c = mix(c, pearl if i % 2 else aqua, (u - 0.797) * 7.9)
            c = mix(c, frost, exp(-(((u - 0.83) / 0.021) ** 2)))
            return p + width * (right * cos(a) + side * sin(a)), c

        arm.loft(42 if i % 2 == 0 else 32, 12, strand)
        arm.put(tag(i, l), soft)
        if i % 2 == 0:
            for b in (0, 1):
                glow = Mesh()
                tip = spine(i, s, 1) + V((s * (0.039 + 0.045 * b), 0.017 - 0.048 * b, 0.047 + 0.05 * b))

                def diamond(u, a):
                    r = 0.014 * sin(pi * u) / (1 + 0.9 * abs(sin(2 * a)))
                    return tip + V(
                        (r * cos(a), 0.68 * r * sin(a), 0.024 * cos(pi * u))
                    ), aqua if b == 0 else milk

                glow.loft(6, 8, diamond)
                glow.put(star(i, l, b) + "Light", spark)


def sculpt():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    save_json("Moon.rig.json", plan())
    glass = material("BellGlass", 0.22, royal, 0.30, 0.708)
    soft = material("Silk", 0.31, royal, 0.13)
    deep = material("Ink", 0.28)
    lit = material("AmberGlow", 0.31, mango, 0.94)
    spark = material("ColdLight", 0.31, aqua, 0.55)
    skin, tide, moon, pearls, heart, mouth = (Mesh() for _ in range(6))
    cap(skin, tide, moon, pearls)
    face(heart, mouth, lit, deep)
    for m, name, mat in [
        (skin, "Cap", glass),
        (tide, "Tide", spark),
        (moon, "Moon", lit),
        (pearls, "Pearls", spark),
        (heart, "Heart", soft),
        (mouth, "Smile", lit),
    ]:
        m.put(name, mat)
    filaments(soft, spark)
    assert set(plan()["bindings"]) == {o.name for o in bpy.context.scene.objects}
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "Moon-static.blend"), compress=True)


def animate():
    bpy.ops.wm.open_mainfile(filepath=str(out / "Moon-bound.blend"), use_scripts=False)
    scene = bpy.context.scene
    arm = bpy.data.objects["Moonlantern"]
    scene.render.fps = FPS
    scene.frame_start = 1
    scene.frame_end = N + 1

    def change(name, rot=None, offset=None, scale=None):
        p = arm.pose.bones[name]
        orient = p.bone.matrix_local.to_quaternion()
        if rot is not None:
            p.rotation_mode = "QUATERNION"
            p.rotation_quaternion = (
                orient.inverted() @ Euler(tuple(map(radians, rot)), "XYZ").to_quaternion() @ orient
            )
            p.keyframe_insert("rotation_quaternion", frame=frame, group=name)
        if offset is not None:
            p.location = orient.inverted() @ (V(offset) * k)
            p.keyframe_insert("location", frame=frame, group=name)
        if scale is not None:
            p.scale = scale
            p.keyframe_insert("scale", frame=frame, group=name)

    for f in range(N + 1):
        frame = f + 1
        t = tau * (f % N) / N
        z = 0.080 * sin(2 * t - 0.56) + 0.012 * sin(4 * t - 0.68)
        change(
            "Float",
            (2.4 * cos(2 * t - 0.25), -4.3 * sin(t + 0.42), 5.8 * sin(t - 0.22)),
            (0.065 * sin(t), -0.038 * cos(t), z),
        )
        bell = cos(2 * t - 0.83) + 0.16 * cos(4 * t - 0.27)
        change("Bell", scale=(1 - 0.059 * bell, 1 + 0.071 * bell, 1 - 0.059 * bell))
        for s, l in ((1, "L"), (-1, "R")):
            blink = 0.93 * exp(-(((f - 74 - 0.3 * s) / 2.06) ** 2))
            change("Blink." + l, scale=(1 + 0.09 * blink, 1 - blink, 1))
        for i, s, l in arms:
            for j in range(count(i)):
                a = (22, 66, 111, 156)[i] * pi / 180
                phase = 2 * t - 0.67 * j - 0.38 * i + 0.16 * s
                drag = 6.2 * sin(phase) * (0.92 + 0.055 * j)
                wave = (3.6 + 0.46 * j) * sin(t - 0.62 * j + 0.34 * i + 0.25 * s)
                change(
                    segment(i, j, l),
                    rot=(
                        -cos(a) * drag + 1.6 * cos(phase + 0.32 * i),
                        -s * sin(a) * drag - wave,
                        1.8 * cos(t - 0.43 * j + 0.9 * s),
                    ),
                )
            if i % 2 == 0:
                for b in (0, 1):
                    u = 2 * t + (0.78 * i + 0.74 * s) + b * pi
                    size = 0.54 + 0.40 * cos(u - 0.85)
                    change(
                        star(i, l, b),
                        rot=(8 * sin(u), 25 * cos(u), 0),
                        offset=(s * 0.034 * cos(u), 0.027 * sin(u), 0.05 * sin(u + 0.67)),
                        scale=(size, size, size),
                    )
    ad = arm.animation_data
    anim = ad.action
    anim.name = "MoonDrift"
    ad.action = None
    track = ad.nla_tracks.new()
    track.name = anim.name
    track.strips.new(anim.name, 1, anim)
    arm.show_in_front = False
    arm.data.display_type = "STICK"
    for name, frame in [("Float", 1), ("Rise", 20), ("Drift", 51), ("Blink", 75), ("Return", 121)]:
        scene.timeline_markers.new(name, frame=frame)
    scene.frame_set(1)
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            v = area.spaces.active
            v.overlay.show_overlays = False
            v.shading.type = "MATERIAL"
            v.region_3d.view_location = V((0, 0, 0.255))
            v.region_3d.view_distance = 0.79
            v.region_3d.view_rotation = Euler((radians(86), 0, radians(9)), "XYZ").to_quaternion()
            v.region_3d.view_perspective = "PERSP"
            v.clip_start = 0.001
            v.clip_end = 50
    bpy.ops.object.select_all(action="DESELECT")
    scene.view_settings.view_transform = "Standard"
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "Moon.blend"), compress=True)


def verify():
    import numpy as np

    def readscene(start):
        sc = bpy.context.scene
        items = {o.name: o for o in sc.objects if o.type == "MESH" and o.find_armature()}
        assert set(items) == set(plan()["bindings"])
        first = {}
        traj = []
        tip = []
        motion = []
        edge = []
        missing = [name for name, o in items.items() if not o.data.color_attributes]
        assert not missing, missing
        for n in range(N + 1):
            sc.frame_set(start + n)
            dg = bpy.context.evaluated_depsgraph_get()
            points = {}
            for name, obj in items.items():
                node = obj.evaluated_get(dg)
                mat = np.array(node.matrix_world)
                coord = np.empty(len(node.data.vertices) * 3, dtype=np.float32)
                node.data.vertices.foreach_get("co", coord)
                vert = coord.reshape(-1, 3) @ mat[:3, :3].T + mat[:3, 3]
                assert np.isfinite(vert).all()
                points[name] = vert
            if not n:
                first = points
                tails = [tag(i, l) for i, s, l in arms]
                ids = [np.argmin(points[name][:, 2]) for name in tails]
            tip.append([points[name][j] for name, j in zip(tails, ids)])
            traj.append([[points[name].min(axis=0), points[name].max(axis=0)] for name in sorted(points)])
            motion.append(
                [np.ptp(points["Cap"][:, 0]), np.ptp(points["Amber.L"][:, 2]), points["Moon"][:, 2].mean()]
            )
            if n in (0, 1, N - 1, N):
                edge.append(points)
        delta = max(np.linalg.norm(points[n] - first[n], axis=1).max() for n in first)
        # 一阶有限差分，给出跨接缝和普通相邻帧的差值。
        seam_a = float(
            max(
                np.linalg.norm((edge[1][n] - edge[0][n]) - (edge[-1][n] - edge[-2][n]), axis=1).max()
                for n in first
            )
        )
        tipspan = np.linalg.norm(np.ptp(tip, axis=0), axis=1)
        assert delta < 0.00001 and np.min(tipspan) > 0.036 and seam_a < 0.002, (delta, tipspan, seam_a)
        return np.array(traj), dict(
            seam_m=float(delta),
            join_delta_m_per_frame=seam_a,
            motion_span_m=np.ptp(motion, axis=0).tolist(),
            tips_diagonal_m=dict(zip(tails, tipspan.tolist())),
        )

    bpy.ops.wm.open_mainfile(filepath=str(out / "Moon.blend"), use_scripts=False)
    orig, source = readscene(1)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = FPS
    # The importer’s optional icosphere is a bone widget, not part of the asset.
    flags = {"disable_bone_shape": True} if "disable_bone_shape" in bpy.ops.import_scene.gltf.get_rna_type().properties else {}
    bpy.ops.import_scene.gltf(filepath=str(out / "Moon.glb"), **flags)
    loaded, replay = readscene(0)
    diff = float(abs(orig - loaded).max())
    report = dict(
        samples=N + 1, components=len(plan()["bindings"]), source=source, glb=replay, max_aabb_delta_m=diff
    )
    save_json("roundtrip.json", report)
    assert diff < 0.00005, report


if __name__ == "__main__":
    if "bpy" in sys.modules:
        task, destination = sys.argv[sys.argv.index("--") + 1 :]
        out = Path(destination).resolve()
        {"sculpt": sculpt, "animate": animate, "verify": verify}[task]()
    else:
        build()
