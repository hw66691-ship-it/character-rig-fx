"""Aster demo. Data adapter for three MPFB 2.0.18 assets. No add-on import or network.
The script only builds a helmeted training pilot. It never constructs an exposed body.
Use studio.py pilot --data DIR --out NEW_DIR, or omit --data to use the supplied kit.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector as V, Quaternion as Q
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from animate_ember import save_new

SHIFT=V((0,0,.85))
FILES={
 "3dobjs/base.obj":"8e761e6624b8f54536409135d1636da63b32486a90d4897f84e121d144f6fb4c",
 "rigs/standard/rig.game_engine.json":"b324ddb4b707721c19630bfadb87c3e3b38eed3b6e4590bb3cead43ea918f799",
 "rigs/standard/weights.game_engine.json":"9f4a773e74ce5ba08415b4f30070338e9f75bae5971b5075b10cd6b9caa58473"}
PALETTE={
 'Seal':('101b30',.18,.40), 'Fabric':('253e57',.12,.68), 'Slate':('334d67',.46,.32),
 'Ceramic':('f4f1df',.21,.32), 'Copper':('ff922c',.33,.29), 'Teal':('07958e',.33,.29),
 'Glass':('071934',.32,.16), 'Pulse':('6bfff0',.11,.22), 'Lemon':('ffdc62',.12,.28)}
MATS={}


def material(name):
    if name in MATS: return MATS[name]
    color,metal,rough=PALETTE[name]
    rgba=tuple((int(color[i:i+2],16)/255)**2.2 for i in (0,2,4))+(1.,)
    mat=bpy.data.materials.new(name)
    mat.diffuse_color=rgba
    mat.metallic=metal
    mat.roughness=rough
    if not mat.node_tree:mat.use_nodes=True
    node=mat.node_tree.nodes.get('Principled BSDF')
    for k,v in [('Base Color',rgba),('Metallic',metal),('Roughness',rough)]:
        node.inputs[k].default_value=v
    if name in ('Pulse','Lemon'):
        node.inputs['Emission Color'].default_value=rgba
        node.inputs['Emission Strength'].default_value=1.7
    MATS[name]=mat
    return mat


def get_data(root):
    def verified(f):
        data=(root/f).read_bytes().replace(b'\r\n',b'\n')
        if hashlib.sha256(data).hexdigest()!=FILES[f]:
            raise ValueError(f'{f} 与 MPFB 2.0.18 教学数据不一致，停止套用固定编号')
        return data.decode('utf-8')
    obj,rig,weights=[verified(k) for k in FILES]
    positions=[];uv=[];groups=defaultdict(list);markers=defaultdict(set)
    group=''
    for line in obj.splitlines():
        parts=line.split()
        if not parts: continue
        code,*fields=parts
        if code=='v':
            x,z,y=map(float,fields[:3])
            positions.append(V((x,-y,z))*.1)
        if code=='vt': uv.append(tuple(map(float,fields[:2])))
        if code=='g': group=fields[0]
        if code=='f' and (group.startswith('joint-') or group in ('body','helper-tights')):
            corners=[f.split('/') for f in fields]
            if group.startswith('joint-'):
                markers[group].update(int(f[0])-1 for f in corners)
            elif group=='helper-tights' or all(abs(positions[int(v[0])-1].x)>.374 and
                         positions[int(v[0])-1].z<.322 for v in corners):
                groups[group].append([(int(v[0])-1,uv[int(v[1])-1]) for v in corners])
    def locate(rec):
        ids=sorted(markers[rec['cube_name']]) if rec['strategy']=='CUBE' else rec['vertex_indices']
        return sum((positions[i] for i in ids),V())/len(ids)
    skeleton=json.loads(rig)
    for rec in skeleton.values():
        rec['h']=locate(rec['head'])
        rec['t']=locate(rec['tail'])
    vertex_weights=defaultdict(list)
    for bone,rows in json.loads(weights)['weights'].items():
        for index,weight in rows:
            if weight>1e-5:
                vertex_weights[index].append((bone,float(weight)))
    return positions,groups,skeleton,vertex_weights


def armature(skeleton):
    arm=bpy.data.armatures.new('Aster.Deform')
    obj=bpy.data.objects.new('AsterRig',arm)
    bpy.context.collection.objects.link(obj)
    obj.show_in_front=True
    obj.select_set(True)
    bpy.context.view_layer.objects.active=obj
    bpy.ops.object.mode_set(mode='EDIT')
    for name,spec in skeleton.items():
        bone=arm.edit_bones.new(name)
        bone.head=spec['h']+SHIFT
        bone.tail=spec['t']+SHIFT
        bone.roll=spec['roll']
    for name,spec in skeleton.items():
        if not spec['parent']:continue
        b=arm.edit_bones[name]
        b.parent=arm.edit_bones[spec['parent']]
        b.use_connect=spec['use_connect'] and (b.head-b.parent.tail).length<1e-5
    bpy.ops.object.mode_set(mode='OBJECT')
    arm.display_type='STICK'
    return obj


def surface(name,verts,faces,mats,rig=None,weights=None,uv=None):
    m=bpy.data.meshes.new(name)
    m.from_pydata([V(v)+SHIFT for v in verts],[],faces)
    m.update()
    if m.validate(): raise ValueError('invalid mesh '+name)
    obj=bpy.data.objects.new(name,m)
    bpy.context.collection.objects.link(obj)
    colors=list(dict.fromkeys(mats))
    for color in colors: m.materials.append(material(color))
    for poly,c in zip(m.polygons,mats):
        poly.material_index=colors.index(c)
        poly.use_smooth=len(poly.vertices)<=4
    if uv:
        layer=m.uv_layers.new(name='UVMap')
        for loop,co in zip(layer.data,uv): loop.uv=co
    if rig:
        groups={}
        for i,links in enumerate(weights):
            links=sorted(links,key=lambda kv:-kv[1])[:4]
            total=sum(w for b,w in links)
            if total<=0:raise ValueError('unweighted '+name+str(i))
            for b,w in links:
                if b not in groups:groups[b]=obj.vertex_groups.new(name=b)
                groups[b].add([i],w/total,'REPLACE')
        mod=obj.modifiers.new('Aster.Skin','ARMATURE')
        mod.object=rig
        mod.use_bone_envelopes=False
        mod.use_vertex_groups=True
    return obj


def underlayer(pos,groups,weights,rig):
    ids={};faces=[];mats=[];uv=[]
    for layer,quads in groups.items():
        for corners in quads:
            face=[]
            for i,coord in corners:
                face.append(ids.setdefault(i,len(ids)))
                uv.append(coord)
            faces.append(face)
            _,_,z=sum((pos[i] for i,_ in corners),V())/len(face)
            mats.append('Seal' if layer=='body' or -.53<z<-.25 or z>.44 else 'Fabric')
    def under_plates(i):
        p=pos[i].copy()
        if -.715<p.z<-.367:
            a=min(1.,max(0.,(-.369-p.z)/.376))
            axis=V((math.copysign(.158+.062*a,p.x),-.032+.033*a,p.z))
            p=axis.lerp(p,.73)
        return p
    suit=surface('Suit',[under_plates(i) for i in ids],faces,mats,rig,[weights[i] for i in ids],uv)
    # Add a light glove over the wrist and fingers, before any hand pose.
    offsets=[(j,suit.data.vertices[j].normal.copy()*.0021) for i,j in ids.items() if i<13380]
    for j,offset in offsets:suit.data.vertices[j].co+=offset
    suit.data.update()
    return suit


def power(x,e):
    return math.copysign(abs(x)**e,x)


class Assembly:
    """Tapered profile lofts. Sections use local right and back axes, radii in metres."""
    def __init__(self):
        self.v=[];self.f=[];self.colors=[];self.bones=[]
    def loft(self,bone,mat,sections,n=16,shape=.75,axis=(0,0,1)):
        z=V(axis).normalized()
        lateral=V((1,0,0)) if abs(z.x)<.88 else V((0,1,0))
        y=z.cross(lateral).normalized()
        x=y.cross(z)
        rows=[]
        for center,rx,ry in sections:
            row=[]
            for i in range(n):
                a=2*math.pi*i/n
                point=V(center)+x*rx*power(math.cos(a),shape)+y*ry*power(math.sin(a),shape)
                row.append(len(self.v));self.v.append(point);self.bones.append([(bone,1.)])
            rows.append(row)
        for i in range(len(rows)-1):
            a,b=rows[i:i+2]
            for k in range(n):
                self.f.append((a[k-1],a[k],b[k],b[k-1]));self.colors.append(mat)
        self.f.extend((rows[0][::-1],rows[-1]));self.colors.extend([mat,mat])
    def shell(self,bone,mat,rows,**kw):
        self.loft(bone,mat,[((x,y,z),w,h) for z,x,y,w,h in rows],**kw)
    def disc(self,bone,mat,center,axis,rad,thick,n=16,shape=1.):
        rx,ry=rad if isinstance(rad,tuple) else (rad,rad)
        cyl=[(V(center)+V(axis).normalized()*t*thick*.5,k*rx,k*ry)
             for t,k in ((-1,.89),(-.72,1),(.72,1),(1,.89))]
        self.loft(bone,mat,cyl,n=n,shape=shape,axis=axis)
    def span(self,bone,mat,a,b,rows,**kw):
        axis=V(b)-V(a)
        self.loft(bone,mat,[(V(a)+axis*t,x,y) for t,x,y in rows],axis=axis,**kw)
    def publish(self,name,rig=None):
        return surface(name,self.v,self.f,self.colors,rig,self.bones)


def helmet(rig):
    parts=Assembly()
    # Back casing, gasket, visor, inset brow, jaw and ear fins.
    parts.shell('head','Ceramic',[
        (.602,0,-.041,.078,.087),(.619,0,-.044,.121,.119),(.710,0,-.043,.151,.145),
        (.796,0,-.036,.145,.140),(.843,0,-.027,.127,.119),(.876,0,-.025,.083,.086),
        (.884,0,-.022,.04,.041)],n=24,shape=.84)
    parts.shell('head','Teal',[
        (.622,0,-.080,.081,.099),(.658,0,-.084,.120,.118),
        (.764,0,-.081,.147,.118),(.811,0,-.069,.130,.109),
        (.821,0,-.082,.089,.084)],n=24,shape=.79)
    parts.shell('head','Glass',[
        (.642,0,-.121,.083,.072),(.674,0,-.122,.121,.092),
        (.742,0,-.110,.142,.109),(.782,0,-.119,.131,.084),
        (.805,0,-.095,.092,.079)],n=24,shape=.7)
    parts.shell('head','Copper',[
        (.777,0,-.145,.131,.057),(.786,0,-.151,.137,.060),
        (.798,0,-.137,.129,.065),(.816,0,-.102,.096,.070)],shape=.68)
    parts.shell('head','Seal',[
        (.595,0,-.088,.062,.080),(.609,0,-.097,.084,.104),
        (.633,0,-.100,.102,.107),(.661,0,-.102,.090,.086)],shape=.67)
    parts.disc('head','Lemon',(0,-.209,.628),(0,-1,0),(.033,.005),.006,12,.54)
    for s in (-1,1):
        parts.span('head','Pulse',(s*.033,-.221,.705),(s*.091,-.205,.733),
                   [(0,.008,.009),(.16,.012,.011),(.89,.010,.010),(1,.004,.004)],n=10)
        for i,(x,r,mat) in enumerate(((.149,.066,'Seal'),(.165,.054,'Copper'),(.178,.037,'Teal'),(.187,.014,'Pulse'))):
            parts.disc('head',mat,(s*x,-.038,.719),(s,0,0),r,.02 if i<3 else .008,20)
        parts.shell('head','Teal',[
            (.742,.107*s,-.027,.047,.071),(.807,.121*s,-.018,.052,.066),
            (.893,.157*s,.018,.030,.033),(.956,.179*s,.062,.006,.006)],n=10,shape=.72)
        parts.shell('head','Copper',[
            (.805,.128*s,-.073,.028,.018),(.831,.134*s,-.064,.026,.022),
            (.929,.17*s,.028,.004,.009)],n=8)
        parts.disc('head','Slate',(s*.06,.105,.723),(0,1,0),(.039,.057),.029,12,.63)
        for j in range(3):
            parts.disc('head','Pulse',(s*.06,.122,.700+.022*j),(0,1,0),(.026,.004),.008,8,.63)
    parts.disc('neck_01','Seal',(0,-.009,.582),(0,0,1),(.117,.105),.085,20)
    parts.disc('neck_01','Copper',(0,-.009,.601),(0,0,1),(.118,.109),.022,20)
    parts.publish('Helmet',rig)


def armor(rig):
    # The chest cover comes off as ONE unbound piece. It is fitted only by fit-wear.
    chest=Assembly()
    chest.shell(None,'Teal',[
        (.276,0,-.042,.132,.118),(.287,0,-.042,.146,.135),
        (.324,0,-.044,.154,.147),(.428,0,-.044,.178,.160),
        (.473,0,-.033,.186,.158),(.534,0,-.022,.134,.127),
        (.548,0,-.022,.117,.117)],n=20,shape=.76)
    chest.shell(None,'Ceramic',[
        (.375,0,-.161,.018,.043),(.426,0,-.12,.12,.098),(.482,0,-.069,.177,.133),
        (.525,0,-.056,.143,.106),(.532,0,-.052,.106,.097)],n=16,shape=.81)
    chest.disc(None,'Seal',(0,-.208,.443),(0,-1,0),.073,.038,8)
    chest.disc(None,'Copper',(0,-.229,.443),(0,-1,0),.059,.016,8)
    chest.disc(None,'Glass',(0,-.238,.443),(0,-1,0),.048,.01,8)
    chest.disc(None,'Pulse',(0,-.245,.443),(0,-1,0),.036,.008,4)
    chest.publish('Chestplate')
    parts=Assembly()
    parts.disc('spine_01','Seal',(0,-.035,.162),(0,0,1),(.182,.148),.091,20,.79)
    parts.disc('spine_01','Copper',(0,-.186,.162),(0,-1,0),(.076,.042),.026,8,.73)
    parts.disc('spine_01','Seal',(0,-.205,.162),(0,-1,0),(.044,.032),.016,8,.73)
    parts.disc('spine_01','Pulse',(0,-.213,.162),(0,-1,0),(.026,.010),.012,8,.61)
    # Separate hip guards and thrusters leave room for torso twist.
    parts.shell('pelvis','Slate',[
        (-.076,0,-.012,.118,.116),(-.052,0,-.020,.171,.139),(.047,0,-.022,.198,.153),
        (.117,0,-.024,.187,.143),(.139,0,-.024,.164,.142)],shape=.69)
    for s in (-1,1):
        parts.disc('pelvis','Copper',(s*.18,-.012,.048),(s,0,0),(.053,.086),.052,10,.52)
        x=.091*s
        parts.shell('spine_03','Slate',[(.251,x,.121,.042,.04),(.295,x,.127,.066,.062),
                   (.498,x,.125,.061,.058),(.56,x,.119,.042,.045)],n=10)
        parts.disc('spine_03','Teal',(x,.122,.274),(0,0,1),.068,.042,12)
        parts.disc('spine_03','Pulse',(x,.122,.248),(0,0,1),.051,.017,12)
        for j in range(3):
            parts.disc('spine_03','Copper',(x,.18,.458-.041*j),(0,1,0),(.037,.008),.018,8,.54)
    parts.publish('Gear',rig)


def limbs(rig,skel):
    for s,side in ((1,'l'),(-1,'r')):
        ua,la,th,leg,foot=(k+'_'+side for k in ('upperarm','lowerarm','thigh','calf','foot'))
        shoulder,elbow,wrist,hip,knee,ankle=[skel[b]['h'] for b in (ua,la,'hand_'+side,th,leg,foot)]
        parts=Assembly()
        parts.span(ua,'Copper',shoulder,elbow,[(-.29,.055,.070),(-.17,.092,.088),(.125,.111,.106),
                      (.331,.104,.098),(.418,.087,.085)],shape=.71)
        parts.span(ua,'Ceramic',shoulder,elbow,[(.285,.112,.106),(.335,.113,.103),(.43,.094,.088)])
        parts.span(ua,'Slate',shoulder,elbow,[(.47,.073,.073),(.55,.079,.072),(.78,.067,.067)])
        parts.span(la,'Seal',elbow,wrist,[(-.21,.043,.047),(.00,.078,.076),(.21,.073,.075)])
        parts.span(la,'Teal',elbow,wrist,[(.12,.071,.076),(.19,.087,.084),(.42,.079,.081),
                       (.84,.059,.066),(1.01,.053,.056)])
        for t,w,r,c in ((.22,.086,.091,'Ceramic'),(.68,.049,.075,'Slate'),(.79,.057,.073,'Pulse'),(.94,.13,.067,'Copper')):
            parts.span(la,c,elbow,wrist,[(t-w/2,r*.95,r*.95),(t-w*.33,r,r),(t+w*.33,r,r),(t+w/2,r*.95,r*.95)])
        parts.span(th,'Slate',hip,knee,[(.17,.102,.111),(.30,.109,.114),(.65,.096,.105),(.82,.081,.080)],shape=.87)
        parts.span(th,'Teal',hip,knee,[(.32,.114,.122),(.35,.118,.123),(.4,.113,.122)],shape=.9)
        parts.disc(leg,'Seal',knee,(1,0,0),(.093,.093),.164,16)
        parts.disc(leg,'Copper',knee+V((0,-.071,.007)),(0,-1,0),(.074,.083),.077,8)
        parts.span(leg,'Teal',knee,ankle,[(.08,.083,.083),(.23,.093,.091),(.51,.084,.083),(.85,.062,.062),(.96,.069,.067)])
        for d,mat in ((.066,'Slate'),(.071,'Lemon')):
            parts.disc(leg,mat,knee+V((0,-d-.044,.007)),(0,-1,0),
                       (.039,.033) if mat=='Slate' else (.026,.009),.006,6)
        parts.span(leg,'Ceramic',knee,ankle,[(.38,.092,.09),(.50,.087,.086),(.59,.083,.082)])
        parts.span(leg,'Copper',knee,ankle,[(.80,.075,.07),(.86,.076,.074),(.91,.072,.073)])
        ax=ankle.x
        parts.shell(foot,'Seal',[(-.849,ax,-.080,.083,.159),(-.841,ax,-.08,.094,.165),(-.806,ax,-.08,.094,.165),
                   (-.795,ax,-.08,.083,.16)],shape=.54)
        parts.shell(foot,'Slate',[(-.815,ax,-.08,.091,.164),(-.764,ax,-.08,.092,.157),(-.747,ax,-.071,.081,.148),
                   (-.695,ax,-.006,.076,.084),(-.676,ax,-.006,.068,.074)],shape=.63)
        parts.disc(foot,'Copper',(ax,-.195,-.779),(0,0,1),(.096,.067),.065,12,.62)
        parts.disc(foot,'Pulse',(ax,-.261,-.78),(0,-1,0),(.056,.006),.006,8,.61)
        parts.publish('Plates.'+side.upper(),rig)


def animate(rig):
    # Pose directions live in world space. Convert to rest-relative quaternion keys.
    def spin(axis,angle): return Q(axis,math.radians(angle))
    def direct(name,dest):
        b=rig.data.bones[name]
        return (b.tail_local-b.head_local).normalized().rotation_difference(V(dest).normalized())
    def ramp(t,a,b):
        x=max(0.,min(1.,(t-a)/(b-a)))
        return x*x*(3-2*x)
    def window(t,a,b,c,d): return ramp(t,a,b)-ramp(t,c,d)
    def per_frame(name,t):
        breath=math.sin(2*math.pi*t)
        raise_arm=window(t,.04,.34,.68,.97) if name=='Signal' else 0.
        thrust=window(t,.28,.40,.47,.69) if name=='Pulse' else 0.
        draw=window(t,.01,.17,.235,.368) if name=='Pulse' else 0.
        swing=window(t,.50,.62,.66,.945) if name=='Pulse' else 0.
        twist=17*draw-34*thrust+28*swing
        rz=lambda a:spin((0,0,1),a)
        rx=lambda a:spin((1,0,0),a)
        base=rx(1.4*breath+7*thrust+4*swing)
        torso=rz(twist) @ base
        rotations={'spine_01':rz(.23*twist) @ base,'spine_02':rz(.58*twist) @ base,
                   'spine_03':torso,'neck_01':rz(.45*twist-6*raise_arm) @ rx(1.5*breath),
                   'head':rz(.09*twist-12*raise_arm) @ rx(-3+2.5*breath+4*raise_arm)}
        for s,side in ((1,'l'),(-1,'r')):
            ua,la,wrist=(k+'_'+side for k in ('upperarm','lowerarm','hand'))
            a=raise_arm if s==-1 else 0.
            p=thrust if s==-1 else swing
            other=swing if s==-1 else thrust
            aim=math.sin((t-.27)*math.tau*2)*a
            upper=V((s*(.45+.035*breath),-.14,-.92))
            fore=V((s*.12,-.68,-.75))
            upper=upper.lerp(V((s*.68,-.65,-.29)),a).lerp(V((-.04*s,-.99,-.02)),p)
            fore=fore.lerp(V((.22*aim,-.45,.87)),a).lerp(V((-.12*s,-1,.13)),p)
            upper=upper.lerp(V((s*.46,.57,-.61)),draw if s==-1 else other*.41)
            fore=fore.lerp(V((-s*.54,-.80,.25)),max(draw,other)*.95)
            rotations[ua]=direct(ua,upper)
            rotations[la]=direct(la,fore)
            rotations[wrist]=direct(wrist,fore.lerp(V((aim*.3,-.17,1)),a)) @ spin((0,0,1),-4*s)
            for digit in ('thumb','index','middle','ring','pinky'):
                for k in range(1,4):
                    b=f'{digit}_0{k}_{side}'
                    flex=0. if name=='Signal' and s==-1 else .38+.62*window(t,.05,.25,.69,.93) if name=='Pulse' else .32
                    # Rotate around the rest palm's transverse axis, not the world Z axis.
                    ps=rig.data.bones
                    across=(ps['index_01_'+side].head_local-ps['pinky_01_'+side].head_local).normalized()
                    q=spin(across,-s*flex*((9,15,14)[k-1] if digit=='thumb' else (38,57,34)[k-1]))
                    parent=ps[b].parent.name
                    rotations[b]=rotations.get(parent,Q()) @ q
        values={}
        for key,current in rotations.items():
            b=rig.data.bones[key]
            parent=b.parent
            while parent and parent.name not in rotations:parent=parent.parent
            delta=(rotations[parent.name].inverted() if parent else Q()) @ current
            rest=b.matrix_local.to_quaternion()
            values[key]=(rest.inverted() @ delta @ rest).normalized()
        return values
    for name,frames in [('Idle',72),('Signal',60),('Pulse',48)]:
        series=defaultdict(list)
        for i in range(frames+1):
            for bone,rot in per_frame(name,i/frames).items():
                if series[bone] and rot.dot(series[bone][-1])<0:rot.negate()
                series[bone].append(rot)
        action=bpy.data.actions.new(name)
        slot=action.slots.new('OBJECT',rig.name)
        bag=action.layers.new('Performance').strips.new(type='KEYFRAME').channelbag(slot,ensure=True)
        for bone,keys in series.items():
            pb=rig.pose.bones[bone]
            pb.rotation_mode='QUATERNION'
            for c in range(4):
                curve=bag.fcurves.new(pb.path_from_id('rotation_quaternion'),index=c,group_name=bone)
                pts=curve.keyframe_points
                pts.add(len(keys))
                pts.foreach_set('co',[v for k,q in enumerate(keys,1) for v in (k,q[c])])
                for point in pts:point.interpolation='LINEAR'
                curve.update()
        track=rig.animation_data_create().nla_tracks.new()
        track.name=name
        strip=track.strips.new(name,1,action)
        strip.action_slot=slot
        strip.extrapolation='NOTHING'
        track.mute=name!='Signal'


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--data',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or args.out.suffix.lower()!='.blend' or args.out.exists() or args.out.is_symlink():
        raise ValueError('请用 studio.py pilot，输出至新的本地路径')
    pos,groups,skeleton,weights=get_data(args.data)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    scene.unit_settings.system='METRIC'
    scene.render.fps=30
    scene.frame_start,scene.frame_end=1,61
    rig=armature(skeleton)
    underlayer(pos,groups,weights,rig)
    limbs(rig,skeleton)
    helmet(rig)
    armor(rig)
    animate(rig)
    scene.frame_set(1)
    bpy.context.view_layer.update()
    for obj in bpy.context.scene.objects:obj.select_set(False)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                a=area.spaces.active
                a.overlay.show_overlays=False
                a.shading.color_type='MATERIAL'
                a.shading.light='STUDIO'
                a.region_3d.view_location=V((0,0,.905))
                a.region_3d.view_rotation=Q((1,0,0),1.37) @ Q((0,1,0),-.28)
                a.region_3d.view_distance=2.85
    save_new(args.out.absolute())


if __name__=='__main__':
    main()
