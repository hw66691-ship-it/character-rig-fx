"""Render four orthographic views of a frozen, evaluated pose in a clean scene."""
import argparse
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
import numpy as np  # Included with Blender
from mathutils import Matrix, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from blender_job import bone_widgets

FRONTS = {"neg-y": (0,-1,0), "pos-y": (0,1,0), "neg-x": (-1,0,0), "pos-x": (1,0,0)}
VIEWS = (("front",0,0), ("side",90,0), ("back",180,0), ("three-quarter",40,10))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    check(bpy.app.background, "请用 studio.py 在独立后台进程运行")
    check(path.is_file() and path.suffix.lower() in (".blend",".glb"), "需要 .blend 或 .glb 文件")
    if path.suffix.lower()==".blend":
        result = bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        # The importer’s optional icosphere is a bone widget, not part of the asset.
        flags = {"disable_bone_shape": True} if "disable_bone_shape" in bpy.ops.import_scene.gltf.get_rna_type().properties else {}
        result = bpy.ops.import_scene.gltf(filepath=str(path), **flags)
    check("FINISHED" in result, "无法读取 "+path.name)
    if bpy.context.object and bpy.context.object.mode!="OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    return bpy.context.scene


def pose(scene, frame, track):
    # Imported glTF often has one active action and muted NLA tracks. Include
    # linked object transforms and morph targets with the same track name.
    owners = set(scene.objects)
    owners.update(o.data for o in scene.objects if o.data)
    owners.update(o.data.shape_keys for o in scene.objects if getattr(o.data,"shape_keys",None))
    ads = [o.animation_data for o in owners if o.animation_data and o.animation_data.nla_tracks]
    names = sorted({t.name for ad in ads for t in ad.nla_tracks})
    spans = []
    if track is not None:
        check(track in names, "找不到 NLA 轨道。可选 "+(", ".join(names) or "无"))
        for ad in ads:
            ad.action = None
            ad.use_nla = True
            for tr in ad.nla_tracks:
                tr.is_solo = False
            for tr in ad.nla_tracks:
                tr.mute = tr.name != track
                if not tr.mute:
                    spans.extend((s.frame_start,s.frame_end) for s in tr.strips if not s.mute)
        check(spans, "指定轨道没有可播放片段")
        frame = min(s[0] for s in spans) if frame is None else frame
        check(any(a-1e-5 <= frame <= b+1e-5 for a,b in spans), "指定帧不在该轨道的有效片段内")
    if frame is None:
        frame = scene.frame_current + scene.frame_subframe
    check(math.isfinite(frame), "帧号必须为有限数")
    tick = math.floor(frame)
    scene.frame_set(tick, subframe=frame-tick)
    bpy.context.view_layer.update()
    actual = scene.frame_current + scene.frame_subframe
    check(abs(frame-actual)<1e-5, "帧号超出 Blender 的有效范围")
    # Report the unforced action as well, e.g. glTF's default Idle action.
    active = sorted({t.name for ad in ads if ad.use_nla for t in ad.nla_tracks if not t.mute})
    actions = sorted({o.animation_data.action.name for o in owners
                      if o.animation_data and o.animation_data.action})
    return dict(frame=round(actual,6), fps=scene.render.fps/scene.render.fps_base, track=track,
                active_tracks=active, active_actions=actions,
                available_tracks=names, track_intervals=sorted(set(spans)))


def allowed(layer):
    if layer.exclude or layer.collection.hide_render or layer.holdout or layer.indirect_only:
        return
    yield from layer.collection.objects
    for child in layer.children:
        yield from allowed(child)


def freeze(source, studio):
    # Copy the evaluated surface, never the original armature, cameras, world,
    # compositor, file-output nodes or animation. Keep UV and vertex colors.
    members = set(allowed(bpy.context.view_layer.layer_collection))
    widgets = bone_widgets(source)
    graph = bpy.context.evaluated_depsgraph_get()
    meshes, points, names = [], [], set()
    for inst in graph.object_instances:
        obj = inst.object
        parent = inst.parent if inst.is_instance else obj
        if (obj.type!="MESH" or obj.original in widgets or not inst.show_self or obj.hide_render or not obj.visible_camera
                or not parent or parent.original not in members or parent.hide_render):
            continue
        me = bpy.data.meshes.new_from_object(obj, preserve_all_data_layers=True, depsgraph=graph)
        if not me or not me.polygons:
            if me:
                bpy.data.meshes.remove(me)
            continue
        dup = bpy.data.objects.new("Sheet."+obj.name,me)
        studio.collection.objects.link(dup)
        matrix = inst.matrix_world.copy()
        # Blender decomposes unparented transforms to TRS. Bake residual shear
        # from scaled parents once so the image matches the sampled bounds.
        trs = Matrix.LocRotScale(*matrix.decompose())
        if max(abs(a-b) for x,y in zip(matrix,trs) for a,b in zip(x,y))>1e-6:
            me.transform(trs.inverted() @ matrix)
        dup.matrix_world = trs
        dup.color = obj.color
        for i,slot in enumerate(obj.material_slots):
            if i < len(me.materials) and slot.material:
                me.materials[i] = slot.material
        xyz = np.empty(len(me.vertices)*3,dtype=np.float32)
        me.vertices.foreach_get("co",xyz)
        m = np.asarray(matrix)
        world = xyz.reshape(-1,3) @ m[:3,:3].T + m[:3,3]
        check(np.isfinite(world).all(), "网格顶点异常 "+obj.name)
        points.append(world)
        names.add(obj.name)
        meshes.append(dict(name=obj.name,instance=inst.is_instance,vertices=len(world),
                           triangles=len(me.loops)-2*len(me.polygons),uv=[l.name for l in me.uv_layers],
                           colors=[a.name for a in me.color_attributes],
                           materials=[m.name if m else None for m in me.materials]))
    check(points, "当前视图层没有可渲染的网格表面，请检查隐藏、集合和显示设置")
    excluded = sorted(o.name for o in source.objects if o.type=="MESH" and o.name not in names)
    return np.concatenate(points), meshes, excluded


def studio_setup(sc, args):
    bpy.context.window.scene = sc
    r = sc.render
    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y, r.resolution_percentage = args.width, args.height, 100
    r.film_transparent = True
    r.use_compositing = r.use_sequencer = r.use_motion_blur = False
    r.image_settings.file_format = "OPEN_EXR"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "16"
    r.image_settings.exr_codec = "ZIP"
    r.dither_intensity = 0
    c = sc.cycles
    c.device = "CPU"
    c.samples = args.samples
    c.use_adaptive_sampling = False
    c.use_denoising = True
    c.denoiser = "OPENIMAGEDENOISE"
    c.max_bounces, c.transparent_max_bounces = 6, 16
    c.seed = 29
    sc.world = bpy.data.worlds.new("Sheet.Sky")
    sc.world.color = (.42,.44,.48)
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    lens = bpy.data.cameras.new("Sheet.Camera")
    lens.type = "ORTHO"
    sc.camera = bpy.data.objects.new(lens.name,lens)
    sc.collection.objects.link(sc.camera)
    lights = []
    for i in range(3):
        name = "Sheet.Softbox"+str(i)
        obj = bpy.data.objects.new(name,bpy.data.lights.new(name,type="AREA"))
        sc.collection.objects.link(obj)
        lights.append(obj)
    return sc.camera,lights


def place_lights(lights, center, scale, axes):
    # Same studio arrangement relative to each camera. Square-law falloff
    # keeps exposure consistent across centimetre and metre based assets.
    rigs = [((-1.55,1.85,2.25),2.25,125,(1,.938,.865)),
            ((1.85,.48,1.6),2.6,53,(.795,.9,1)),
            ((1.25,1.55,-1.6),1.5,158,(1,.937,.83))]
    for obj,(offset,size,energy,color) in zip(lights,rigs):
        obj.data.shape = "DISK"
        obj.data.size, obj.data.energy, obj.data.color = size*scale, energy*scale*scale, color
        obj.location = center + (axes @ Vector(offset))*scale
        obj.rotation_euler = (center-obj.location).to_track_quat("-Z","Y").to_euler()


def compose_view(sc, camera, lights, args, points, extent, view):
    name, azimuth, pitch = view
    front = Vector(FRONTS[args.front])
    up = Vector((0,0,1))
    theta, elevation = map(math.radians,(azimuth,pitch))
    normal = (front*math.cos(theta)+up.cross(front)*math.sin(theta))*math.cos(elevation)+up*math.sin(elevation)
    orientation = (-normal).to_track_quat("-Z","Y")
    axes = orientation.to_matrix()
    local = points @ np.asarray(axes)
    lo, hi = local.min(axis=0), local.max(axis=0)
    center = axes @ Vector((lo+hi)*.5)
    w,h = args.width,args.height
    units = max((hi[0]-lo[0])/w,(hi[1]-lo[1])/h)/.84
    check(units>0, "该角度没有可见面积 "+name)
    camera.location = center + normal*(extent*3)
    camera.rotation_euler = orientation.to_euler()
    camera.data.clip_start = extent*.01
    camera.data.clip_end = extent*8
    camera.data.ortho_scale = units*max(w,h)
    place_lights(lights,center,extent,axes)
    bpy.context.view_layer.update()
    # Measure using Blender's actual camera gate, taking portrait aspect into account.
    gate = np.asarray(camera.data.view_frame(scene=sc))
    sx,sy = np.ptp(gate[:,:2],axis=0)
    width,height = hi[:2]-lo[:2]
    dx,dy = (1-width/sx)*w*.5, (1-height/sy)*h*.5
    camera_z = float(camera.location.dot(normal))
    check(min(dx,dy)>1 and camera_z-hi[2]>camera.data.clip_start
          and camera_z-lo[2]<camera.data.clip_end, "取景不足 "+name)
    return dict(view=name, azimuth_deg=azimuth, elevation_deg=pitch,
                camera_xyz=list(camera.location), target_xyz=list(center),
                width=w,height=h,ortho_scale=camera.data.ortho_scale,
                projected_size=[float(width),float(height)],
                geometry_margin_px=[round(float(dx),3),round(float(dy),3)])


def render_tile(sc, tmp, row):
    sc.render.filepath = str(tmp)
    result = bpy.ops.render.render(write_still=True,scene=sc.name)
    check("FINISHED" in result and tmp.is_file(), "渲染失败 "+row["view"])
    img = bpy.data.images.load(str(tmp),check_existing=False)
    try:
        w,h = img.size
        check((w,h)==(row["width"],row["height"]), "单格分辨率错误")
        data = np.empty(w*h*4,dtype=np.float32)
        img.pixels.foreach_get(data)
    finally:
        bpy.data.images.remove(img)
        tmp.unlink()
    rgba = data.reshape(h,w,4)
    check(np.isfinite(rgba).all(), "渲染产生非有限值")
    alpha = rgba[:,:,3]
    ink = alpha >= .5/255
    xx,yy = np.flatnonzero(ink.any(axis=0)), np.flatnonzero(ink.any(axis=1))
    check(len(xx)>0 and len(yy)>0, "视图为空或完全透明 "+row["view"])
    box = [int(xx[0]),h-1-int(yy[-1]),int(xx[-1])+1,h-int(yy[0])]
    border = min(box[0],box[1],w-box[2],h-box[3])
    check(border>=1, "渲染触及视图边缘 "+row["view"])
    row.update(alpha_box_px=box, min_margin_px=border, visible_pixels=int(ink.sum()), unclipped=True)
    return rgba


def save_sheet(sc, data, png, transparent):
    settings = sc.render.image_settings
    settings.file_format = "PNG"
    settings.color_mode = "RGBA" if transparent else "RGB"
    settings.color_depth = "8"
    settings.compression = 65
    h,w,_ = data.shape
    out = bpy.data.images.new("Sheet.Result",width=w,height=h,alpha=True,float_buffer=True)
    out.alpha_mode = "PREMUL"
    out.pixels.foreach_set(data.reshape(-1))
    out.update()
    out.save_render(filepath=str(png),scene=sc)
    bpy.data.images.remove(out)


def render(args, sc, xyz, tmp):
    w,h = args.width,args.height
    camera,lights = studio_setup(sc,args)
    result = np.empty((2*h,2*w,4),dtype=np.float32)
    extent = float(np.ptp(xyz,axis=0).max())
    check(math.isfinite(extent) and extent>0, "网格没有有效尺寸")
    rows = []
    for i,view in enumerate(VIEWS):
        row = compose_view(sc,camera,lights,args,xyz,extent,view)
        block = render_tile(sc,tmp/(view[0]+".exr"),row)
        if not args.transparent:
            block[:,:,:3] += (1-block[:,:,3:4])*np.array([.63,.685,.765],dtype=np.float32)
            block[:,:,3] = 1.
        x,y = i%2*w,i//2*h
        row["tile_xy"] = [x,y]
        result[h-y:2*h-y,x:x+w] = block
        rows.append(row)
    save_sheet(sc,result,tmp/"sheet.png",args.transparent)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--frame",type=float)
    parser.add_argument("--track")
    parser.add_argument("--width",type=int,default=640)
    parser.add_argument("--height",type=int,default=640)
    parser.add_argument("--samples",type=int,default=12)
    parser.add_argument("--front",choices=FRONTS,default="neg-y")
    parser.add_argument("--transparent",action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    check(128<=args.width<=2048 and 128<=args.height<=2048, "单格宽和高必须为 128 到 2048")
    check(1<=args.samples<=128, "采样数必须为 1 到 128")
    src = args.input.expanduser().absolute()
    out = args.out.expanduser().absolute()
    check(out.suffix.lower()==".png", "输出文件名需以 .png 结尾")
    report = out.with_suffix(".json")
    for file in (out,report):
        check(not os.path.lexists(file),"目标已存在，请改用新路径 "+file.name)
    source = load(src)
    timing = pose(source,args.frame,args.track)
    sc = bpy.data.scenes.new("Sheet")
    xyz, meshes, excluded = freeze(source,sc)
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix=".look-",dir=out.parent) as work:
        tmp = Path(work)
        views = render(args,sc,xyz,tmp)
        info = dict(schema="look-sheet/1", source=src.name, image=out.name, blender=bpy.app.version_string,
                    **timing, engine="CYCLES",device="CPU",samples=args.samples,transparent=args.transparent,
                    width=args.width*2,height=args.height*2,front=args.front,unclipped=True,
                    bounds=dict(min=xyz.min(axis=0).tolist(),max=xyz.max(axis=0).tolist()),
                    meshes=meshes,mesh_count=len(meshes),triangles=sum(m["triangles"] for m in meshes),
                    excluded=excluded,views=views)
        data = tmp/"sheet.json"
        data.write_text(json.dumps(info,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
        # Same-volume exclusive publication: never replace an existing path or symlink.
        png = tmp/"sheet.png"
        os.link(png,out)
        try:
            os.link(data,report)
        except BaseException:
            if not out.is_symlink() and out.exists() and out.samefile(png):
                out.unlink()
            raise
    print(f"OK look-sheet → {out.name} + {report.name}")


if __name__ == "__main__":
    main()
