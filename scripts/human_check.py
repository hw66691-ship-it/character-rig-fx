"""Narrow humanoid intake for named game skeletons and optional Charbaby evidence."""
import argparse
import json
import os
import sys
from pathlib import Path

from audit_glb import audit,unique
from delivery import expect,plan_check,test_contract


def body_plan(style):
    """Core structural subset. Do not assume finger naming or require optional twist joints."""
    if style=='engine':
        spine=['pelvis','spine_01','neck_01','head']
    elif style=='godot':
        spine=['Hips','Spine','Neck','Head']
    elif style in ('mixamo','mixamo-colon'):
        tag='mixamorig'+(':' if style.endswith('colon') else '')
        spine=[tag+n for n in ('Hips','Spine','Neck','Head')]
    else:
        raise ValueError('未知骨架命名方式')
    chains=[spine]
    weighted=[spine[-1]]
    for side in ('Left','Right'):
        if style=='engine':
            names=[n+'_'+side[0].lower() for n in ('upperarm','lowerarm','hand','thigh','calf','foot')]
        elif style=='godot':
            names=[side+n for n in ('UpperArm','LowerArm','Hand','UpperLeg','LowerLeg','Foot')]
        else:
            names=[tag+side+n for n in ('Arm','ForeArm','Hand','UpLeg','Leg','Foot')]
        chains.extend([spine[:2]+names[:3],spine[:1]+names[3:]])
        weighted.extend(names[2::3])
    return dict(schema='rig-delivery/1',chains=chains,weighted=weighted)


def read(file):
    expect(file.is_file() and file.stat().st_size<=8*1024*1024,'输入清单需要是本地 JSON，最多 8 MiB')
    doc=json.loads(file.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
    expect(isinstance(doc,dict),'清单应为一个 JSON 对象')
    return doc


def dependencies(manifest,checks):
    errors=[]
    if manifest is not None:
        name=manifest.get('mesh_source')
        if manifest.get('ok',True) is not True or not isinstance(name,str) or not name.strip():
            errors.append('上游未成功或没有 mesh_source，请核实输入实体')
        elif 'synthetic_preview_humanoid' in name.strip().lower():
            errors.append('mesh_source 是合成占位体，不能代表拟合结果')
    if checks is not None:
        if checks.get('passed') is not True:
            errors.append('上游导出检查未通过')
        rows=checks.get('checks')
        for name in ('gltf_spec','three','blender_import'):
            item=rows.get(name) if isinstance(rows,dict) else None
            if not isinstance(item,dict) or item.get('ok') is not True:
                errors.append(name+' 未通过或被跳过')
    return errors


def inspect(file, custom=None, manifest=None, checks=None, require_motion=False):
    # This is a preliminary check. The caller still specifies the desired action and thresholds.
    errors=dependencies(manifest,checks)
    evidence={}
    a=audit(file,require_skin=True,max_influences=8,evidence=evidence)
    result=dict(schema='human-check/1',file=file.name,errors=errors,warnings=a['warnings'][:],
                source_report=manifest is not None, export_report=checks is not None,
                body_clips=[],other_clips=[],status='fail',draft_written=False)
    if a['status'] not in ('pass','warn'):
        errors.extend(a['errors']+a['unsupported'])
        if a['status']=='incomplete' and not dependencies(manifest,checks):
            result['status']='incomplete'
        return result,None
    doc=evidence['doc']
    visible=evidence['visible']
    active=sorted({doc['nodes'][i]['skin'] for i in visible if 'skin' in doc['nodes'][i]})
    names=[{doc['nodes'][i].get('name') for i in doc['skins'][s]['joints']} for s in active]
    found=[]
    if custom is not None:
        plan_check(custom)
        found.append(('custom',custom))
    else:
        for name in ('engine','godot','mixamo','mixamo-colon'):
            candidate=body_plan(name)
            needed=plan_check(candidate)
            if any(needed<=n for n in names):
                found.append((name,candidate))
    if len(found)!=1:
        errors.append('无法唯一识别这副人形主骨链。自定义角色请提供与实际骨名相符的 --plan')
        return result,None
    style,plan=found[0]
    result['naming']=style
    v=test_contract(file,plan)
    result['warnings']=list(dict.fromkeys(result['warnings']+v['warnings']))
    if v['status'] not in ('pass','warn'):
        errors.extend(v['errors']+v['unsupported'])
        return result,None
    sid=v['stats']['validated_skin']
    ids=doc['skins'][sid]['joints']
    # Only joints that carry weight or are ancestors of those joints can count.
    affect=set()
    for idx in visible:
        node=doc['nodes'][idx]
        if node.get('skin')==sid:
            affect.update(ids[k] for k in evidence['positive'][node['mesh']])
    for i in list(affect):
        while i in evidence['parents'] and evidence['parents'][i] not in affect:
            i=evidence['parents'][i]
            affect.add(i)
    chain=plan_check(plan)
    # Blinking and eye-only tracks are never part of the preset's body test.
    # For an artist-supplied plan its named chains define what counts as movement.
    if style!='custom':
        chain.difference_update(plan['chains'][0][2:])
    drivers={i:doc['nodes'][i].get('name') for i in ids if i in affect and doc['nodes'][i].get('name') in chain}
    for i,(name,seconds,turn) in enumerate(evidence['clips']):
        moves=evidence['moves'][i]
        drive=sorted(n for j,n in drivers.items() if turn.get(j,0)>=.5 or moves.get(j,0)>=.001)
        row=dict(name=name[:160],seconds=round(seconds,6),drivers=drive)
        result['body_clips' if drive else 'other_clips'].append(row)
    result['skin']=sid
    result['joints']=len(ids)
    result['max_influences']=v['stats']['max_influences']
    if not result['body_clips']:
        (errors if require_motion else result['warnings']).append('未检出主链关键帧运动。检查导出的身体片段和 A 姿用途')
    if not errors:
        result['status']='warn' if result['warnings'] else 'pass'
    return result,plan if not errors else None


def main(argv=None):
    p=argparse.ArgumentParser(description='人形入库检查，支持常见 Humanoit/MPFB 游戏骨名与定制计划',allow_abbrev=False)
    p.add_argument('input',type=Path)
    for key in ('plan','manifest','export-checks','draft','out'):
        p.add_argument('--'+key,type=Path,required=key=='out')
    p.add_argument('--require-body-motion',action='store_true')
    a=p.parse_args(argv)
    try:
        files=[f for f in [a.out,a.draft] if f is not None]
        expect(len({f.resolve() for f in files})==len(files),'报告、计划必须分开')
        for f in files:
            expect(f.suffix.lower()=='.json' and not os.path.lexists(f),'请提供新的 JSON 路径')
        def maybe(f):
            return read(f) if f is not None else None
        result,plan=inspect(a.input,maybe(a.plan),maybe(a.manifest),maybe(a.export_checks),a.require_body_motion)
        def save(path,data):
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('x',encoding='utf8') as f:
                f.write(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
        if a.draft and plan:
            save(a.draft,plan)
            result['draft_written']=True
        save(a.out,result)
        print('人形检查',result['status'],a.out)
        return 0 if result['status'] in ('pass','warn') else 1
    except (ValueError,TypeError,OSError,RecursionError) as exc:
        print('人形检查无法执行',str(exc)[:320],file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
