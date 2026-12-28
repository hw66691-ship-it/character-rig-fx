"""Unit and deterministic tree-property tests for the offline FK map inspector."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import random
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("offline_map_check", ROOT / "scripts" / "map_check.py")
mc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mc)


def inventory(label, names, parents):
    bones = [
        dict(name=n, parent=parents[n], deform=parents[n] is not None, constraints=[],
             connected=False, rotation_mode="QUATERNION", use_inherit_rotation=True, use_local_location=True)
        for n in names
    ]
    rig = dict(name=label, bones=bones, roots=[n for n in names if parents[n] is None],
               editable=True, parent=None, identity_basis=True, pose_position="POSE",
               has_drivers=False, use_tweak_mode=False, constraints=[])
    return dict(schema="character-scan/1", armatures=[rig], actions=[{"name": "Walk"}])


class OfflineMapCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.reset()
        self.count = 0

    def reset(self):
        self.S = inventory("S", ["root", "arm", "hand"], {"root": None, "arm": "root", "hand": "arm"})
        self.T = inventory("T", ["base", "wing", "tip"], {"base": None, "wing": "base", "tip": "wing"})
        self.M = {"base": "root", "wing": "arm", "tip": "hand"}

    def run_check(self, *extra, mode=("--root", "root"), direction="target-to-source", raw=None):
        self.count += 1
        report = self.p / f"r{self.count}.json"
        draft = self.p / f"d{self.count}.json"
        inputs = []
        args = []
        for flag, data in (("source", self.S), ("target", self.T), ("map", self.M)):
            path = self.p / (flag + ".json")
            path.write_text(raw if raw is not None and flag == "map" else json.dumps(data), encoding="utf-8")
            inputs.append((path, path.read_bytes()))
            args.extend(["--" + flag, str(path)])
        args.extend(["--direction", direction, "--action", "Walk", *mode,
                     "--report", str(report), "--draft", str(draft), *extra])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = mc.main(args)
        for path, original in inputs:
            self.assertEqual(path.read_bytes(), original)
        self.report = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
        self.draft = json.loads(draft.read_text(encoding="utf-8")) if draft.exists() else None
        self.codes = {e["code"] for e in self.report.get("errors", [])}
        if self.report:
            self.assertEqual(self.report["ok"],self.report["pass"])
            self.assertEqual(self.report["ok"],rc==0)
        if rc:
            self.assertIsNone(self.draft)
        return rc

    def test_explicit_inverse_and_motion(self):
        self.assertEqual(self.run_check("--translate", "arm", "--translation-scale", "1.25"), 0)
        self.assertEqual(self.draft, dict(schema="retarget-map/1", source_armature="S",
            target_armature="T", root="root", action="Walk", output_action="Walk_Retarget",
            translate=["arm"], translation_scale=1.25, bones={"root": "base", "arm": "wing", "hand": "tip"}))
        self.assertEqual(self.run_check(mode=("--in-place",)), 0)
        self.assertIsNone(self.draft["root"])
        self.assertEqual(self.run_check("--translate", "root", mode=("--in-place",)), 1)
        self.assertIn("IN_PLACE_ROOT", self.codes)

    def test_el_wrapped_and_duplicate_inputs(self):
        raw = "@@JSON@@" + json.dumps(dict(ok=True, map=self.M, hips=None, unmapped_key_parts=[]))
        self.assertEqual(self.run_check(raw=raw), 0)
        self.assertIn("NO_HIPS", [w["code"] for w in self.report["warnings"]])
        self.assertEqual(self.run_check(raw='{"base":"root","base":"arm"}'), 2)
        self.M["tip"] = "arm"
        self.assertEqual(self.run_check(), 1)
        self.assertIn("DUPLICATE_SOURCE", self.codes)

    def test_no_automatic_direction_guess(self):
        self.M = {s:t for t,s in self.M.items()}
        self.assertEqual(self.run_check(), 1)
        self.assertIn("DIRECTION", self.codes)
        self.M = {"schema": "retarget-map/1", "bones": self.M}
        self.assertEqual(self.run_check(), 2)
        with self.assertRaises(SystemExit):
            self.run_check(direction="source-to-target")

    def test_select_unique_armature(self):
        self.S["armatures"] += self.T["armatures"]
        self.assertEqual(self.run_check(), 2)
        self.assertEqual(self.run_check("--source-armature", "S"), 0)

    def test_full_count_deceptive_control_rig(self):
        # 36 out of 36 pairs is not evidence of an FK-compatible skeleton.
        t = ["t"+str(i) for i in range(36)]
        s = ["root"] + ["s"+str(i) for i in range(1,36)]
        s[1] = "ORG-spine.001"
        self.S = inventory("source", s, {n:s[i-1] if i else None for i,n in enumerate(s)})
        self.T = inventory("target", t, {n:t[i-1] if i else None for i,n in enumerate(t)})
        self.S["armatures"][0]["bones"][1].update(deform=False, parent=None)
        self.T["armatures"][0]["bones"][17]["constraints"] = ["COPY_TRANSFORMS"]
        self.M = dict(zip(t,s))
        self.assertEqual(self.run_check(), 1)
        self.assertEqual(self.report["pairs"], 36)
        self.assertTrue({"CONTROL","ROOT_PAIR","CONSTRAINT","ROOT_COUNT"} <= self.codes)

    def test_optional_legacy_fields_warn(self):
        arm = self.S["armatures"][0]
        del arm["editable"]
        del arm["bones"][1]["connected"]
        self.assertEqual(self.run_check(), 0)
        self.assertEqual({"ARM_FIELDS","BONE_FIELDS"}, {w["code"] for w in self.report["warnings"]})

    def test_state_constraints_actions_and_outputs(self):
        for field, value in (("parent","RigParent"), ("constraints",["COPY_TRANSFORMS"]),
                             ("has_drivers",True), ("pose_position","REST"), ("identity_basis",False),
                             ("editable",False), ("use_tweak_mode",True)):
            with self.subTest(field=field):
                self.reset()
                self.S["armatures"][0][field] = value
                self.assertEqual(self.run_check(), 1)
                self.assertIn("ARM_STATE", self.codes)
        self.reset()
        self.S["actions"] = []
        self.T["actions"].append(dict(name="Walk_Retarget"))
        self.T["armatures"][0]["tracks"] = [dict(name="Walk_Retarget")]
        self.assertEqual(self.run_check(), 1)
        self.assertTrue({"MISSING_ACTION","ACTION_COLLISION","TRACK_COLLISION"} <= self.codes)
        self.reset()
        self.T["armatures"][0]["bones"][1].update(connected=True, rotation_mode="AXIS_ANGLE", use_local_location=False)
        self.assertEqual(self.run_check("--translate","arm"), 1)
        self.assertTrue({"CONNECTED_TRANSLATION","ROTATION_MODE","NONSTANDARD_FK"} <= self.codes)
        self.assertEqual(self.run_check("--translation-scale","nan"), 2)

    def test_dropped_branch_never_hides_chain_break(self):
        del self.M["tip"]
        self.assertEqual(self.run_check(), 1)
        self.assertEqual(self.run_check("--allow-partial"), 0)
        self.M["tip"] = "hand"
        del self.M["wing"]
        self.assertEqual(self.run_check("--allow-partial"), 1)
        self.assertIn("PARENT_MISMATCH", self.codes)

    def test_root_and_cycle(self):
        self.assertEqual(self.run_check(mode=("--root","arm")), 1)
        self.assertIn("ROOT_SELECTION", self.codes)
        self.S["armatures"][0]["bones"][1]["parent"] = "hand"
        self.assertEqual(self.run_check(), 1)
        self.assertIn("PARENT_CYCLE", self.codes)
        self.T["armatures"][0]["bones"][1]["parent"] = "not.a.bone"
        self.assertEqual(self.run_check(), 1)
        self.assertIn("DANGLING_PARENT", self.codes)

    def test_no_overwrite(self):
        p = self.p / "reserved.json"
        p.write_bytes(b"keep")
        self.assertEqual(self.run_check("--draft", str(p)), 2)
        self.assertEqual(p.read_bytes(), b"keep")
        self.assertEqual(self.run_check("--report", str(self.p / "map.json")), 2)
        fail = self.p / "same.json"
        self.assertEqual(self.run_check("--report", str(fail), "--draft", str(fail)), 2)
        self.assertFalse(fail.exists())

    def test_randomized_parent_chain_and_reordering(self):
        rng = random.Random(241228)
        for _ in range(40):
            count = rng.randint(3, 45)
            parent = [None]+[rng.randrange(i) for i in range(1,count)]
            s = ["root"] + ["s"+str(i) for i in range(1,count)]
            t = ["base"] + ["t"+str(i) for i in range(1,count)]
            self.S = inventory("S", s, {n:s[parent[i]] if i else None for i,n in enumerate(s)})
            self.T = inventory("T", t, {n:t[parent[i]] if i else None for i,n in enumerate(t)})
            self.M = dict(zip(t,s))
            rng.shuffle(self.S["armatures"][0]["bones"])
            self.assertEqual(self.run_check(), 0)
            self.assertEqual(self.draft["bones"], dict(zip(s,t)))
            self.T["armatures"][0]["bones"][-1]["parent"] = t[0 if parent[-1]!=0 else 1]
            self.assertEqual(self.run_check(), 1)
            self.assertIn("PARENT_MISMATCH", self.codes)


if __name__ == "__main__":
    unittest.main()
