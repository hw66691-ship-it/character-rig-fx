"""离线回归。设置 ATLAS_SAMPLE_DIR 可额外审计真实 synthetic/reimport 配对。"""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from audit_glb import audit, parse_glb
from restore_atlas import ATLAS, ROLES, restore


def png(value):
    def block(tag, b):
        return struct.pack(">I", len(b)) + tag + b + struct.pack(">I", zlib.crc32(tag+b))
    return (b"\x89PNG\r\n\x1a\n" + block(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + block(b"IDAT", zlib.compress(bytes([0, value, 92, 47, 255]))) + block(b"IEND", b""))


def jpeg():
    """1x1 灰阶基线 JPEG。DC 差值与 AC 均为零。"""
    def block(tag, b):
        return b"\xff" + bytes([tag]) + struct.pack(">H", len(b)+2) + b
    huffman = bytes([1])+bytes(16)
    return (b"\xff\xd8" + block(219, bytes([0])+bytes([1])*64)
            + block(192, bytes([8,0,1,0,1,1,1,17,0]))
            + block(196, b"\0"+huffman+b"\x10"+huffman)
            + block(218, bytes([1,1,0,0,63,0])) + b"\x3f\xff\xd9")


def fixture(original):
    doc = dict(asset={"version": "2.0"}, scene=0, scenes=[{"nodes": [0]}], nodes=[{"mesh": 0}],
               meshes=[{"primitives": []}], materials=[], accessors=[], bufferViews=[],
               samplers=[{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071}], images=[], textures=[])
    data = bytearray()
    def view(payload):
        data.extend(bytes((-len(data)) % 4))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(data), byteLength=len(payload)))
        data.extend(payload)
        return len(doc["bufferViews"])-1
    def acc(values, dim, kind, code="f", **extra):
        idx = view(struct.pack("<"+code*len(values), *values))
        doc["accessors"].append(dict(bufferView=idx, count=len(values)//dim, type=kind,
                                     componentType={"f": 5126, "H": 5123, "B": 5121}[code], **extra))
        return len(doc["accessors"])-1
    def material(name, tex):
        return dict(name=name, extras={"keep": "untouched"}, alphaMode="MASK",
                    pbrMetallicRoughness={"baseColorTexture": {"index": tex}})
    attrs = {"POSITION": acc([0,0,0, 1,0,0, 0,1,0, 1,1,0], 3, "VEC3", min=[0,0,0], max=[1,1,0]),
             "TEXCOORD_0": acc([0,0, 1,0, 0,1, 1,1], 2, "VEC2")}
    indices = [0,1,2, 2,1,3] if original else [1,3,2, 1,2,0]
    prim = dict(material=0 if original else 1, attributes=attrs, indices=acc(indices, 1, "SCALAR", "H"))
    doc["meshes"][0]["primitives"].append(prim)
    if original:
        doc["materials"].append(material("SourceHair", 0))
        doc["materials"][0]["extras"][ATLAS] = dict(zip(ROLES, range(4)))
    else:
        doc["materials"].extend([material("Coat", 0), material("Hair", 1)])
        doc["meshes"][0]["primitives"].append(dict(prim, material=0))
        attrs["JOINTS_0"] = acc([0]*16, 4, "VEC4", "B")
        attrs["WEIGHTS_0"] = acc([1,0,0,0]*4, 4, "VEC4")
        doc["nodes"][0]["skin"] = 0
        doc["nodes"].append({"name": "HeadRoot"})
        doc["scenes"][0]["nodes"].append(1)
        ibm = acc([int(i%5 == 0) for i in range(16)], 16, "MAT4")
        doc["skins"] = [dict(joints=[1], skeleton=1, inverseBindMatrices=ibm)]
        doc["animations"] = [dict(name="Nod", channels=[dict(sampler=0, target=dict(node=1, path="translation"))],
                                  samplers=[dict(input=acc([0,1], 1, "SCALAR", min=[0], max=[1]),
                                                 output=acc([0,0,0, 0,.1,0], 3, "VEC3"))])]
    for shade in ([1, 2, 3, 4] if original else [8, 1]):
        doc["textures"].append(dict(source=len(doc["images"]), sampler=0))
        doc["images"].append(dict(bufferView=view(png(shade)), mimeType="image/png"))
    doc["buffers"] = [dict(byteLength=len(data))]
    return doc, data


def save(path, fixture):
    obj, data = fixture
    js = json.dumps(obj).encode("utf-8")
    js += b" "*(-len(js)%4)
    padded = bytes(data) + bytes(-len(data)%4)
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28+len(js)+len(padded), len(js), b"JSON")
                     + js + struct.pack("<I4s", len(padded), b"BIN\0") + padded)


def bytes_at(doc, data, image):
    view = doc["bufferViews"][doc["images"][image]["bufferView"]]
    start = view.get("byteOffset", 0)
    return bytes(data[start:start+view["byteLength"]])


class RestoreAtlasTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.src, self.target, self.out = [self.folder / n for n in ("source.glb", "target.glb", "result.glb")]
        self.a, self.b = fixture(True), fixture(False)
        save(self.src, self.a)
        save(self.target, self.b)

    def rejects(self, reason, **kwargs):
        save(self.src, self.a)
        save(self.target, self.b)
        with self.assertRaisesRegex(ValueError, reason):
            restore(self.target, self.src, self.out, **kwargs)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.out.with_suffix(".json").exists())

    def verify(self):
        src, s = parse_glb(self.src)
        old, b = parse_glb(self.target)
        new, c = parse_glb(self.out)
        self.assertEqual(c[:len(b)], b)
        for k in old:
            if k in ("images", "textures", "samplers", "bufferViews"):
                self.assertEqual(new[k][:len(old[k])], old[k])
            elif k not in ("buffers", "materials"):
                self.assertEqual(new[k], old[k])
        self.assertEqual(new["materials"][:-1], old["materials"][:-1])
        links = new["materials"][-1]["extras"].pop(ATLAS)
        old["materials"][-1].setdefault("extras", {})
        self.assertEqual(new["materials"][-1], old["materials"][-1])
        for role, index in src["materials"][0]["extras"][ATLAS].items():
            u, v = src["textures"][index], new["textures"][links[role]]
            self.assertEqual(bytes_at(src,s,u["source"]), bytes_at(new,c,v["source"]))
            self.assertEqual(src["samplers"][u["sampler"]], new["samplers"][v["sampler"]])

    def test_keep_rig_animation_and_other_material(self):
        p = subprocess.run([sys.executable, "-B", str(SCRIPTS/"restore_atlas.py"), str(self.target),
                            "--source", str(self.src), "--out", str(self.out)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        info = json.loads(self.out.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(info, json.loads(p.stdout))
        self.assertEqual(info["added"]["images"], 3)
        self.assertEqual(info["added"]["samplers"], 0)
        self.assertEqual(info["uv_triangles"], 2)
        self.assertEqual(audit(self.out, require_skin=True, require_motion=True)["status"], "pass")
        self.verify()
        again = self.folder/"again.glb"
        result = restore(self.out, self.src, again, report=self.folder/"twice.json")
        self.assertFalse(any(result["added"].values()))
        self.assertEqual(self.out.read_bytes(), again.read_bytes())

    def test_named_disambiguation(self):
        self.b[0]["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] = 1
        self.a[0]["materials"].append(dict(self.a[0]["materials"][0], name="Other"))
        self.rejects("--source-material")
        self.rejects("--material", source_material="SourceHair")
        restore(self.target, self.src, self.out, material="Hair", source_material="SourceHair")
        self.verify()

    def test_preserve_shared_sampler_and_reuse_existing_image(self):
        self.b[0]["samplers"][0]["wrapS"] = 10497
        save(self.target, self.b)
        info = restore(self.target, self.src, self.out)
        new, _ = parse_glb(self.out)
        self.assertEqual(info["added"]["samplers"], 1)
        self.assertEqual(info["added"]["images"], 3)
        self.assertEqual(new["samplers"][0]["wrapS"], 10497)
        self.assertEqual(new["textures"][1]["sampler"], 0)
        self.assertEqual(info["atlases"][ROLES[0]]["image"], 1)
        self.assertTrue(all(r["sampler"] == 1 for r in info["atlases"].values()))

    def test_wrong_texture_or_name(self):
        self.rejects("主色图", material="Coat")
        self.rejects("唯一", material="hair")

    def test_embedded_jpeg_and_missing_target_sampler(self):
        d, data = self.a
        block = d["bufferViews"][-1]
        data[block["byteOffset"]:] = jpeg()
        block["byteLength"] = len(jpeg())
        d["images"][-1]["mimeType"] = "image/jpeg"
        d["buffers"][0]["byteLength"] = len(data)
        del self.b[0]["samplers"]
        for tex in self.b[0]["textures"]:
            del tex["sampler"]
        save(self.src, self.a)
        save(self.target, self.b)
        info = restore(self.target, self.src, self.out)
        model, bin_data = parse_glb(self.out)
        self.assertEqual(bytes_at(model, bin_data, info["atlases"][ROLES[-1]]["image"]), jpeg())
        self.assertEqual(info["added"]["samplers"], 1)
        self.assertEqual(model["samplers"], d["samplers"])
        self.assertNotIn("sampler", model["textures"][0])

    def test_conflicting_existing_roles(self):
        restore(self.target, self.src, self.out)
        self.b = parse_glb(self.out)
        self.out.unlink()
        self.out.with_suffix(".json").unlink()
        links = self.b[0]["materials"][1]["extras"][ATLAS]
        links[ROLES[1]], links[ROLES[2]] = links[ROLES[2]], links[ROLES[1]]
        self.rejects("已有不同")

    def test_coincident_image_data_in_distinct_atlas_slots(self):
        d, data = self.a
        d["images"][3]["bufferView"] = d["images"][2]["bufferView"]
        save(self.src, self.a)
        info = restore(self.target, self.src, self.out)
        self.assertEqual(info["added"]["images"], 2)
        self.assertEqual(len({v["texture"] for v in info["atlases"].values()}), 4)
        self.verify()

    def test_uv_change_duplicates_and_winding(self):
        for ids in ([1,3,2, 1,3,2], [0,2,1, 1,3,2]):
            struct.pack_into("<6H", self.b[1], self.b[0]["bufferViews"][2]["byteOffset"], *ids)
            self.rejects("UV")
        self.b = fixture(False)
        struct.pack_into("<f", self.b[1], self.b[0]["bufferViews"][1]["byteOffset"], 0.125)
        self.rejects("UV")
        self.b[0]["materials"][1]["pbrMetallicRoughness"]["baseColorTexture"]["texCoord"] = 1
        self.rejects("TEXCOORD_0")

    def test_bad_source_atlases(self):
        self.a[0]["materials"][0]["extras"][ATLAS][ROLES[-1]] = 999
        self.rejects("索引越界")
        self.a[0]["materials"][0]["extras"][ATLAS][ROLES[-1]] = 1
        self.rejects("彼此独立")
        self.a = fixture(True)
        del self.a[0]["materials"][0]["extras"][ATLAS][ROLES[-1]]
        self.rejects("四个图集")
        self.a = fixture(True)
        self.a[1][-1] ^= 1
        self.rejects("PNG")
        self.a = fixture(True)
        self.a[0]["images"][0]["uri"] = "unread.png"
        self.rejects("URI")
        self.a = fixture(True)
        self.a[0]["extensionsUsed"] = ["EXT_meshopt_compression"]
        self.rejects("未压缩")

    def test_no_overwrite_including_report_and_conflicting_extras(self):
        self.b[0]["materials"][1]["extras"][ATLAS] = {ROLES[1]: 123}
        self.rejects("四个图集")
        save(self.target, fixture(False))
        for path in [self.target, self.src]:
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "拒绝覆盖"):
                restore(self.target, self.src, path)
            self.assertEqual(before, path.read_bytes())
        report = self.out.with_suffix(".json")
        report.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError, "拒绝覆盖"):
            restore(self.target, self.src, self.out)
        self.assertEqual(report.read_bytes(), b"existing")
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(os.environ.get("ATLAS_SAMPLE_DIR"), "可选真实样本未设置")
    def test_real_mesh2hair_blender_pair(self):
        samples = Path(os.environ["ATLAS_SAMPLE_DIR"])
        self.src, self.target = samples/"synthetic.glb", samples/"reimport.glb"
        info = restore(self.target, self.src, self.out)
        self.assertEqual(info["uv_triangles"], 480)
        self.assertEqual(info["added"]["images"], 3)
        self.assertEqual(info["added"]["samplers"], 0)
        self.assertEqual(info["audit"]["stats"]["image_sizes"], [[512,512]]*4)
        self.verify()


if __name__ == "__main__":
    unittest.main()
