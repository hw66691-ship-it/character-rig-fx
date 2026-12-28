"""Bake one diagnostic NLA clip on a copy of a static Blender armature.

Run inside Blender, e.g. -b --factory-startup --disable-autoexec --python-exit-code 1
-P scripts/pose_test.py -- --input bound.blend --out trial.blend [--plan poses.json].
An omitted plan selects a few weighted joints for small local-axis excursions.
These are skinning probes, never a performance or an anatomical range estimate.
"""
import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

import bpy
import numpy as np  # Bundled with Blender
from mathutils import Quaternion

NAME = "PoseTest"
FPS = 30
AXES = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def source(scene, plan):
    rigs = [o for o in scene.objects if o.type == 'ARMATURE'
            and o.name == plan.get("armature", o.name)]
    require(len(rigs) == 1, "需要唯一的骨架对象。多骨架时请在计划中填写 armature 对象名")
    rig = rigs[0]
    require(not rig.library and not rig.data.library, "请先将链接骨架本地化到副本")
    require(rig.data.pose_position == 'POSE', "请将骨架切到姿势位置后另存副本")
    meshes = [m for m in scene.objects if m.type == 'MESH' and any(
        mod.type == 'ARMATURE' and mod.object == rig and mod.show_viewport for mod in m.modifiers)]
    require(meshes, "没有找到已启用该骨架修改器的网格")
    for block in [rig, rig.data, *meshes, *(m.data.shape_keys for m in meshes if m.data.shape_keys)]:
        ad = block.animation_data
        require(not ad or not (ad.action or ad.nla_tracks or ad.drivers),
                f"{block.name} 已有动画、轨道或驱动，请改用静态绑定副本")
    require(NAME not in bpy.data.actions, f"文件已含 {NAME} 动作，请使用未测试的副本")
    return rig, meshes


def automatic(rig, meshes):
    """Rank direct, positive vertex-group weights, avoiding root translations."""
    score = {b.name: 0. for b in rig.data.bones if b.use_deform and b.parent}
    for mesh in meshes:
        groups = {g.index: g.name for g in mesh.vertex_groups if g.name in score}
        for v in mesh.data.vertices:
            for entry in v.groups:
                name = groups.get(entry.group)
                if name and entry.weight > 0:
                    score[name] += entry.weight
    selected = sorted((n for n in score if score[n] > 0), key=lambda n: (-score[n], n))[:4]
    require(selected, "找不到有顶点权重的非根变形骨。可用 --plan 指定实际控制骨")
    return [{"bone": n, "axis": "X", "degrees": angle}
            for n in selected for angle in (18, -18)]


def settings(plan, rig, meshes):
    steps = plan["steps"] if "steps" in plan else automatic(rig, meshes)
    require(isinstance(steps, list) and steps, "steps 应是非空数组")
    for i, step in enumerate(steps):
        require(isinstance(step, dict) and set(step) == {"bone", "axis", "degrees"},
                f"步骤 {i+1} 应包含 bone、axis 和 degrees")
        name, axis, angle = step["bone"], step["axis"], step["degrees"]
        require(isinstance(name, str) and name in rig.pose.bones, f"步骤 {i+1} 找不到骨骼 {name}")
        require(isinstance(axis, str) and axis in AXES, f"{name} 的局部轴应为 X、Y 或 Z")
        require(number(angle) and 0 < abs(angle) <= 180, f"{name} 的角度应在 ±180 度内且非零")
    seconds = plan.get("step_seconds", 1.2)
    require(number(seconds) and .2 <= seconds <= 1048574/FPS, "每步至少 0.2 秒，且不得超出 Blender 帧范围")
    length = round(seconds*FPS/2)*2
    require(length*len(steps) <= 1048574, "压力测试超出 Blender 帧范围")
    limit = plan.get("stretch_limit", 1.6)
    require(number(limit) and limit > 1, "stretch_limit 应大于 1，按边长倍数计算")
    measure = plan.get("measure", True)
    require(type(measure) is bool, "measure 仅接受 true 或 false")
    return steps, length, limit, measure


def bake(scene, rig, steps, length):
    """The local rotation of every untested joint stays at its input pose."""
    scene.render.fps, scene.render.fps_base = FPS, 1.
    scene.frame_start, scene.frame_end = 0, len(steps)*length
    scene.use_preview_range = False
    ad = rig.animation_data_create()
    ad.use_nla = True
    action = bpy.data.actions.new(NAME)
    slot = action.slots.new("OBJECT", rig.name)
    layer = action.layers.new("Diagnostic only")
    bag = layer.strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
    joints = {}
    peaks = []
    for index, step in enumerate(steps):
        name = step["bone"]
        bone = rig.pose.bones[name]
        if name not in joints:
            bone.rotation_mode = 'QUATERNION'
            neutral = bone.rotation_quaternion.normalized()
            joints[name] = (neutral, {0: neutral, scene.frame_end: neutral})
        neutral, keys = joints[name]
        start = index*length
        peak = start + length//2
        marker = f'{index+1:02d} · {name} · {step["axis"]}{step["degrees"]:+g}°'
        scene.timeline_markers.new(marker, frame=peak)
        for i in range(length+1):
            scale = .5-.5*math.cos(math.tau*i/length)
            angle = math.radians(step["degrees"])*scale
            keys[start+i] = neutral @ Quaternion(AXES[step["axis"]], angle)
        peaks.append(dict(step, start_frame=start, peak_frame=peak,
                          peak_s=peak/FPS, end_frame=start+length))

    for name, (_, keys) in joints.items():
        path = rig.pose.bones[name].path_from_id("rotation_quaternion")
        ordered = sorted(keys.items())
        for component in range(4):
            curve = bag.fcurves.new(path, index=component, group_name=name)
            curve.keyframe_points.add(len(ordered))
            data = [v for frame,q in ordered for v in (frame, q[component])]
            curve.keyframe_points.foreach_set("co", data)
            for point in curve.keyframe_points:
                point.interpolation = 'LINEAR'
            curve.update()

    track = ad.nla_tracks.new()
    track.name = NAME
    strip = track.strips.new(NAME, 0, action)
    strip.action_slot = slot
    strip.extrapolation = 'NOTHING'
    strip.blend_type = 'REPLACE'
    return peaks


def geometry(mesh, graph):
    """World-space positions and evaluated edge indices, including modifiers."""
    current = mesh.evaluated_get(graph)
    v, e = current.data.vertices, current.data.edges
    xyz = np.empty(3*len(v), dtype=np.float32)
    edges = np.empty(2*len(e), dtype=np.int32)
    v.foreach_get("co", xyz)
    e.foreach_get("vertices", edges)
    world = np.asarray(current.matrix_world, dtype=np.float64)
    points = xyz.reshape(-1, 3) @ world[:3,:3].T + world[:3,3]
    return points, edges.reshape(-1, 2)


def compare(neutral, peak, limit):
    a, edges = neutral
    b, current = peak
    row = {"vertices": len(b), "nonfinite_vertices": int((~np.isfinite(b).all(axis=1)).sum()),
           "same_topology": a.shape == b.shape and np.array_equal(edges,current)}
    if not row["same_topology"] or not len(b):
        return row
    valid = np.isfinite(a).all(axis=1) & np.isfinite(b).all(axis=1)
    if valid.any():
        distance = np.linalg.norm(b[valid]-a[valid], axis=1)
        row["max_displacement"] = float(distance.max())
    eligible = edges[valid[edges].all(axis=1)]
    x, y = eligible.T
    rest = np.linalg.norm(a[x]-a[y], axis=1)
    keep = rest > 0
    row["skipped_edges"] = int(len(edges)-keep.sum())
    if keep.any():
        ratio = np.linalg.norm(b[x[keep]]-b[y[keep]], axis=1)/rest[keep]
        row["max_edge_ratio"] = float(ratio.max())
        row["edges_over_limit"] = int((ratio > limit).sum())
        row["worst_edge_vertices"] = eligible[keep][int(ratio.argmax())].tolist()
    return row


def measure_peaks(scene, meshes, peaks, report):
    scene.frame_set(0)
    graph = bpy.context.evaluated_depsgraph_get()
    neutral = {m.name: geometry(m,graph) for m in meshes}
    report["neutral_nonfinite_vertices"] = {
        n: int((~np.isfinite(points).all(axis=1)).sum()) for n,(points,_) in neutral.items()}
    for step in peaks:
        scene.frame_set(step["peak_frame"])
        graph = bpy.context.evaluated_depsgraph_get()
        rows = step["meshes"] = {}
        for m in meshes:
            row = rows[m.name] = compare(neutral[m.name], geometry(m,graph), report["stretch_limit"])
            if (report["neutral_nonfinite_vertices"][m.name] or row["nonfinite_vertices"]
                    or not row["same_topology"] or not row["vertices"] or row.get("edges_over_limit",0)):
                report["flagged"].append({"peak_frame":step["peak_frame"], "mesh":m.name})
        if not any(row.get("max_displacement",0) > 0 for row in rows.values()):
            report["warnings"].append(f'第 {step["peak_frame"]} 帧未测到网格位移，请检查骨骼、权重和约束')
    scene.frame_set(0)


def publish(dest, sidecar, report):
    """Keep relative asset paths correct. An existing file is never replaced."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name("."+uuid4().hex+".blend")
    with ExitStack() as undo:
        undo.callback(temp.unlink, missing_ok=True)
        result = bpy.ops.wm.save_as_mainfile(filepath=str(temp), copy=True, relative_remap=True, compress=True)
        require('FINISHED' in result, "无法生成测试副本")
        with sidecar.open("x", encoding="utf-8") as f:
            undo.callback(sidecar.unlink, missing_ok=True)
            json.dump(report, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
        with temp.open("rb") as src, dest.open("xb") as out:
            undo.callback(dest.unlink, missing_ok=True)
            shutil.copyfileobj(src, out)
        temp.unlink()
        undo.pop_all()


def main(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--plan", type=Path)
    args = p.parse_args(argv)
    src = args.input.expanduser().resolve(strict=True)
    dest = args.out.expanduser().absolute()
    require(src.suffix.lower() == dest.suffix.lower() == ".blend", "输入和输出均应为 .blend")
    side = dest.with_suffix(".pose.json")
    for file in (dest, side):
        if os.path.lexists(file):
            raise FileExistsError(f"为保留现有文件，请换一个输出名 {file}")
    plan = {}
    if args.plan:
        plan = json.loads(args.plan.expanduser().read_text(encoding="utf-8-sig"))
        require(isinstance(plan,dict) and plan.get("schema") == "pose-test/1", "需要 pose-test/1 计划")
        require(not set(plan)-{"schema","armature","steps","step_seconds","measure","stretch_limit"},
                "计划中存在未知字段，请核对拼写")
    bpy.ops.wm.open_mainfile(filepath=str(src), use_scripts=False, load_ui=False)
    scene = bpy.context.scene
    rig, meshes = source(scene,plan)
    steps, length, limit, measure = settings(plan,rig,meshes)
    peaks = bake(scene,rig,steps,length)
    report = {
        "schema":"pose-report/1", "clip":NAME, "armature":rig.name,
        "purpose":"仅用于绑定压力测试，局部轴和角度不代表角色表演或生理活动范围。",
        "selection":"manual" if "steps" in plan else "weighted", "fps":FPS,
        "step_seconds":length/FPS, "duration_s":scene.frame_end/FPS, "steps":peaks,
        "measure":measure, "stretch_limit":limit, "warnings":[], "flagged":[],
        "limits":"仅检查中性帧与每步峰值。位移按 Blender 世界单位计。"
                 "边长倍率为峰值与中性帧之比，超过阈值仅提示复查。"
                 "不检测穿插、面翻转、体积损失或峰值间的异常。"
                 "拓扑不一致时跳过差分，零长和非有限边不计。"
    }
    if measure:
        measure_peaks(scene,meshes,peaks,report)
    scene.frame_set(0)
    publish(dest,side,report)
    count = len(report.get("flagged",[]))
    result = f"{count} 处网格需复查" if measure else "未测量网格"
    print(f"仅用于绑定压力测试 · {NAME} · {len(peaks)} 步 · {result} · {side}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--")+1:])
