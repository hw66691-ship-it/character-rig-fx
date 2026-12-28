#!/usr/bin/env python3
"""Run via python3 tests/test_fit_wear.py. Only creates fixtures in a private temporary folder."""
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
PLAN = ROOT / "assets" / "wear-plan.json"
FIT = SCRIPTS / "fit_wear.py"


def make_fixture(file):
    from mathutils import Matrix
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    rig = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for n in ["spine", "chest", "head", "control"]:
        b = rig.data.edit_bones.new(n)
        b.head, b.tail = (0, 0, 0), (0, 1, 0)
        b.use_deform = n != "control"
    bpy.ops.object.mode_set(mode="OBJECT")
    mat = Matrix.Translation((1, -2, 0.3)) @ Matrix.Rotation(0.53, 4, 'Z') @ Matrix.Diagonal((2, 1.5, 1, 1))

    def mesh(n, coords, basis):
        ob = bpy.data.objects.new(n, bpy.data.meshes.new(n))
        scene.collection.objects.link(ob)
        ob.matrix_world = basis
        tx = basis.inverted() @ mat
        ob.data.from_pydata([tx @ Vector(v) for v in coords], [], [(i, i+1, i+2) for i in range(0, len(coords), 3)])
        ob.data.update()
        return ob

    body = mesh("Body", [(0, 0, z) if i == 0 else (1, 0, z) if i == 1 else (0, 1, z)
                         for z in (0, 2) for i in range(3)], mat)
    body.modifiers.new("Skin", "ARMATURE").object = rig
    for bone, ids, w in [("spine", [0], 1.), ("chest", [1], 1.), ("spine", [2], .5),
                         ("chest", [2], .5), ("head", [3,4,5], 1.), ("control", [0,1,2], 1.)]:
        group = body.vertex_groups.get(bone) or body.vertex_groups.new(name=bone)
        group.add(ids, w, 'REPLACE')
    shirt = mesh("Shirt", [(.25,.25,.02), (.75,.15,.02), (.2,.6,.02)], Matrix.Translation((-.5, 1, -.5)))
    shirt.vertex_groups.new(name="mask").add([0], .375, 'REPLACE')
    shirt.shape_key_add(name="Basis")
    shirt.shape_key_add(name="Wrinkle").data[1].co.z += .1
    hair = mesh("Hair", [(.25,.25,2.12), (.33,.25,2.12), (.25,.5,2.12)], Matrix.Identity(4))
    hair.modifiers.new("Finish", 'SOLIDIFY')
    rig.pose.bones["chest"].location = (0., 0., .6)
    rig.pose.bones["chest"].keyframe_insert("location", frame=7)
    scene.frame_set(7)
    bpy.ops.wm.save_as_mainfile(filepath=str(file))


def verify(file):
    bpy.ops.wm.open_mainfile(filepath=str(file), use_scripts=False, load_ui=False)
    objs = bpy.context.scene.objects
    shirt, hair, rig = objs["Shirt"], objs["Hair"], objs["Rig"]
    assert bpy.context.scene.frame_current == 7 and rig.data.pose_position == 'POSE'
    assert rig.animation_data.action and abs(rig.pose.bones["chest"].location.z - .6) < 1e-6
    assert shirt.parent is None and tuple(shirt.location) == (-.5, 1., -.5)
    assert [m.type for m in hair.modifiers] == ["ARMATURE", "SOLIDIFY"]
    for ob in (shirt, hair):
        assert ob.find_armature() == rig
        assert sum(m.type == "ARMATURE" for m in ob.modifiers) == 1
    assert abs(shirt.vertex_groups["mask"].weight(0) - .375) < 1e-6
    keys = shirt.data.shape_keys.key_blocks
    assert abs(keys["Wrinkle"].data[1].co.z - keys["Basis"].data[1].co.z - .1) < 1e-6
    for i, expected in enumerate([.375, .825, .5]):
        assert abs(shirt.vertex_groups["chest"].weight(i) - expected) < 1e-6
        assert abs(shirt.vertex_groups["spine"].weight(i) + expected - 1) < 1e-6
        assert hair.vertex_groups["head"].weight(i) == 1.
    rest = shirt.matrix_world @ shirt.data.vertices[0].co
    expected = Vector((1 + .5*math.cos(.53) - .375*math.sin(.53), -2 + .5*math.sin(.53) + .375*math.cos(.53), .32))
    assert (rest - expected).length < 1e-6
    for mode, dz in [('POSE', .6*.375), ('REST', 0.)]:
        rig.data.pose_position = mode
        bpy.context.view_layer.update()
        deformed = shirt.evaluated_get(bpy.context.evaluated_depsgraph_get())
        p = deformed.matrix_world @ deformed.data.vertices[0].co
        assert (p - rest - Vector((0., 0., dz))).length < 1e-6


def rejection_checks(folder):
    import fit_wear as fw
    src = folder / "input.blend"
    out = folder / "reject.blend"
    cfg = folder / "change.json"
    report = out.with_suffix(".json")

    def fresh():
        bpy.ops.wm.open_mainfile(filepath=str(src), use_scripts=False, load_ui=False)
        return json.loads(PLAN.read_text()), bpy.context.scene.objects

    def rejects(expected, action):
        try:
            action()
        except ValueError as ex:
            assert expected in str(ex), (expected, ex)
        else:
            raise AssertionError(f"应当拒绝 {expected}")
        assert not out.exists() and not report.exists()

    plan, objs = fresh()
    del plan["armature"]
    del plan["targets"][0]["bones"]
    plan["max_influences"] = 1
    plan["targets"][1]["source"] = "Body"
    result = fw.transfer(plan)
    assert result["targets"][0]["truncated_vertices"] == 3
    assert result["targets"][0]["max_influences"] == 1
    assert objs["Shirt"].vertex_groups["spine"].weight(0) == 1.
    assert objs["Shirt"].vertex_groups["chest"].weight(1) == 1.
    plan, objs = fresh()
    plan["targets"][0]["bones"] = ["chest"]
    result = fw.transfer(plan)
    assert result["targets"][0]["bones"] == ["chest"]
    assert objs["Shirt"].vertex_groups["chest"].weight(0) == 1.
    assert abs(result["targets"][0]["min_kept_weight"] - .375) < 1e-6
    assert result["targets"][0]["least_kept_vertex"] == 0
    for key,message in (("min_surface_weight","无满足"),("min_kept_weight","拒绝放大")):
        plan, objs = fresh()
        plan["targets"][0].update(bones=["chest"], **{key:.995})
        rejects(message,lambda:fw.transfer(plan))
        assert not objs["Shirt"].find_armature()
        plan["targets"][0][key]=1.01
        rejects(key,lambda:fw.limits(plan["targets"][0],plan))
    # A per-item override must sample the second surface, not the global body.
    plan, objs = fresh()
    scalp = objs["Body"].copy()
    scalp.data = objs["Body"].data.copy()
    bpy.context.scene.collection.objects.link(scalp)
    scalp.vertex_groups["head"].remove([3, 4, 5])
    scalp.vertex_groups["chest"].add([3, 4, 5], 1., "REPLACE")
    plan["targets"][1].update(source=scalp.name, bones=["chest"], max_distance=.12)
    result = fw.transfer(plan)
    assert result["targets"][1]["source"] == scalp.name
    assert objs["Hair"].vertex_groups["chest"].weight(0) == 1.
    for error, mutate in [
        ("超过上限", lambda p, o: p["targets"][1].update(max_distance=.05)),
        ("无候选骨", lambda p, o: p["targets"][0].update(bones=["head"])),
        ("不可变形", lambda p, o: p["targets"][0].update(bones=["control"])),
        ("同名组", lambda p, o: o["Hair"].vertex_groups.new(name="head")),
        ("已有骨架", lambda p, o: o["Hair"].modifiers.new("Unused", "ARMATURE")),
        ("其他变形绑定", lambda p, o: o["Hair"].modifiers.new("Old", "SURFACE_DEFORM")),
        ("共享网格", lambda p, o: bpy.data.objects.new("Other", o["Hair"].data)),
        ("需要唯一", lambda p, o: o["Body"].modifiers.new("Extra", "ARMATURE")),
        ("骨架不匹配", lambda p, o: p.update(armature="Wrong")),
        ("变换不可逆", lambda p, o: setattr(o["Hair"], "scale", (0, 1, 1))),
        ("未蒙皮源顶点", lambda p, o: o["Body"].vertex_groups["spine"].remove([0])),
    ]:
        plan, objs = fresh()
        mutate(plan, objs)
        rejects(error, lambda: fw.transfer(plan))
        assert "spine" not in objs["Shirt"].vertex_groups and not objs["Shirt"].find_armature()
    for error, update in [("有限正数", {"max_distance": float("nan")}),
                          ("有限正数", {"max_distance": True}),
                          ("整数", {"max_influences": 5}),
                          ("未知字段", {"max_distanc": 1}),
                          ("目标重复", {"targets":[{"mesh":"Hair"}] * 2}),
                          ("候选骨", {"targets":[{"mesh":"Hair","bones":["head"]*2}]})]:
        cfg.write_text(json.dumps(dict(plan, **update)))
        rejects(error, lambda: fw.read_plan(cfg))
    cfg.write_text('{"source":"A","source":"B"}')
    rejects("重复字段", lambda: fw.read_plan(cfg))
    args = [str(src), "--plan", str(PLAN), "--out", str(out)]
    for path in (out, report):
        path.write_bytes(b"preserve")
        try:
            fw.main(args)
        except ValueError as ex:
            assert "未占用" in str(ex)
        else:
            raise AssertionError("不允许覆盖")
        assert path.read_bytes() == b"preserve"
        path.unlink()
    print("WEAR EDGE PASS")


def check():
    from studio import run
    with tempfile.TemporaryDirectory(prefix="wear-") as tmp:
        folder = Path(tmp).resolve()
        src, out = folder / "input.blend", folder / "out" / "fit.blend"
        own = Path(__file__).resolve()
        run(own, "make", folder)
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        run(FIT, src, "--plan", PLAN, "--out", out)
        report = json.loads(out.with_suffix(".json").read_text())
        assert report["schema"] == "wear-report/1" and report["status"] == "pass" and report["vertices"] == 6
        for row, expected in zip(report["targets"], [.02, .12]):
            assert abs(row["max_distance"] - expected) < 1e-6 and row["max_weight_error"] <= 1e-6
        run(own, "verify", folder)
        cfg = folder / "bad.json"
        plan = json.loads(PLAN.read_text())
        plan["targets"][1]["max_distance"] = .05
        cfg.write_text(json.dumps(plan))
        bad = folder / "bad.blend"
        sidecar = folder / "sidecar.json"
        failed = subprocess.run([sys.executable, str(FIT), str(src), "--plan", str(cfg),
                                 "--out", str(bad), "--report", str(sidecar)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert failed.returncode != 0 and "超过上限".encode() in failed.stdout, failed.stdout
        assert not bad.exists() and not sidecar.exists()
        assert digest == hashlib.sha256(src.read_bytes()).hexdigest()
        assert not list(folder.rglob(".wear-*"))
        print("WEAR TEST PASS")


if __name__ == "__main__":
    if "bpy" in sys.modules:
        import bpy
        from mathutils import Vector
        command, tmp = sys.argv[sys.argv.index("--")+1:]
        folder = Path(tmp)
        if command == "make":
            make_fixture(folder / "input.blend")
        else:
            verify(folder / "out" / "fit.blend")
            rejection_checks(folder)
    else:
        check()
