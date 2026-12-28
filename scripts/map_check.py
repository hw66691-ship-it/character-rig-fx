#!/usr/bin/env python3
"""Offline FK preflight for EL4CTEO target-to-source maps. No Blender import."""
import argparse
import json
import math
import os
import re
import sys
from pathlib import Path


class Invalid(ValueError):
    """Malformed inventory, map, command line or output location."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def name(value, field):
    require(isinstance(value, str) and value.strip() and "\0" not in value, f"{field} 需要非空名称")
    return value


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"JSON 键重复 {key!r}")
        result[key] = value
    return result


def reject_number(value):
    raise Invalid(f"非有限数值 {value}")


def load(path):
    require(path.is_file(), f"输入不是普通文件 {path.name}")
    text = path.read_text(encoding="utf-8-sig").strip()
    if text.startswith("@@JSON@@"):
        text = text[len("@@JSON@@"):]
    value = json.loads(text, object_pairs_hook=unique, parse_constant=reject_number)
    require(isinstance(value, dict), f"{path.name} 的根节点必须为 JSON 对象")
    return value


def array(value, field):
    require(isinstance(value, list), f"{field} 应为数组")
    return value


def string_list(value, field):
    return [name(v, field) for v in array(value, field)]


def el_map(doc):
    require(doc.get("schema") != "retarget-map/1", "已是源骨→目标骨格式，请勿二次转换")
    if isinstance(doc.get("map"), dict):
        require(doc.get("ok", True) is True and doc.get("pass", True) is True, "上游映射未成功")
        require(not set(doc).difference({"map", "ok", "pass", "hips", "unmapped_key_parts"}),
                "EL 映射包装对象含无法识别的字段")
        pairs = doc["map"]
    else:
        pairs = doc
    require(pairs, "候选映射为空")
    return {name(t, "目标骨"): name(s, "源骨") for t, s in pairs.items()}


def choose_arm(scan, choice, side):
    require(scan.get("schema") == "character-scan/1", f"{side} 需要 character-scan/1")
    arms = array(scan.get("armatures"), f"{side}.armatures")
    require(all(isinstance(a, dict) for a in arms), f"{side} 骨架记录格式错误")
    names = [name(arm.get("name"), f"{side}.name") for arm in arms]
    require(len(set(names)) == len(names), f"{side} 骨架名称重复")
    selected = [a for a in arms if choice is None or choice == a["name"]]
    require(len(selected) == 1, f"{side} 请指定唯一骨架，当前有 {names}")
    return selected[0]


def check(a):
    src, dst, candidate = load(a.source), load(a.target), load(a.map)
    pairs = el_map(candidate)
    source = choose_arm(src, a.source_armature, "source")
    target = choose_arm(dst, a.target_armature, "target")
    issues, warnings = [], []
    result = dict(schema="map-check/1", direction=a.direction,
                  draft_direction="source-to-target", pairs=len(pairs),
                  source_armature=source["name"], target_armature=target["name"],
                  errors=issues, warnings=warnings, draft_written=False)

    def item(code, side, detail, bone=None, warning=False):
        row = dict(code=code, side=side, detail=detail)
        if bone is not None:
            row["bone"] = bone
        (warnings if warning else issues).append(row)

    def read_bones(arm, side):
        rows = array(arm.get("bones"), f"{side}.bones")
        require(rows, f"{side} 骨架无骨骼")
        bones = {}
        for b in rows:
            require(isinstance(b, dict), f"{side} 骨骼记录格式错误")
            n = name(b.get("name"), f"{side}.bone")
            require(n not in bones, f"{side} 骨名重复 {n}")
            require("parent" in b and type(b.get("deform")) is bool, f"{side} {n} 缺 parent 或 deform")
            if b["parent"] is not None:
                name(b["parent"], f"{side}.{n}.parent")
            string_list(b.get("constraints"), f"{side}.{n}.constraints")
            bones[n] = b
        roots = {n for n, b in bones.items() if b["parent"] is None}
        if "roots" in arm:
            declared = string_list(arm["roots"], f"{side}.roots")
            if len(declared) != len(roots) or set(declared) != roots:
                item("ROOT_LIST", side, "清单的 roots 与实际父子关系不一致")
        if len(roots) != 1:
            item("ROOT_COUNT", side, f"需要单根 FK 骨架，实际 {len(roots)} 个顶层骨")
        for n, b in bones.items():
            if b["parent"] is not None and b["parent"] not in bones:
                item("DANGLING_PARENT", side, f"父骨不存在 {b['parent']}", n)
        done = set()
        for n in bones:
            path = set()
            cur = n
            while cur in bones and cur not in done:
                if cur in path:
                    item("PARENT_CYCLE", side, "骨骼父链成环", cur)
                    break
                path.add(cur)
                cur = bones[cur]["parent"]
            done.update(path)
        props = {"parent": None, "constraints": [], "identity_basis": True,
                 "editable": True, "pose_position": "POSE", "has_drivers": False,
                 "use_tweak_mode": False}
        missing = sorted(set(props) - arm.keys())
        if missing:
            item("ARM_FIELDS", side, "旧清单未核实 " + ", ".join(missing), warning=True)
        for prop, expected in props.items():
            if prop not in arm:
                continue
            value = arm[prop]
            if type(expected) is bool:
                require(type(value) is bool, f"{side}.{prop} 应为布尔量")
            if value != expected:
                item("ARM_STATE", side, f"{prop} 不满足简单 FK 骨架前提")
        return bones

    S, T = read_bones(source, "source"), read_bones(target, "target")
    source_names, target_names = set(pairs.values()), set(pairs)
    unknown_src = sorted(source_names - S.keys())
    unknown_dst = sorted(target_names - T.keys())
    if unknown_src or unknown_dst:
        if target_names <= S.keys() and source_names <= T.keys():
            item("DIRECTION", "map", "键值似乎颠倒，须确认输入为目标骨→源骨，不自动猜测")
        for side, missing in (("source", unknown_src), ("target", unknown_dst)):
            for n in missing:
                item("UNKNOWN_BONE", side, "映射引用不存在的骨骼", n)

    seen = {}
    for t, s in pairs.items():
        if s in seen:
            item("DUPLICATE_SOURCE", "source", f"同一源骨被 {seen[s]} 和 {t} 重复使用", s)
        else:
            seen[s] = t

    translate = [name(x, "translate") for x in a.translate]
    require(len(set(translate)) == len(translate), "translate 含重复源骨")
    moving = set(translate)
    if a.root is not None:
        name(a.root, "root")
        require(a.root not in moving, "root 已包含位移，无需再次指定 translate")
        moving.add(a.root)
        if a.root not in S or S[a.root]["parent"] is not None:
            item("ROOT_SELECTION", "source", "指定的 root 不是源骨架的顶层骨", a.root)
    for n in sorted(moving - source_names):
        item("MOTION_UNMAPPED", "source", "位移骨未在候选映射中", n)
    for side, bones, selected in (("source", S, source_names), ("target", T, target_names)):
        missing_props = set()
        for n, b in bones.items():
            root = b["parent"] is None
            if n not in selected:
                if root:
                    item("ROOT_UNMAPPED", side, "根骨必须映射，即使原地播放也要保留父链", n)
                elif b["deform"]:
                    item("UNMAPPED_DEFORM", side, "变形骨未覆盖", n, a.allow_partial)
                continue
            if not root and not b["deform"] or re.match(r"^(?:ORG|MCH|WGT|CTRL|CONTROL)(?:[._-]|$)", n, re.I):
                item("CONTROL", side, "映射引用控制、机构或非变形辅助骨，请先建立干净 FK 副本", n)
            if b["constraints"]:
                item("CONSTRAINT", side, "存在约束 " + ", ".join(b["constraints"]), n)
            for field in ("use_inherit_rotation", "use_local_location", "connected", "rotation_mode"):
                if field not in b:
                    missing_props.add(field)
                elif field == "rotation_mode":
                    require(isinstance(b[field], str), f"{side}.{n} 的旋转模式无效")
                    if side == "target" and b[field] not in {"QUATERNION", "XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX"}:
                        item("ROTATION_MODE", side, "目标骨需四元数或欧拉角", n)
                else:
                    require(type(b[field]) is bool, f"{side}.{n}.{field} 应为布尔量")
                    if field != "connected" and not b[field]:
                        item("NONSTANDARD_FK", side, f"{field} 为假", n)
        if missing_props:
            item("BONE_FIELDS", side, "旧清单中部分骨未核实 " + ", ".join(sorted(missing_props)), warning=True)

    for t, s in pairs.items():
        if t not in T or s not in S:
            continue
        ps, pt = S[s]["parent"], T[t]["parent"]
        if (ps is None) != (pt is None):
            item("ROOT_PAIR", "map", f"{s} 和 {t} 的根层级不同", t)
        elif ps is not None and (pt not in pairs or pairs.get(pt) != ps):
            item("PARENT_MISMATCH", "map", f"要求直接父骨 {pt} → {ps}，不能跳过辅助骨或扭转骨", t)
        if s in moving and T[t].get("connected"):
            item("CONNECTED_TRANSLATION", "target", "连接父尾的骨不可接收非零平移", t)
        if a.in_place and ps is None and s in moving:
            item("IN_PLACE_ROOT", "source", "原地模式不能通过 translate 加回根位移", s)
    if isinstance(candidate.get("map"), dict):
        unmapped = string_list(candidate.get("unmapped_key_parts", []), "unmapped_key_parts")
        if unmapped:
            item("EL_UNMAPPED", "map", "EL 报告缺少关键部位 " + ", ".join(unmapped), warning=a.allow_partial)
        if not candidate.get("hips"):
            item("NO_HIPS", "map", "未识别 hips，需单独验证根位移与骨盆位移", warning=True)
    require(math.isfinite(a.translation_scale) and a.translation_scale > 0, "translation-scale 应为有限正数")
    action = name(a.action, "action")
    output_action = name(a.output_action if a.output_action is not None else action + "_Retarget", "output_action")
    for scan, side, key in ((src, "source", action), (dst, "target", output_action)):
        if "actions" not in scan:
            item("ACTIONS_UNVERIFIED", side, "清单不含动作列表，需要人工确认动作和槽", warning=True)
            continue
        actions = array(scan["actions"], f"{side}.actions")
        require(all(isinstance(x, dict) for x in actions), f"{side}.actions 格式错误")
        names = {name(x.get("name"), "action.name") for x in actions}
        if side == "source" and key not in names:
            item("MISSING_ACTION", side, f"未找到动作 {key}")
        if side == "target" and key in names:
            item("ACTION_COLLISION", side, f"已有同名目标动作 {key}")
    if any(isinstance(t, dict) and t.get("name") == output_action for t in array(target.get("tracks", []), "target.tracks")):
        item("TRACK_COLLISION", "target", f"已有同名目标轨道 {output_action}")
    if src.get("meters_per_unit") != dst.get("meters_per_unit"):
        item("UNITS", "map", "请核对两侧单位和位移比例", warning=True)
    result["pass"] = result["ok"] = not issues
    result["source_deform"] = sum(b["deform"] for b in S.values())
    result["target_deform"] = sum(b["deform"] for b in T.values())
    draft = None
    if not issues:
        draft = dict(schema="retarget-map/1", action=action, output_action=output_action,
                     source_armature=source["name"], target_armature=target["name"], root=a.root,
                     translate=translate, translation_scale=a.translation_scale, bones=seen)
    return result, draft


def save(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for field in ("source", "target", "map", "report"):
        p.add_argument("--" + field, type=Path, required=True)
    p.add_argument("--direction", required=True, choices=["target-to-source"])
    p.add_argument("--source-armature")
    p.add_argument("--target-armature")
    p.add_argument("--action", required=True)
    p.add_argument("--output-action")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--root")
    mode.add_argument("--in-place", action="store_true")
    p.add_argument("--translate", action="append", default=[])
    p.add_argument("--translation-scale", type=float, default=1.0)
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument("--draft", type=Path)
    a = p.parse_args(argv)
    try:
        paths = [x for x in (a.report, a.draft) if x is not None]
        require(len({x.resolve() for x in paths}) == len(paths), "报告和草稿不能共用输出路径")
        for x in paths:
            require(x.suffix.lower() == ".json" and x.parent.is_dir(), "输出必须是现有目录下的 .json")
            require(not os.path.lexists(x), f"拒绝覆盖 {x.name}")
        report, draft = check(a)
        if a.draft and draft is not None:
            save(a.draft, draft)
            report["draft_written"] = True
        save(a.report, report)
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
        return 0 if report["pass"] else 1
    except (OSError, ValueError, RecursionError) as exc:
        print("MAP CHECK ERROR", str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
