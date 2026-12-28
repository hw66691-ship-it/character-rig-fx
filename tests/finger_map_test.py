"""python3 tests/finger_map_test.py /path/to/authorized/hands.glb"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1]/'scripts')]


def check(folder, source):
    import bpy
    import finger_map as fm
    from finger_layer_test import fixture, PLAN
    from mathutils import Vector

    def rejected(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError('应拒绝冲突或不兼容的候选计划')

    original = folder/'original.blend'
    target = folder/'rolled.blend'
    fixture(original)
    bpy.ops.object.mode_set(mode='EDIT')
    # Known straight, mirrored hands. Every phalanx has a different nonzero roll.
    for i,bone in enumerate(bpy.context.object.data.edit_bones):
        bone.roll = .31*(i-13)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=str(target))
    before = target.read_bytes()
    template = json.loads(PLAN.read_text(encoding='utf8'))
    for side,sign in [('R',1),('L',-1)]:
        src,out = folder/f'{side}.json',folder/f'{side}-result.json'
        plan = dict(template,wrist='hand.'+side,side=side,clip='TakeHold_'+side.lower(),
                    bones={k[:-1]+side.lower():v[:-1]+side for k,v in template['bones'].items()})
        src.write_text(json.dumps(plan),encoding='utf8')
        fm.generate(target,source,src,out)
        p,axes = fm.read_plan(out)
        assert {k:v for k,v in plan.items() if k!='axis_wxyz' and k!='axes_wxyz'} == {
                k:v for k,v in p.items() if k!='axis_wxyz' and k!='axes_wxyz'}
        assert len(p['axes_wxyz'])==15 and target.read_bytes()==before
        bones = bpy.context.scene.objects['Rig'].data.bones
        for name,dest in p['bones'].items():
            frame = bones[dest].matrix_local.to_quaternion() @ axes[name]
            assert (frame @ Vector((1,0,0))-Vector((0,1,0))).length<1e-5
            if not name.startswith('thumb'):
                assert (frame @ Vector((0,1,0))-Vector((-sign,0,0))).length<1e-5
                assert (frame @ Vector((0,0,1))-Vector((0,0,sign))).length<1e-5
        data = out.read_bytes()
        rejected(lambda:fm.generate(target,source,src,out))
        assert out.read_bytes()==data
    bpy.ops.object.mode_set(mode='EDIT')
    edit = bpy.context.object.data.edit_bones
    edit['middle.01.R'].head = edit['hand.R'].head
    bpy.ops.object.mode_set(mode='OBJECT')
    broken = folder/'zero-palm.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(broken))
    rejected(lambda:fm.generate(broken,source,PLAN,folder/'invalid.json'))
    assert not (folder/'invalid.json').exists()
    print('PASS two mirrored palms, 30 longitudinal axes, 24 roll axes, overwrite and degenerate-palm rejection')


if __name__=='__main__':
    if '--' in sys.argv:
        check(*map(Path,sys.argv[sys.argv.index('--')+1:]))
    else:
        import studio
        ap = argparse.ArgumentParser(description=__doc__)
        ap.add_argument('source',type=Path)
        library = ap.parse_args().source.resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix='finger-map-',dir=Path.cwd()) as work:
            studio.run(HERE,Path(work).resolve(),library)
