"""以静止手掌和逐节滚转校准 finger-layer/1 的候选轴向。只写新的 JSON。"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
from uuid import uuid4

import bpy
from mathutils import Matrix, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from finger_layer import DIGITS, check_side, open_rig, parse_glb, read_clip, read_plan, require, unit


def calibrate(rig, plan, nodes):
    bones, links = rig.data.bones, plan['bones']
    wrist, side = plan['wrist'], plan['side'].lower()
    for ancestor in bones[wrist].parent_recursive:
        check_side(ancestor.name, plan['side'], False)
    roots = {d:bones[links[f'{d}_01_{side}']].head_local for d in DIGITS}
    # X points towards fingertips. Y points to the thumb side on BOTH hands.
    x = roots['middle'] - bones[wrist].head_local
    across = roots['index'] - roots['pinky']
    require(min(x.length,across.length)>1e-6, '腕与中指根、食指根与小指根不能重合')
    x.normalize()
    z = x.cross(across.normalized())
    require(z.length>.2, '掌长与掌宽接近平行，无法确定手掌平面')
    z.normalize()
    y = z.cross(x)
    width = across.dot(y)
    u = {d:(point-roots['pinky']).dot(y)/width for d,point in roots.items()}
    require(0<u['ring']<u['middle']<1 and u['thumb']>u['ring'], '指根排序异常，请核对侧别与映射')
    palm = Matrix([x,y,z]).transposed().to_quaternion()
    X, Y = Vector((1,0,0)), Vector((0,1,0))
    axes, angles = {}, {}
    for digit in DIGITS:
        source, parent = palm, wrist
        for i in (1,2,3):
            key = f'{digit}_{i:02}_{side}'
            bone = bones[links[key]]
            require(bone.parent and bone.parent.name==parent, f'{bone.name} 需直接连接 {parent}')
            parent = bone.name
            a,b,c,w = nodes[key]['rotation']
            source = (source @ unit([w,a,b,c],key)).normalized()
            target = bone.matrix_local.to_quaternion()
            src = source @ X
            dst = (bone.tail_local-bone.head_local).normalized()
            require(src.dot(dst)>0, f'{bone.name} 静止朝向差异至少 90°，请用舒展的中性手姿校准')
            # Parallel transport the bind frame onto the measured phalanx. Keep twist.
            q = (target.inverted() @ src.rotation_difference(dst) @ source).normalized()
            if q.w<0:
                q.negate()
            require((q @ X-Y).length<1e-5, f'{bone.name} 纵轴未对齐')
            axes[key] = [round(v,8) for v in q]
            angles[key] = math.degrees(src.angle(dst))
    return dict(plan,axis_wxyz=axes['index_01_'+side],axes_wxyz=axes), angles


def generate(target, source, template, output):
    require(bpy.app.background, '仅允许在 Blender 后台独立进程中运行')
    for path,ext in ((target,'.blend'),(source,'.glb'),(template,'.json'),(output,'.json')):
        require(path.suffix.lower()==ext, f'{path} 应为 {ext}')
    require(not os.path.lexists(output), f'拒绝覆盖已有文件 {output}')
    p,old = read_plan(template)
    read_clip(source,p,old)  # validate the single-side source skeleton and selected channel mask
    doc,_ = parse_glb(source)
    rig,_,_ = open_rig(target,p['armature'],[p['wrist'],*p['bones'].values()])
    plan,angles = calibrate(rig,p,{n['name']:n for n in doc['nodes']})
    output.parent.mkdir(parents=True,exist_ok=True)
    temp = output.with_name(f'.finger-map-{uuid4().hex}.json')
    data = json.dumps(plan,indent=2,ensure_ascii=False,allow_nan=False)+'\n'
    stream = temp.open('x',encoding='utf8')
    try:
        with stream:
            stream.write(data)
        read_plan(temp)
        os.link(temp,output)
    finally:
        temp.unlink(missing_ok=True)
    peak = max(angles,key=angles.get)
    print(f'FINGER MAP OK  {output}，15 根。静止轴校正最大 {peak} {angles[peak]:.2f}°。请逐指复核握合方向。')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('target',type=Path)
    for flag in ('source','plan','out'):
        ap.add_argument('--'+flag,type=Path,required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    generate(args.target,args.source,args.plan,args.out)
