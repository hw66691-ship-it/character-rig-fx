"""Worker for studio.py. Run only in a fresh Blender background process."""
from pathlib import Path
import argparse
import json
import sys
import struct
import tempfile
import math
import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
from rigging import bind, world_vertices, require, validate


def bone_widgets(scene):
    # Filter based on the actual custom-shape link, not the mesh name.
    # Preserve weighted objects that are also referenced by an artist as a display shape.
    return {bone.custom_shape for ob in scene.objects if ob.type=="ARMATURE"
            for bone in ob.pose.bones if bone.custom_shape and bone.custom_shape.type=="MESH"
            and not bone.custom_shape.find_armature()}


def load_input(path, allow_skeleton=False):
    require(bpy.app.background, "请通过 studio.py 在新后台进程运行，避免关闭当前工作")
    suffix = path.suffix.lower()
    if suffix == ".blend":
        result = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if suffix in (".glb",".gltf"):
            # The importer’s optional icosphere is a bone widget, not part of the asset.
            flags = {"disable_bone_shape": True} if "disable_bone_shape" in bpy.ops.import_scene.gltf.get_rna_type().properties else {}
            result = bpy.ops.import_scene.gltf(filepath=str(path), **flags)
        elif suffix == ".fbx":
            result = bpy.ops.import_scene.fbx(filepath=str(path))
        elif suffix == ".obj":
            result = bpy.ops.wm.obj_import(filepath=str(path))
        else:
            raise ValueError("使用 .blend、.glb、.gltf、.fbx 或 .obj 文件")
    require("FINISHED" in result, f"导入失败 {path.name}")
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and len(o.data.vertices)]
    if allow_skeleton:
        widgets=bone_widgets(bpy.context.scene)
        meshes=[o for o in meshes if o not in widgets]
    if allow_skeleton and not meshes:
        require(any(o.type=='ARMATURE' and len(o.data.bones) for o in bpy.context.scene.objects),
                "活动场景没有网格或有效骨架")
    else:
        require(meshes, "活动场景没有网格。请先把曲线或实例转成网格副本")
    return meshes


def bounds(xyz):
    return {"min":xyz.min(axis=0).tolist(), "max":xyz.max(axis=0).tolist()}


def inventory(meshes):
    scene = bpy.context.scene
    issues, armatures, geometry = [], [], []
    for obj in scene.objects:
        if obj.type != 'ARMATURE':
            continue
        bones = obj.data.bones
        ad=obj.animation_data
        basis=obj.matrix_world.to_3x3()
        armatures.append({
            "parent":obj.parent.name if obj.parent else None,
            "constraints":[c.type for c in obj.constraints],
            "identity_basis":all(abs(basis[r][c]-(r==c))<1e-5 for r in range(3) for c in range(3)),
            "editable":obj.library is None and obj.data.library is None and obj.mode=='OBJECT',
            "pose_position":obj.data.pose_position,"has_drivers":bool(ad and ad.drivers),
            "use_tweak_mode":bool(ad and ad.use_tweak_mode),
            "name":obj.name,"roots":[b.name for b in bones if not b.parent],
            "bones":[{"name":b.name,"parent":b.parent.name if b.parent else None,
                      "head":list(obj.matrix_world@b.head_local), "tail":list(obj.matrix_world@b.tail_local),
                      "deform":b.use_deform,"connected":b.use_connect,
                      "rotation_mode":obj.pose.bones[b.name].rotation_mode,
                      "use_inherit_rotation":b.use_inherit_rotation,"use_local_location":b.use_local_location,
                      "constraints":[c.type for c in obj.pose.bones[b.name].constraints]}
                     for b in bones],
            "tracks":[{"name":t.name,"muted":t.mute,"strips":[s.action.name for s in t.strips if s.action]}
                      for t in (obj.animation_data.nla_tracks if obj.animation_data else [])]})
    for obj in meshes:
        data = obj.data
        has_uv = bool(data.uv_layers)
        arm = obj.find_armature()
        row = dict(name=obj.name,vertices=len(data.vertices),triangles=sum(len(p.vertices)-2 for p in data.polygons),
                   bounds=bounds(world_vertices(obj)),uv=[u.name for u in data.uv_layers],
                   color_layers=[c.name for c in data.color_attributes],
                   shape_keys=list(data.shape_keys.key_blocks.keys()) if data.shape_keys else [],
                   materials=[m.material.name if m.material else None for m in obj.material_slots],
                   modifiers=[m.type for m in obj.modifiers],armature=arm.name if arm else None,
                   visible=obj.visible_get(),world_scale=list(obj.matrix_world.to_scale()))
        if arm:
            deform = {b.name for b in arm.data.bones if b.use_deform}
            ids = {g.index for g in obj.vertex_groups if g.name in deform}
            empty = bad = peak = 0
            for v in data.vertices:
                weights = [g.weight for g in v.groups if g.group in ids and g.weight>0]
                peak = max(peak,len(weights))
                if not weights:
                    empty += 1
                elif abs(sum(weights)-1)>1e-4:
                    bad += 1
            row["weights"] = dict(unweighted=empty,unnormalized=bad,max_influences=peak)
            if empty or bad or peak>4:
                issues.append(f"{obj.name} 检查形变权重或刚性挂件。空 {empty}，未归一 {bad}，最大影响 {peak}")
        if obj.matrix_world.determinant() <= 0:
            issues.append(f"{obj.name} 存在镜像或奇异变换，检查法线和骨轴")
        if not has_uv and any(m.material and m.material.node_tree and
                any(n.type=="TEX_IMAGE" for n in m.material.node_tree.nodes) for m in obj.material_slots):
            issues.append(f"{obj.name} 材质有图片，网格没有 UV")
        if not row["visible"]:
            issues.append(f"{obj.name} 隐藏，仍在当前场景内，导出前检查")
        if obj.parent_type == "BONE":
            row["rigid_parent"] = obj.parent_bone
        geometry.append(row)
    box = np.array([v for r in geometry for v in r['bounds'].values()])
    images = []
    for img in bpy.data.images:
        if img.type in ('RENDER_RESULT','COMPOSITING') or img.users==0:
            continue
        images.append(dict(name=img.name,dimensions=list(img.size),color_space=img.colorspace_settings.name,
                           packed=bool(img.packed_file),source=img.source))
        if not all(img.size):
            issues.append(f"{img.name} 图片不可读，请检查相对路径")
    return dict(schema="character-scan/1", coordinates="Blender world XYZ (Z up), unevaluated meshes",
                bounds=bounds(box) if geometry else None,units=scene.unit_settings.system,meters_per_unit=scene.unit_settings.scale_length,
                fps=scene.render.fps/scene.render.fps_base,
                triangles=sum(o['triangles'] for o in geometry),mesh_count=len(geometry),
                meshes=geometry, armatures=armatures,images=images,issues=issues,
                excluded_widgets=sorted(o.name for o in bone_widgets(scene)),
                actions=[dict(name=a.name, frames=list(a.frame_range)) for a in bpy.data.actions])


def export_roots():
    # Only our own deform armatures. A plain identity parent is useful in the
    # .blend for editing, but glTF skin takes its world transform from joints.
    # Detach the skin only in this disposable export scene. Leave any foreign
    # hierarchy, constraints, object tracks and non-identity transforms alone.
    for obj in list(bpy.context.scene.objects):
        arm = obj.parent
        if (obj.type != "MESH" or not arm or arm.type != "ARMATURE" or arm.parent
            or arm.get("character_rig_fx") != "rig-plan/1" or arm.constraints or arm.library
            or not arm.matrix_world.is_identity or obj.parent_type != "OBJECT" or obj.children
            or obj.animation_data or obj.constraints or not obj.matrix_parent_inverse.is_identity
            or not any(m.type=="ARMATURE" and m.object==arm for m in obj.modifiers)):
            continue
        ad = arm.animation_data
        if ad:
            actions = [ad.action] + [s.action for t in ad.nla_tracks for s in t.strips if s.action]
            if ad.drivers or any(not f.data_path.startswith('pose.bones[')
                                for a in actions if a for l in a.layers for s in l.strips
                                for bag in getattr(s,'channelbags',()) for f in bag.fcurves):
                continue
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = world
    bpy.context.view_layer.update()


def sample_glb(source, path):
    """Blender wants an armature parent during export. A glTF skinned mesh is a root.
    Move only the one verified, unanimated, identity child in our own sample.
    Keep the BIN chunk byte for byte, including every inverse bind and track."""
    raw=source.read_bytes()
    head=struct.Struct("<4sIII4s")
    magic,version,size,n,kind=head.unpack_from(raw)
    require((magic,version,size,kind)==(b"glTF",2,len(raw),b"JSON"),"示例 GLB 结构异常")
    edge=head.size+n
    d=json.loads(raw[head.size:edge])
    require(len(d["scenes"])==1 and len(d["skins"])==1,"样件只能有一个场景和一套蒙皮")
    nodes=d["nodes"]
    roots=d["scenes"][0]["nodes"]
    ids=[i for i,o in enumerate(nodes) if "skin" in o]
    require(len(ids)==1,"样件合并后应恰有一张蒙皮网格")
    child=ids[0]
    if child not in roots:
        parents=[i for i,o in enumerate(nodes) if child in o.get("children",[])]
        require(len(parents)==1 and roots==parents,"样件要求全场唯一父级")
        top=parents[0]
        for i in (child,top):
            require(not {"matrix","rotation","translation","scale"}.intersection(nodes[i]),"蒙皮父级或子级含变换")
            require(not any(c["target"].get("node")==i for a in d.get("animations",[]) for c in a["channels"]),
                    "样件不应有物体级动画")
        require(not nodes[child].get("children") and len(nodes[top]["children"])>1,"意外的子层级")
        nodes[top]["children"].remove(child)
        roots.insert(0,child)
        meta=json.dumps(d,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")
        meta+=b" "*(-len(meta)%4)
        raw=head.pack(magic,version,len(raw)-n+len(meta),len(meta),kind)+meta+raw[edge:]
    with path.open('xb') as dest:
        dest.write(raw)


def export_glb(path, mode, influences, compact):
    if compact:
        pack_character()
        obj=bpy.context.object
        arm=obj.find_armature()
        require(arm and arm.matrix_world.is_identity and obj.matrix_world.is_identity and
                obj.parent in (arm,None) and not arm.parent,"示例需要唯一静止父级")
        if obj.parent is None:
            obj.parent=arm
            bpy.context.view_layer.update()
    else:
        export_roots()
    props = bpy.ops.export_scene.gltf.get_rna_type().properties
    kwargs = dict(filepath=str(path),export_format="GLB",use_active_scene=True,
                  export_yup=True,export_rest_position_armature=True,export_skins=True,
                  export_animations=mode!="none",export_def_bones=False,export_extras=False,
                  export_apply=False,export_all_influences=influences=="all",
                  export_morph=True,export_lights=False,export_cameras=False,
                  export_animation_mode={"nla":"NLA_TRACKS","actions":"ACTIONS","scene":"SCENE",
                                         "none":"ACTIONS"}[mode],
                  export_frame_step=1, export_force_sampling=True,export_frame_range=False)
    credits=Path(__file__).resolve().parents[1]/"assets"/"handcraft-license.txt"
    if credits.is_file() and "export_copyright" in props:
        license_text=credits.read_text(encoding="utf8")
        if any(t.name.startswith("Handcraft-License") and t.as_string()==license_text for t in bpy.data.texts):
            kwargs["export_copyright"]=license_text
    if "export_influence_nb" in props and influences!="all":
        kwargs["export_influence_nb"] = int(influences)
    elif influences=="8":
        raise ValueError("此 Blender 不支持明确导出 8 个影响")
    if "export_anim_slide_to_zero" in props:
        kwargs["export_anim_slide_to_zero"] = True
    for k in list(kwargs):
        if k not in props:
            raise ValueError(f"当前 Blender 未提供选项 {k}，先查看该版本 glTF 导出接口")
    if compact:
        with tempfile.TemporaryDirectory(dir=path.parent,prefix=".sample-") as t:
            temp=Path(t)/path.name
            kwargs["filepath"]=str(temp)
            result=bpy.ops.export_scene.gltf(**kwargs)
            require("FINISHED" in result and temp.is_file(),"导出失败")
            sample_glb(temp,path)
    else:
        result = bpy.ops.export_scene.gltf(**kwargs)
        require("FINISHED" in result and path.is_file(), "导出失败")


def pack_character():
    # Only the in-house demonstration specimens. All parts were built in one coordinate
    # system, use the same skin, and have no per-object animation or shape keys.
    meshes = [o for o in bpy.context.scene.objects if o.type=="MESH"]
    arm = meshes[0].find_armature()
    ember = arm and "blade_tip" in arm.data.bones and "tail.01" in arm.data.bones
    aster = arm and arm.name=="AsterRig" and {o.name for o in meshes}=={
        "Helmet","Suit","Chestplate","Gear","Plates.L","Plates.R"} and all(o.matrix_world.is_identity for o in meshes)
    require(ember or aster, "只合并随包赤狐或巡航员样例")
    require(all(not o.data.shape_keys and not o.animation_data and o.find_armature()==arm and
                len(o.modifiers)==1 and o.modifiers[0].type=="ARMATURE" for o in meshes),
            "样例含额外依赖，不能安全合并")
    bpy.ops.object.select_all(action='DESELECT')
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes)>1:
        require('FINISHED' in bpy.ops.object.join(),"合并示例时出错")
    bpy.context.object.name = "Aster.Surface" if aster else "Ember.Surface"


def save_json(path, info):
    with path.open("x",encoding="utf-8") as f:
        json.dump(info,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write("\n")


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("job",choices=("inspect","landmarks","bind","export","check-plan","motion-scan"))
    parser.add_argument("input",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--plan",type=Path)
    parser.add_argument("--method",choices=("envelope","heat"),default="envelope")
    parser.add_argument("--smooth",type=int,choices=range(0,6),default=1)
    parser.add_argument("--mode",default="actions",choices=("actions","nla","none","scene"))
    parser.add_argument("--influences",default="all",choices=("4","8","all"))
    parser.add_argument("--sample-compact",action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    path = args.out.absolute()
    require(not path.exists() and not path.is_symlink(),f"目标已存在 {path.name}")
    meshes = load_input(args.input.resolve(strict=True), allow_skeleton=args.job=="inspect")
    plan = json.loads(args.plan.read_text(encoding="utf-8-sig")) if args.plan else None
    path.parent.mkdir(parents=True,exist_ok=True)
    if args.job=="inspect":
        save_json(path, inventory(meshes))
    elif args.job=="landmarks":
        from landmarks import write_landmarks
        write_landmarks(meshes,path,plan)
    elif args.job=="check-plan":
        validate(plan,meshes)
        save_json(path,dict(valid=True,bones=len(plan["bones"]),meshes=len(meshes)))
    elif args.job=="bind":
        side = path.with_suffix(".weights.json")
        require(not side.exists() and not side.is_symlink(), "请改用新文件名，避免覆盖报告")
        arm, rows = bind(meshes,plan,args.method,args.smooth)
        result = inventory(meshes)
        require(all(o["weights"]["unweighted"]==0 and o["weights"]["unnormalized"]==0
                    and o["weights"]["max_influences"]<=4 for o in result["meshes"]), "权重复验失败")
        result.update(method=args.method,smooth=args.smooth,bindings=rows)
        require("FINISHED" in bpy.ops.wm.save_as_mainfile(filepath=str(path),compress=True), "保存失败")
        save_json(side,result)
    elif args.job=="export":
        export_glb(path,args.mode,args.influences,args.sample_compact)
    elif args.job=="motion-scan":
        from motion_scan import analyze
        save_json(path,analyze(meshes,plan or {}))
    print(f"OK {args.job} → {path.name}")


if __name__ == "__main__":
    run()
