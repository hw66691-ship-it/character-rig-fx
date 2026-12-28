"""Standard library tests and an original, self-contained curved-lock fixture."""
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "scripts"))
from hair_cards import ZONES, convert


def line(group, points, guide=0, normal=(0, -1, 0)):
    return dict(groom_group_id=group, groom_guide=guide, rootOrigin=list(points[0]),
                rootProxyNormal=list(normal), groom_root_uv=[.25, .6], groom_width_cm=.012,
                points=[x for p in points for x in p])


def document(rows, space="blenderZUpMeters", **extra):
    guides = sum(r["groom_guide"] for r in rows)
    doc = dict(format="mesh2hair.curves.v3", coordinateSpace=space,
               unitScaleToMeters=.01 if space == "ue5MetaHumanCentimeters" else 1.,
               strands=rows, strandCount=len(rows)-guides, guideStrandCount=guides,
               renderStrandCount=len(rows)-guides, exportedStrandCount=len(rows),
               exportedGroupIds=sorted(set(r["groom_group_id"] for r in rows)))
    doc.update(extra)
    return doc


def write(path, value):
    with path.open("x", encoding="utf-8") as f:
        f.write(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    return path


def parse(path):
    verts, uv, faces, groups = [], [], [], []
    for raw in path.read_text().splitlines():
        tag, *vals = raw.split()
        if tag == "v":
            verts.append(tuple(map(float, vals)))
        if tag == "vt":
            uv.append(tuple(map(float, vals)))
        if tag == "o":
            groups.append(vals[0])
        if tag == "f":
            pairs = [list(map(int, t.split("/"))) for t in vals]
            if not all(a == b and 0 < a <= len(verts) for a, b in pairs):
                raise AssertionError("OBJ vertex/UV indexing")
            faces.append(pairs)
    return verts, uv, faces, groups


def center(pair):
    return tuple((a+b)/2 for a, b in zip(*pair))


def sample(folder):
    """Produce curved fan-shaped locks and no face, armature, texture or external geometry."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for j in range(9):
        for i in range(32):
            a = (i/31-.5)*2.77 + .013*math.sin(i*4+j)
            q = j/8
            points = []
            for k in range(19):
                t = k/18
                h = a - .44*t + .13*math.sin(math.pi*t)*math.sin(4*a + q)
                radius = .049+.044*q+.066*math.sin(t*1.96) + .007*math.cos(6*a)
                x = radius*math.sin(h) + .038*t*t
                y = -radius*math.cos(h)+.015*q+.022*t
                z = 1.74-.022*q+.024*math.cos(a)+.011*math.sin(t*6)-(.119+.072*q+.014*math.cos(7*a))*t**1.54
                points.append([x, y, z])
            rows.append(line(0, points, normal=(math.sin(a), -math.cos(a), .18)))
    guides = [dict(r, groom_guide=1) for r in rows[::12]]
    source = write(folder/"fan-guides.json", document(guides+rows, pointsPerStrand=19))
    plan = write(folder/"fan-plan.json", dict(schema="hair-cards/1", maxTriangles=1440,
                                              segments=10, widthMm=13, tipRatio=.08))
    result = convert(source, folder/"fan.obj", plan)
    print("fan.obj", result["cards"], "cards", result["triangles"], "triangles")


class HairCards(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.serial = 0
        self.a = line(0, [(0, 0, 1), (0, 0, .8)])

    def make(self, value, plan=None):
        self.serial += 1
        src = write(self.root / ("lines%d" % self.serial + (".obj" if isinstance(value, str) else ".json")), value)
        out = self.root / f"strips{self.serial}.obj"
        info = convert(src, out, plan)
        self.assertEqual(info, json.loads(out.with_suffix(".json").read_text()))
        v, t, f, g = parse(out)
        self.assertEqual(len(f), info["quads"])
        self.assertEqual(2*len(f), info["triangles"])
        self.assertLessEqual(info["triangles"], info["maxTriangles"])
        self.assertEqual(len(v), len(t))
        self.assertEqual(len(v), info["vertices"])
        self.assertEqual(len(v), 2*(info["segments"]+1)*info["cards"])
        self.assertEqual(len(g), sum(1 for x in info["groups"].values() if x["cards"]))
        self.assertTrue(all(len(x) == 4 for x in f))
        self.assertTrue(all(all(map(math.isfinite, p)) for p in v))
        s = info["segments"]
        for j in range(0, len(t), 2*(s+1)):
            last = None
            for i in range(s+1):
                k = j+2*i
                self.assertEqual([u for u, _ in t[k:k+2]], [0., 1.])
                self.assertAlmostEqual(t[k][1], i/s)
                self.assertEqual(t[k][1], t[k+1][1])
                d = [a-b for a, b in zip(*v[k:k+2])]
                self.assertGreater(math.hypot(*d), 0)
                if last:
                    self.assertLess(math.hypot(*d), math.hypot(*last))
                    self.assertGreaterEqual(sum(a*b for a, b in zip(last, d)), -1e-12)
                last = d
        return info, v, out

    def test_axes_scale_source_and_tip(self):
        orig = [(1., 2., 3.), (1., 1.9, 3.)]
        equivalent = [
            document([line(0, [(1, -3, 2), (1, -3, 1.9)])]),
            document([line(0, [(300, -100, 200), (300, -100, 190)])],
                     "ue5MetaHumanCentimeters", exportTransform={"scale": 2, "offsetCm": [1, 2, 3]}),
            document([line(0, [(10, 20, 30), (10, 19, 30)])], "threeYUpNormalized", unitScaleToMeters=.1),
            document([line(0, [(30, 20, -10), (30, 19, -10)])], "threeYUpNormalized",
                     unitScaleToMeters=.1, exportTransform={"targetImportFrame": "ue5InterchangeXZY"}),
            document([line(0, [(8, 6, 0), (8, 5.8, 0)])], "threeYUpNormalized",
                     unitScaleToMeters=.5, normalization={"scale": 2, "offset": [1, 1, 1]},
                     exportTransform={"unfittedFrame": "sourceMesh", "sourceImportFrame": "ue5InterchangeXZY"}),
            document([line(0, [(4, 6, 8), (4, 5.8, 8)])], "threeYUpNormalized",
                     unitScaleToMeters=.5, normalization={"scale": 2, "offset": [1, 1, 1]},
                     exportTransform={"unfittedFrame": "sourceMesh", "sourceImportFrame": "ue5XForwardZNegXY"}),
            "# Coordinate Space: ue5MetaHumanCentimeters (file)\nv 300 -100 200\nv 300 -100 190\nl 1 2\n",
        ]
        for value in equivalent:
            _, v, _ = self.make(value)
            self.assertLess(math.dist(center(v[:2]), orig[0]), 1e-10)
            self.assertLess(math.dist(center(v[-2:]), orig[-1]), 1e-10)
            self.assertAlmostEqual(math.dist(*v[:2]), .012)
            self.assertAlmostEqual(math.dist(*v[-2:]), .012*.12)

    def test_five_zones_obj_json_auto(self):
        obj = ["# Coordinate Space: blenderZUpMeters (Blender)"]
        rows = []
        for i, group in enumerate(ZONES):
            for k, name in enumerate(("guides", "strands")):
                if i == 3 and k:
                    continue
                obj.extend([f"o groom_{group}_{name}", f"g groom_{group}_{name}",
                            f"v {i} {k} 1", f"v {i} {k} .9", f"v {i} {k} 0.86", "l -3 -2 -1"])
                rows.append(line(i, [(i, k, 1), (i, k, .9), (i, k, .86)], 1-k))
        for data in (document(rows, pointsPerStrand=3), "\n".join(obj)):
            result, v, _ = self.make(data)
            self.assertEqual(result["cards"], 5)
            self.assertEqual(result["groups"]["stubble"]["selectedRole"], "guides")
            self.assertAlmostEqual(center(v[:2])[2], -1.)
            info, v, _ = self.make(data, dict(role="guides", groups={"beard":{"enabled":False}}))
            self.assertEqual(info["cards"], 4)
            self.assertAlmostEqual(center(v[:2])[2], 0.)
            self.assertEqual(self.make(data, dict(maxTriangles=11))[0]["triangles"], 10)
            with self.assertRaises(ValueError):
                self.make(data, dict(maxTriangles=9))

    def test_obj_axis_metadata_and_ambiguity(self):
        raw = "v 1 2 3\nv 1 2 2.9\nl 1 2\n"
        report, verts, _ = self.make(raw)
        self.assertTrue(report["warnings"])
        self.assertEqual(center(verts[:2]), (1, 3, -2))
        opts = dict(coordinateSpace="threeYUpNormalized", unitScaleToMeters=.5)
        report, verts, _ = self.make(raw, opts)
        self.assertTrue(report["warnings"])
        self.assertEqual(center(verts[:2]), (.5, 1, 1.5))
        for config in (opts, dict(coordinateSpace=None), dict(unitScaleToMeters=.01)):
            with self.assertRaises(ValueError):
                self.make("# Coordinate Space: blenderZUpMeters\n" + raw, config)
        with self.assertRaises(ValueError):
            self.make(raw, dict(coordinateSpace=None))

    def test_spatial_balance_and_reproducible(self):
        rows = [line(0, [(i/1e6, 0, 1), (i/1e6, 0, .6)]) for i in range(300)]
        rows += [line(0, [(5, 0, 1), (5, 0, .7)])]
        rows += [line(gid, [(0, 0, 1), (.01, 0, .9)]) for gid in range(1, 5)]
        cfg = dict(maxTriangles=73, segments=6)
        a, v, p = self.make(document(rows), cfg)
        self.assertEqual(a["cards"], 6)
        self.assertEqual(a["groups"]["head_hair"]["cards"], 2)
        self.assertGreater(max(x for x, y, z in v), 4.99)
        self.assertEqual(p.read_bytes(), self.make(document(rows), cfg)[2].read_bytes())
        for _, data in a["groups"].items():
            self.assertGreater(data["cards"], 0)

    def test_chunk_boundaries_repeated_points_and_identical_roots(self):
        rows = [line(0, [(0, 0, 1), (0, 0, 1), (0, 0, .1)])]*1400
        dummy = dict(self.a, points=[0]*6, rootOrigin=[0, 0, 0])
        doc = document([dummy]+rows)
        doc = {"sourceName": "猫"*65518, "strands": doc.pop("strands"), **doc}
        info, v, _ = self.make(doc, {"maxTriangles": 156})
        self.assertEqual(info["cards"], 13)
        self.assertEqual(info["groups"]["head_hair"]["collapsed"], 1)
        self.assertAlmostEqual(center(v[6:8])[1], .55)

    def test_reject_bad_data(self):
        original = document([self.a])
        bad = [[], {}, {"format":"other"}, dict(original, exportedStrandCount=0),
               dict(original, coordinateSpace="unknown"), dict(original, coordinateSpace=None),
               dict(original, pointsPerStrand=3),
               dict(original, unitScaleToMeters=-1), dict(original, exportedGroupIds=[1]),
               dict(original, coordinateSpace="threeYUpNormalized", exportTransform={"unfittedFrame":"sourceMesh"}),
               "v 0 0 0\nf 1 1 1", "l 1 2", "v 0 0 0\nv 0 1 1\nl 0 2",
               "v 0 0 0\nv 1 1 1\ng xyz\nl 1 2", "v nan 0 0\nv 0 1 1\nl 1 2",
               "# Coordinate Space: threeYUpNormalized\nv 0 0 0\nv 1 2 3\nl 1 2"]
        for invalid in (dict(groom_group_id=5), dict(groom_guide=2), dict(points=[[0, 0, 1], [0, 0, 0]]),
                        dict(points=[0, 0, 1, 0, 0, 1]), dict(points=[0, 0, 1, 0, 0, True]),
                        dict(points=[0, 0, 1, 0, 0, math.inf]), dict(rootOrigin=[3, 2, 1])):
            bad.append(dict(original, strands=[dict(self.a, **invalid)]))
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.make(value)
        for option in ({"maxTriangles":1},{"segments":0},{"tipRatio":0},{"widthMm":True},
                       {"groups":{"chin":{}}},{"schema":"1"},{"role":"unknown"},{"wat":1}):
            with self.subTest(option=option), self.assertRaises(ValueError):
                self.make(original, option)
        self.assertFalse(list(self.root.glob("strips*")))

    def test_failed_pair_keeps_original_and_no_partial(self):
        src = write(self.root/"input.json", document([self.a]))
        out = self.root/"new.obj"
        report = write(self.root/"new.json", "old")
        with self.assertRaises(FileExistsError):
            convert(src, out)
        self.assertFalse(out.exists())
        self.assertEqual(report.read_text(), "old")
        bad = write(self.root/"turn.json", document([self.a,line(0, [(0, 0, 1), (0, 0, .4), (0, 0, 1)])]))
        with self.assertRaises(ValueError):
            convert(bad, out, report=self.root/"bad.json")
        self.assertFalse(out.exists())
        custom = self.root/"custom.json"
        convert(src, out, report=custom)
        self.assertTrue(custom.exists())
        with self.assertRaises(FileExistsError):
            convert(src, out, report=self.root/"more.json")
        self.assertFalse((self.root/"more.json").exists())

    def test_cli_and_truncation(self):
        path = write(self.root/"guide.json", '{"format":"mesh2hair.curves.v3","strands":[')
        result = subprocess.run([sys.executable, HERE/"scripts/hair_cards.py", path, "--out", self.root/"no.obj"],
                                capture_output=True, text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse((self.root/"no.obj").exists())

    def test_random_strips(self):
        rng = random.Random(187)
        for _ in range(52):
            rows = []
            for gid in range(5):
                for i in range(rng.randint(1, 24)):
                    x, y = rng.uniform(-.1, .1), rng.uniform(-.1, .1)
                    slope = rng.uniform(-.007, .007)
                    points = [(x+t*slope, y+.015*math.sin(t*.54), 1.7-t*.013) for t in range(rng.randint(3, 14))]
                    rows.append(line(gid, points))
            budget = rng.randint(10, 367)
            self.make(document(rows), dict(maxTriangles=budget, segments=rng.randint(1, 18),
                                          widthMm=rng.uniform(1, 18), tipRatio=rng.uniform(.05, .45)))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--sample"]:
        sample(sys.argv[2])
    else:
        unittest.main()
