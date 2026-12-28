"""在临时目录生成微型 GLB。运行 python3 -m unittest discover -s tests。"""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SCRIPT = Path(__file__).resolve().parents[1]/"scripts"/"audit_glb.py"
sys.path.insert(0, str(SCRIPT.parent))
from audit_glb import audit


def chunk(kind, data, fill=b"\0"):
    data += fill*((-len(data)) % 4)
    return struct.pack("<I4s", len(data), kind)+data


def sample():
    def png(kind, data):
        return struct.pack(">I", len(data))+kind+data+struct.pack(">I", zlib.crc32(kind+data))
    image = (b"\x89PNG\r\n\x1a\n"+png(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0))+
             png(b"IDAT", zlib.compress(b"\0"+b"\xff"*8))+png(b"IEND", b""))
    parts = [
        struct.pack("<9f",0,0,0, 1,0,0, 0,1,0),
        bytes([0,1,0,0])*3,
        bytes([128,127,0,0])*3,
        struct.pack("<3H",0,1,2),
        struct.pack("<16f",*(1 if i % 5 == 0 else 0 for i in range(16)))*2,
        struct.pack("<2f",0.,1.5),
        struct.pack("<6f",0.,0.,0.,0.,1.,0.),
        image,
    ]
    specs = [(5126,"VEC3",3),(5121,"VEC4",3),(5121,"VEC4",3),(5123,"SCALAR",3),
             (5126,"MAT4",2),(5126,"SCALAR",2),(5126,"VEC3",2)]
    a = [dict(bufferView=i, componentType=c, type=t, count=n) for i,(c,t,n) in enumerate(specs)]
    a[0].update(min=[0,0,0], max=[1,1,0])
    a[2]["normalized"] = True
    a[5].update(min=[0], max=[1.5])
    p = dict(attributes={"POSITION":0,"JOINTS_0":1,"WEIGHTS_0":2}, indices=3, material=0)
    doc = dict(asset=dict(version="2.0"), scene=0, scenes=[dict(nodes=[0,1])],
               nodes=[dict(mesh=0,skin=0),dict(children=[2]),dict(name="Socket_FX")],
               meshes=[dict(primitives=[p])], skins=[dict(joints=[1,2],inverseBindMatrices=4)],
               accessors=a, materials=[{}], textures=[dict(source=0)], images=[dict(bufferView=7,mimeType="image/png")],
               animations=[dict(samplers=[dict(input=5,output=6)],channels=[dict(sampler=0,target=dict(node=2,path="translation"))])])
    return doc,parts


def pack(doc, parts, stride=0):
    views, binary = [], b""
    for part in parts:
        binary += b"\0"*((-len(binary))%4)
        views.append(dict(buffer=0, byteOffset=len(binary), byteLength=len(part)))
        binary += part
    if stride:
        views[0]["byteStride"]=stride
    doc.update(bufferViews=views, buffers=[dict(byteLength=len(binary))])
    chunks = chunk(b"JSON",json.dumps(doc).encode(),b" ")+chunk(b"BIN\0",binary)
    return struct.pack("<4sII",b"glTF",2,12+len(chunks))+chunks


class GLB(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.src=Path(d.name)/"角色.glb"
        self.d,self.p=sample()

    def run_case(self, expected="fail", **kwargs):
        self.src.write_bytes(pack(self.d,self.p))
        result=audit(self.src,**kwargs)
        self.assertEqual(result["status"],expected,result)
        return result["stats"]

    def test_valid(self):
        stats=self.run_case("pass",require_skin=True,require_motion=True)
        self.assertEqual((stats["triangles"],stats["max_influences"],stats["rgba8_bytes"]),(1,2,8))
        self.assertEqual(stats["animations"][0]["duration_s"],1.5)
        self.assertTrue(stats["helper_candidates"][0]["weighted"])

    def test_interleaved(self):
        self.p[0]=b"".join(self.p[0][i:i+12]+bytes(4) for i in range(0,36,12))
        self.src.write_bytes(pack(self.d,self.p,stride=16))
        self.assertEqual(audit(self.src)["status"],"pass")
        self.src.write_bytes(pack(self.d,self.p,stride=20))
        self.assertEqual(audit(self.src)["status"],"fail")

    def test_joint_sets(self):
        self.d["nodes"][1]["children"].extend([3,4,5])
        self.d["nodes"].extend([{}, {}, {}])
        self.d["skins"][0]["joints"].extend([3,4,5])
        self.p[4]=self.p[4][:64]*5
        self.d["accessors"][4]["count"]=5
        self.d["meshes"][0]["primitives"][0]["attributes"].update(JOINTS_1=7, WEIGHTS_1=8)
        for k in [1,2]:
            self.d["accessors"].append(dict(self.d["accessors"][k],bufferView=k+7))
        self.p[1]=bytes([0,1,2,3])*3
        self.p[2]=bytes([51]*4)*3
        self.p.extend([bytes([4,0,0,0])*3,bytes([51,0,0,0])*3])
        self.run_case()
        self.assertEqual(self.run_case("pass",max_influences=5)["max_influences"],5)

    def test_helper_only_and_bounds(self):
        self.p[2]=bytes([255,0,0,0])*3
        self.run_case(require_motion=True)
        self.d["animations"][0]["channels"][0]["target"]["node"]=1
        self.run_case("pass",require_motion=True)
        self.d["accessors"][0]["max"]=[1,100,1]
        self.run_case("warn")
        self.d["skins"][0]["skeleton"]=0
        self.run_case()

    def test_invalid(self):
        for title,change in [
            ("position",lambda a,p:a["accessors"][0].update(count=10000000)),
            ("float",lambda a,p:p.__setitem__(0,struct.pack("<f",float("nan"))+p[0][4:])),
            ("index",lambda a,p:p.__setitem__(3,struct.pack("<3H",0,1,3))),
            ("bone",lambda a,p:p.__setitem__(1,bytes([2,1,0,0])*3)),
            ("duplicate",lambda a,p:p.__setitem__(1,bytes(12))),
            ("sum",lambda a,p:p.__setitem__(2,bytes([120,120,0,0])*3)),
            ("zero",lambda a,p:p.__setitem__(2,bytes(12))),
            ("attr",lambda a,p:a["accessors"][2].update(count=2)),
            ("skin",lambda a,p:a["skins"][0].update(joints=[1,1])),
            ("cycle",lambda a,p:a["nodes"][2].update(children=[1])),
            ("matrix",lambda a,p:a["accessors"][4].update(count=1)),
            ("time",lambda a,p:p.__setitem__(5,bytes(8))),
            ("motion",lambda a,p:a["accessors"][6].update(count=1)),
            ("texture",lambda a,p:a["textures"][0].update(source=12)),
            ("png",lambda a,p:p.__setitem__(7,b"x")),
            ("mat",lambda a,p:a["materials"][0].update(normalTexture={"index":-1})),
        ]:
            with self.subTest(case=title):
                self.d,self.p=sample()
                change(self.d,self.p)
                self.run_case()

    def test_limits(self):
        self.run_case(max_influences=1)
        self.p[6]=bytes(24)
        self.run_case("warn")
        self.run_case(require_motion=True)
        del self.d["nodes"][0]["skin"]
        self.run_case(require_skin=True)

    def test_cubic(self):
        self.d["animations"][0]["samplers"][0]["interpolation"]="CUBICSPLINE"
        self.d["accessors"][6]["count"]=6
        self.p[6]=struct.pack("<18f",*(1 if i==8 else 0 for i in range(18)))
        self.run_case("pass",require_motion=True)

    def test_incomplete(self):
        self.d["accessors"][0]["sparse"]={}
        self.run_case("incomplete")
        self.d,self.p=sample()
        self.d["images"][0]={"uri":"unavailable.png"}
        self.run_case("incomplete")

    def test_cli(self):
        data=pack(self.d,self.p)
        self.src.write_bytes(data)
        def cli(*args):
            return subprocess.run([sys.executable,str(SCRIPT),str(self.src),*args],capture_output=True)
        dst=self.src.with_suffix(".json")
        proc=cli("--require-skin","--require-motion","--json",str(dst))
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertEqual(json.loads(dst.read_bytes()),json.loads(proc.stdout))
        self.assertEqual(cli("--json",str(dst)).returncode,0)
        dst.write_bytes(b"unrelated")
        self.assertEqual(cli("--json",str(dst)).returncode,2)
        self.assertEqual(dst.read_bytes(),b"unrelated")
        self.assertEqual(cli("--json",str(self.src)).returncode,2)
        self.assertEqual(self.src.read_bytes(),data)
        self.src.write_bytes(data[:-1])
        self.assertEqual(cli().returncode,1)
        self.d["extensionsRequired"]=["KHR_draco_mesh_compression"]
        self.src.write_bytes(pack(self.d,self.p))
        self.assertEqual(cli().returncode,2)


if __name__=="__main__":
    unittest.main()
