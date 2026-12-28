"""Standard-library coverage for the original test pieces. No upstream assets required."""
import copy
import hashlib
import json
import math
import random
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE/'scripts'))
import pattern_check as pc


def sheet(w=10,h=20):
    unit = {"vertices":[[0,0],[w,0],[w,h],[0,h]],
            "edges":[{"endpoints":[i,(i+1)%4]} for i in range(4)]}
    return {"pattern":{"panels":{"a":unit,"b":copy.deepcopy(unit)},"stitches":[pair()]},
            "properties":{"units_in_meter":100,"curvature_coords":"relative"}}


def pair(a="a",i=0,b="b",j=0):
    return [{"panel":a,"edge":i},{"panel":b,"edge":j}]


def report(d):
    return pc.Pattern(d,"test_specification.json").report


def errors(d):
    return {i["code"] for i in report(d)["issues"]}


class Measurements(unittest.TestCase):
    def test_01_rectangles_change_units_and_origin(self):
        rng=random.Random(209)
        for _ in range(60):
            w,h = rng.uniform(1,200),rng.uniform(1,200)
            u = rng.choice([1,10,100,1000])
            d = sheet(w,h)
            d["properties"]["units_in_meter"] = u
            for p in d["pattern"]["panels"].values():
                x0,y0=rng.randint(-30,30),rng.randint(-30,30)
                p["vertices"]=[[x0+x*u/100,y0+y*u/100] for x,y in p["vertices"]]
            r=report(d)
            self.assertEqual(r["status"],"pass")
            self.assertAlmostEqual(r["panels"][0]["perimeter_cm"],2*(w+h))
            self.assertAlmostEqual(r["stitches"][0]["difference_cm"],0,places=10)
            self.assertEqual(r["summary"]["unreferenced_edges"],6)

    def test_02_quadratic_absolute_legacy_and_conservative_bounds(self):
        # Exact length of t -> 10*(t, t*(1-t)).
        expected = 5*(math.sqrt(2)+math.asinh(1))
        for a,b in [(0j,10+0j),(11+7j,11+17j)]:
            for mode,spec in (("relative",[.5,.5]),
                              ("relative",{"type":"quadratic","params":[[.5,.5]]}),
                              ("absolute",{"type":"quadratic","params":[
                                  [(a+(b-a)*(.5+.5j)).real,(a+(b-a)*(.5+.5j)).imag]]})):
                _,length,error,pts,_=pc.curve(a,b,spec,mode,1)
                self.assertLessEqual(abs(length-expected),error+1e-9)
                self.assertLess(error,.00051)
                self.assertAlmostEqual(abs(pts[len(pts)//2]-(a+(b-a)*(.5+.25j))),0)

    def test_03_cubic_rotation_scale_reverse(self):
        spec={"type":"cubic","params":[[.25,-.35],[.75,-.35]]}
        a,b=2+5j,17+4j
        first=pc.curve(a,b,spec,"relative",1)
        for a2,b2,s in [(a*1j,b*1j,1),(b*2,a*2,2),(-a*3,-b*3,3)]:
            second=pc.curve(a2,b2,spec,"relative",1)
            self.assertLess(abs(first[1]*s-second[1]),first[2]*s+second[2]+1e-8)
        self.assertGreater(first[1],abs(a-b))

    def test_04_circle_orientation_and_large_arc(self):
        for right in (0,1):
            for large in (0,1):
                _,length,error,pts,_=pc.curve(0j,10+0j,{"type":"circle","params":[100,large,right]},"relative",.1)
                self.assertAlmostEqual(length,math.pi*10/3*(5 if large else 1))
                self.assertEqual(error,0)
                self.assertEqual(pts[len(pts)//2].imag<0,bool(right))
                self.assertEqual(pts[0],0j)
                self.assertEqual(pts[-1],10)

    def test_05_invalid_curves_never_fall_back_to_chord_length(self):
        for c in [None,False,[],[.5],{"type":"circle","params":[3,0,1]},
                  {"type":"circle","params":[9,2,1]}, {"type":"ellipse","params":[1,0,0]},
                  {"type":"cubic","params":[[.5,.5]]}]:
            d=sheet()
            d["pattern"]["panels"]["a"]["edges"][0]["curvature"]=c
            r=report(d)
            self.assertIn("bad_curve",errors(d))
            self.assertIsNone(r["panels"][0]["edges"][0]["length_cm"])
            self.assertIsNone(r["panels"][0]["perimeter_cm"])
            self.assertIsNone(r["stitches"][0]["difference_cm"])

    def test_06_invalid_units_do_not_emit_centimetres(self):
        for u in (None,-100,0,True,"cm",float("inf")):
            d=sheet()
            d["properties"]["units_in_meter"]=u
            r=report(d)
            self.assertIn("invalid_units",errors(d))
            self.assertIsNone(r["panels"][0]["perimeter_cm"])
            self.assertIsNone(r["panels"][1]["edges"][1]["length_cm"])

    def test_07_length_threshold_both_criteria_and_swapped_sides(self):
        for a,b,status in [(10,9.5,"pass"),(10,9.49,"warn"),(100,96,"pass"),(100,94.9,"warn"),(2,1.6,"pass")]:
            d=sheet(a,b)
            sides=pair("a",0,"b",1)
            for s in (sides,sides[::-1]):
                d["pattern"]["stitches"]=[s]
                r=report(d)
                self.assertEqual(r["status"],status)
                self.assertAlmostEqual(r["stitches"][0]["difference_cm"],abs(a-b))


class Topology(unittest.TestCase):
    def test_08_endpoint_type_range_and_zero(self):
        for wrong in (True,-1,6,1.5,"2",None):
            d=sheet()
            d["pattern"]["panels"]["a"]["edges"][0]["endpoints"]=[wrong,1]
            self.assertIn("bad_endpoints",errors(d))
        d=sheet()
        d["pattern"]["panels"]["a"]["vertices"][1]=[0,0]
        self.assertIn("zero_edge",errors(d))
        self.assertFalse(report(d)["panels"][0]["closed"])

    def test_09_closure_including_last_edge(self):
        for j in range(4):
            d=sheet()
            d["pattern"]["panels"]["a"]["edges"].pop(j)
            self.assertIn("open_loop",errors(d))
            self.assertFalse(report(d)["panels"][0]["closed"])

    def test_10_invalid_pairs(self):
        for row,code in [(pair("a",0,"a",0),"self_stitch"),
                         (pair("a",0,"ghost",0),"unknown_panel"),
                         (pair("a",0,"b",False),"unknown_edge"),(pair("a",0,"b",-1),"unknown_edge"),
                         (pair("a",0,"b",4),"unknown_edge"),(pair()+["yes"],"bad_flag"),
                         (["a"],"bad_stitch"),([{},None],"unknown_panel")]:
            d=sheet()
            d["pattern"]["stitches"]=[row]
            self.assertIn(code,errors(d))
            self.assertEqual(report(d)["status"],"fail")

    def test_11_duplicate_reverse_and_reused_edge(self):
        for row,code in [(pair()[::-1],"duplicate_pair"),(pair(),"duplicate_pair"),
                         (pair("b",2,"a",0),"edge_reused")]:
            d=sheet()
            d["pattern"]["stitches"].append(row)
            self.assertIn(code,errors(d))
            self.assertEqual([s["status"] for s in report(d)["stitches"]],["fail","fail"])

    def test_12_dart_and_face_marker_are_valid(self):
        d=sheet()
        d["pattern"]["stitches"]=[pair("a",0,"a",2)+["right_wrong"]]
        self.assertEqual(report(d)["status"],"pass")
        self.assertTrue(report(d)["stitches"][0]["right_wrong"])

    def test_13_bow_tie_and_branch(self):
        d=sheet()
        p=d["pattern"]["panels"]["a"]
        p["vertices"]=[[0,0],[2,2],[0,2],[2,0]]
        self.assertTrue({"crossing","zero_area"}<=errors(d))
        p["edges"]=[{"endpoints":a} for a in [[0,1],[1,0],[0,2],[2,0]]]
        self.assertIn("repeated_vertex",errors(d))

    def test_14_order_and_unreferenced_edges(self):
        d=sheet()
        d["pattern"]["panel_order"]=["b","a"]
        d["pattern"]["stitches"]=[]
        r=report(d)
        self.assertEqual(r["panels"][0]["name"],"b")
        self.assertEqual(r["summary"]["unreferenced_edges"],8)
        self.assertEqual(r["status"],"pass")
        d["pattern"]["panel_order"]=["b","b"]
        self.assertIn("panel_order",errors(d))


class Files(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)
        self.source=self.d/"input.json"
        self.source.write_text(json.dumps(sheet()),encoding="utf-8")

    def test_15_safe_svg_and_html(self):
        d=sheet()
        key='</title><script>window.invalid=1</script>&雪'
        d["pattern"]["panels"][key]=d["pattern"]["panels"].pop("a")
        d["pattern"]["stitches"][0][0]["panel"]=key
        self.source.write_text(json.dumps(d),encoding="utf-8")
        report=pc.check_file(self.source,self.d/'drawing.svg')
        tree=ET.parse(self.d/'drawing.svg')
        self.assertEqual(len(tree.findall('.//{*}script')),0)
        self.assertEqual(report["sha256"],hashlib.sha256(self.source.read_bytes()).hexdigest())
        pc.check_file(self.source,self.d/'interactive.html')
        output=(self.d/'interactive.html').read_text()
        self.assertEqual(output.count('<script>'),1)
        self.assertIn("data-seam=",output)
        self.assertEqual(report,json.loads((self.d/'interactive.json').read_text()))

    def test_16_preserve_source_and_both_destinations(self):
        old=self.source.read_bytes()
        with self.assertRaises(FileExistsError):
            pc.check_file(self.source,self.d/"input.svg")
        self.assertEqual(old,self.source.read_bytes())
        self.assertFalse((self.d/"input.svg").exists())
        pc.check_file(self.source,self.d/"v.svg",self.d/"report.json")
        with self.assertRaises(FileExistsError):
            pc.check_file(self.source,self.d/"v.svg",self.d/"absent.json")
        self.assertFalse((self.d/'absent.json').exists())

    def test_17_broken_json_or_unsupported_root(self):
        for bad in ['{"pattern":1,"pattern":2}','null','NaN','{"pattern":{"panels":{}}}','{']:
            self.source.write_text(bad)
            with self.assertRaises(ValueError):
                pc.check_file(self.source,self.d/'bad.html')
            self.assertFalse((self.d/'bad.html').exists())

    def test_18_exit_codes_and_fail_report(self):
        def call(stem):
            return subprocess.run([sys.executable,str(BASE/'scripts/pattern_check.py'),str(self.source),
                '--out',str(self.d/(stem+'.html'))],capture_output=True,text=True)
        self.assertEqual(call('pass').returncode,0)
        d=sheet()
        d["pattern"]["stitches"].append(pair())
        self.source.write_text(json.dumps(d))
        self.assertEqual(call('fail').returncode,1)
        self.assertEqual(json.loads((self.d/'fail.json').read_text())["status"],"fail")
        self.assertEqual(call('pass').returncode,2)


if __name__=="__main__":
    unittest.main()
