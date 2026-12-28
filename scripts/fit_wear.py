#!/usr/bin/env python3
"""Transfer skin weights in the undeformed world-space cage, without touching the input."""
import argparse
import json
import math
import os
import sys
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
if __name__ == "__main__" and "bpy" not in sys.modules:
    from studio import run
    run(Path(__file__).resolve(), *sys.argv[1:])
    sys.exit(0)

import bpy
from mathutils.bvhtree import BVHTree


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    out = {}
    for key, value in pairs:
        require(key not in out, f"计划重复字段 {key}")
        out[key] = value
    return out


def name(value):
    return isinstance(value, str) and bool(value.strip())


def limits(spec, base):
    dist = spec.get("max_distance", base.get("max_distance"))
    count = spec.get("max_influences", base.get("max_influences", 4))
    require(type(dist) in (int, float) and math.isfinite(dist) and dist > 0,
            "max_distance 必须为有限正数，按世界坐标计算")
    require(type(count) is int and 1 <= count <= 4, "max_influences 需为 1 到 4 的整数")
    for attr in ("min_surface_weight","min_kept_weight"):
        floor = spec.get(attr,base.get(attr,0.0))
        require(type(floor) in (int,float) and 0<=floor<=1, f"{attr} 应在 0 到 1 之间")
    return dist, count


def read_plan(path):
    plan = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    require(isinstance(plan, dict) and plan.get("schema") == "wear-plan/1", "需要 wear-plan/1 计划")
    common = {"source", "max_distance", "max_influences", "min_surface_weight", "min_kept_weight"}
    require(set(plan) <= common | {"schema", "armature", "targets"}, "计划有未知字段")
    require(name(plan.get("source")) and ("armature" not in plan or name(plan["armature"])),
            "需要有效源网格名和可选骨架名")
    limits(plan, {})
    require(isinstance(plan.get("targets"), list) and plan["targets"], "targets 不能为空")
    seen = set()
    for row in plan["targets"]:
        require(isinstance(row, dict) and set(row) <= common | {"mesh", "bones"}, "目标字段无效")
        require(name(row.get("mesh")) and name(row.get("source", plan["source"])), "目标或源网格名无效")
        require(row["mesh"] not in seen, f"目标重复 {row['mesh']}")
        seen.add(row["mesh"])
        if "bones" in row:
            bones = row["bones"]
            require(isinstance(bones, list) and bones and all(map(name, bones))
                    and len(set(bones)) == len(bones), f"{row['mesh']} 候选骨为空、重复或无效")
        limits(row, plan)
    return plan


def get_mesh(key):
    obj = bpy.context.view_layer.objects.get(key)
    require(obj and obj.type == 'MESH' and obj.mode == 'OBJECT' and obj.data.vertices,
            f"{key} 应为活动视图层中非空、对象模式的网格")
    require(not (obj.library or obj.data.library or obj.override_library or obj.data.override_library),
            f"{key} 请先在副本中本地化网格")
    parent = obj
    while parent:
        require(not parent.parent or parent.parent_type == 'OBJECT', f"{key} 存在骨骼或顶点父级")
        require(not parent.constraints and (parent.type == 'ARMATURE' or not parent.animation_data),
                f"{key} 对象或父级存在动画或约束，请准备静止副本")
        parent = parent.parent
    det = obj.matrix_world.to_3x3().determinant()
    require(math.isfinite(det) and det != 0, f"{key} 变换不可逆")
    return obj


def cage(obj):
    # Never use evaluated_get() for fitting. A loaded action may already pose the source.
    keys = obj.data.shape_keys
    coords = keys.reference_key.data if keys else obj.data.vertices
    require(len(coords) == len(obj.data.vertices), f"{obj.name} 基础形态键顶点数不符")
    verts = [obj.matrix_world @ v.co for v in coords]
    require(all(math.isfinite(x) for p in verts for x in p), f"{obj.name} 坐标非有限")
    return verts


def barycentric(point, a, b, c):
    u, v, p = b - a, c - a, point - a
    normal = u.cross(v)
    beta = p.cross(v).dot(normal) / normal.length_squared
    gamma = u.cross(p).dot(normal) / normal.length_squared
    raw = (1.0 - beta - gamma, beta, gamma)
    require(all(math.isfinite(s) and -1e-4 <= s <= 1.0001 for s in raw),
            "最近三角形数值不稳定，请清理极瘦三角形或将工作副本移近原点")
    positive = [max(0., s) for s in raw]
    total = sum(positive)
    return [s / total for s in positive]


class Surface:
    def __init__(self, key, arm_name):
        obj = get_mesh(key)
        mods = [m for m in obj.modifiers if m.type == 'ARMATURE']
        require(len(mods) == 1 and mods[0].object, f"{key} 需要唯一且有效的骨架修改器")
        mod = mods[0]
        self.rig = mod.object
        require(self.rig.type == 'ARMATURE' and self.rig.name in bpy.context.view_layer.objects
                and (not arm_name or self.rig.name == arm_name), f"{key} 骨架不匹配或不在视图层")
        det = self.rig.matrix_world.to_3x3().determinant()
        require(math.isfinite(det) and det != 0 and self.rig.mode != 'EDIT', "骨架变换不可逆或仍在编辑")
        require(mod.use_vertex_groups and not mod.use_bone_envelopes and not mod.vertex_group
                and mod.show_viewport and mod.show_render, f"{key} 需启用纯顶点组蒙皮，不支持包络或修改器遮罩")
        require(not obj.parent or obj.parent.type != 'ARMATURE' or obj.parent == self.rig,
                f"{key} 的父骨架和蒙皮骨架不一致")
        self.preserve_volume = mod.use_deform_preserve_volume
        self.bones = [b.name for b in self.rig.data.bones if b.use_deform]
        group_names = {g.index: g.name for g in obj.vertex_groups if g.name in self.bones}
        self.weights = []
        for i, vert in enumerate(obj.data.vertices):
            row = [(group_names[g.group], g.weight) for g in vert.groups if g.group in group_names]
            require(all(math.isfinite(w) and 0 <= w <= 1 for _, w in row), f"{key} 顶点 {i} 权重非法")
            total = sum(w for _, w in row)
            self.weights.append([(k, w / total) for k, w in row if w and total > 1e-8])
        self.coords = cage(obj)
        obj.data.calc_loop_triangles()
        self.tris = []
        for tri in obj.data.loop_triangles:
            ids = tuple(tri.vertices)
            a, b, c = [self.coords[i] for i in ids]
            if (b - a).cross(c - a).length_squared > 0:
                self.tris.append(ids)
        require(self.tris, f"{key} 缺少非退化三角面")
        self.tree = BVHTree.FromPolygons(self.coords, self.tris, all_triangles=True)

    def fit(self, row, base):
        obj = get_mesh(row["mesh"])
        key = obj.name
        require(not any(m.type == 'ARMATURE' for m in obj.modifiers) and not obj.find_armature()
                and not (obj.parent and obj.parent.type == 'ARMATURE'), f"{key} 已绑定骨架或已有骨架修改器")
        require(not any(m.type in {'MESH_DEFORM', 'SURFACE_DEFORM', 'HOOK', 'CLOTH', 'LATTICE'}
                        for m in obj.modifiers), f"{key} 已有其他变形绑定或模拟，请先隔离未绑定副本")
        conflicts = [g.name for g in obj.vertex_groups if g.name in self.rig.data.bones]
        require(not conflicts, f"{key} 已有骨骼同名组 {conflicts}，拒绝覆盖")
        require(obj.data.users == 1, f"{key} 共享网格数据，请先在副本中转为单用户")
        distance, cap = limits(row, base)
        order = {k: i for i, k in enumerate(row.get("bones", self.bones))}
        invalid = set(order).difference(self.bones)
        require(order and not invalid, f"{key} 缺失或不可变形的候选骨 {sorted(invalid)}")
        # Explicit anatomical mask. Do not amplify the tiny weight of an unrelated limb.
        minimum = row.get("min_surface_weight",base.get("min_surface_weight",0.))
        floor = row.get("min_kept_weight",base.get("min_kept_weight",0.))
        tris,tree = self.tris,self.tree
        if minimum:
            candidates=[sum(w for b,w in links if b in order)+1e-7>=minimum for links in self.weights]
            tris=[tri for tri in self.tris if all(candidates[j] for j in tri)]
            require(tris, f"{key} 无满足 min_surface_weight 的三角面，先核对候选部位")
            tree=BVHTree.FromPolygons(self.coords,tris,all_triangles=True)
        result = []
        report = dict(mesh=key, filtered_source_faces=len(self.tris)-len(tris), kept_floor=floor, surface_floor=minimum, source=row.get("source", base["source"]), vertices=len(obj.data.vertices),
                      distance_limit=distance, influence_limit=cap, max_distance=0., max_influences=0,
                      truncated_vertices=0, min_kept_weight=1., max_weight_error=0.,
                      farthest_vertex=0, least_kept_vertex=0)
        for i, co in enumerate(cage(obj)):
            point, _, hit, dist = tree.find_nearest(co)
            require(hit is not None and math.isfinite(dist), f"{key} 顶点 {i} 找不到有效表面")
            # BVH coordinates are float32. Include a point exactly on the configured boundary.
            require(dist <= distance * (1 + 1e-6), f"{key} 顶点 {i} 距离 {dist:.8g} 超过上限 {distance:.8g}")
            if dist > report["max_distance"]:
                report.update(max_distance=dist, farthest_vertex=i)
            tri = tris[hit]
            factors = barycentric(point, *(self.coords[j] for j in tri))
            weights = {}
            for j, factor in zip(tri, factors):
                if factor <= 1e-8:
                    continue
                require(self.weights[j], f"{key} 顶点 {i} 引用未蒙皮源顶点 {j}")
                for bone, w in self.weights[j]:
                    if bone in order:
                        weights[bone] = weights.get(bone, 0.) + factor * w
            ranked = sorted((k for k, w in weights.items() if w > 1e-7),
                            key=lambda k: (-weights[k], order[k]))
            require(ranked, f"{key} 顶点 {i} 最近三角面无候选骨有效权重")
            report["truncated_vertices"] += int(len(ranked) > cap)
            kept = ranked[:cap]
            total = sum(weights[k] for k in kept)
            require(total+1e-7>=floor, f"{key} 顶点 {i} 保留权重 {total:.6f} 小于 {floor}，拒绝放大")
            if total < report["min_kept_weight"]:
                report.update(min_kept_weight=total, least_kept_vertex=i)
            result.append([(k, weights[k] / total) for k in kept])
        report["bones"] = sorted({k for weights in result for k, _ in weights})
        return obj, self, result, report


def apply_weights(obj, surface, rows, report):
    matrix = obj.matrix_world.copy()
    groups = {k: obj.vertex_groups.new(name=k) for k in report["bones"]}
    require(all(g.name == k for k, g in groups.items()), f"{obj.name} 骨名被改写")
    for i, weights in enumerate(rows):
        for k, w in weights:
            groups[k].add([i], w, 'REPLACE')
    mod = obj.modifiers.new("Wear", 'ARMATURE')
    mod.object = surface.rig
    mod.use_vertex_groups = True
    mod.use_bone_envelopes = False
    mod.use_deform_preserve_volume = surface.preserve_volume
    if len(obj.modifiers) > 1:
        obj.modifiers.move(len(obj.modifiers) - 1, 0)
    bpy.context.view_layer.update()
    require(obj.matrix_world == matrix and obj.find_armature() == surface.rig, f"{obj.name} 绑定或变换异常")
    indices = {g.index for g in groups.values()}
    for i, v in enumerate(obj.data.vertices):
        weights = [g.weight for g in v.groups if g.group in indices]
        err = abs(sum(weights) - 1.)
        require(err <= 1e-6 and len(weights) == len(rows[i]) <= report["influence_limit"],
                f"{obj.name} 顶点 {i} 权重写入校验失败")
        report["max_weight_error"] = max(err, report["max_weight_error"])
        report["max_influences"] = max(len(weights), report["max_influences"])
    return report


def transfer(plan):
    bpy.context.view_layer.update()
    src = Surface(plan["source"], plan.get("armature"))
    cache = {plan["source"]: src}
    pending = []
    for row in plan["targets"]:
        key = row.get("source", plan["source"])
        if key not in cache:
            cache[key] = Surface(key, src.rig.name)
        pending.append(cache[key].fit(row, plan))
    reports = [apply_weights(*job) for job in pending]
    return dict(schema="wear-report/1", status="pass", armature=src.rig.name, source=plan["source"],
                blender=bpy.app.version_string, targets=reports, vertices=sum(r["vertices"] for r in reports))


def save(out, report, data):
    # Stage each file beside its destination. link() fails if someone creates that name meanwhile.
    token = uuid.uuid4().hex
    tmp = out.with_name(".wear-" + token + ".blend")
    info = report.with_name(".wear-" + token + ".json")
    try:
        with info.open("x", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2, allow_nan=False)
            fp.write("\n")
        ok = bpy.ops.wm.save_as_mainfile(filepath=str(tmp), copy=True, check_existing=False, relative_remap=True)
        require("FINISHED" in ok, "保存副本失败")
        os.link(tmp, out)
        try:
            os.link(info, report)
        except BaseException:
            if os.path.samefile(tmp, out):
                out.unlink()
            raise
    finally:
        tmp.unlink(missing_ok=True)
        info.unlink(missing_ok=True)


def main(argv):
    require(bpy.app.background, "请用 studio.run 在独立后台 Blender 运行")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    a = parser.parse_args(argv)
    src = a.input.expanduser().absolute()
    out = a.out.expanduser().absolute()
    report = (a.report or out.with_suffix(".json")).expanduser().absolute()
    require(src.is_file() and src.suffix.lower() == ".blend", "需要输入 .blend 文件")
    require(out not in report.parents and report not in out.parents, "输出和报告不能互为父路径")
    for path, ext in ((out, ".blend"), (report, ".json")):
        require(path.suffix.lower() == ext and not os.path.lexists(path), f"请使用未占用的 {ext} 路径 {path}")
    plan = read_plan(a.plan.expanduser().absolute())
    ok = bpy.ops.wm.open_mainfile(filepath=str(src), load_ui=False, use_scripts=False)
    require("FINISHED" in ok, "打开 .blend 失败")
    data = transfer(plan)
    for path in (out, report):
        path.parent.mkdir(parents=True, exist_ok=True)
    save(out, report, data)
    print(f"WEAR PASS {len(data['targets'])} 件，{data['vertices']} 顶点 -> {out} / {report}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])
