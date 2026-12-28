"""Run python3 tests/pilot_roundtrip.py FOLDER after studio.py pilot --out FOLDER.
Reports metre-based bidirectional nearest-vertex errors after round trip even when seams split."""
import sys
import json
from pathlib import Path
if 'bpy' not in sys.modules:
    if len(sys.argv)!=2:
        sys.exit("python3 tests/pilot_roundtrip.py 巡航员输出目录")
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
    from studio import run
    run(Path(__file__).resolve(),Path(sys.argv[1]).resolve(strict=True))
    sys.exit(0)
import bpy
import numpy as np
from mathutils.kdtree import KDTree

folder=Path(sys.argv[-1])
expected=set(json.loads((folder/'03-right.json').read_text(encoding='utf-8'))['axes_wxyz'])
bpy.ops.wm.open_mainfile(filepath=str(folder/'aster.blend'),load_ui=False,use_scripts=False)


def skeleton():
    (rig,)= [o for o in bpy.context.scene.objects if o.type=='ARMATURE']
    assert len(rig.data.bones)==53
    return rig


def play(rig,name):
    ad=rig.animation_data
    ad.action=None
    ad.use_nla=True
    for tr in ad.nla_tracks:
        tr.is_solo=False
    for tr in ad.nla_tracks:
        tr.mute=tr.name!=name
    assert name in ad.nla_tracks, list(ad.nla_tracks.keys())
    strips=ad.nla_tracks[name].strips
    return min(s.frame_start for s in strips)


def at(t):
    i=int(t//1)
    bpy.context.scene.frame_set(i,subframe=t-i)
    bpy.context.view_layer.update()


def capture(rig,clip):
    first=play(rig,clip)
    samples=[]
    for i in range(61):
        at(first+i)
        samples.append([np.array(b.matrix) for b in rig.pose.bones])
    return np.asarray(samples)


def vertices():
    dg=bpy.context.evaluated_depsgraph_get()
    all_points=[]
    for o in bpy.context.scene.objects:
        if o.type!='MESH' or o.hide_render:
            continue
        ev=o.evaluated_get(dg)
        data=ev.data
        buf=np.empty(len(data.vertices)*3,dtype=np.float32)
        data.vertices.foreach_get('co',buf)
        mat=np.array(ev.matrix_world)
        all_points.append(buf.reshape(-1,3)@mat[:3,:3].T+mat[:3,3])
    points=np.concatenate(all_points)
    assert np.isfinite(points).all()
    return points


def cloud_error(a,b):
    tree=KDTree(len(a))
    for i,pt in enumerate(a):
        tree.insert(pt,i)
    tree.balance()
    return max(tree.find(pt)[2] for pt in b)


def geometry(rig):
    result={}
    for clip,indices in (('Idle',(0,33,72)),('Signal',(0,28,39,60)),
                        ('TakeHold',(0,16,39,52,60)),('Pulse',(0,9,20,31,48))):
        first=play(rig,clip)
        for i in indices:
            at(first+i)
            result[(clip,i)]=vertices()
    return result


def verify_fingers(rig):
    diffs=np.abs(capture(rig,'Signal')-capture(rig,'TakeHold')).max(axis=(0,2,3))
    changed=set(b.name for b,d in zip(rig.pose.bones,diffs) if d>1e-5)
    others=max(d for b,d in zip(rig.pose.bones,diffs) if b.name not in expected)
    print('Finger check',len(changed),'other bone max delta',float(others))
    assert changed==expected and len(changed)==15, sorted(changed^expected)
    return float(others)


rig=skeleton()
assert bpy.context.scene.render.fps==30
verify_fingers(rig)
truth=geometry(rig)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.render.fps=30
bpy.context.scene.render.fps_base=1
# The importer’s optional icosphere is a bone widget, not part of the asset.
flags = {"disable_bone_shape": True} if "disable_bone_shape" in bpy.ops.import_scene.gltf.get_rna_type().properties else {}
bpy.ops.import_scene.gltf(filepath=str(folder/'aster.glb'), **flags)
rig=skeleton()
verify_fingers(rig)
output=geometry(rig)
errors={}
for (clip,i),a in truth.items():
    b=output[clip,i]
    e=max(cloud_error(a,b),cloud_error(b,a))
    errors[f'{clip}/{i}']=round(e*1000,6)
print('Sample errors in mm',json.dumps(errors))
peak=max(errors.values())
assert peak<.2, peak
print('PASS pilot 61 frames × 2 files,',len(errors),'shape pairs, worst',peak,'mm')
