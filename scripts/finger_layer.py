"""把 Handcraft 单手 fingers 动作烘到既有 FK Action 的副本，详见 references/fingers.md。"""
import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_glb import Accessor, finite, get, integer, parse_glb, unique, vector
from retarget import open_rig, require, save

DIGITS = ('index', 'middle', 'ring', 'pinky', 'thumb')


def names(side):
    return [f'{digit}_{i:02}_{side.lower()}' for digit in DIGITS for i in (1, 2, 3)]


def check_side(name, side, explicit=True):
    parts = re.split('[ ._:|-]+', re.sub('(Left|Right)(?=[A-Z])', r'_\1_', name).lower())
    labels = {s[0].upper() for s in parts if s in {'l', 'r', 'left', 'right'}}
    require((not labels and not explicit) or labels == {side}, f'{name} 必须有明确且一致的左右标记，如 .{side}')


def unit(values, tag):
    vector(values, 4, tag)
    require(abs(math.hypot(*values)-1) < 0.001, f'{tag} 应为单位四元数')
    return Quaternion(values).normalized()


def read_plan(path):
    p = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique,
                   parse_constant=finite, parse_float=finite)
    require(isinstance(p, dict) and p.get('schema') == 'finger-layer/1', '需要 finger-layer/1 计划')
    fields = set('schema armature base_action output_action side wrist clip bones axis_wxyz'.split())
    require(fields <= p.keys() <= fields | {'axes_wxyz', 'frames', 'fade'}, '计划缺字段或有未知字段')
    side, bones, axes = p['side'], p['bones'], p.get('axes_wxyz', {})
    require(side in ('L', 'R') and isinstance(bones, dict) and set(bones) == set(names(side)),
            '必须显式映射同侧五指各三节')
    for key in [p[k] for k in ('armature','base_action','output_action','wrist','clip')] + list(bones.values()):
        require(isinstance(key, str) and key.strip() and '\0' not in key, '骨、物体与动作名须为非空文本')
    require(p['clip'].endswith('_'+side.lower()), '请选择同侧手指动作，不能使用 _wrist 轨')
    require(len({p['wrist'], *bones.values()}) == 16, '目标腕骨与 15 根指骨必须一一对应')
    for key in [p['wrist'], *bones.values()]:
        check_side(key, side)
    for src, dest in bones.items():
        digit = re.search(r'(?:^|[. _:|-]|hand)(thumb|index|middle|ring|pinky|little)(?=[0-9. _-]|$)', dest.lower())
        if digit:
            require(src.startswith(digit[1].replace('little','pinky')+'_'), f'疑似手指错配 {src} → {dest}')
    require(isinstance(axes, dict) and axes.keys() <= bones.keys(), 'axes_wxyz 键必须为已映射的源骨')
    require(type(p.get('fade',0)) is int and p.get('fade',0)>=0, 'fade 须为非负整数帧')
    rotations = {}
    for key, values in {'*':p['axis_wxyz'], **axes}.items():
        q = unit(values, key)
        require((q @ Vector((1,0,0)) - Vector((0,1,0))).length < 1e-4,
                f'{key} 轴转换必须使源局部 +X 对齐目标局部 +Y')
        rotations[key] = q
    return p, {key:rotations.get(key,rotations['*']) for key in bones}


def read_clip(path, p, axes):
    doc, binary = parse_glb(path)
    meta = doc['asset'].get('extras', {})
    require(meta.get('sampleRate') == 60 and meta.get('axes') == 'Y up, local X along phalanges'
            and not doc.get('extensionsRequired'), '需要 Handcraft library/hands.glb 原版轴系和 60 Hz 采样')
    clips = [a for a in doc['animations'] if a.get('name') == p['clip']]
    require(len(clips)==1, f'找不到唯一的手指片段 {p["clip"]}')
    clip, nodes = clips[0], doc['nodes']
    require(len(clip['channels']) == 15, '必须有 15 条旋转通道')
    require(len(nodes)==len({n['name'] for n in nodes}), '源节点重名')
    # Only read tightly packed, uncompressed float channels. No scene import.
    views = []
    for v in doc['bufferViews']:
        offset = integer(v.get('byteOffset',0), 'byteOffset')
        end = offset + integer(v['byteLength'], 'byteLength', 1)
        require(v['buffer']==0 and end<=len(binary) and not (v.get('extensions') or v.get('byteStride')),
                '源数据压缩、交错或越界')
        views.append((binary[offset:end],offset,0))
    def accessor(i, kind):
        raw = get(doc['accessors'], i, '动画采样')
        require(2<=raw['count']<=3600 and 'bufferView' in raw, '需要 2–3600 个内嵌关键帧')
        a = Accessor(raw, views, i, lambda _: None)
        a.expect(kind)
        return a
    samples = {}
    for ch in clip['channels']:
        target = ch['target']
        node = get(nodes, target['node'], '源骨')
        key = node['name']
        require(target['path']=='rotation' and key in axes and key not in samples
                and node.get('extras',{}).get('role')=='finger' and 'matrix' not in node
                and node.get('scale',[1,1,1])==[1,1,1], f'源通道不是唯一且标准的同侧指旋转 {key}')
        digit, index, side = key.split('_')
        parent = 'hand_'+side if index=='01' else f'{digit}_{int(index)-1:02}_{side}'
        require([n['name'] for n in nodes if target['node'] in n.get('children',[])] == [parent],
                f'源骨链错误 {key}')
        sampler = get(clip['samplers'], ch['sampler'], 'sampler')
        time, values = accessor(sampler['input'],'SCALAR'), accessor(sampler['output'],'VEC4')
        require(sampler.get('interpolation','LINEAR')=='LINEAR' and time.n==values.n
                and all(abs(t-i/60)<1e-5 for i,(t,) in enumerate(time)), '源时间轴必须从 0 开始等距 60 Hz')
        c = axes[key]
        # glTF XYZW local rotations include the node bind. Blender stores rest-relative WXYZ.
        x,y,z,w = node['rotation']
        left, right = c @ unit([w,x,y,z],key).inverted(), c.inverted()
        samples[key] = [(left @ unit([w,x,y,z],key) @ right).normalized() for x,y,z,w in values]
    require(len({len(q) for q in samples.values()})==1, '指节采样长度不一致')
    return samples


def attach(ad, action, slot, muted):
    tr = ad.nla_tracks.new(prev=ad.nla_tracks[-1]) if ad.nla_tracks else ad.nla_tracks.new()
    tr.name = action.name
    strip = tr.strips.new(action.name, int(action.frame_range[0]), action)
    strip.action_slot = slot
    tr.mute = muted
    return tr


def bake(target, p, samples):
    bones, wrist, name = p['bones'], p['wrist'], p['output_action']
    rig, scene, fps = open_rig(target, p['armature'], [wrist,*bones.values()])
    ad, pose = rig.animation_data, rig.pose.bones
    for parent in pose[wrist].parent_recursive:
        check_side(parent.name, p['side'], False)
    require(not any(b.constraints for b in pose) and not rig.override_library, '请先烘成无约束的本地 FK 副本')
    require(name not in bpy.data.actions and name not in ad.nla_tracks, f'已有同名动作或轨道 {name}')
    base = bpy.data.actions.get(p['base_action'])
    require(base and not base.library and len(base.slots)==len(base.layers)==len(base.layers[0].strips)==1,
            '需要本地单槽单层的基础动作')
    slot = base.slots[0]
    old, old_slot = ad.action, ad.action_slot
    linked = [s for t in ad.nla_tracks for s in t.strips if s.action==base and s.action_slot==slot]
    require((old==base and old_slot==slot) or linked, '基础动作必须绑定到指定骨架的活动槽或 NLA')
    require(not old or (old_slot and ad.action_influence==1 and ad.action_blend_type=='REPLACE'),
            '请先烘焙活动动作的混合效果')
    for s in linked:
        require(s.scale==s.repeat==1 and s.blend_type=='REPLACE' and
                not (s.use_reverse or s.use_animated_time or s.use_animated_influence or s.modifiers or
                     s.blend_in or s.blend_out) and (s.action_frame_start,s.action_frame_end)==tuple(base.frame_range),
                '请先烘焙 NLA 片段裁剪、变速与混合')
    first, last = map(int,base.frame_range)
    require((first,last)==tuple(base.frame_range) and 0<=first<last<=1048574 and last-first<=14400,
            '基础动作应为非负整数帧，跨度 1–14400 帧')
    bounds, fade = p.get('frames',[first,last]), p.get('fade',0)
    require(isinstance(bounds,list) and len(bounds)==2 and all(type(i) is int for i in bounds) and
            first<=bounds[0]<bounds[1]<=last and 2*fade<=bounds[1]-bounds[0], '区间或渐变超出基础动作')
    start,end = bounds
    channels = {}
    for key, dest in bones.items():
        digit,index,side = key.split('_')
        expected = wrist if index=='01' else bones[f'{digit}_{int(index)-1:02}_{side}']
        b = pose[dest]
        require(b.parent and b.parent.name==expected and b.rotation_mode!='AXIS_ANGLE',
                f'{dest} 需为 {expected} 的直接子骨，使用四元数或欧拉角')
        channels[key] = b.path_from_id('rotation_quaternion' if b.rotation_mode=='QUATERNION' else 'rotation_euler')
    action = base.copy()
    action.name = name
    require(action.name==name, '新动作名过长')
    bag = action.layers[0].strips[0].channelbag(action.slots[0])
    require(bag and bag.fcurves, '基础动作没有曲线')
    for c in list(bag.fcurves):
        if c.data_path in channels.values():
            bag.fcurves.remove(c)
    ad.use_nla = False
    ad.action, ad.action_slot = base, slot
    ad.action_blend_type, ad.action_influence = 'REPLACE', 1.0
    previous, baked = {}, {key:[] for key in bones}
    count = len(next(iter(samples.values())))
    for frame in range(first,last+1):
        scene.frame_set(frame)
        alpha = (min(1,(frame-start)/fade,(end-frame)/fade) if fade else 1) if start<=frame<=end else 0
        for key,dest in bones.items():
            b = pose[dest]
            require(b.location.length < 1e-5 and all(abs(s-1)<1e-5 for s in b.scale),
                    f'{dest} 第 {frame} 帧含位移或缩放，需先烘焙为纯旋转 FK')
            q = b.matrix_basis.to_quaternion()
            if alpha:
                t = (frame-start)*(count-1)/(end-start)
                i = min(count-2,int(t))
                finger = samples[key][i].slerp(samples[key][i+1],t-i)
                q = q.slerp(finger.normalized(),alpha).normalized()
            if b.rotation_mode=='QUATERNION':
                if key in previous and q.dot(previous[key])<0:
                    q.negate()
            else:
                q = q.to_euler(b.rotation_mode,previous[key]) if key in previous else q.to_euler(b.rotation_mode)
            require(all(map(math.isfinite,q)), f'非有限旋转 {dest}')
            previous[key] = q
            baked[key].append(tuple(q))
    for key, path in channels.items():
        for i, values in enumerate(zip(*baked[key])):
            curve = bag.fcurves.new(path,index=i,group_name=bones[key])
            keys = curve.keyframe_points
            keys.add(len(values))
            keys.foreach_set('co',[x for pair in enumerate(values,first) for x in pair])
            for point in keys:
                point.interpolation = 'LINEAR'
            curve.update()
    ad.action = None
    if old and not any(s.action==old and s.action_slot==old_slot for t in ad.nla_tracks for s in t.strips):
        attach(ad,old,old_slot,True)
    ad.use_nla = True
    tr = attach(ad,action,action.slots[0],False)
    tr.is_solo = True
    scene.frame_start,scene.frame_end = first,last
    scene.frame_set(first)
    return dict(schema='finger-layer-report/1', armature=rig.name, base_action=base.name,
                output_action=action.name, track=tr.name, side=p['side'], clip=p['clip'],
                source_fps=60, source_seconds=(count-1)/60, target_fps=fps, target_seconds=(end-start)/fps,
                action_frames=[first,last], frames=[start,end], fade=fade, mapped_bones=len(bones),
                bones=bones, wrist=wrist, samples=last-first+1,
                warnings=[] if scene.render.fps_base==1 else ['非整数帧率请回读 GLB 复核实际秒数'],
                preserved_active=old.name if old else None, axis_wxyz=p['axis_wxyz'], axes_wxyz=p.get('axes_wxyz',{}))


def main():
    require(bpy.app.background, '仅允许在 Blender 后台独立进程中运行')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    for key in ('source','plan','out','report'):
        parser.add_argument('--'+key,type=Path,required=key!='report')
    a = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    a.report = a.report or a.out.with_suffix('.json')
    for path,extension in [(a.target,'.blend'),(a.source,'.glb'),(a.plan,'.json'),(a.out,'.blend'),(a.report,'.json')]:
        require(path.suffix.lower()==extension, f'{path} 应为 {extension}')
    for path in (a.out,a.report):
        require(not os.path.lexists(path), f'拒绝覆盖已有文件 {path}')
    p,axes = read_plan(a.plan)
    result = bake(a.target,p,read_clip(a.source,p,axes))
    credits=Path(__file__).resolve().parents[1]/'assets'/'handcraft-license.txt'
    if credits.is_file():
        notice=credits.read_text(encoding='utf8')
        if not any(t.as_string()==notice for t in bpy.data.texts):
            bpy.data.texts.new('Handcraft-License.txt').write(notice)
    save(a,result)
    print('FINGER LAYER OK',result['output_action'])


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(f'FINGER LAYER ERROR  {error}', file=sys.stderr, flush=True)
        raise
