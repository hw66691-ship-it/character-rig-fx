"""星潮鳐，非人形例子。和 studio.py 放在一起运行 python3 ray_example.py --out ray-build
仅使用本地程序构造的几何、顶点色和动作。Blender 坐标采用 Z 向上、头朝 −Y。
"""
import argparse
import json
import subprocess
import sys
from math import pi, tau, sin, cos, sqrt, exp, radians, acos
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve()
SPAN, H, LENGTH = 3.15, 1.30, 96  # 单翼展、身体高度、循环间隔数

def mix(a, b, t):
    t = max(0., min(t, 1.))
    return tuple(x+(y-x)*t for x,y in zip(a,b))

def rgb(code):
    def linear(x):
        return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4
    return tuple(linear(int(code[i:i+2],16)/255) for i in (0,2,4))

NAVY, INK, BLUE, SEA, SKY, MILK, GOLD, SUN, CORAL = map(
    rgb, '061545 070a22 143eac 00adb8 57f4e2 e1fff4 ffa624 fff1a7 fb7656'.split())

class Surface:
    """每个截面只存一圈点。首尾各收为单顶点，环间接四边面。"""
    def __init__(self):
        self.xyz, self.colors, self.faces = [], [], []

    def loft(self, sample, rows, sides):
        last = []
        for i in range(rows+1):
            ids = []
            for j in range(1 if i in (0,rows) else sides):
                p,c = sample(i/rows, tau*j/sides)
                ids.append(len(self.xyz))
                self.xyz.append((p[0],p[1],p[2]+H))
                self.colors.extend((*c,1.))
            if last:
                for j in range(sides):
                    k = (j+1)%sides
                    if len(last)==1: f = (last[0],ids[j],ids[k])
                    elif len(ids)==1: f = (last[k],last[j],ids[0])
                    else: f = (last[j],ids[j],ids[k],last[k])
                    self.faces.append(f)
            last = ids

    def mesh(self, name, material):
        import bpy, bmesh
        m = bpy.data.meshes.new(name)
        m.from_pydata(self.xyz,[],self.faces)
        bm = bmesh.new()
        bm.from_mesh(m)
        bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        if any(not e.is_manifold for e in bm.edges):
            raise ValueError(f"{name} 截面接缝没有闭合")
        bm.to_mesh(m)
        bm.free()
        m.polygons.foreach_set("use_smooth",[True]*len(m.polygons))
        col = m.color_attributes.new(name="Pigment",type="BYTE_COLOR",domain="POINT")
        col.data.foreach_set("color",self.colors)
        m.materials.append(material)
        m.update()
        obj = bpy.data.objects.new(name,m)
        bpy.context.scene.collection.objects.link(obj)

def section(x,a):
    # 中线切向保持连续，翼尖弦长和厚度一起归零。
    s, v = abs(x), .5-.5*cos(a)
    q = (sqrt(s*s+.009)-sqrt(.009))/(sqrt(1.009)-sqrt(.009))
    chord = (1.33-.70*q**.92)*sqrt(max(0,1-s*s))
    y = .91*q**1.33 + chord*(2*v-1)
    z = .29*q**4-.11*sin(pi*q)+q*chord*(.11*sin(pi*v)+.067*sin(2*pi*v))
    z += (.46*exp(-(s/.235)**2)+.09)*(1-s*s)**.52*sin(a)*(1+.26*cos(a))
    return SPAN*x,y,z

def wave(s):
    return .12*sin(5*sqrt(s*s+.006)+.5)

def mantle(u, a):
    # 轨道纹顺着翼面流向，腹部浅色。所有色值随蒙皮变形，无外部贴图。
    x = sin(pi*(u-.5))
    s, v = abs(x), .5-.5*cos(a)
    c = mix(BLUE,SEA,.12+.69*s+.24*cos(a))
    if a > pi: c = mix(MILK,SKY,.60*s+.15*cos(a))
    else:
        stripe = v+wave(s)
        c = mix(c, NAVY,.92*exp(-((stripe-.52)/.170)**2))
        c = mix(c, SKY,.80*exp(-((stripe-.295)/.054)**2))
        c = mix(c, BLUE,.84*exp(-((stripe-.77)/.12)**2))
        c = mix(c, SKY,.86*exp(-((stripe-.83)/.041)**2))
    edge = min(v,1-v,(1-s)*.9)
    c = mix(c,NAVY,(.030-edge)*120)
    c = mix(c,mix(CORAL,SUN,s),(.014-edge)*160)
    return section(x,a),c

def jewels(surf):
    # 金箔星斑嵌在曲面内外两侧，边线不受躯干顶点色采样密度限制。
    def inlay(cx,cy,rx,ry,star):
        def point(u,a):
            r = sin(pi*u)/(1.+star*1.35*abs(sin(2*a))**1.42)
            x = cx+rx*r*cos(a)
            v = cy+ry*r*sin(a)-wave(abs(x))
            X,Y,Z = section(x,acos(1-2*v))
            return (X,Y,Z+.021*cos(pi*u)), mix(GOLD,SUN,cos(pi*u)**2)
        surf.loft(point,8,40 if star else 14)
    inlay(0,.48,.108,.155,1)
    for side in (-1,1):
        for k in range(7):
            d = (1.5, .65, .85)[k%3]*(1-.06*k)
            inlay(side*(.19+.115*k),.52,.022*d,.047*d,k%3==0)
            inlay(side*(.239+.115*k),.60,.009,.016,0)
    # 嘴角向上，坐标随正面弧度而变。
    def smile(u,a):
        q = 2*u-1
        x,y,z = section(.091*q,-.092+.19*q*q)
        r = .017*sin(pi*u)**.36
        return (x,y-.003+r*cos(a),z+r*sin(a)),INK
    surf.loft(smile,24,8)

def streamer(u,a):
    r = sin(pi*u)**.42
    leaf = exp(-((u-.91)/.052)**2)
    x = r*(.135*(1-u)**2+.040+.73*leaf)*cos(a)
    z = r*(.115*(1-u)**2+.039+.050*leaf)*sin(a)+.14*sin(u*pi*2)+.26*u
    c = mix(BLUE,SEA,.4+.5*sin(9*pi*u))
    if u>.78: c = mix(c,mix(SKY,GOLD,abs(cos(a))**4),(u-.78)*15)
    return (x,.72+3.64*u,z),c

def face(surf,side):
    # 两个向前卷起的头鳍，角膜、虹膜、瞳孔和眼神光使用同一个局部坐标系。
    def fin(u,a):
        r = sin(pi*u)**.53
        x = .54+.29*sin(2.5*u)+.15*r*cos(a)
        z = .06+.21*u**3-.21*sin(3.4*u)+.092*r*sin(a)
        return (side*x,-.53-1.22*u,z), mix(mix(BLUE,SKY,u),GOLD,(u-.78)*6)
    surf.loft(fin,28,16)
    from mathutils import Vector
    n = Vector((.55*side,-.76,.42)).normalized()
    t = Vector((.76,.55*side,0)).normalized()
    b = n.cross(t)
    center = Vector((side*.46,-.91,.225))
    def bead(p,rx,ry,rz,c):
        def point(u,a):
            q = p+sin(pi*u)*(rx*t*cos(a)+ry*b*sin(a))+rz*n*cos(pi*u)
            return q,c
        surf.loft(point,14,28)
    bead(center,.224,.212,.148,NAVY)
    bead(center+.047*n,.196,.185,.145,MILK)
    bead(center+.105*n,.156,.165,.112,SEA)
    bead(center+.132*n,.124,.144,.103,INK)
    bead(center+.218*n-.044*t+.066*b,.042,.042,.021,MILK)
    bead(center+.228*n+.041*t-.037*b,.018,.018,.011,SKY)

def plan():
    # 尾链不会牵动胸鳍，双眼随躯干刚性移动。
    bones = []
    def bone(name,parent,h,t,r):
        bones.append(dict(name=name,parent=parent,head=h,tail=t,radius=r))
        return name
    root = bone("Swim",None,[0,-1.14,H],[0,.96,H],.32)
    wings, tail = [root], [root]
    for side,label in [(-1,'R'),(1,'L')]:
        parent = root
        points = [[side*x,.82*(x/SPAN)**1.4,H+.22*(x/SPAN)**4]
                  for x in (.36,1.07,1.77,2.47,SPAN)]
        for i,(a,b) in enumerate(zip(points,points[1:])):
            parent = bone(f"Wing{i+1}.{label}",parent,a,b,.29)
            wings.append(parent)
    parent = root
    for i in range(6):
        parent = bone(f"Tail{i+1}",parent,[0,.96+i*.57,H],[0,.96+(i+1)*.57,H],.16)
        tail.append(parent)
    return dict(schema="rig-plan/1",name="Starwake",bones=bones,
                bindings={"Mantle":wings,"Streamer":tail,"Mask":[root]})

def sculpt(out):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mat = bpy.data.materials.new("Lagoon")
    if mat.node_tree is None: mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Roughness"].default_value = .35
    pigment = mat.node_tree.nodes.new("ShaderNodeVertexColor")
    pigment.layer_name = "Pigment"
    mat.node_tree.links.new(pigment.outputs["Color"],shader.inputs["Base Color"])
    skin, tail, mask = Surface(),Surface(),Surface()
    skin.loft(mantle,154,92)
    jewels(skin)
    tail.loft(streamer,84,20)
    for side in (-1,1): face(mask,side)
    skin.mesh("Mantle",mat)
    tail.mesh("Streamer",mat)
    mask.mesh("Mask",mat)
    (out/"ray.rig.json").write_text(json.dumps(plan(),indent=2)+"\n",encoding="utf-8")
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"ray-static.blend"),compress=True)

def animate(out):
    import bpy
    from mathutils import Quaternion, Vector
    bpy.ops.wm.open_mainfile(filepath=str(out/"ray-bound.blend"))
    arm = bpy.data.objects["Starwake"]
    scene = bpy.context.scene
    scene.render.fps,scene.frame_start,scene.frame_end = 24,1,LENGTH+1
    def turn(name,x=0.,y=0.,z=0.):
        p = arm.pose.bones[name]
        q = p.bone.matrix_local.to_quaternion()
        p.rotation_mode = 'QUATERNION'
        r = Quaternion((1,0,0),radians(x)) @ Quaternion((0,1,0),radians(y)) @ Quaternion((0,0,1),radians(z))
        p.rotation_quaternion = q.inverted() @ r @ q
        p.keyframe_insert("rotation_quaternion",frame=frame,group=name)
    for f in range(LENGTH+1):
        frame, phase = f+1, tau*(f%LENGTH)/LENGTH
        body = arm.pose.bones["Swim"]
        body.location = Vector((.10*sin(phase),-.075*cos(phase*2),.14*sin(2*phase-.6)))
        body.keyframe_insert("location",frame=frame,group=body.name)
        turn("Swim",x=3.5*sin(2*phase-.2),y=5.5*sin(phase),z=4.6*cos(phase))
        for side,label in [(-1,'R'),(1,'L')]:
            for i in range(4):
                wave = 2*phase-.69*i+.11*side*sin(phase)
                turn(f"Wing{i+1}.{label}",x=3*sin(wave-.8),y=-side*(10+2*i)*sin(wave))
        for i in range(6):
            turn(f"Tail{i+1}",x=6*sin(2*phase-.72*i),z=(7+1.3*i)*sin(phase-.47*i))
    ad = arm.animation_data
    action = ad.action
    action.name = "Glide"
    ad.action = None
    tr = ad.nla_tracks.new()
    tr.name = action.name
    tr.strips.new(action.name,1,action)
    scene.frame_set(1)
    arm.show_in_front = False
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"ray.blend"),compress=True)

def verify(out):
    """读回导出成品的顶点色和蒙皮，逐帧检查翼尖、尾尖运动与全网格循环接缝。"""
    import bpy
    import numpy as np
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 24
    # The importer’s optional icosphere is a bone widget, not part of the asset.
    flags = {"disable_bone_shape": True} if "disable_bone_shape" in bpy.ops.import_scene.gltf.get_rna_type().properties else {}
    bpy.ops.import_scene.gltf(filepath=str(out/"ray.glb"), **flags)
    parts = {o.name:o for o in scene.objects if o.type=="MESH" and o.find_armature()}
    if set(parts)!={"Mantle","Mask","Streamer"} or any(not o.data.color_attributes for o in parts.values()):
        raise ValueError("GLB 回读后缺少蒙皮部件或顶点色")
    first, trace = {}, []
    for frame in range(LENGTH+1):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        points = {}
        for name,obj in parts.items():
            mesh = obj.evaluated_get(graph)
            xyz = np.empty(len(mesh.data.vertices)*3,np.float32)
            mesh.data.vertices.foreach_get("co",xyz)
            mat = np.array(mesh.matrix_world)
            points[name] = xyz.reshape(-1,3) @ mat[:3,:3].T+mat[:3,3]
            if not np.isfinite(points[name]).all():
                raise ValueError(f"{name} 第 {frame} 帧存在非有限顶点")
        if frame==0:
            first = points
            # 在静态网格锁定解剖位置，避免尾巴卷起时把尾鳍边缘误认成尖端。
            wings = parts["Mantle"].data.vertices
            tail = parts["Streamer"].data.vertices
            left = max(wings,key=lambda v:v.co.x).index
            right = min(wings,key=lambda v:v.co.x).index
            tip = max(tail,key=lambda v:v.co.y).index
        trace.append([points["Mantle"][left,2],points["Mantle"][right,2],points["Streamer"][tip,0]])
    delta = max(np.linalg.norm(points[k]-first[k],axis=1).max() for k in points)
    travel = np.ptp(trace,axis=0)
    if delta>1e-4 or min(travel)<.5:
        raise ValueError("循环接缝或肢体运动幅度异常")
    result = dict(samples=LENGTH+1,max_seam_error=float(delta),wing_z_span=travel[:2].tolist(),
                  tail_x_span=float(travel[2]),units="Blender world")
    (out/"ray.loop.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")

def build():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--studio",type=Path,default=HERE.with_name("studio.py"))
    p.add_argument("--out",required=True,type=Path)
    args = p.parse_args()
    out = args.out.expanduser().resolve()
    studio = args.studio.resolve(strict=True)
    sys.path.insert(0,str(studio.parent))
    from studio import run
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        p.error("请指定新的输出目录，以保留上次结果")
    out.mkdir(parents=True,exist_ok=True)
    def invoke(script,*args):
        subprocess.run([sys.executable,"-B",str(script),*map(str,args)],check=True)
    run(HERE,"sculpt",out)
    invoke(studio,"bind",out/"ray-static.blend","--plan",out/"ray.rig.json",
           "--method","envelope","--smooth","2","--out",out/"ray-bound.blend")
    invoke(studio,"landmarks",out/"ray-static.blend","--plan",out/"ray.rig.json","--out",out/"ray-markers.html")
    run(HERE,"animate",out)
    invoke(studio,"export",out/"ray.blend","--mode","nla","--influences","4","--out",out/"ray.glb")
    report = out/"ray.audit.json"
    invoke(studio.with_name("audit_glb.py"),out/"ray.glb","--require-skin","--require-motion","--json",report)
    run(HERE,"verify",out)
    clips = json.loads(report.read_text(encoding="utf-8"))["stats"]["animations"]
    if not any(a["name"]=="Glide" and abs(a["duration_s"]-4)<1e-4 and a["moving_channels"]>=15 for a in clips):
        raise ValueError("Glide 的名称、时长或运动通道数有变化，请检查导出设置")

    invoke(studio,"review",out/"ray.glb","--config",studio.parent.parent/"assets"/"ray.preview.json",
           "--out",out/"ray-studio.html")

if __name__=="__main__":
    if "--" in sys.argv and "bpy" in sys.modules:
        task,directory = sys.argv[sys.argv.index("--")+1:]
        {"sculpt":sculpt,"animate":animate,"verify":verify}[task](Path(directory))
    else:
        build()
