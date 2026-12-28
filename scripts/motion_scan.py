"""Measure the evaluated rig in world space. No keyframes or source are written."""
import math
import numpy as np
import bpy
from mathutils import Vector
from rigging import require, coords


def anchor(arm,name):
    b = arm.pose.bones.get(name)
    require(b is not None,f"缺少骨骼 {name}")
    return arm.matrix_world @ b.head


def segment_distance(p,a,b):
    u = b-a
    require(u.length > 1.e-7, "两挂点重合，不能校验接触")
    s = min(1.,max(0.,u.dot(p-a)/u.length_squared))
    return (p-(a+u*s)).length,s


def stretch_probe(arm, meshes, spec):
    """Compare evaluated edges with the armature in rest position at clip start."""
    from pose_test import geometry
    limit = spec.get('limit',1.6)
    require(type(limit) in (float,int) and math.isfinite(limit) and limit>1,"stretch.limit 须大于 1")
    only = set(spec.get('meshes',[]))
    group = [m for m in meshes if m.name in only or (not only and m.find_armature()==arm)]
    require(group and (not only or len(group)==len(only)), "拉伸检测找不到指定网格")
    prev = arm.data.pose_position
    require(prev=='POSE', "请切到姿势位置后再做动作检查")
    rest = {}
    try:
        arm.data.pose_position = 'REST'
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        for obj in group:
            v,e = geometry(obj,graph)
            require(np.isfinite(v).all() and len(e),f"{obj.name} 静态顶点或边无效")
            l = np.linalg.norm(v[e[:,0]]-v[e[:,1]],axis=1)
            keep = l>1e-9
            require(keep.any(),f"{obj.name} 没有可比较的边")
            rest[obj.name] = (len(v), e, e[keep], l[keep])
    finally:
        arm.data.pose_position = prev
        bpy.context.view_layer.update()
    rows = {n:dict(max_ratio=0,frames_over=0,skipped_edges=len(e)-len(edges))
            for n,(_,e,edges,lengths) in rest.items()}
    def check(graph,t):
        for obj in group:
            num,edges,pairs,lengths = rest[obj.name]
            v,e = geometry(obj,graph)
            require(num==len(v) and np.array_equal(e,edges),f"{obj.name} 拓扑改变，无法逐边比较")
            require(np.isfinite(v).all(),f"{obj.name} 顶点异常，时刻 {t}")
            factors = np.linalg.norm(v[pairs[:,0]]-v[pairs[:,1]],axis=1)/lengths
            k = int(factors.argmax())
            peak = float(factors[k])
            row = rows[obj.name]
            if peak>limit:
                row['frames_over']+=1
            if peak>row['max_ratio'] or 'at' not in row:
                row.update(max_ratio=peak,at=t,edge=pairs[k].tolist())
    return check,dict(limit=limit,meshes=rows)


def analyze(meshes, plan):
    require(plan.get("schema")=="motion-probe/1", "需要 motion-probe/1 计划")
    known = {"schema","armature","track","sample_hz","probes","contacts","locks","floor","stretch","min_path","loop_tolerance"}
    require(not set(plan)-known,"发现未知探针字段 "+str(sorted(set(plan)-known)))
    sc = bpy.context.scene
    choices = [o for o in sc.objects if o.type=="ARMATURE" and o.name==plan.get("armature",o.name)]
    require(len(choices)==1,"请在计划里指明唯一的 armature")
    arm = choices[0]
    fps = sc.render.fps / sc.render.fps_base
    track = plan.get("track")
    if track:
        ad = arm.animation_data
        require(ad and track in ad.nla_tracks,f"缺少 NLA 轨道 {track}，请先 inspect 核对名称")
        ad.action = None
        ad.use_nla = True
        for tr in ad.nla_tracks:
            tr.is_solo = False
            tr.mute = tr.name!=track
        require(ad.nla_tracks[track].strips, "指定的 NLA 轨道为空")
        first = min(s.frame_start for s in ad.nla_tracks[track].strips)
        last = max(s.frame_end for s in ad.nla_tracks[track].strips)
    else:
        first,last = sc.frame_start,sc.frame_end
    duration = (last-first)/fps
    hz = float(plan.get("sample_hz",min(fps,60)))
    require(duration>0 and 1<=hz<=240 and duration*hz<=3000, "检查采样率或动作时长，最多 3000 个常规采样点")
    times = {min(i/hz,duration) for i in range(math.ceil(duration*hz-1e-8)+1)}
    contacts,locks = plan.get('contacts',[]), plan.get('locks',[])
    points = set(plan.get("probes",[]))
    for c in contacts:
        require(len(c['segment'])==2 and coords(c['target']) and float(c['tolerance'])>=0,"接触检查配置错误")
        points.update(c["segment"])
        times.add(c['time'])
    for c in locks:
        require(c['end']>c['start'] and c['tolerance']>=0, "检查支撑时间")
        points.add(c['bone'])
        times.update([c["start"],c["end"]])
    require(points or 'floor' in plan or 'stretch' in plan, '至少指定一个挂点、足底、拉伸、触点或支撑骨')
    require(all(type(t) in (float,int) and 0<=t<=duration+1e-5 for t in times),
            f"采样区间超出动作时长 {duration:.4g}s，请确认帧率和 NLA 片段")
    times = sorted(times)
    joints, failures = {}, []
    check_floor = plan.get('floor')
    floor_rows = []
    if check_floor is not None:
        only = set(check_floor.get("meshes",[]))
        probes = [m for m in meshes if not only or m.name in only]
        require(probes and (not only or len(probes)==len(only)), "足底检测找不到指定网格")
    result = {}
    edge_check = None
    if 'stretch' in plan:
        sc.frame_set(math.floor(first),subframe=first-math.floor(first))
        edge_check,result['stretch'] = stretch_probe(arm,meshes,plan['stretch'])
    for t in times:
        frame = first + t*fps
        sc.frame_set(math.floor(frame), subframe=frame-math.floor(frame))
        graph = bpy.context.evaluated_depsgraph_get()
        if edge_check:
            edge_check(graph,t)
        live = arm.evaluated_get(graph)
        pose = {n:anchor(live,n) for n in sorted(points)}
        require(all(math.isfinite(el) for x in pose.values() for el in x),"挂点坐标无效")
        joints[t] = pose
        if check_floor is not None:
            low = float("inf")
            for o in probes:
                ev = o.evaluated_get(graph)
                v = ev.data.vertices
                if len(v):
                    data = np.empty(len(v)*3,np.float32)
                    v.foreach_get('co',data)
                    z = np.asarray(ev.matrix_world[2])
                    low = min(low, float((data.reshape(-1,3)@z[:3]).min()+z[3]))
            require(math.isfinite(low),f"采样 {t} 没有可用足底顶点")
            floor_rows.append((low,t))
    hits, planted = [],[]
    if edge_check:
        rows = result["stretch"]["meshes"]
        result["stretch"]["max_ratio"] = max(row["max_ratio"] for row in rows.values())
        for n,row in rows.items():
            if row["frames_over"]:
                failures.append(f"{n} 在 {row['at']:.4g}s 拉长至 {row['max_ratio']:.5g} 倍，检查边 {row['edge']}")
    for c in contacts:
        a,b = [joints[c["time"]][k] for k in c["segment"]]
        d,s = segment_distance(Vector(c["target"]),a,b)
        hits.append(dict(time=c["time"],distance=d,along=s,tolerance=c["tolerance"],a=list(a),b=list(b)))
        if d>c["tolerance"]:
            failures.append(f'{c["time"]}s 刃段离靶 {d:.5g}')
    for c in locks:
        n = c['bone']
        d,at = max(((joints[t][n]-joints[c['start']][n]).length,t)
                   for t in times if c["start"]<=t<=c["end"])
        planted.append(dict(bone=n,maximum_drift=d,at=at,tolerance=c['tolerance']))
        if d>c['tolerance']:
            failures.append(f"{n} 漂移 {d:.5g}")
    if floor_rows:
        low,at = min(floor_rows)
        result["floor"] = {"minimum_z":low,"at":at}
        if low < float(check_floor.get('z',0))-float(check_floor['tolerance']):
            failures.append(f"最低点 Z={low:.5g}，检查穿地或挂件")
    path = {}
    for n in sorted(points):
        trace = [joints[t][n] for t in times]
        delta = (trace[0]-trace[-1]).length
        path[n]=dict(travel=sum((a-b).length for a,b in zip(trace,trace[1:])),end_gap=delta)
        if "loop_tolerance" in plan and delta>plan["loop_tolerance"]:
            failures.append(f"{n} 循环首尾相差 {delta:.5g}")
    if "min_path" in plan:
        for n,limit in plan["min_path"].items():
            require(n in path,f"{n} 不在采样目标中")
            if path[n]["travel"]<limit:
                failures.append(f"{n} 移动不足，请检查是否有有效动作")
    return dict(schema="motion-probe-result/1",track=track or "scene",fps=fps,duration=duration,
                samples=len(times),status="fail" if failures else "pass",failures=failures,
                paths=path,contacts=hits,locks=planted,**result)
