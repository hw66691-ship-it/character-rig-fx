"""Bake one evaluated Blender scene to a standalone FK armature and action."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

import bpy
from bpy_extras import anim_utils
from mathutils import Matrix
import numpy as np


def need(value, reason):
    if not value:
        raise ValueError(reason)


def distinct(pairs):
    data = {}
    for k, v in pairs:
        need(k not in data, f"计划的键重复 {k!r}")
        data[k] = v
    return data


def label(value, field):
    need(isinstance(value, str) and value.strip() and "\0" not in value, f"{field} 应为非空名称")
    return value


def options():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("input", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--report", type=Path)
    a = p.parse_args(sys.argv[sys.argv.index("--")+1:])
    a.report = a.report or a.out.with_suffix(".json")
    for k in ("input", "plan", "out", "report"):
        f = getattr(a, k).expanduser().absolute()
        setattr(a, k, f)
        suffix = ".blend" if k in ("input", "out") else ".json"
        need(f.suffix.lower() == suffix, f"{k} 需为 {suffix}")
        if k in ("input", "plan"):
            need(f.is_file(), f"找不到 {f.name}")
        else:
            need(not os.path.lexists(f), f"拒绝覆盖 {f.name}")
    doc = json.loads(a.plan.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct)
    need(isinstance(doc, dict) and doc.get("schema") == "bake-fk/1", "需要 bake-fk/1 计划")
    allowed = "schema armature root action frames output_armature rename parents strip_prefix allow_bbone_frames"
    unknown = set(doc).difference(allowed.split())
    need(not unknown, f"计划字段无法识别 {sorted(unknown)}")
    doc.setdefault("output_armature", "BakedFK")
    for k in ("armature", "root", "action", "output_armature"):
        label(doc.get(k), k)
    frames = doc.get("frames")
    need(isinstance(frames, list) and len(frames) == 2 and all(type(f) is int for f in frames)
         and -1048574 <= frames[0] < frames[1] <= 1048574, "frames 需要递增的两个整数帧号")
    for k in ("rename", "parents"):
        table = doc.setdefault(k, {})
        need(isinstance(table, dict), f"{k} 需要源骨名对应表")
        for n, v in table.items():
            label(n, k)
            label(v, k)
    need(isinstance(doc.setdefault("strip_prefix", ""), str), "strip_prefix 需要字符串")
    need(type(doc.setdefault("allow_bbone_frames", False)) is bool, "allow_bbone_frames 需要布尔值")
    return a, doc


def read_scene(path):
    status = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    need("FINISHED" in status, f"无法打开 {path.name}")
    return bpy.context.scene


def describe(arm, cfg):
    data = arm.data.bones
    root = cfg["root"]
    b = data.get(root)
    need(b is not None and b.parent is None, f"{root} 需要是存在的无父级运动根，请检查 root.001 等重名")
    deform = [b.name for b in data if b.use_deform]
    need(deform, "所选骨架没有变形骨")
    names = [root] + [n for n in deform if n != root]
    kept = set(names)
    for table in ("parents", "rename"):
        unknown = set(cfg[table]) - kept
        need(not unknown, f"{table} 只能引用根和变形骨，无法处理 {sorted(unknown)}")
    need(root not in cfg["parents"], "不得为运动根指定父骨")
    names_out = {}
    parents = {root: None}
    detached, via_helper = [], []
    for n in names:
        new = cfg["rename"].get(n, n.removeprefix(cfg["strip_prefix"]))
        names_out[n] = label(new, "输出骨名")
        if n == root:
            continue
        parent = data[n].parent
        direct = parent.name if parent else None
        while parent and parent.name not in kept:
            parent = parent.parent
        if parent is None:
            detached.append(n)
        if parent and parent.name != direct:
            via_helper.append(n)
        selected = cfg["parents"].get(n, parent.name if parent else root)
        need(selected in kept, f"{n} 的新父骨 {selected} 不在输出计划内")
        parents[n] = selected
    need(len(set(names_out.values())) == len(names), "剥离前缀或重命名后发生骨名冲突")
    if len(detached) > 1:
        need(set(detached) <= cfg["parents"].keys(),
             f"有多条独立变形链，请在 parents 明确各自父级 {detached}")
    done = {root}
    for n in names:
        seen = set()
        while n not in done:
            need(n not in seen, f"输出父链成环 {n}")
            seen.add(n)
            n = parents[n]
        done.update(seen)
    multi = [n for n in names if data[n].bbone_segments > 1]
    need(not multi or cfg["allow_bbone_frames"],
         f"多段 B-Bone 不能保留曲线蒙皮，确认仅需骨坐标时设 allow_bbone_frames=true {multi[:6]}")
    return dict(names=names_out, parents=parents, deform=deform, detached=detached,
                helper_paths=via_helper, bbone_frames_only=multi,
                omitted_roots=[b.name for b in data if not b.parent and b.name not in kept])


def validate_affine(mats, labels, frame):
    # The downstream FK retargeter requires unit scale and a proper rotation.
    need(np.isfinite(mats).all(), f"帧 {frame} 存在非有限变换")
    rot = mats[:, :3, :3]
    det = np.linalg.det(rot)
    if det.min() <= 0:
        raise ValueError(f"帧 {frame} {labels[det.argmin()]} 存在镜像或奇异变换")
    gram = rot.transpose(0, 2, 1) @ rot
    err = np.abs(gram - np.eye(3))
    i, j, k = np.unravel_index(err.argmax(), err.shape)
    if err[i, j, k] > 2e-5:
        kind = "剪切 shear" if np.max(err[:, (0, 0, 1), (1, 2, 2)]) > 2e-5 else "骨缩放或变化的对象缩放"
        raise ValueError(f"帧 {frame} {labels[i]} 检测到{kind}，请先制作刚性 FK 副本")
    return float(err[i, j, k])


def rigid(m):
    # Project only round-off on poses that have already passed validate_affine.
    u, _, vt = np.linalg.svd(m[..., :3, :3])
    return u @ vt


def clip_info(scene):
    r, u = scene.render, scene.unit_settings
    need(r.frame_map_old == r.frame_map_new, "请先应用场景时间重映射")
    need(r.fps > 0 and math.isfinite(r.fps_base) and r.fps_base > 0, "源帧率无效")
    need(math.isfinite(u.scale_length) and u.scale_length > 0, "场景单位比例无效")
    return dict(fps=r.fps, fps_base=r.fps_base, frames_per_second=r.fps / r.fps_base,
                units=u.system, length_unit=u.length_unit, meters_per_unit=u.scale_length)


def evaluated(arm, frame):
    bpy.context.scene.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    return arm.evaluated_get(dg)


def matrices(arm, names, static_scale):
    basis = np.array(arm.matrix_world, dtype=np.float64)
    result = basis @ np.array([arm.pose.bones[n].matrix for n in names], dtype=np.float64)
    result[:, :3, :3] /= static_scale
    return result


def sample(path, cfg):
    scene = read_scene(path)
    first, last = cfg["frames"]
    arm = scene.objects.get(cfg["armature"])
    need(arm and arm.type == 'ARMATURE' and arm.name in bpy.context.view_layer.objects,
         "未找到活动视图层中指定的源骨架")
    need(arm.data.pose_position == "POSE" and arm.mode in {"OBJECT", "POSE"}, "请在姿态位置下保存骨架")
    need(not arm.is_missing and not arm.data.is_missing, "源骨架引用丢失")
    need(not (arm.animation_data and arm.animation_data.use_tweak_mode), "请先退出 NLA 片段编辑")
    info = describe(arm, cfg)
    info.update(clip_info(scene))
    names = list(info["names"])
    start = evaluated(arm, first)
    anchor = np.array(start.matrix_world, dtype=np.float64)
    static_scale = float(np.linalg.norm(anchor[:3, 0]))
    need(math.isfinite(static_scale) and static_scale > 0, "骨架对象缩放无效")
    rest = anchor @ np.array([arm.data.bones[n].matrix_local for n in names], dtype=np.float64)
    rest[:, :3, :3] /= static_scale
    validate_affine(rest, names, first)
    lengths = static_scale * np.array([arm.data.bones[n].length for n in names])
    need(np.isfinite(lengths).all() and lengths.min() > 1e-6, "包含退化或过短的输出骨")
    extent = np.linalg.norm(np.ptp(rest[:, :3, 3], axis=0)) + lengths.max()
    tolerance = float(max(1e-7, 2e-5 * extent))
    count = last-first+1
    info.update(schema="bake-fk-report/1", source_armature=arm.name, armature=cfg["output_armature"],
                action=cfg["action"], root=info["names"][cfg["root"]], frames=[first, last],
                samples=count, duration_s=(last-first)/info["frames_per_second"],
                bones=len(names), source_bones=len(arm.data.bones), object_scale=static_scale,
                unit_tolerance=tolerance, basis_tolerance=2e-5,
                source_constraints=sum(len(b.constraints) for b in arm.pose.bones),
                source_drivers=len(arm.animation_data.drivers) if arm.animation_data else 0)
    raw = np.empty((count, len(names), 4, 4), dtype=np.float64)
    worst = 0.0
    for i, frame in enumerate(range(first, last+1)):
        ev = evaluated(arm, frame)
        obj = np.array(ev.matrix_world, dtype=np.float64)
        obj[:3, :3] /= static_scale
        validate_affine(obj[None, :, :], [arm.name], frame)
        if ev.animation_data:
            broken = [fc.data_path for fc in ev.animation_data.drivers if not fc.mute and not fc.is_valid]
            need(not broken, f"帧 {frame} 存在失效驱动 {broken[:3]}")
        for bone in ev.pose.bones:
            if any(not c.mute and c.influence > 0.0 and not c.is_valid for c in bone.constraints):
                raise ValueError(f"帧 {frame} {bone.name} 约束无效")
        need(not any(not c.mute and c.influence > 0.0 and not c.is_valid for c in ev.constraints),
             f"帧 {frame} 骨架对象约束无效")
        raw[i] = matrices(ev, names, static_scale)
        worst = max(worst, validate_affine(raw[i], names, frame))
        # Check evaluated endpoints independently of the matrix decomposition.
        tails = np.array([obj[:3, 3] + static_scale*(obj[:3, :3] @ np.array(ev.pose.bones[n].tail)) for n in names])
        computed = raw[i, :, :3, 3] + lengths[:, None] * raw[i, :, :3, 1]
        need(np.max(np.linalg.norm(tails-computed, axis=-1)) <= tolerance, f"帧 {frame} 骨尾伸展不能以刚性变换表示")
    info["source_basis_residual"] = worst
    info["static_pose"] = bool(np.max(np.abs(raw-raw[0])) < 1e-7)
    return info, rest, lengths, raw


def create_rig(info, rest, lengths):
    # The old main database is no longer used. Do not edit, reparent or export source meshes.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps, sc.render.fps_base = info["fps"], info["fps_base"]
    sc.unit_settings.system = info["units"]
    sc.unit_settings.scale_length = info["meters_per_unit"]
    sc.unit_settings.length_unit = info["length_unit"]
    first, last = info["frames"]
    # Some Blender releases clamp a negative scene playback start to zero.
    if first < 0:
        first, last = 1, info["samples"]
    need(last <= 1048574, "帧范围在转换为可播放时间线后超出 Blender 上限")
    info["output_frames"] = [first, last]
    sc.frame_end, sc.frame_start, sc.frame_end = last, first, last
    sc.frame_set(first)
    data = bpy.data.armatures.new(info["armature"])
    rig = bpy.data.objects.new(info["armature"], data)
    need(rig.name == info["armature"], "输出骨架名被截断或重命名")
    sc.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = data.edit_bones
    names, deform = info["names"], set(info["deform"])
    for (src, dst), mat, size in zip(names.items(), rest, lengths):
        b = eb.new(dst)
        need(b.name == dst, f"输出骨名被截断或重命名 {dst}")
        b.head = mat[:3, 3].tolist()
        b.tail = (mat[:3, 3] + size * mat[:3, 1]).tolist()
        b.matrix = Matrix(mat.tolist())
        b.length = float(size)
        b.use_deform = src in deform
        b.use_connect = False
        b.inherit_scale = 'FULL'
        b.use_inherit_rotation = b.use_local_location = True
    for src, parent in info["parents"].items():
        if parent is not None:
            eb[names[src]].parent = eb[names[parent]]
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    need(len(data.bones) == len(names), "输出骨骼数量与计划不符")
    return rig


def write_action(rig, info, raw):
    names = list(info["names"].values())
    indices = {k:i for i,k in enumerate(info["names"])}
    parent = [indices.get(info["parents"][k], -1) for k in indices]
    rest = np.array([rig.data.bones[n].matrix_local for n in names], dtype=np.float64)
    inv_rest = np.linalg.inv(rest)
    frames = np.arange(info["output_frames"][0], info["output_frames"][1]+1, dtype=np.float64)
    act = bpy.data.actions.new(info["action"])
    need(act.name == info["action"], "动作名被截断或重命名")
    ad = rig.animation_data_create()
    ad.action = act
    slot = ad.action_slot or act.slots.new(id_type="OBJECT", name=rig.name)
    ad.action_slot = slot
    bag = anim_utils.action_ensure_channelbag_for_slot(act, slot)
    def keys(pb, channel, values):
        path = pb.path_from_id(channel)
        for i in range(values.shape[1]):
            curve = bag.fcurves.ensure(path, index=i, group_name=pb.name)
            points = curve.keyframe_points
            points.add(len(frames))
            coords = np.column_stack((frames, values[:, i])).astype(np.float32)
            points.foreach_set("co", coords.ravel())
            for point in points:
                point.interpolation = "LINEAR"
            curve.update()
    info["translate"] = []
    for i, n in enumerate(names):
        p = parent[i]
        # For default Blender FK, P_i = P_p @ rest_p^-1 @ rest_i @ basis_i.
        if p < 0:
            basis = inv_rest[i] @ raw[:, i]
        else:
            relative = np.linalg.inv(raw[:, p]) @ raw[:, i]
            basis = inv_rest[i] @ rest[p] @ relative
        pb = rig.pose.bones[n]
        pb.rotation_mode = "QUATERNION"
        quat = np.array([Matrix(m.tolist()).to_quaternion() for m in rigid(basis)], dtype=np.float64)
        for j in range(1, len(quat)):
            if quat[j-1] @ quat[j] < 0:
                quat[j] *= -1.0
        keys(pb, "rotation_quaternion", quat)
        loc = basis[:, :3, 3]
        if p < 0 or np.max(np.linalg.norm(loc, axis=1)) > min(1e-6, info["unit_tolerance"] / len(names)):
            keys(pb, "location", loc)
            if p >= 0:
                info["translate"].append(n)
    bpy.context.scene.frame_set(info["output_frames"][0])


def verify(path, info, expected, lengths):
    sc = read_scene(path)
    rig = sc.objects.get(info["armature"])
    need(len(sc.objects) == 1 and rig and rig.type == "ARMATURE" and not bpy.data.meshes and not bpy.data.texts,
         "输出含非预期数据")
    need(not rig.parent and not rig.constraints and rig.matrix_world.is_identity, "输出骨架未归一")
    need(all(info[k] == v for k, v in clip_info(sc).items()), "回读时单位或帧率变化")
    need([sc.frame_start, sc.frame_end] == info["output_frames"], "输出帧范围变化")
    ad = rig.animation_data
    need(ad and ad.action and ad.action.name == info["action"] and ad.action_slot and not ad.drivers and not ad.nla_tracks,
         "回读时动作槽、驱动器或轨道不符")
    names = info["names"]
    need(len(rig.data.bones) == len(names), "回读骨数不符")
    deform = set(info["deform"])
    for src, n in names.items():
        bone, pb = rig.data.bones[n], rig.pose.bones[n]
        need((bone.parent.name if bone.parent else None) == names.get(info["parents"][src]), f"{n} 父链不符")
        need(not pb.constraints and bone.use_local_location and bone.use_inherit_rotation and not bone.use_connect
             and pb.rotation_mode == "QUATERNION" and bone.use_deform == (src in deform), f"{n} 不是预期的简单 FK 骨")
    position, rotation, frame_pos, frame_rot = 0., 0., None, None
    track = []
    labels = list(names.values())
    for i, ref in enumerate(expected):
        frame = info["output_frames"][0]+i
        actual = matrices(evaluated(rig, frame), labels, 1.0)
        validate_affine(actual, labels, frame)
        track.append(actual[0, :3, 3])
        head = ref[:, :3, 3] - actual[:, :3, 3]
        tail = head + (ref[:, :3, 1] - actual[:, :3, 1]) * lengths[:, None]
        errors = np.maximum(np.linalg.norm(head, axis=1), np.linalg.norm(tail, axis=1))
        if errors.max() > position:
            position, frame_pos = float(errors.max()), [frame, labels[errors.argmax()]]
        delta = rigid(actual).transpose(0, 2, 1) @ rigid(ref)
        angles = np.arccos(np.clip((np.trace(delta, axis1=1, axis2=2)-1) * .5, -1, 1))
        if angles.max() > rotation:
            rotation, frame_rot = float(angles.max()), [frame, labels[angles.argmax()]]
    need(position <= info["unit_tolerance"], f"骨头或骨尾世界位置误差超限 {position:.8g}，{frame_pos}")
    need(rotation <= 5e-5, f"世界旋转误差超限 {rotation:.8g} rad，{frame_rot}")
    def describe_root(track):
        return dict(start=track[0].tolist(), end=track[-1].tolist(), delta=(track[-1]-track[0]).tolist(),
                    length=float(np.linalg.norm(np.diff(track, axis=0), axis=1).sum()))
    info["root_source"] = describe_root(expected[:, 0, :3, 3])
    info["root_output"] = describe_root(np.asarray(track))
    info["verification"] = dict(max_position_error=position, worst_position=frame_pos,
                                max_rotation_rad=rotation, worst_rotation=frame_rot,
                                bone_frame_pairs=info["bones"]*info["samples"],
                                max_position_error_m=position*info["meters_per_unit"])
    info.update(ok=True, motion_only=True)


def publish(a, info, raw, lengths):
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.report.parent.mkdir(parents=True, exist_ok=True)
    temp = a.out.with_name(".fk-" + uuid4().hex + ".blend")
    created = []
    try:
        saved = bpy.ops.wm.save_as_mainfile(filepath=str(temp), copy=True, check_existing=False, compress=True)
        need("FINISHED" in saved and temp.is_file(), "临时保存失败")
        verify(temp, info, raw, lengths)
        report = json.dumps(info, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        with temp.open("rb") as inp, a.out.open("xb") as output:
            created.append(a.out)
            shutil.copyfileobj(inp, output)
        with a.report.open("x", encoding="utf-8") as stream:
            created.append(a.report)
            stream.write(report)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    finally:
        temp.unlink(missing_ok=True)
    print("BAKE FK OK", info["armature"], info["action"], info["verification"])


def main():
    need(bpy.app.background and not bpy.context.preferences.filepaths.use_scripts_auto_execute,
         "仅在禁用自动执行的 Blender 独立后台运行")
    a, cfg = options()
    info, rest, lengths, raw = sample(a.input, cfg)
    rig = create_rig(info, rest, lengths)
    write_action(rig, info, raw)
    publish(a, info, raw, lengths)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("BAKE FK ERROR", str(exc), file=sys.stderr, flush=True)
        raise
