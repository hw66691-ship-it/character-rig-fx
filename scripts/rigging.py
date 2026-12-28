"""Build a deform armature for *static* meshes, from explicit world-space landmarks.
Blender background process only. Nothing is committed until every mesh passes.
"""
import math
import bpy
import numpy as np
from mathutils import Vector


def require(ok, message):
    if not ok:
        raise ValueError(message)


def coords(v):
    return (isinstance(v, list) and len(v) == 3 and
            all(type(x) in (float, int) and math.isfinite(x) for x in v))


def validate(plan, meshes):
    require(isinstance(plan, dict) and plan.get("schema") == "rig-plan/1", "需要 rig-plan/1")
    require(not any(o.type=="ARMATURE" for o in bpy.context.scene.objects),
            "场景已有骨架。本命令仅用于独立静模，请勿重绑已有资产")
    bones, routes = plan.get("bones"), plan.get("bindings")
    require(isinstance(bones, list) and bones, "骨架不能为空")
    require(isinstance(routes, dict) and routes, "请给每个物体指定候选骨")
    known, deform = set(), set()
    for b in bones:
        require(isinstance(b, dict), "无效的骨骼记录")
        n = b.get("name")
        require(isinstance(n, str) and n.strip() and len(n.encode()) <= 63 and
                not any(ord(c) < 32 for c in n) and n not in known, f"骨名重复、空白或过长 {n!r}")
        require("parent" in b and (b["parent"] is None or b["parent"] in known),
                f"{n} 的父骨不存在，请按父骨在前的顺序填写")
        require(coords(b.get("head")) and coords(b.get("tail")) and
                (Vector(b["tail"]) - Vector(b["head"])).length > 1e-6, f"{n} 骨长为零或坐标无效")
        require(type(b.get("deform", True)) is bool, f"{n} deform 必须是布尔值")
        r = b.get("radius", 1)
        require(type(r) in (int, float) and math.isfinite(r) and r > 0, f"{n} radius 必须大于零")
        require(type(b.get("roll", 0)) in (int, float) and math.isfinite(b.get("roll", 0)),
                f"{n} 的 roll 应为弧度")
        known.add(n)
        if b.get("deform", True):
            deform.add(n)
    require(deform, "缺少形变骨")
    require(meshes, "场景里没有网格")
    names = {m.name for m in meshes}
    require(not (routes.keys() - names - {"*"}), f"计划中存在未找到的物体 {routes.keys()-names-{'*'}}")
    for obj in meshes:
        keys = routes.get(obj.name, routes.get("*"))
        require(isinstance(keys, list) and keys and all(isinstance(n,str) and n in deform for n in keys)
                and len(set(keys)) == len(keys), f"{obj.name} 的候选骨为空、重复、缺失或含辅助骨")
        require(obj.data.vertices and obj.data.polygons, f"{obj.name} 无有效面片")
        require(abs(obj.matrix_world.determinant()) > 1e-12, f"{obj.name} 世界变换不可逆")
        require(not obj.library and not obj.data.library, f"{obj.name} 是链接资产，请先本地化副本")
        require(not obj.find_armature() and not any(m.type == "ARMATURE" for m in obj.modifiers),
                f"{obj.name} 已有骨架，请保留绑定并走检查或重定向")
        require(not set(obj.vertex_groups.keys()).intersection(known), f"{obj.name} 有同名顶点组，请先核对")
        require(not (obj.animation_data and (obj.animation_data.action or obj.animation_data.nla_tracks)),
                f"{obj.name} 含物体动画，请先保留源动画并整理静态副本")
        require(not obj.constraints and obj.parent_type == 'OBJECT',
                f"{obj.name} 依赖约束或特殊父级，请先烘焙独立静态副本")
    return bones, routes


def world_vertices(obj):
    xyz = np.empty(len(obj.data.vertices)*3, np.float32)
    obj.data.vertices.foreach_get("co", xyz)
    mat = np.array(obj.matrix_world)
    xyz = xyz.reshape(-1, 3) @ mat[:3, :3].T + mat[:3, 3]
    require(np.isfinite(xyz).all(), f"{obj.name} 顶点坐标无效")
    return xyz


def nearest_weights(v, lines):
    """Smooth transition near an articulated joint, with local thickness scale.

    Use the distance to the finite segment, not only the two landmarks.
    The radius ratio is bounded to keep a large cranium from taking the neck.
    Subtract row maxima before exp: even a remote point gets a finite result.
    """
    h = np.array([x["head"] for x in lines], dtype=float)
    vec = np.array([x["tail"] for x in lines], dtype=float) - h
    l2 = (vec*vec).sum(axis=1)
    rad = np.array([x.get("radius", math.sqrt(d)*.29) for x,d in zip(lines,l2)])
    ref = np.median(rad)
    widths = np.clip(rad, ref*.46, ref*1.72)
    weights = np.empty((len(v), len(lines)), np.float32)
    for i, (origin, tangent) in enumerate(zip(h,vec)):
        dv = v - origin
        u = np.clip((dv*tangent).sum(axis=1)/l2[i], 0., 1.)
        delta = dv - tangent[None,:] * u[:,None]
        weights[:,i] = -np.sqrt((delta*delta).sum(axis=1) + (.13*widths[i])**2)/(.32*widths[i])
    weights -= weights.max(axis=1, keepdims=True)
    np.exp(weights, out=weights)
    weights /= weights.sum(axis=1,keepdims=True)
    return weights


def smooth_and_limit(mesh, w, passes):
    if passes and len(mesh.edges):
        edges = np.empty(len(mesh.edges)*2,np.int32)
        mesh.edges.foreach_get("vertices", edges)
        x,y = edges.reshape(-1,2).T
        degree = np.bincount(edges, minlength=len(w))
        scale = (.32/np.maximum(degree,1)).astype(np.float32)
        for _ in range(passes):
            for k in range(w.shape[1]):
                a = w[:,k]
                avg = np.bincount(x,a[y],minlength=len(w)) + np.bincount(y,a[x],minlength=len(w))
                a += scale*(avg - degree*a)
    require(np.isfinite(w).all() and np.all(w.sum(axis=1)>1e-8), "存在未绑定顶点，请修正关节或更换绑法")
    # Stable ties are resolved by the candidate order in the plan.
    idx = np.argsort(-w,axis=1,kind="stable")[:,:4]
    keep = np.take_along_axis(w,idx,axis=1)
    keep[keep < .0001] = 0.
    keep /= keep.sum(axis=1,keepdims=True)
    require(np.isfinite(keep).all(), "归一失败，请检查骨骼半径")
    return idx, keep


def build_armature(plan):
    name = str(plan.get("name") or "Rig")
    data = bpy.data.armatures.new(name)
    arm = bpy.data.objects.new(name,data)
    bpy.context.scene.collection.objects.link(arm)
    arm["character_rig_fx"] = "rig-plan/1"
    arm.show_in_front = True
    data.display_type = "OCTAHEDRAL"
    bpy.ops.object.select_all(action='DESELECT')
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for entry in plan["bones"]:
        b = data.edit_bones.new(entry["name"])
        require(b.name == entry["name"], "骨名被 Blender 改写，请换更短或无冲突的名字")
        b.head, b.tail, b.roll = entry["head"], entry["tail"], entry.get("roll",0)
        b.use_deform = entry.get("deform", True)
        if entry["parent"] is not None:
            b.parent = data.edit_bones[entry["parent"]]
            b.use_connect = (b.head - b.parent.tail).length < 1e-7
        if "radius" in entry:
            b.head_radius = b.tail_radius = entry["radius"]
    bpy.ops.object.mode_set(mode="OBJECT")
    require(len(arm.data.bones)==len(plan["bones"]), "Blender 调整了骨架，检查尺寸")
    return arm


def bone_heat(obj, arm, names):
    """Get Blender heat weights on a temporary object. Preserve source metadata."""
    saved = [b.use_deform for b in arm.data.bones]
    tmp = obj.copy()
    tmp.data = obj.data.copy()
    bpy.context.scene.collection.objects.link(tmp)
    try:
        tmp.hide_set(False)
        tmp.hide_viewport = False
        for b in arm.data.bones:
            b.use_deform = b.name in names
        bpy.ops.object.select_all(action="DESELECT")
        for o in [tmp,arm]:
            o.select_set(True)
        bpy.context.view_layer.objects.active = arm
        result = bpy.ops.object.parent_set(type='ARMATURE_AUTO',keep_transform=True)
        require("FINISHED" in result, f"{obj.name} 热扩散失败")
        groups = {tmp.vertex_groups[n].index:i for i,n in enumerate(names) if n in tmp.vertex_groups}
        w = np.zeros((len(tmp.data.vertices),len(names)),np.float32)
        for v in tmp.data.vertices:
            for g in v.groups:
                if g.group in groups:
                    w[v.index,groups[g.group]] = g.weight
        require(np.all(w.sum(axis=1)>1e-7), f"{obj.name} 热扩散有空权重，请检查网格或试 envelope")
        return w
    finally:
        for b,old in zip(arm.data.bones,saved):
            b.use_deform = old
        data = tmp.data
        bpy.data.objects.remove(tmp,do_unlink=True)
        if data.users == 0:
            bpy.data.meshes.remove(data)


def bind(meshes, plan, method="envelope", passes=1):
    bones, routes = validate(plan, meshes)
    by_name = {b["name"]: b for b in bones}
    arm = build_armature(plan)
    report = []
    bpy.context.view_layer.update()
    # Detach children first. A parent's new transform should never move its child.
    matrices = [o.matrix_world.copy() for o in meshes]
    for obj,mat in zip(meshes,matrices):
        if obj.data.users>1:
            obj.data = obj.data.copy()
        obj.parent = None
        obj.matrix_world = mat
    bpy.context.view_layer.update()
    for obj,mat in zip(meshes,matrices):
        names = routes.get(obj.name, routes.get("*"))
        before = world_vertices(obj)
        require(np.max(np.abs(np.array(mat) - np.array(obj.matrix_world))) < 1e-5,
                f"{obj.name} 父级含剪切，先处理静态副本")
        require(len(before)*len(names) < 25_000_000,
                f"{obj.name} 候选骨过多，请按部件限骨或先做工作分辨率拓扑")
        if len(names) == 1:
            group = obj.vertex_groups.new(name=names[0])
            group.add(list(range(len(before))), 1., 'REPLACE')
            mixed, peak = 0, 1
        else:
            if method == "heat":
                w = bone_heat(obj,arm,names)
            else:
                w = nearest_weights(before,[by_name[n] for n in names])
            idx, keep = smooth_and_limit(obj.data, w, passes)
            nonzero = np.count_nonzero(keep,axis=1)
            mixed,peak = int((nonzero>1).sum()),int(nonzero.max())
            groups = [obj.vertex_groups.new(name=n) for n in names]
            for vi,(indices,values) in enumerate(zip(idx.tolist(),keep.tolist())):
                for k,a in zip(indices,values):
                    if a>0:
                        groups[k].add([vi],a,'REPLACE')
        obj.parent = arm
        obj.matrix_world = mat
        mod = obj.modifiers.new("Skin","ARMATURE")
        mod.object = arm
        mod.use_vertex_groups,mod.use_bone_envelopes = True,False
        report.append(dict(mesh=obj.name, vertices=len(before), blended=mixed, max_influences=peak))
    bpy.context.view_layer.update()
    for obj,mat in zip(meshes,matrices):
        require(np.max(np.abs(np.array(mat)-np.array(obj.matrix_world))) < 1e-5, f"{obj.name} 绑定发生静态偏移")
    bpy.ops.object.select_all(action='DESELECT')
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    return arm, report
