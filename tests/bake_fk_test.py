"""Run python3 tests/bake_fk_test.py [--out NEW_DIR]. No downloaded assets."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).absolute()
SCRIPTS = HERE.parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
PLAN = {"schema": "bake-fk/1", "armature": "Control", "action": "TestStep",
        "root": "root", "frames": [-2, 6], "strip_prefix": "DEF-",
        "parents": {"DEF-Socket": "DEF-Hips"}, "rename": {"DEF-Palm": "腕.L"}}


def write(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def fixture(folder):
    import bpy
    import math
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = PLAN["frames"]
    sc.render.fps, sc.render.fps_base = 24, 1.001
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.length_unit = "CENTIMETERS"
    sc.unit_settings.scale_length = 0.01
    data = bpy.data.armatures.new("Control")
    arm = bpy.data.objects.new("Control", data)
    sc.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    arm.rotation_euler.z = 0.25
    arm.scale = (1.25,) * 3
    bpy.ops.object.mode_set(mode="EDIT")
    def add(n, parent, head, tail):
        b = data.edit_bones.new(n)
        b.head, b.tail = head, tail
        b.use_deform = n.startswith("DEF-")
        if parent:
            b.parent = data.edit_bones[parent]
    add("root", None, (0,0,0), (0,1,0))
    add("MCH-Guide", "root", (0,0,0), (0,1,0))
    add("DEF-Hips", "MCH-Guide", (0,0,0), (0,1,0))
    add("DEF-Arm", "DEF-Hips", (0,1,0), (0,2,0))
    add("DEF-Palm", "DEF-Arm", (0,2,0), (0,3,0))
    add("CTRL-Wrist", None, (1,0,0), (1,1,0))
    add("DEF-Socket", None, (1,1,0), (1,2,0))
    bpy.ops.object.mode_set(mode="OBJECT")
    pb = arm.pose.bones
    c = pb["DEF-Palm"].constraints.new("COPY_ROTATION")
    c.target, c.subtarget = arm, "CTRL-Wrist"
    for f, t in [(-2,0.0), (2,.5), (6,1.)]:
        sc.frame_set(f)
        arm.location = (0.1, -0.2, .15*t)
        arm.keyframe_insert("location", frame=f)
        for n, value in [("root", (.2*t,0,0)), ("MCH-Guide", (0,.035*t,0))]:
            pb[n].location = value
            pb[n].keyframe_insert("location", frame=f)
        for n, value in [("DEF-Arm",.65*t), ("CTRL-Wrist",math.radians(160+45*t))]:
            pb[n].rotation_mode = 'XYZ'
            pb[n].rotation_euler.z = value
            pb[n].keyframe_insert("rotation_euler", frame=f)
    arm.animation_data.action.name = PLAN["action"]
    mesh = bpy.data.meshes.new("ExistingSkin")
    mesh.from_pydata([(0,0,0), (.1,0,0), (0,1,0)], [], [(0,1,2)])
    ob = bpy.data.objects.new("ExistingSkin", mesh)
    sc.collection.objects.link(ob)
    ob.modifiers.new("Skin", "ARMATURE").object = arm
    ob.vertex_groups.new(name="DEF-Hips").add([0,1,2], 1, "REPLACE")
    sc.frame_set(-2)
    def save(n):
        assert bpy.ops.wm.save_as_mainfile(filepath=str(folder / (n+".blend")), copy=True) == {"FINISHED"}
    save("input")
    arm.scale = (-1.25,1.25,1.25)
    save("reflected")
    arm.scale = (1.25,)*3
    pb["DEF-Hips"].scale=(2,1,1)
    save("scaled")
    pb["DEF-Hips"].scale=(1,1,1)
    # A non-uniformly scaled helper and a rotated child introduce genuine shear.
    pb["MCH-Guide"].scale=(2,1,1)
    pb["DEF-Hips"].rotation_mode="XYZ"
    pb["DEF-Hips"].rotation_euler.z=.71
    save("shear")
    pb["MCH-Guide"].scale=(1,1,1)
    pb["DEF-Hips"].rotation_euler.z=0
    data.bones["DEF-Palm"].bbone_segments=3
    save("bbone")


def negative(folder):
    import bake_fk
    cases = [
        ("input", {"root":"DEF-Arm"}, "无父级"),
        ("input", {"root":"Missing"}, "无父级"),
        ("input", {"rename":{"DEF-Palm":"Arm"}}, "冲突"),
        ("input", {"parents":{"DEF-Hips":"DEF-Arm"}}, "成环"),
        ("input", {"parents":{"DEF-Arm":"Lost"}}, "不在输出"),
        ("input", {"rename":{"DEF-Arm":"x"*4096}}, "截断"),
        ("input", {"frames":[1,1]}, "递增"),
        ("input", {"frames":[1,False]}, "递增"),
        ("input", {"invented":True}, "无法识别"),
        ("scaled", {}, "缩放"),
        ("shear", {}, "剪切"),
        ("reflected", {}, "镜像"),
        ("bbone", {}, "多段"),
    ]
    blocked = []
    for i, (kind, changes, token) in enumerate(cases):
        plan = folder / "negative-plan.json"
        write(plan, {**PLAN, **changes})
        out = folder / f"blocked-{i}.blend"
        sys.argv = ["bake_fk.py", "--", str(folder / (kind+".blend")), "--plan", str(plan), "--out", str(out)]
        try:
            bake_fk.main()
        except ValueError as e:
            assert token in str(e), (kind, str(e), token)
            blocked.append([kind, str(e)])
        else:
            raise AssertionError(f"invalid case accepted {i}")
        assert not out.exists() and not out.with_suffix(".json").exists()
    write(folder / "rejections.json", blocked)


def compare(folder):
    import bpy
    import numpy as np
    def capture(filename, obj_name, names, input_scene):
        assert bpy.ops.wm.open_mainfile(filepath=str(folder/filename), load_ui=False, use_scripts=False) == {"FINISHED"}
        sc = bpy.context.scene
        arm = sc.objects[obj_name]
        if input_scene:
            assert sc.objects["ExistingSkin"].find_armature() == arm
        else:
            assert len(sc.objects)==1 and len(bpy.data.meshes)==0 and not arm.animation_data.drivers
            assert all(not b.constraints for b in arm.pose.bones)
        result = []
        for t in range(9):
            sc.frame_set(t-2 if input_scene else t+1)
            ev = arm.evaluated_get(bpy.context.evaluated_depsgraph_get())
            result.append(np.array([ev.matrix_world @ getattr(ev.pose.bones[n], end)
                                 for n in names for end in ("head","tail")],dtype=np.float64))
        return np.stack(result)
    report = read(folder/"take.json")
    names = report["names"]
    reference = capture("input.blend", "Control", names, True)
    results = {}
    for file in ("fk.blend","retarget.blend"):
        actual = capture(file, "BakedFK", names.values(), False)
        err = np.linalg.norm(reference-actual,axis=2)
        delta = actual[-1,0]-actual[0,0]
        assert err.max() < 1e-5, (file,err.max())
        assert np.allclose(delta, [.25*np.cos(.25),.25*np.sin(.25),.15], atol=1e-6)
        results[file] = dict(max_error=float(err.max()),root_delta=delta.tolist())
    write(folder/"world-check.json",results)


def run(folder):
    from studio import blender_path
    blender = blender_path()
    assert blender, "需要 Blender 5.2"
    def cmd(*args, failure=False):
        p = subprocess.run([str(x) for x in args], capture_output=True, text=True)
        if bool(p.returncode)!=failure:
            raise AssertionError(f"{args!r}\n{p.stdout[-2000:]}\n{p.stderr[-1500:]}")
    def call(*args, **kw):
        cmd(sys.executable, "-B", SCRIPTS/"studio.py", *args, **kw)
    def worker(stage):
        cmd(blender, "--background","--factory-startup","--disable-autoexec","--python-exit-code","1",
            "--python", HERE, "--", stage, folder)
    worker("make")
    source, out, plan = folder/"input.blend", folder/"fk.blend", folder/"plan.json"
    def digest(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()
    before = digest(source)
    write(plan,PLAN)
    call("bake-fk",source,"--out",out,"--plan",plan,"--report",folder/"take.json")
    report = read(folder/"take.json")
    assert report["ok"] and report["root"]=="root" and report["samples"]==9 and report["output_frames"]==[1,9]
    assert abs(report["meters_per_unit"]-.01)<1e-8 and abs(report["frames_per_second"]-24/1.001)<1e-5
    assert report["bones"]==5 and report["source_bones"]==7 and report["motion_only"]
    assert report["translate"] and report["verification"]["bone_frame_pairs"]==45
    baked = digest(out)
    call("bake-fk",source,"--plan",plan,"--out",out,failure=True)
    call("bake-fk",source,"--plan",plan,"--out",folder/"wrong.blend","--report",plan,failure=True)
    assert not (folder/"wrong.blend").exists() and read(plan)==PLAN
    write(folder/"allow-bbone.json",{**PLAN,"allow_bbone_frames":True})
    call("bake-fk",folder/"bbone.blend","--plan",folder/"allow-bbone.json","--out",folder/"endpoint.blend")
    assert read(folder/"endpoint.json")["bbone_frames_only"]==["DEF-Palm"]
    worker("negative")
    scan = folder/"scan.json"
    call("inspect",out,"--out",scan)
    doc = read(scan)
    assert doc["mesh_count"]==0 and doc["triangles"]==0 and len(doc["armatures"])==1
    arm = doc["armatures"][0]
    assert arm["roots"]==["root"] and not any(b["constraints"] for b in arm["bones"])
    write(folder/"el.json",{b["name"]:b["name"] for b in arm["bones"]})
    translations = [token for n in report["translate"] for token in ("--translate",n)]
    draft = folder/"draft.json"
    call("map-check","--source",scan,"--target",scan,"--map",folder/"el.json",
         "--direction","target-to-source","--action",report["action"],"--root",report["root"],
         "--report",folder/"check.json","--draft",draft,*translations)
    assert read(folder/"check.json")["pass"]
    call("retarget",out,"--target",out,"--map",draft,"--out",folder/"retarget.blend")
    assert read(folder/"retarget.json")["ignored_translations"]==[]
    worker("compare")
    assert digest(source)==before and digest(out)==baked
    print("BAKE FK TEST OK",len(read(folder/"rejections.json")),"negative cases, 2 no-overwrite cases",
          read(folder/"world-check.json"))


if __name__ == "__main__":
    if "--" in sys.argv:
        stage, directory = sys.argv[sys.argv.index("--")+1:]
        {"make":fixture, "negative":negative, "compare":compare}[stage](Path(directory))
    else:
        ap = argparse.ArgumentParser()
        ap.add_argument("--out", type=Path)
        args = ap.parse_args()
        if args.out:
            args.out.mkdir(parents=True,exist_ok=False)
            run(args.out.absolute())
        else:
            with tempfile.TemporaryDirectory(prefix="bake-fk-") as tmp:
                run(Path(tmp).absolute())
