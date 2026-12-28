"""Bake a single FK Action between aligned Blender armatures. See references/retarget.md."""
import argparse
import json
import math
import os
import sys
from pathlib import Path
from uuid import uuid4

import bpy
from mathutils import Matrix


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f'映射中重复的键 {key!r}')
        result[key] = value
    return result


def options():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('source', 'target', 'map', 'out', 'report'):
        p.add_argument('--' + arg, type=Path, required=arg != 'report')
    p.add_argument('--action', help='源 Action 名')
    p.add_argument('--name', help='新 Action 名')
    a = p.parse_args(sys.argv[sys.argv.index('--') + 1:])
    a.report = a.report or a.out.with_suffix('.json')
    for file in (a.source, a.target, a.map):
        require(file.is_file(), f'缺少文件 {file}')
    for file in (a.source, a.target, a.out):
        require(file.suffix.lower() == '.blend', f'需要 .blend 文件 {file}')
    require(a.report.suffix.lower() == '.json', '报告扩展名须为 .json')
    for file in (a.out, a.report):
        require(not os.path.lexists(file), f'拒绝覆盖已有文件 {file}')
    m = json.loads(a.map.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
    require(isinstance(m, dict) and m.get('schema') == 'retarget-map/1', '需要 retarget-map/1 映射')
    unknown = set(m) - set('schema action output_action source_armature target_armature root translate translation_scale bones'.split())
    require(not unknown, f'未知映射字段 {sorted(unknown)}')
    a.action = a.action or m.get('action')
    a.name = a.name or m.get('output_action') or f'{a.action}_Retarget'
    links = m.get('bones')
    require(isinstance(links, dict) and links, 'bones 需要非空的源骨→目标骨对应表')
    for name in [a.action, a.name, *links, *links.values()]:
        require(isinstance(name, str) and name.strip() and '\0' not in name, f'名称无效 {name!r}')
    require(len(set(links.values())) == len(links), '多根源骨不能指向同一目标骨')
    a.root = m.get('root')
    extra = m.get('translate', [])
    require(isinstance(extra, list) and all(isinstance(x, str) for x in extra), 'translate 需要源骨名数组')
    a.move = set(extra)
    if a.root is not None:
        require(isinstance(a.root, str), 'root 需要源骨名或 null')
        a.move.add(a.root)
    require(a.move <= links.keys(), f'位移骨不在映射中 {a.move - links.keys()}')
    a.scale = m.get('translation_scale', 1)
    require(type(a.scale) in (int, float) and math.isfinite(a.scale) and a.scale >= 0, 'translation_scale 需要非负有限数')
    a.bones = links
    return a, m


def open_rig(path, selector, names):
    bpy.ops.wm.open_mainfile(filepath=str(path.absolute()), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    rigs = [r for r in scene.objects if r.type == 'ARMATURE']
    chosen = [r for r in rigs if selector is None or r.name == selector]
    require(len(chosen) == 1, f'{path.name} 需要选择唯一骨架对象，现有 {[r.name for r in rigs]}')
    rig = chosen[0]
    require(rig.library is None and rig.data.library is None, '请用本地可编辑骨架副本')
    require(rig.mode == 'OBJECT' and rig.data.pose_position == 'POSE', '请用对象模式保存并启用姿态位置')
    require(not rig.constraints and not rig.parent, f'{rig.name} 不支持对象约束或父级控制')
    axes = rig.matrix_world.to_3x3()
    require(all(abs(axes[i][j] - (i == j)) < 1e-5 for i in range(3) for j in range(3)),
            f'{rig.name} 需要先统一对象旋转和缩放')
    ad = rig.animation_data_create()
    require(not ad.drivers and not ad.use_tweak_mode, f'{rig.name} 请退出 NLA 编辑并烘焙驱动器')
    missing = set(names) - set(rig.pose.bones.keys())
    require(not missing, f'{path.name} 缺骨 {sorted(missing)}')
    for name in names:
        pb = rig.pose.bones[name]
        bone = pb.bone
        require(not pb.constraints and bone.use_inherit_rotation and bone.use_local_location, f'{name} 请先烘焙为标准 FK')
    require(scene.render.frame_map_old == scene.render.frame_map_new, '请先应用场景时间重映射')
    return rig, scene, scene.render.fps / scene.render.fps_base


def channels(action, slot):
    for layer in action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(slot)
            if bag:
                yield from bag.fcurves


def sample(a, selector):
    rig, scene, fps = open_rig(a.source, selector, a.bones)
    action = bpy.data.actions.get(a.action)
    require(action, f'找不到动作 {a.action!r}，现有 {list(bpy.data.actions.keys())}')
    ad = rig.animation_data
    users = [ad] + [s for tr in ad.nla_tracks for s in tr.strips]
    slots = {s.action_slot for s in users if s.action == action and s.action_slot}
    require(len(slots) == 1, f'{a.action} 必须在源骨架的活动动作或 NLA 片段中绑定唯一动作槽')
    slot = slots.pop()
    paths = {c.data_path for c in channels(action, slot)}
    require(any(path.startswith(rig.pose.bones[n].path_from_id() + '.') for path in paths for n in a.bones),
            '动作中没有映射骨的关键帧')
    require(not any(path.startswith(('location', 'scale', 'rotation_', 'delta_')) for path in paths),
            '请先把骨架对象的运动烘焙到根骨')
    rest, parents = {}, {}
    for n in a.bones:
        b = rig.data.bones[n]
        rest[n] = b.matrix_local.to_quaternion()
        parents[n] = b.parent.name if b.parent else None
        require(not b.parent or parents[n] in a.bones, f'请补上 {n} 的父骨 {parents[n]}')
    require(a.root is None or parents[a.root] is None, 'root 必须是无父级的源骨，骨盆等另写入 translate')
    ad.use_nla = False
    ad.action = None
    for pb in rig.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    ad.action, ad.action_slot = action, slot
    ad.action_blend_type, ad.action_influence = 'REPLACE', 1.0
    start, end = action.frame_range
    require(math.isfinite(end-start) and end > start, '源动作至少要有两个不同的时间点')
    frames = [start, *range(math.floor(start)+1, math.ceil(end)), end]
    samples, ignored = [], set()
    for t in frames:
        scene.frame_set(math.floor(t), subframe=t % 1)
        sample = {}
        for name in a.bones:
            pb = rig.pose.bones[name]
            q, v = pb.matrix_basis.to_quaternion(), pb.location.copy()
            require(all(math.isfinite(x) for x in (*q, *v)) and all(abs(s-1) < 1e-5 for s in pb.scale),
                    f'骨骼缩放或非有限数值 {name}，帧 {t}')
            if name not in a.move and v.length > 1e-5:
                ignored.add(name)
            sample[name] = (q, v)
        samples.append(((t-start)/fps, sample))
    info = dict(source_armature=rig.name, source_action=action.name, source_fps=fps,
                source_frames=[start, end], ignored_translations=sorted(ignored))
    return rest, parents, samples, info


def track(ad, action, slot, muted=False):
    tr = ad.nla_tracks.new(prev=ad.nla_tracks[-1]) if ad.nla_tracks else ad.nla_tracks.new()
    tr.name = action.name
    strip = tr.strips.new(action.name, 1, action)
    if slot:
        strip.action_slot = slot
    tr.mute = muted
    return tr


def bake(a, selector, rest, parents, samples, info):
    rig, scene, fps = open_rig(a.target, selector, a.bones.values())
    ad = rig.animation_data
    require(a.name not in bpy.data.actions and a.name not in ad.nla_tracks, f'目标已有同名动作或轨道 {a.name}，请改 --name')
    correction = {}
    for n, target in a.bones.items():
        pb = rig.pose.bones[target]
        require((pb.parent.name if pb.parent else None) == a.bones.get(parents[n]), f'{target} 的父链与 {n} 不一致')
        require(pb.rotation_mode != 'AXIS_ANGLE', f'{target} 需要四元数或欧拉旋转模式')
        if n in a.move and pb.bone.use_connect:
            require(not any(s[n][1].length * a.scale > 1e-5 for _, s in samples), f'连接骨 {target} 不能接收位移')
        # B_target = C B_source C^-1, where C = rest_target^-1 rest_source.
        correction[n] = pb.bone.matrix_local.to_quaternion().inverted() @ rest[n]
    old, old_slot = ad.action, ad.action_slot
    if old:
        ad.action = None
        track(ad, old, old_slot, True)
    ad.use_nla = False
    action = ad.action = bpy.data.actions.new(a.name)
    require(action.name == a.name, '新动作名过长或存在冲突')
    previous = {}
    for seconds, pose in samples:
        frame = 1 + seconds * fps
        for n, target in a.bones.items():
            pb, c = rig.pose.bones[target], correction[n]
            src, v = pose[n]
            q = (c @ src @ c.inverted()).normalized()
            if pb.rotation_mode == 'QUATERNION':
                if n in previous and q.dot(previous[n]) < 0:
                    q.negate()
                pb.rotation_quaternion = previous[n] = q
                channel = 'rotation_quaternion'
            else:
                e = q.to_euler(pb.rotation_mode, previous[n]) if n in previous else q.to_euler(pb.rotation_mode)
                pb.rotation_euler = previous[n] = e
                channel = 'rotation_euler'
            pb.location = (c @ v) * a.scale if n in a.move else (0, 0, 0)
            pb.scale = (1, 1, 1)
            require(pb.keyframe_insert(data_path=channel, frame=frame), f'无法写入 {target}')
            if n in a.move:
                require(pb.keyframe_insert(data_path='location', frame=frame), f'无法写入 {target} 位移')
    slot = ad.action_slot
    for curve in channels(action, slot):
        for point in curve.keyframe_points:
            point.interpolation = 'LINEAR'
    ad.action = None
    ad.use_nla = True
    new = track(ad, action, slot)
    new.is_solo = True
    scene.frame_start, scene.frame_end = 1, math.ceil(frame-1e-6)
    scene.frame_set(1)
    info.update(target_armature=rig.name, output_action=action.name, track=new.name, target_fps=fps,
                duration_seconds=samples[-1][0], samples=len(samples), mapped_bones=len(a.bones),
                translation_scale=a.scale, translate=sorted(a.move), preserved_active=old.name if old else None,
                output_frames=[1, frame], output=str(a.out.absolute()))


def save(a, info):
    for path in (a.out, a.report):
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.out.with_name(f'.retarget-{uuid4().hex}.blend')
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(tmp.absolute()), copy=True,
                                             relative_remap=True, check_existing=False)
        require('FINISHED' in result and tmp.is_file(), '无法保存 Blender 副本')
        os.link(tmp, a.out)  # atomic, refuses both existing files and symlinks
        try:
            with a.report.open('x', encoding='utf-8') as report:
                json.dump(info, report, ensure_ascii=False, indent=2)
                report.write('\n')
        except Exception:
            if os.path.samefile(tmp, a.out):
                a.out.unlink()
            raise
    finally:
        tmp.unlink(missing_ok=True)
    print('RETARGET OK', json.dumps(info, ensure_ascii=False))


if __name__ == '__main__':
    try:
        require(bpy.app.background, '仅允许在 Blender 后台独立进程中运行')
        args, mapping = options()
        motion = sample(args, mapping.get('source_armature'))
        bake(args, mapping.get('target_armature'), *motion)
        save(args, motion[-1])
    except Exception as error:
        print(f'RETARGET ERROR  {error}', file=sys.stderr, flush=True)
        raise
