"""Compare a self-contained GLB against a job's explicit rig and motion requirements."""
import collections
import json
import math
from pathlib import Path

from audit_glb import audit, unique


def expect(ok, reason):
    if not ok:
        raise ValueError(reason)


def num(v, lo=0, hi=1e9):
    return type(v) in (int,float) and lo <= v <= hi and math.isfinite(v)


def named(n):
    return isinstance(n,str) and n.strip() == n and 0 < len(n) <= 200


def clean_names(xs, n):
    return (isinstance(xs,list) and n <= len(xs) <= 512 and
            all(named(s) for s in xs) and len(xs)==len(set(xs)))


def plan_check(p):
    keys = {'schema','chains','weighted','actions','limits','no_controls'}
    expect(isinstance(p,dict) and not set(p)-keys and p.get('schema')=='rig-delivery/1',
           '请按 rig-delivery/1 填写，不能含未识别的字段')
    chains=p.get('chains')
    expect(isinstance(chains,list) and 1<=len(chains)<=128 and all(clean_names(c,2) for c in chains),
           '至少给出一条由两根或以上不同骨构成的祖先链')
    names={s for c in chains for s in c}
    root=chains[0][0]
    expect(len(names)<=512 and all(c[0]==root for c in chains),
           '各链从同一根骨起算，最多 512 个不同骨名')
    expect(clean_names(p.get('weighted'),1) and not set(p['weighted'])-names,
           'weighted 必须是 chains 内明确指定的带权骨名列表')
    expect(type(p.get('no_controls',False)) is bool,'no_controls 需为布尔值')
    lim=p.get('limits',{})
    expect(isinstance(lim,dict) and set(lim)<=set(('triangles','bytes','influences','primitives'))
           and all(type(x) is int and x>0 for x in lim.values()),'预算仅接受正整数')
    acts=p.get('actions',{})
    expect(isinstance(acts,dict) and len(acts)<=128,'actions 需为动作名到检查项的字典')
    for name,a in acts.items():
        expect(named(name) and isinstance(a,dict) and set(a)<={'seconds','tolerance','turn_deg','move_local'},
               '检查动作名与时长、允许偏差、旋转或位移阈值字段')
        turns, moves = a.get('turn_deg',{}), a.get('move_local',{})
        expect(isinstance(turns,dict) and isinstance(moves,dict) and (turns or moves)
               and set(turns)<=names and set(moves)<=names and
               all(num(v,.01,180) for v in turns.values()) and
               all(num(v,1e-6) for v in moves.values()),
               '动作至少指定一个链内骨局部转角（0.01–180°）或局部位移（≥0.000001）')
        expect(('seconds' in a and num(a['seconds'],.0001) and
                num(a.get('tolerance',.001),0,a['seconds']*.5)) or
               ('seconds' not in a and 'tolerance' not in a),'请核对动作时长和公差')
    return names


def test_contract(file, plan):
    p = plan if isinstance(plan,dict) else json.loads(Path(plan).read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
    names=plan_check(p)
    limits=p.get('limits',{})
    e={}
    file=Path(file)
    result=audit(file,True,bool(p.get('actions')),limits.get('influences',4),evidence=e)
    result.update(schema="rig-verdict/1", tool="character-rig-fx gate",file=file.name)
    if result['status'] not in ('pass','warn'):
        return result
    issues=result['errors']
    stats=result['stats']
    stats["bytes"]=file.stat().st_size
    for k,val in limits.items():
        actual=stats['max_influences' if k=='influences' else k]
        if actual>val:
            issues.append(f'{k} 超过预算 {actual} > {val}')
    data=e['doc']
    nodes=data['nodes']
    # Match one real skeleton, never assemble a pass from independent accessories or inactive scenes.
    visible_sets=collections.defaultdict(set)
    for i in sorted(e['visible']):
        ob=nodes[i]
        if 'skin' not in ob:
            continue
        js=data['skins'][ob['skin']]['joints']
        visible_sets[ob['skin']].update(js[k] for k in e['positive'][ob['mesh']])
    matches=[]
    closest=None
    for sid,actual in visible_sets.items():
        ids=data['skins'][sid]['joints']
        lookup=collections.defaultdict(list)
        for i in ids:
            lookup[nodes[i].get('name','')].append(i)
        missing=sorted(n for n in names if not lookup[n])
        dup=sorted(n for n in names if len(lookup[n])>1)
        unweighted=sorted(n for n in p['weighted'] if not any(i in actual for i in lookup[n]))
        if closest is None or sum(map(len,(missing,dup,unweighted)))<sum(map(len,closest)):
            closest=missing,dup,unweighted
        if not missing and not dup and not unweighted:
            matches.append((sid,{n:lookup[n][0] for n in sorted(names)},ids,actual))
    if not matches:
        if closest:
            for label,items in zip(('缺少骨','重名骨','未在目标蒙皮获得权重'),closest):
                if items: issues.append(label+' '+', '.join(items))
        else:
            issues.append('没有活动场景的蒙皮')
    if len({tuple(x[1].values()) for x in matches})>1:
        issues.append('找到多套相同命名的骨架，先单独导出目标')
    if matches:
        sid,by_name,ids,actual=matches[0]
        stats['validated_skin']=sid
        stats['weighted_joint_count']=len(actual)
        parents=e['parents']
        active=set(actual)
        for j in list(active):
            while j in parents and parents[j] not in active:
                j=parents[j]
                active.add(j)
        controls=[nodes[i].get('name','') for i in ids if
                  nodes[i].get('name','').upper().startswith(('CTRL-','MCH-','ORG-','CTRL_','MCH_','ORG_'))]
        if controls:
            (issues if p.get("no_controls") else result["warnings"]).append(
                "导出骨含控制/机制骨命名前缀 "+", ".join(controls[:12]))
        for a,b in sorted(set((a,b) for c in p['chains'] for a,b in zip(c,c[1:]))):
            i=by_name[b]
            while i!=by_name[a] and i in parents: i=parents[i]
            if i!=by_name[a]:
                issues.append(f'父链顺序错误 {a} → {b}')
        stats['turn_deg']={}
        for label,rule in p.get('actions',{}).items():
            clips=[(seconds,turns,e['moves'][i]) for i,(name,seconds,turns) in enumerate(e['clips']) if name==label]
            if len(clips)!=1:
                issues.append(f'{label} 动作数量应为 1，实际 {len(clips)}')
                continue
            seconds,turns,moves=clips[0]
            if 'seconds' in rule and abs(seconds-rule['seconds'])>rule.get('tolerance',.001):
                issues.append(f"{label} 时长不符，实测 {seconds:.6f}s，目标 {rule['seconds']}s")
            stats['turn_deg'][label]={}
            for bone,minimum in rule.get('move_local',{}).items():
                idx=by_name[bone]
                measured=moves.get(idx,0)
                stats.setdefault('move_local',{}).setdefault(label,{})[bone]=round(measured,9)
                if idx not in active:
                    issues.append(f'{label} 的 {bone} 平移不能带动任何有权顶点')
                if measured+1e-9<minimum:
                    issues.append(f'{label} 的 {bone} 局部位移不足，实测 {measured:.7f}，要求 {minimum}')
            for bone,minimum in rule.get('turn_deg',{}).items():
                idx=by_name[bone]
                measured=turns.get(idx,0)
                stats['turn_deg'][label][bone]=round(measured,6)
                if idx not in active:
                    issues.append(f'{label} 的 {bone} 不驱动任何有权顶点或其祖先链')
                if measured+1e-5<minimum:
                    issues.append(f'{label} 的 {bone} 旋转不足，实测 {measured:.3f}°，要求 {minimum}°')
    result['status']='fail' if issues else 'warn' if result['warnings'] else 'pass'
    return result
