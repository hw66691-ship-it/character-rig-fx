"""Offline Blender integration. Invoke with python3 tests/test_look_sheet.py."""
import base64
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(os.environ.get("RIG_SKILL_DIR",ROOT))
sys.path.insert(0,str(SKILL/"scripts"))
sys.dont_write_bytecode = True
import studio

SCRIPT = ROOT/"scripts"/"look_sheet.py"
ASSETS = SKILL/"assets"/"examples"


def rgba_alpha(png, w, h):
    """Read alpha from Blender's non-interlaced RGBA output, no Pillow needed."""
    pos = 8
    data = bytearray()
    while pos<len(png):
        n,kind = struct.unpack(">I4s",png[pos:pos+8])
        if kind==b"IDAT":
            data.extend(png[pos+8:pos+8+n])
        pos += 12+n
    raw = zlib.decompress(data)
    step = 4*w+1
    prev = bytearray(w)
    rows = []
    for y in range(h):
        off = y*step
        mode = raw[off]
        row = bytearray(w)
        for x,value in enumerate(raw[off+4:off+step:4]):
            a,b,c = row[x-1] if x else 0,prev[x],prev[x-1] if x else 0
            pred = a+b-c
            paeth = min((a,b,c),key=lambda v:abs(v-pred))
            row[x] = (value+(0,a,b,(a+b)//2,paeth)[mode])%256
        rows.append(row)
        prev = row
    return rows


@unittest.skipUnless(studio.blender_path(),"本机需要 Blender")
class LookSheet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name)/"四视图 测试"
        self.dest.mkdir()
        self.src = ASSETS/"ember.blend"

    def invoke(self, src, name, *options, error=None):
        path = self.dest/(name+".png")
        raw = src.read_bytes()
        args = [str(src),"--out",str(path),"--width","196","--height","168","--samples","3",*options]
        if error:
            cmd = [studio.blender_path(),"--background","--factory-startup","--disable-autoexec",
                   "--python-exit-code","1","--python",str(SCRIPT),"--",*args]
            result = subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(error,result.stdout.decode("utf-8",errors="replace"))
        else:
            studio.run(SCRIPT,*args)
        self.assertEqual(src.read_bytes(),raw)
        self.assertFalse(list(self.dest.glob(".look-*")))
        return path

    def check_sheet(self,path,w,h,transparent):
        raw = path.read_bytes()
        self.assertEqual(raw[:8],b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">IIBBBBB",raw[16:29]),(2*w,2*h,8,6 if transparent else 2,0,0,0))
        info = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertNotIn(str(path.parent),str(info))
        self.assertEqual(info["schema"],"look-sheet/1")
        self.assertEqual((info["width"],info["height"],info["transparent"]),(2*w,2*h,transparent))
        self.assertEqual((info["engine"],info["device"]),("CYCLES","CPU"))
        self.assertTrue(info["unclipped"])
        self.assertEqual(info["mesh_count"],len(info["meshes"]))
        self.assertEqual(info["triangles"],37404)
        views = info["views"]
        self.assertEqual([v["view"] for v in views],["front","side","back","three-quarter"])
        self.assertAlmostEqual(views[0]["ortho_scale"],views[2]["ortho_scale"],places=4)
        if transparent:
            alpha = rgba_alpha(raw,2*w,2*h)
        for i,v in enumerate(views):
            x,y = i%2*w,i//2*h
            self.assertEqual(v["tile_xy"],[x,y])
            self.assertEqual((v["width"],v["height"]),(w,h))
            self.assertTrue(v["unclipped"])
            self.assertGreater(v["visible_pixels"],w*h*.02)
            self.assertGreaterEqual(v["min_margin_px"],min(w,h)*.04)
            self.assertGreater(min(v["geometry_margin_px"]),1)
            if transparent:
                # Measure independently from the final PNG. Its Y axis must point down.
                ink = [(j,k) for k,row in enumerate(alpha[y:y+h])
                       for j,a in enumerate(row[x:x+w]) if a>0]
                xx,yy = zip(*ink)
                measured = [min(xx),min(yy),max(xx)+1,max(yy)+1]
                self.assertLessEqual(max(abs(a-b) for a,b in zip(measured,v["alpha_box_px"])),1)
                self.assertTrue(any(0<a<255 for row in alpha[y:y+h] for a in row[x:x+w]))
        return info

    def test_current_frame_matches_export_and_alpha(self):
        original = self.check_sheet(self.invoke(self.src,"自然帧"),196,168,False)
        self.assertEqual((original["frame"],original["fps"],original["mesh_count"]),(23,50,34))
        self.assertIn("EmberRush",original["active_tracks"])
        # Unpack the original teaching GLB directly from the offline specimen.
        html = (ASSETS/"ember.html").read_text(encoding="utf-8")
        glb = self.dest/"赤狐.glb"
        glb.write_bytes(base64.b64decode(re.search(r'id="payload">([^<]+)',html)[1]))
        frame = 1+24*original["frame"]/original["fps"]
        imported = self.check_sheet(self.invoke(glb,"重读","--frame",str(frame),"--track","EmberRush",
                                                "--transparent"),196,168,True)
        self.assertAlmostEqual(imported["frame"],frame)
        self.assertEqual(imported["active_tracks"],["EmberRush"])
        self.assertEqual(imported["active_actions"],[])
        # Some Blender versions can prevent default widgets during GLB import.
        # Check visible geometry regardless of whether it created a helper first.
        self.assertNotIn("Icosphere", {m["name"] for m in imported["meshes"]})
        self.assertEqual(sum(m["triangles"] for m in imported["meshes"]), original["triangles"])
        for edge in ("min","max"):
            for a,b in zip(original["bounds"][edge],imported["bounds"][edge]):
                self.assertAlmostEqual(a,b,delta=1e-4)

    def test_distant_custom_shape_is_excluded_and_real_icosphere_remains(self):
        # The role must be discovered from the bone link, never a name filter.
        rig = self.dest / "带显示骨.blend"
        setup = """import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.object.armature_add()
arm=bpy.context.object
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2)
bpy.context.object.name="Icosphere"
bpy.ops.mesh.primitive_cube_add(size=2, location=(20,40,15))
widget=bpy.context.object
widget.name="DisplayGeometry"
arm.pose.bones[0].custom_shape = widget
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""
        subprocess.run([studio.blender_path(),"--background","--factory-startup","--disable-autoexec",
                        "--python-exit-code","1","--python-expr",setup,"--",str(rig)],check=True)
        shot = self.invoke(rig, "真球和辅助骨")
        data = json.loads(shot.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(data["excluded"], ["DisplayGeometry"])
        self.assertEqual([m["name"] for m in data["meshes"]], ["Icosphere"])
        self.assertEqual(data["triangles"],80)
        self.assertLess(max(data["bounds"]["max"]),1.01)

    def test_track_start_portrait_and_facing(self):
        path = self.invoke(self.src,"纵向","--track","Idle","--front","pos-x","--height","224")
        report = self.check_sheet(path,196,224,False)
        self.assertEqual(report["frame"],0)
        self.assertEqual(report["active_tracks"],["Idle"])
        front = report["views"][0]
        self.assertGreater(front["camera_xyz"][0],front["target_xyz"][0])
        self.assertAlmostEqual(front["camera_xyz"][1],front["target_xyz"][1],places=4)

    def test_pair_never_replaces_existing_files(self):
        name = self.dest/"存在"
        for ext in (".png",".json"):
            occupied = name.with_suffix(ext)
            occupied.write_bytes(b"keep")
            self.invoke(self.src,name.name,error="目标已存在")
            self.assertEqual(occupied.read_bytes(),b"keep")
            self.assertEqual(list(self.dest.iterdir()),[occupied])
            occupied.unlink()
        if os.name!="nt":
            name.with_suffix(".json").symlink_to("not-present")
            self.invoke(self.src,name.name,error="目标已存在")
            self.assertTrue(name.with_suffix(".json").is_symlink())
            self.assertFalse(name.with_suffix(".png").exists())

    def test_bad_track_frame_and_size_leave_no_outputs(self):
        for args,expected in [(("--track","Missing"),"找不到 NLA"),
                              (("--track","Guard","--frame","130"),"有效片段"),
                              (("--width","0"),"单格宽")]:
            with self.subTest(args=args):
                self.invoke(self.src,"错误",*args,error=expected)
                self.assertEqual(list(self.dest.iterdir()),[])


if __name__=="__main__":
    unittest.main()
