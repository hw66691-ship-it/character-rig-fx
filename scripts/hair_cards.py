#!/usr/bin/env python3
"""将五分区曲线变成有三角面上限的发片。Python 3.9+，不依赖 Blender。"""
import argparse
from array import array
from bisect import bisect_right
import heapq
import json
import math
import os
from pathlib import Path
import re
import sys

ZONES = ("head_hair", "mustache", "beard", "stubble", "eyebrows")
# Relative card widths. These are art controls in millimetres, not fibre diameters.
WIDTHS = (1.0, .24, .46, .09, .18)
SPACES = ("blenderZUpMeters", "ue5MetaHumanCentimeters", "threeYUpNormalized")
DEFAULT = dict(schema="hair-cards/1", maxTriangles=2400, segments=6,
               widthMm=12, tipRatio=.12, role="auto", groups={})


def number(x, label, lo=-1e10, hi=1e10, integer=False):
    if (isinstance(x, bool) or not isinstance(x, int if integer else (int, float))
            or not lo <= x <= hi or not math.isfinite(x)):
        raise ValueError(f"{label} 应为 {lo} 到 {hi} 的有限" + ("整数" if integer else "数值"))
    return x


def triple(v, label):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise ValueError(f"{label} 需要三个坐标")
    return tuple(number(x, label) for x in v)


def fields(obj, allowed, label):
    if not isinstance(obj, dict):
        raise ValueError(f"{label} 应为对象")
    unknown = set(obj).difference(allowed)
    if unknown:
        raise ValueError(f"{label} 未知字段 {unknown}")


def unique(items):
    result = {}
    for k, v in items:
        if k in result:
            raise ValueError(f"JSON 字段重复 {k}")
        result[k] = v
    return result


def invalid(value):
    raise ValueError(f"JSON 非有限值 {value}")


def settings(plan):
    if plan is None:
        plan = {}
    elif not isinstance(plan, dict):
        with Path(plan).expanduser().open(encoding="utf-8-sig") as f:
            plan = json.load(f, object_pairs_hook=unique, parse_constant=invalid)
    fields(plan, set(DEFAULT) | {"coordinateSpace", "unitScaleToMeters"}, "计划")
    cfg = {**DEFAULT, **plan}
    if cfg["schema"] != DEFAULT["schema"] or cfg["role"] not in ("auto", "strands", "guides"):
        raise ValueError("计划使用 hair-cards/1，role 可用 auto、strands、guides")
    number(cfg["maxTriangles"], "maxTriangles", 2, 2_000_000, True)
    number(cfg["segments"], "segments", 1, 64, True)
    number(cfg["widthMm"], "widthMm", .01, 1000)
    number(cfg["tipRatio"], "tipRatio", .01, .99)
    fields(cfg["groups"], ZONES, "groups")
    zones = {}
    for name, ratio in zip(ZONES, WIDTHS):
        opts = cfg["groups"].get(name, {})
        fields(opts, ("widthMm", "weight", "enabled"), name)
        if type(opts.get("enabled", True)) is not bool:
            raise ValueError(f"{name}.enabled 应为布尔值")
        zones[name] = dict(enabled=opts.get("enabled", True),
                           widthMm=number(opts.get("widthMm", cfg["widthMm"]*ratio), name+".widthMm", .0001, 1000),
                           weight=number(opts.get("weight", 1), name+".weight", .001, 1000))
    cfg["groups"] = zones
    return cfg


class Stream:
    """Consume one strand at a time, without retaining its colour array or a huge JSON tree."""
    decoder = json.JSONDecoder(object_pairs_hook=unique, parse_constant=invalid)

    def __init__(self, f):
        self.f, self.data, self.pos, self.eof = f, "", 0, False

    def fill(self):
        new = self.f.read(65536)
        self.data, self.pos = self.data[self.pos:] + new, 0
        self.eof = not new

    def peek(self):
        while True:
            while self.pos < len(self.data) and self.data[self.pos] in " \r\n\t":
                self.pos += 1
            if self.pos < len(self.data):
                return self.data[self.pos]
            if self.eof:
                return ""
            self.fill()

    def expect(self, token):
        if self.peek() != token:
            raise ValueError(f"JSON 缺少 {token}")
        self.pos += 1

    def value(self):
        self.peek()
        while True:
            try:
                val, end = self.decoder.raw_decode(self.data, self.pos)
            except json.JSONDecodeError:
                if self.eof:
                    raise
            else:
                if self.eof or (end < len(self.data) and self.data[end] in ",]}: \r\n\t"):
                    self.pos = end
                    return val
            if len(self.data)-self.pos > 8_388_608:
                raise ValueError("单条曲线或字段超过 8 MiB，请检查 JSON 结构")
            self.fill()

    def section(self, start, end):
        self.expect(start)
        if self.peek() != end:
            while True:
                yield
                if self.peek() == end:
                    break
                self.expect(",")
        self.expect(end)


def record(store, gid, role, pts, normal=None):
    data = store[gid][role]
    if all(pts[i] == pts[i % 3] for i in range(3, len(pts))):
        store[gid]["collapsed"] += 1
    else:
        data.append((pts, normal))


def read_json(f, store):
    stream, meta = Stream(f), {}
    counts = [0, 0]
    groups, sizes = set(), set()
    for _ in stream.section("{", "}"):
        key = stream.value()
        if not isinstance(key, str) or key in meta:
            raise ValueError("JSON 顶层键必须是唯一字符串")
        stream.expect(":")
        if key != "strands":
            meta[key] = stream.value()
            continue
        meta[key] = True
        for _ in stream.section("[", "]"):
            s = stream.value()
            if not isinstance(s, dict):
                raise ValueError("strands 中每项应为对象")
            gid = number(s.get("groom_group_id"), "groom_group_id", 0, 4, True)
            guide = number(s.get("groom_guide", 0), "groom_guide", 0, 1, True)
            pts = s.get("points")
            if not isinstance(pts, list) or len(pts) < 6 or len(pts) % 3:
                raise ValueError(f"第 {sum(counts)+1} 条 points 应为至少两点的扁平 xyz 数组")
            points = array("d", (number(v, "points") for v in pts))
            if "rootOrigin" in s and math.dist(triple(s["rootOrigin"], "rootOrigin"), points[:3]) > 1e-6:
                raise ValueError("rootOrigin 与首点不一致，请检查根梢顺序")
            norm = triple(s["rootProxyNormal"], "rootProxyNormal") if "rootProxyNormal" in s else None
            record(store, gid, "guides" if guide else "strands", points, norm)
            counts[guide] += 1
            groups.add(gid)
            sizes.add(len(pts)//3)
    if stream.peek() or meta.get("format") != "mesh2hair.curves.v3" or not sum(counts):
        raise ValueError("需要完整且非空的 mesh2hair.curves.v3 文件")
    if "pointsPerStrand" in meta and sizes != {number(meta["pointsPerStrand"], "pointsPerStrand", 2, 1_000_000, True)}:
        raise ValueError("pointsPerStrand 与曲线长度不符")
    for key, n in (("strandCount", counts[0]), ("renderStrandCount", counts[0]),
                   ("guideStrandCount", counts[1]), ("exportedStrandCount", sum(counts))):
        if key in meta and number(meta[key], key, 0, 100_000_000, True) != n:
            raise ValueError(f"{key} 与实际曲线数量不符")
    if "exportedGroupIds" in meta:
        ids = meta["exportedGroupIds"]
        if not isinstance(ids, list) or not groups.issubset(number(i, "exportedGroupIds", 0, 4, True) for i in ids):
            raise ValueError("exportedGroupIds 与曲线分区不符")
    if "coordinateSpace" not in meta:
        raise ValueError("缺少 coordinateSpace")
    return meta


def read_obj(f, store):
    xyz, label, info = array("d"), "head_hair", {"format": "OBJ v+l"}
    for row, line in enumerate(f, 1):
        raw = line.strip()
        if raw.startswith("# Coordinate Space:"):
            space = raw.split(":", 1)[1].strip().split(" ")[0]
            if info.get("coordinateSpace", space) != space:
                raise ValueError("OBJ 坐标声明冲突")
            info["coordinateSpace"] = space
        tokens = raw.partition("#")[0].split()
        if not tokens:
            continue
        kind, vals = tokens[0], tokens[1:]
        if kind in ("o", "g"):
            label = " ".join(vals)
        elif kind == "v":
            if len(vals) != 3:
                raise ValueError(f"OBJ 第 {row} 行需要 xyz")
            xyz.extend(number(float(v), f"OBJ v 第 {row} 行") for v in vals)
        elif kind == "l":
            match = re.fullmatch(r"(?:groom_)?([a-z_]+?|[0-4])(?:_(guides|strands))?", label)
            if not match or match[1] not in ZONES + ("0", "1", "2", "3", "4"):
                raise ValueError(f"OBJ 第 {row} 行未知分区 {label!r}")
            if len(vals) < 2:
                raise ValueError(f"OBJ 第 {row} 行折线点不足")
            pts = array("d")
            for token in vals:
                if not re.fullmatch(r"[+-]?\d+(?:/[+-]?\d+)?", token):
                    raise ValueError(f"OBJ 第 {row} 行索引无效")
                k = int(token.split("/")[0])
                i = k-1 if k > 0 else len(xyz)//3 + k
                if k == 0 or not 0 <= i < len(xyz)//3:
                    raise ValueError(f"OBJ 第 {row} 行索引越界")
                pts.extend(xyz[3*i:3*i+3])
            gid = int(match[1]) if match[1].isdigit() else ZONES.index(match[1])
            record(store, gid, match[2] or "strands", pts)
        elif kind not in {"s", "vt", "vn", "usemtl", "mtllib"}:
            raise ValueError(f"OBJ 第 {row} 行仅支持导线文件，遇到 {kind}")
    return info


def transform(meta, cfg, notes):
    """Return Y-up metres for Blender's default Wavefront import."""
    if meta["format"] != "OBJ v+l" and ("coordinateSpace" in cfg or "unitScaleToMeters" in cfg):
        raise ValueError("JSON 自带坐标和单位，不允许用 OBJ 参数覆盖")
    if "coordinateSpace" in cfg and meta.get("coordinateSpace", cfg["coordinateSpace"]) != cfg["coordinateSpace"]:
        raise ValueError("计划与 OBJ 文件头的坐标空间冲突")
    space = meta.get("coordinateSpace", cfg.get("coordinateSpace"))
    if "coordinateSpace" not in meta and "coordinateSpace" not in cfg:
        space = SPACES[0]
        notes.append("OBJ 未声明坐标，按 Blender Z 向上、米读取")
    if space not in SPACES:
        raise ValueError(f"不支持的坐标空间 {space!r}")
    fixed = {SPACES[0]: 1., SPACES[1]: .01}.get(space)
    scale = number(meta.get("unitScaleToMeters", cfg.get("unitScaleToMeters", fixed)), "unitScaleToMeters", 1e-12, 1e8)
    if fixed and not math.isclose(fixed, scale):
        raise ValueError(f"{space} 单位比例应为 {fixed}")
    xf = meta.get("exportTransform", {})
    if not isinstance(xf, dict):
        raise ValueError("exportTransform 应为对象")
    offset = (0., 0., 0.)
    axes = None
    if space == SPACES[2]:
        axes = xf.get("targetImportFrame")
        if xf.get("unfittedFrame") == "sourceMesh":
            norm = meta.get("normalization")
            if not isinstance(norm, dict):
                raise ValueError("sourceMesh 缺少 normalization，不能恢复原点")
            scale = 1/number(norm.get("scale"), "normalization.scale", 1e-12, 1e12)
            offset = triple(norm.get("offset"), "normalization.offset")
            axes = xf.get("sourceImportFrame", "ue5InterchangeXZY")
        if axes not in (None, "ue5InterchangeXZY", "ue5XForwardZNegXY"):
            raise ValueError(f"未知三维导入坐标 {axes}")
        if meta["format"] == "OBJ v+l":
            notes.append("归一化 OBJ 只能按给定比例保留预览原点，恢复源模型位置请用 JSON")
    def rotate(x, y, z):
        if space == SPACES[0]:
            return x, z, -y
        if space == SPACES[1]:
            return -y, z, x
        if axes == "ue5InterchangeXZY":
            return -z, y, x
        return x, y, z
    def point(x, y, z):
        return rotate(x*scale-offset[0], y*scale-offset[1], z*scale-offset[2])
    return point, rotate, dict(space=space, unitScaleToMeters=scale, offset=list(offset), importFrame=axes)


def quotas(sources, cfg, notes):
    active = [i for i, rows in enumerate(sources) if rows]
    if not active:
        raise ValueError("没有可用的非零长度导线，请检查分区、role 或源数据")
    budget = cfg["maxTriangles"]//2
    if budget < len(active):
        raise ValueError(f"每个有效分区至少保留一张发片，maxTriangles 至少为 {2*len(active)}")
    steps = min(cfg["segments"], budget//len(active))
    if steps != cfg["segments"]:
        notes.append(f"为保留每个有效分区，纵向段数降至 {steps}")
    count = [int(bool(rows)) for rows in sources]
    priority = [cfg["groups"][name]["weight"]*math.sqrt(len(rows)) for name, rows in zip(ZONES, sources)]
    left = min(sum(map(len, sources)), budget//steps) - len(active)
    while left:
        i = max(active, key=lambda k: priority[k]/(1+count[k]) if count[k] < len(sources[k]) else -1)
        count[i] += 1
        left -= 1
    return count, steps


def spread(rows, want):
    """Bisect the widest occupied root cell. Dense patches cannot hide isolated locks."""
    if len(rows) == want:
        return rows
    roots = [tuple(r[0][:3]) for r in rows]
    cells = []

    def insert(ids):
        pts = [roots[i] for i in ids]
        bounds = [(min(axis), max(axis)) for axis in zip(*pts)]
        width, axis = max((b-a, j) for j, (a, b) in enumerate(bounds))
        center = tuple((a+b)*.5 for a, b in bounds)
        heapq.heappush(cells, (-width, -len(ids), ids[0], axis, center, ids))

    insert(list(range(len(rows))))
    while len(cells) < want:
        _, _, _, axis, center, ids = heapq.heappop(cells)
        low, high = [], []
        for i in ids:
            (low if roots[i][axis] < center[axis] else high).append(i)
        if not low or not high:
            cut = len(ids)//2
            low, high = ids[:cut], ids[cut:]
        insert(low)
        insert(high)
    chosen = [min(ids, key=lambda i: math.dist(roots[i], center)) for *_, center, ids in cells]
    return [rows[i] for i in sorted(chosen)]


def sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def plus(a, b, s=1.):
    return tuple(x+s*y for x, y in zip(a, b))


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def cross(a, b):
    return a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]


def unit(v):
    length = math.hypot(*v)
    if length < 1e-12:
        raise ValueError("导线局部折返或长度过小，无法生成稳定发片")
    return tuple(x/length for x in v)


def resample(pts, point, steps):
    path, arc = [], [0.]
    for p in zip(*[iter(pts)]*3):
        q = point(*p)
        if max(map(abs, q)) > 1e5:
            raise ValueError("换算后坐标超过 100 km，请核对单位")
        if path:
            gap = math.dist(path[-1], q)
            if gap < 1e-10:
                continue
            arc.append(arc[-1]+gap)
        path.append(q)
    if arc[-1] < 1e-7:
        raise ValueError("导线换算后不足 0.0001 mm，请检查单位")
    sampled = [path[0]]
    for i in range(1, steps):
        s = arc[-1]*i/steps
        k = bisect_right(arc, s)
        alpha = (s-arc[k-1])/(arc[k]-arc[k-1])
        sampled.append(plus(path[k-1], sub(path[k], path[k-1]), alpha))
    return sampled+[path[-1]], arc[-1]


def frames(path, normal):
    edges = [unit(sub(b, a)) for a, b in zip(path, path[1:])]
    mid = []
    for a, b in zip(edges, edges[1:]):
        if dot(a, b) < -.99999:
            raise ValueError("发束发生原路折返，请修复导线或提高 segments")
        mid.append(unit(plus(a, b)))
    tangents = [edges[0]] + mid + [edges[-1]]
    first = tangents[0]
    # The winding is side x tangent. Project each outward normal once,
    # then transport the frame without a world-up pole at a vertical lock.
    if not normal or math.hypot(*cross(first, normal)) < 1e-6:
        normal = (0., 0., 1.) if abs(first[2]) < .96 else (0., 1., 0.)
    side = unit(cross(first, normal))
    sides = [side]
    for a, b in zip(tangents, tangents[1:]):
        # Minimal rotation in the tangent plane, with a perpendicular
        # projection for a degenerate half turn.
        denom = 1+dot(a, b)
        vec = plus(side, plus(a, b), -dot(side, b)/denom) if denom > 1e-7 else plus(side, b, -dot(side, b))
        side = unit(vec)
        if dot(side, sides[-1]) < 0:
            side = tuple(-v for v in side)
        sides.append(side)
    return sides


def strip(row, point, rotate, steps, thickness, tip):
    pts, normal = row
    path, length = resample(pts, point, steps)
    sides = frames(path, rotate(*normal) if normal else None)
    # Bound the width by the available arc and by the tighter edge of
    # every bend. Shrinking the whole lock preserves monotonic taper.
    width = min(thickness, .71*length)
    for i, (a, b) in enumerate(zip(sides, sides[1:])):
        turn = math.dist(a, b)
        if turn > 1e-8:
            width = min(width, 1.27*math.dist(path[i], path[i+1])/turn)
    if width*tip < 1e-10:
        raise ValueError("发梢过细，无法可靠导出")
    rings = []
    for i, (p, v) in enumerate(zip(path, sides)):
        half = .5*width*(1-(1-tip)*(i/steps)**1.35)
        rings.append((plus(p, v, -half), plus(p, v, half)))
    for (a, b), (d, c) in zip(rings, rings[1:]):
        ab, ac, ad = sub(b, a), sub(c, a), sub(d, a)
        if dot(cross(ab, ac), cross(ac, ad)) <= 0:
            raise ValueError("发片局部翻折，请检查导线弯曲或提高 segments")
    return rings, width


def mesh(f, chosen, steps, cfg, info, point, rotate):
    f.write("# Hair cards | metres | Y up | Blender OBJ default -Z forward, Y up\n")
    f.write("# Strip UV  u=left..right  v=root..tip\n")
    idx, lo, hi = 1, [math.inf]*3, [-math.inf]*3
    for name, rows in zip(ZONES, chosen):
        if not rows:
            continue
        group = info["groups"][name]
        f.write(f"o Hair_{name}\ng Hair_{name}\ns 1\n")
        width = cfg["groups"][name]["widthMm"]*.001
        limits = [math.inf, 0]
        for row in rows:
            rings, size = strip(row, point, rotate, steps, width, cfg["tipRatio"])
            limits = min(limits[0], size), max(limits[1], size)
            for i, pair in enumerate(rings):
                for u, p in enumerate(pair):
                    for k, x in enumerate(p):
                        lo[k], hi[k] = min(lo[k], x), max(hi[k], x)
                    f.write("v " + " ".join(f"{v:.14g}" for v in p) + "\n")
                    f.write(f"vt {u} {i/steps:.9g}\n")
            for i in range(steps):
                k = idx+i*2
                f.write("f " + " ".join(f"{j}/{j}" for j in (k, k+1, k+3, k+2)) + "\n")
            idx += 2*(steps+1)
        group["rootWidthMmRange"] = [round(x*1000, 7) for x in limits]
        group["object"] = "Hair_"+name
    info["boundsMeters"] = [lo, hi]
    info["vertices"] = idx-1


def convert(source, out, plan=None, report=None):
    """Write a fresh OBJ plus JSON. Return the report dictionary."""
    src, obj = (Path(p).expanduser().absolute() for p in (source, out))
    dst = Path(report).expanduser().absolute() if report is not None else obj.with_suffix(".json")
    if src.suffix.lower() not in (".json", ".obj") or obj.suffix.lower() != ".obj" or dst.suffix.lower() != ".json":
        raise ValueError("输入应为 JSON 或 OBJ，发片输出为 .obj，报告为 .json")
    for p in (obj, dst):
        if os.path.lexists(p):
            raise FileExistsError(f"请使用新文件名，已存在 {p}")
    cfg, notes = settings(plan), []
    store = [dict(strands=[], guides=[], collapsed=0) for _ in ZONES]
    with src.open(encoding="utf-8-sig") as f:
        meta = (read_obj if src.suffix.lower() == ".obj" else read_json)(f, store)
    point, rotate, space = transform(meta, cfg, notes)
    sources, groups = [], {}
    for name, data in zip(ZONES, store):
        role = cfg["role"]
        if role == "auto":
            role = "strands" if data["strands"] else "guides"
        usable = data[role] if cfg["groups"][name]["enabled"] else []
        sources.append(usable)
        groups[name] = dict(strands=len(data["strands"]), guides=len(data["guides"]),
                            collapsed=data["collapsed"], selectedRole=role if usable else None)
        if data["collapsed"]:
            notes.append(f"{name} 忽略了 {data['collapsed']} 条零长度线")
    del store
    counts, steps = quotas(sources, cfg, notes)
    chosen = [spread(rows, n) for rows, n in zip(sources, counts)]
    del sources
    total = sum(counts)
    for name, n in zip(ZONES, counts):
        groups[name].update(cards=n, triangles=n*steps*2)
    info = dict(schema="hair-cards-report/1", input=src.name, output=obj.name,
                format=meta["format"], sourceFrame=space, outputFrame="Y_UP_METERS",
                maxTriangles=cfg["maxTriangles"], segments=steps, cards=total,
                tipRatio=cfg["tipRatio"], quads=total*steps, triangles=total*steps*2,
                groups=groups, warnings=notes)
    for p in (obj, dst):
        p.parent.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        with obj.open("x", encoding="utf-8", newline="\n") as f:
            created.append(obj)
            mesh(f, chosen, steps, cfg, info, point, rotate)
        with dst.open("x", encoding="utf-8", newline="\n") as f:
            created.append(dst)
            json.dump(info, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.write("\n")
    except BaseException:
        for p in created:
            p.unlink(missing_ok=True)
        raise
    return info


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path, help="Mesh-2-Hair v3 JSON 或含 v、l 的 OBJ")
    cli.add_argument("--out", type=Path, required=True, help="新发片 .obj")
    cli.add_argument("--plan", type=Path, help="可选的 hair-cards/1 设置")
    cli.add_argument("--report", type=Path, help="默认与发片同名的 .json")
    args = cli.parse_args(argv)
    try:
        info = convert(args.input, args.out, args.plan, args.report)
    except (OSError, ValueError, RecursionError, OverflowError) as exc:
        cli.error(str(exc))
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
