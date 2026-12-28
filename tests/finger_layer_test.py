"""python3 tests/finger_layer_test.py /path/to/authorized/hands.glb"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
sys.dont_write_bytecode=True
PLAN = ROOT/'assets/finger-plan.json'


def fixture(path):
    import bpy
    from mathutils import Quaternion
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    scene.render.fps,scene.render.fps_base=30,1
    data=bpy.data.armatures.new('Hands')
    rig=bpy.data.objects.new('Rig',data)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active=rig
    bpy.ops.object.mode_set(mode='EDIT')
    for side,x in [('R',0.2),('L',-0.2)]:
        def bone(label,parent,y,size,offset=0):
            b=data.edit_bones.new(label+'.'+side)
            b.head=(x+offset,y,0)
            b.tail=(x+offset,y+size,0)
            b.parent=parent
            return b
        wrist=bone('hand',bone('forearm',bone('shoulder',None,0,.25),.25,.25),.5,.08)
        for j,digit in enumerate(('thumb','index','middle','ring','pinky')):
            b=wrist
            for i in range(3):
                b=bone(f'{digit}.{i+1:02}',b,.58+i*.025,.025,(j-2)*(.019 if x>0 else -.019))
    bpy.ops.object.mode_set(mode='OBJECT')
    # One weighted triangle per bone suffices to exercise a real glTF skin.
    xyz=[]; faces=[]
    for b in data.bones:
        i=len(xyz)
        xyz.extend([(b.head_local.x+dx,b.head_local.y,0) for dx in (-.005,.005)]+[tuple(b.tail_local)])
        faces.append([i,i+1,i+2])
    mesh=bpy.data.meshes.new('Skin')
    mesh.from_pydata(xyz,[],faces)
    obj=bpy.data.objects.new('Skin',mesh)
    scene.collection.objects.link(obj)
    obj.parent=rig
    obj.modifiers.new('Skin','ARMATURE').object=rig
    for i,b in enumerate(data.bones):
        obj.vertex_groups.new(name=b.name).add(faces[i],1,'REPLACE')
    for i,name in enumerate(['shoulder.R','forearm.R','hand.R','hand.L','middle.03.L','index.02.R']):
        pb=rig.pose.bones[name]
        pb.rotation_mode='XYZ' if i==5 else 'QUATERNION'
        prop='rotation_euler' if i==5 else 'rotation_quaternion'
        for frame,a in [(5,.01),(29,.5),(53,.13)]:
            q=Quaternion((1,i*.07,.2),a*(1+i*.1))
            setattr(pb,prop,q.to_euler() if i==5 else q)
            pb.keyframe_insert(data_path=prop,frame=frame)
    ad=rig.animation_data
    ad.action.name='Reach'
    scene.frame_set(5)
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


def check(work, source):
    import bpy
    import finger_layer as fl
    from mathutils import Quaternion
    from audit_glb import parse_glb, Accessor

    def matrices(path):
        bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)
        scene=bpy.context.scene
        rig=scene.objects['Rig']
        results={}
        for frame in range(5,54):
            scene.frame_set(frame)
            for b in rig.pose.bones:
                results[frame,b.name]=tuple(v for row in b.matrix for v in row)
        bag=bpy.data.actions['Reach'].layers[0].strips[0].channelbags[0]
        curves={(f.data_path,f.array_index):[(tuple(k.co),k.interpolation) for k in f.keyframe_points]
                for f in bag.fcurves}
        return results,curves,(scene.render.fps,scene.render.fps_base)
    original,before,timing=matrices(work/'original.blend')
    result,after,fps=matrices(work/'new.blend')
    assert before==after and timing==fps and set(bpy.data.actions.keys())=={'Reach','Reach_Grip'}
    plan,q=fl.read_plan(PLAN)
    selected=set(plan['bones'].values())
    changed={name for (frame,name),m in result.items() if max(abs(x-y) for x,y in zip(m,original[frame,name]))>1e-5}
    assert changed==selected,changed
    doc,bin_data=parse_glb(work/'verify.glb')
    views=[(bin_data[v.get('byteOffset',0):][:v['byteLength']],v.get('byteOffset',0),v.get('byteStride',0))
           for v in doc['bufferViews']]
    def samples(i):
        return list(Accessor(doc['accessors'][i],views,i,lambda _:None))
    def rotations(clip):
        out={}
        for c in clip['channels']:
            t=c['target']
            if t['path']=='rotation':
                s=clip['samplers'][c['sampler']]
                times=samples(s['input'])
                assert abs((times[-1][0]-times[0][0])-1.6)<1e-5
                out[doc['nodes'][t['node']]['name']]=samples(s['output'])
        return out
    tracks={a['name']:rotations(a) for a in doc['animations']}
    assert set(tracks)=={'Reach','Reach_Grip'}
    a,b=tracks['Reach'],tracks['Reach_Grip']
    assert set(a)==set(b) and {key for key in a if a[key]!=b[key]}==selected
    assert b['index.02.R'][-1][0]<-.5 and len(b['index.02.R'])==49
    # Check an oblique thumb's rest correction at fractional sample 1.875.
    thumb=fl.read_clip(source,plan,q)['thumb_01_r']
    for i,(x,y,z,w) in enumerate(b['thumb.01.R']):
        t=i*90/48
        j=min(int(t),89)
        assert abs(Quaternion((w,x,y,z)).normalized().dot(thumb[j].slerp(thumb[j+1],t-j).normalized()))>.99999

    def fail(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError('损坏的计划或输出冲突未被拦截')
    # Existing .blend and report are both immutable, including on failure.
    args=sys.argv
    try:
        for out in ('original.blend','new.blend','collision.blend'):
            report=work/'collision.json'
            report.write_text('keep-me',encoding='utf8')
            sys.argv=['blender','--',str(work/'original.blend'),'--source',str(source),
                      '--plan',str(PLAN),'--out',str(work/out)]
            fail(fl.main)
            assert report.read_text(encoding='utf8')=='keep-me' and not (work/'collision.blend').exists()
    finally:
        sys.argv=args
    candidate=work/'plan.json'
    def read(p):
        candidate.write_text(json.dumps(p),encoding='utf8')
        return fl.read_plan(candidate)
    for changes in ({'clip':'TakeHold_l'},{'clip':'TakeHold_r_wrist'},{'wrist':'hand.L'},
                    {'axis_wxyz':[1,0,0,0]},{'axis_wxyz':[0,0,0,0]},
                    {'axes_wxyz':{'hand_r':plan['axis_wxyz']}},{'bones':{}},
                    {'bones':dict(plan['bones'],index_01_r='index.01.L')},
                    {'bones':dict(plan['bones'],index_01_r='index.02.R')}):
        fail(lambda:read(dict(plan,**changes)))
    bad=dict(plan['bones'],index_01_r='index.02.R',index_02_r='index.01.R')
    fail(lambda:fl.bake(work/'original.blend',dict(plan,bones=bad),fl.read_clip(source,plan,q)))
    fail(lambda:fl.bake(work/'original.blend',dict(plan,frames=[0,50]),fl.read_clip(source,plan,q)))
    fail(lambda:fl.bake(work/'original.blend',dict(plan,output_action='Reach'),fl.read_clip(source,plan,q)))
    # Layer the other side onto the existing NLA strip. Validate per-bone roll and fade boundaries.
    left=dict(plan,clip='TakeHold_l',side='L',wrist='hand.L',base_action='Reach_Grip',
              output_action='Both',frames=[9,49],fade=3,axes_wxyz={'index_02_l':[0,.70710678,.70710678,0]},
              bones={k[:-1]+'l':v[:-1]+'L' for k,v in plan['bones'].items()})
    p,axes=read(left)
    motions=fl.read_clip(source,p,axes)
    assert motions['index_02_l'][-1].x<-.5
    fl.bake(work/'new.blend',p,motions)
    scene=bpy.context.scene
    rig=scene.objects['Rig']
    for frame in range(5,54):
        scene.frame_set(frame)
        for bone in rig.pose.bones:
            if bone.name in p['bones'].values() and 9<frame<49:
                continue
            m=tuple(v for row in bone.matrix for v in row)
            assert max(abs(x-y) for x,y in zip(m,result[frame,bone.name]))<1e-5,(frame,bone.name)
    scene.frame_set(46)
    assert rig.pose.bones['index.02.L'].matrix_basis.to_quaternion().x<-.45
    assert rig.animation_data.nla_tracks['Both'].is_solo
    print('PASS 49 frames × 36 bones, original + NLA export, both sides, FK, roll and fades')


def main(source):
    import studio
    source=source.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='finger-test-',dir=Path.cwd()) as folder:
        work=Path(folder)
        target,out=work/'original.blend',work/'new.blend'
        studio.run(HERE,'make',work,source)
        old=target.read_bytes()
        studio.run('finger_layer.py',target,'--source',source,'--plan',PLAN,'--out',out)
        assert old==target.read_bytes()
        glb=studio.job('export',out,work/'verify.glb','--mode','nla','--influences','4')
        report=studio.audit(glb,require_skin=True,require_motion=True)
        assert report['status'] not in ('fail','incomplete'),report
        print('Exported',report['stats']['animations'])
        studio.run(HERE,'check',work,source)


if __name__=='__main__':
    if '--' in sys.argv:
        op,folder,library=sys.argv[sys.argv.index('--')+1:]
        if op=='make':
            fixture(Path(folder)/'original.blend')
        else:
            check(Path(folder),Path(library))
    else:
        ap=argparse.ArgumentParser(description=__doc__)
        ap.add_argument('source',type=Path)
        main(ap.parse_args().source)
