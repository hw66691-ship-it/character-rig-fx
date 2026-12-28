#!/usr/bin/env python3
"""离线检查单文件 GLB 2.0。0 通过或有提示，1 数据错误，2 无法完整检查。"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile


class Incomplete(Exception):
    """缺少解码器、外部文件或超过本工具资源上限。"""


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def integer(value, field, lower=0):
    check(type(value) is int and value >= lower, f"{field} 应为 ≥{lower} 的整数")
    return value


def get(items, index, field):
    check(type(index) is int and 0 <= index < len(items), f"{field} 索引越界")
    return items[index]


def vector(values, width, field):
    check(isinstance(values, list) and len(values) == width and
          all(type(v) in (int, float) and math.isfinite(v) for v in values),
          f"{field} 应有 {width} 个有限数值")
    return values


def objects(values, field):
    check(isinstance(values, list) and all(isinstance(x, dict) for x in values),
          f"{field} 应为对象数组")
    return values


def finite(s):
    n = float(s)
    check(math.isfinite(n), "JSON 含非有限数值")
    return n


def unique(pairs):
    out = {}
    for k, v in pairs:
        check(k not in out, "JSON 字段重复")
        out[k] = v
    return out


def parse_glb(path):
    size = path.stat()
    check(stat.S_ISREG(size.st_mode), "输入须为普通文件")
    if size.st_size > 256 << 20:
        raise Incomplete("GLB 超出 256 MiB 离线检查上限")
    data = memoryview(path.read_bytes())
    check(len(data) >= 20, "GLB 文件头截断")
    magic, version, length = struct.unpack_from("<4sII", data)
    check(magic == b"glTF" and length == len(data), "GLB 标识或声明长度错误")
    if version != 2:
        raise Incomplete("仅支持 GLB 2")
    offset, doc, binary = 12, None, None
    while offset < length:
        check(offset + 8 <= length, "区块头截断")
        n, kind = struct.unpack_from("<I4s", data, offset)
        end = offset + 8 + n
        check(not n % 4 and end <= length, "区块未对齐或越界")
        payload = data[offset+8:end]
        if offset == 12:
            check(kind == b"JSON", "首块必须为 JSON")
            if n > 16 << 20:
                raise Incomplete("JSON 超出 16 MiB 检查上限")
            doc = json.loads(payload.tobytes().decode("utf-8"), parse_constant=finite,
                             parse_float=finite, object_pairs_hook=unique)
            check(isinstance(doc, dict) and isinstance(doc.get("asset"), dict), "缺少 asset")
            if doc["asset"].get("version") != "2.0":
                raise Incomplete("仅支持 glTF 2.0")
        elif kind == b"BIN\0":
            check(binary is None, "BIN 区块重复")
            binary = payload
        else:
            check(kind != b"JSON", "JSON 区块重复")
        offset = end
    buffers = objects(doc.get("buffers", []), "buffers")
    if len(buffers) > 1 or any("uri" in b for b in buffers):
        raise Incomplete("仅检查单个内嵌 BIN，不读取 URI 或外部缓冲")
    if not buffers:
        check(binary is None, "BIN 缺少 buffers 声明")
        return doc, memoryview(b"")
    n = integer(buffers[0]["byteLength"], "buffers[0].byteLength", 1)
    check(binary is not None and n <= len(binary) <= n+3 and not any(binary[n:]), "BIN 长度或填充错误")
    return doc, binary[:n]


FORMATS = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
SHAPES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 2, "MAT3": 3, "MAT4": 4}


class Accessor:
    def __init__(self, a, views, i, spend):
        self.tag = t = f"accessors[{i}]"
        self.kind, self.ct = a["type"], a["componentType"]
        check(self.kind in SHAPES and type(self.ct) is int and self.ct in FORMATS, t+" 类型非法")
        self.norm = a.get("normalized", False)
        check(type(self.norm) is bool and (not self.norm or self.ct in range(5120, 5124)), t+" 归一化标记非法")
        self.n = integer(a["count"], t+".count", 1)
        fmt, rows = FORMATS[self.ct], SHAPES[self.kind]
        width, square = struct.calcsize("<"+fmt), self.kind.startswith("MAT")
        cols = rows if square else 1
        self.dim = rows*cols
        pad = (-rows*width) % 4 if square else 0
        # 列首对齐，最后一列末尾允许省略填充。
        self.layout = struct.Struct("<"+(rows*fmt+"x"*pad)*(cols-1)+rows*fmt)
        self.offset = integer(a.get("byteOffset", 0), t+".byteOffset")
        if "sparse" in a:
            raise Incomplete(t+" 使用 sparse，未解码")
        self.data, self.interleaved = None, False
        if "bufferView" in a:
            self.data, start, stride = get(views, a["bufferView"], t+".bufferView")
            self.interleaved = bool(stride)
            self.stride = stride or self.layout.size+pad
            check(not self.offset % width and not (start+self.offset) % (4 if square else width), t+" 未对齐")
            check(self.stride >= self.layout.size and self.offset+(self.n-1)*self.stride+
                  self.layout.size <= len(self.data), t+" 步长过短或超出 bufferView")
        else:
            check(self.offset == 0, t+" 无 bufferView 时不能有偏移")
        spend(self.n*self.dim)
        self.lo = vector(a["min"], self.dim, t+".min") if "min" in a else None
        self.hi = vector(a["max"], self.dim, t+".max") if "max" in a else None
        if self.lo and self.hi:
            check(all(l <= h for l, h in zip(self.lo, self.hi)), t+" 声明边界倒置")
        if self.ct == 5126 and self.data is not None:
            check(all(all(map(math.isfinite, row)) for row in self), t+" 含非有限浮点数")

    def row(self, i):
        return self.layout.unpack_from(self.data, self.offset+i*self.stride) if self.data is not None else (0,)*self.dim

    def __iter__(self):
        return (self.row(i) for i in range(self.n))

    def expect(self, kind, types=(5126,), normalized=False):
        check(self.kind == kind and self.ct in types and self.norm == (normalized and self.ct != 5126),
              self.tag+" 的向量、分量类型或归一化标记不匹配")


def position_bounds(pos, warnings, spend):
    if not (pos.lo and pos.hi):
        warnings.append(pos.tag+" POSITION 缺少包围盒 min/max")
        return
    spend(pos.n*3)
    lo, hi = list(pos.row(0)), list(pos.row(0))
    for row in pos:
        for i, value in enumerate(row):
            if value < lo[i]:
                lo[i] = value
            if value > hi[i]:
                hi[i] = value
    if not all(math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)
               for a, b in zip(lo+hi, pos.lo+pos.hi)):
        warnings.append(pos.tag+" POSITION 声明包围盒与实际顶点不一致")


def image_size(data, mime):
    # 只读文件头。不会解压纹理或根据文件头声明的像素数分配内存。
    if mime == "image/png":
        check(data[:8] == b"\x89PNG\r\n\x1a\n" and data[8:16] == b"\0\0\0\rIHDR" and len(data) >= 33, "PNG 头错误")
        return struct.unpack_from(">II", data, 16)
    if mime != "image/jpeg":
        raise Incomplete("仅估算内嵌 PNG 和 JPEG 的纹理内存")
    check(data[:2] == b"\xff\xd8", "JPEG 头错误")
    pos = 2
    while pos+4 <= len(data) and data[pos] == 255:
        marker = data[pos+1]
        if marker == 255:
            pos += 1
            continue
        size = struct.unpack_from(">H", data, pos+2)[0]
        check(size >= 2 and pos+2+size <= len(data), "JPEG 标记长度错误")
        if 192 <= marker <= 207 and marker not in (196, 200, 204):
            check(size >= 8, "JPEG 帧头截断")
            h, w = struct.unpack_from(">HH", data, pos+5)
            return w, h
        if marker in (218, 217):
            break
        pos += 2+size
    raise ValueError("JPEG 缺少图像尺寸")


def materials(doc, views, stats, spend):
    images, textures, mats = doc["images"], doc["textures"], doc["materials"]
    sizes, rgba = [], 0
    for i, img in enumerate(images):
        if "uri" in img:
            raise Incomplete(f"images[{i}] 使用 URI，不读取外部或内联文本图像")
        buf, _, stride = get(views, img["bufferView"], "image.bufferView")
        check(not stride and "mimeType" in img, "图像步长或 mimeType 错误")
        spend(len(buf) if img["mimeType"] == "image/jpeg" else 1)
        w, h = image_size(buf, img["mimeType"])
        check(w > 0 and h > 0, "纹理尺寸为零")
        sizes.append([w, h])
        rgba += w*h*4
    for tex in textures:
        if "sampler" in tex:
            get(doc["samplers"], tex["sampler"], "texture.sampler")
        if "source" not in tex and tex.get("extensions"):
            raise Incomplete("纹理仅有扩展编码")
        get(images, tex["source"], "texture.source")
    for m in mats:
        glow="KHR_materials_emissive_strength"
        if glow in m.get("extensions",{}):
            ext=m["extensions"][glow]
            check(glow in doc.get("extensionsUsed",[]) and isinstance(ext,dict),
                  "自发光强度扩展未声明或格式不对")
            intensity=ext.get("emissiveStrength",1.)
            check(type(intensity) in (int,float) and math.isfinite(intensity) and intensity>=0,
                  "自发光强度必须是非负有限数")
            check(all(0<=x<=1 for x in vector(m.get("emissiveFactor",[0,0,0]),3,"emissiveFactor")),
                  "自发光分量超界")
        check(m.get("alphaMode", "OPAQUE") in ("OPAQUE", "MASK", "BLEND"), "alphaMode 非法")
        for group in (m, m.get("pbrMetallicRoughness", {})):
            for key in ("baseColorTexture", "metallicRoughnessTexture", "normalTexture", "occlusionTexture", "emissiveTexture"):
                if key in group:
                    get(textures, group[key]["index"], key)
    stats.update(materials=len(mats), textures=len(textures), image_sizes=sizes, rgba8_bytes=rgba)


HELPER = re.compile(r"(^|[^a-z])(ik|fk|ctrl|fx|vfx|tip|end|aux)([^a-z]|$)|"
                    r"helper|socket|attach|weapon|prop_|twist|挂点|插槽|辅助|特效|武器|末端", re.I)


def hierarchy(doc, acc, warnings, stats, spend):
    nodes, skins = doc["nodes"], doc["skins"]
    parents, mesh_nodes, bindings, joints = {}, set(), {}, set()
    for i, node in enumerate(nodes):
        label = f"nodes[{i}]"
        check(isinstance(node.get("name", ""), str), label+" 名称错误")
        check("matrix" not in node or not {"translation", "rotation", "scale"}.intersection(node),
              label+" 同时使用 matrix 与 TRS")
        for attr, width in (("matrix", 16), ("translation", 3), ("rotation", 4), ("scale", 3)):
            if attr in node:
                values = vector(node[attr], width, label+"."+attr)
                if attr == "rotation":
                    check(abs(math.hypot(*values)-1) <= .001, label+" 旋转四元数未归一")
        check(isinstance(node.get("children", []), list), label+" children 应为数组")
        for child in node.get("children", []):
            get(nodes, child, label+".children")
            check(child not in parents, label+" 重复子节点或多父节点")
            parents[child] = i
        if "mesh" in node:
            get(doc["meshes"], node["mesh"], label+".mesh")
            mesh_nodes.add(i)
        if "skin" in node:
            check("mesh" in node, label+" 有 skin 但无 mesh")
            get(skins, node["skin"], label+".skin")
            bindings.setdefault(node["mesh"], set()).add(node["skin"])
    roots = set(range(len(nodes)))-parents.keys()
    def descend(stack):
        seen = set()
        while stack:
            i = stack.pop()
            if i not in seen:
                seen.add(i)
                stack.extend(nodes[i].get("children", []))
        return seen
    check(len(descend(list(roots))) == len(nodes), "节点层级存在环")
    for scene in doc["scenes"]:
        seen = set()
        check(isinstance(scene.get("nodes", []), list), "场景根节点应为数组")
        for i in scene.get("nodes", []):
            get(nodes, i, "scene.nodes")
            check(i in roots and i not in seen, "场景中有非根或重复节点")
            seen.add(i)
    if "scene" in doc:
        scene = get(doc["scenes"], doc["scene"], "scene")
        mesh_nodes &= descend(list(scene.get("nodes", [])))
    check(mesh_nodes, "无可见场景网格节点")
    for i, skin in enumerate(skins):
        tag, ids = f"skins[{i}]", skin["joints"]
        check(isinstance(ids, list) and ids, tag+" 缺少 joints")
        for j in ids:
            get(nodes, j, tag+".joints")
        check(len(set(ids)) == len(ids), tag+" 关节重复")
        joints.update(ids)
        if "skeleton" in skin:
            root = skin["skeleton"]
            get(nodes, root, tag+".skeleton")
            # 已确认的父链只遍历一次。
            linked = {root}
            for j in ids:
                while j not in linked:
                    spend(1)
                    check(j in parents, tag+" skeleton 不是所有关节的祖先")
                    linked.add(j)
                    j = parents[j]
        if "inverseBindMatrices" in skin:
            m = get(acc, skin["inverseBindMatrices"], tag+".inverseBindMatrices")
            m.expect("MAT4")
            check(m.n >= len(ids), tag+" 逆绑定矩阵数量不足")
            for j in range(len(ids)):
                v = m.row(j)
                check(math.dist(v[3::4], (0, 0, 0, 1)) < 1e-4, tag+" 逆绑定矩阵末行错误")
                det = (v[0]*(v[5]*v[10]-v[9]*v[6])-v[4]*(v[1]*v[10]-v[9]*v[2])+
                       v[8]*(v[1]*v[6]-v[5]*v[2]))
                check(det != 0, tag+" 逆绑定矩阵奇异")
        else:
            warnings.append(tag+" 未提供逆绑定矩阵，将按单位矩阵解释")
    live_skins = {nodes[i]["skin"] for i in mesh_nodes if "skin" in nodes[i]}
    stats.update(nodes=len(nodes), skins=len(skins), bound_skins=len(live_skins), joints=len(joints))
    return bindings, joints, parents, mesh_nodes, live_skins


def weights(pairs, count, limit, skin_ids, skins, used, stats, tag, spend):
    check(pairs, tag+" 已绑定骨架但无权重")
    spend(count*len(pairs)*8)
    max_joint = min((len(skins[i]["joints"]) for i in skin_ids), default=65536)
    positive = set()
    tolerance = 1e-4 if any(w.ct == 5126 for _, w in pairs) else 1e-8
    for v in range(count):
        row, total = set(), 0.0
        for joints, weights in pairs:
            scale = {5121: 255, 5123: 65535, 5126: 1}[weights.ct]
            for j, raw in zip(joints.row(v), weights.row(v)):
                if j >= max_joint:
                    raise ValueError(f"{tag} 顶点 {v} 关节索引 {j} 越界")
                if not raw:
                    continue
                if not 0 < raw <= scale or j in row:
                    raise ValueError(f"{tag} 顶点 {v} 权重越界或有效关节重复")
                row.add(j)
                total += raw/scale
        if not row:
            raise ValueError(f"{tag} 顶点 {v} 零权重")
        if abs(total-1) > tolerance:
            raise ValueError(f"{tag} 顶点 {v} 权重和未归一 ({total:.6g})")
        if len(row) > limit:
            raise ValueError(f"{tag} 顶点 {v} 受 {len(row)} 个关节影响，超出上限 {limit}")
        stats["max_influences"] = max(stats["max_influences"], len(row))
        positive.update(row)
    for sid in skin_ids:
        used.update(skins[sid]["joints"][j] for j in positive)
    if skin_ids:
        stats["skinned_vertices"] += count
    return positive


def geometry(doc, acc, bindings, joints, limit, stats, warnings, spend, evidence=None):
    used, checked = set(), set()
    stats.update(vertices=0, triangles=0, primitives=0, skinned_vertices=0, max_influences=0)
    for i, mesh in enumerate(doc["meshes"]):
        primitives = objects(mesh["primitives"], "primitives")
        check(primitives, "空网格")
        for n, primitive in enumerate(primitives):
            tag = f"meshes[{i}].primitives[{n}]"
            if "KHR_draco_mesh_compression" in primitive.get("extensions", {}):
                raise Incomplete(tag+" 使用 Draco 压缩")
            attrs = {key: get(acc, val, tag+"."+key) for key, val in primitive["attributes"].items()}
            pos = attrs["POSITION"]
            pos.expect("VEC3")
            check(all(a.n == pos.n for a in attrs.values()), tag+" 属性顶点数不一致")
            if pos not in checked:
                position_bounds(pos, warnings, spend)
                checked.add(pos)
            if "material" in primitive:
                get(doc["materials"], primitive["material"], tag+".material")
            for key, attr in attrs.items():
                if key in ("NORMAL", "TANGENT"):
                    attr.expect("VEC3" if key == "NORMAL" else "VEC4")
                elif key.startswith(("TEXCOORD_", "COLOR_")):
                    kind = "VEC2" if key.startswith("TEX") else "VEC3" if attr.dim == 3 else "VEC4"
                    attr.expect(kind, (5121, 5123, 5126), True)
                elif not (key == "POSITION" or key.startswith("_") or re.fullmatch(r"(JOINTS|WEIGHTS)_\d+", key)):
                    warnings.append(tag+" 未识别顶点属性 "+key[:64])
            count = pos.n
            if "indices" in primitive:
                idx = get(acc, primitive["indices"], tag+".indices")
                idx.expect("SCALAR", (5121, 5123, 5125))
                spend(idx.n)
                cap = min(pos.n, (1 << (idx.layout.size*8))-1)
                check(not idx.interleaved and all(k[0] < cap for k in idx), tag+" 索引越界或错误步长")
                count = idx.n
            mode = integer(primitive.get("mode", 4), tag+".mode")
            check(mode <= 6 and count >= (1, 2, 2, 2, 3, 3, 3)[mode] and
                  (mode != 4 or count % 3 == 0) and (mode != 1 or count % 2 == 0), tag+" 图元数量错误")
            stats["vertices"] += pos.n
            stats["primitives"] += 1
            stats["triangles"] += count//3 if mode == 4 else count-2 if mode >= 5 else 0
            targets = objects(primitive.get("targets", []), tag+".targets")
            check(len(targets) == len(primitives[0].get("targets", [])), tag+" 形态键数不一致")
            for target in targets:
                for k, ref in target.items():
                    a = get(acc, ref, tag+".targets")
                    check(k in attrs and a.n == pos.n, tag+" 形态键属性不匹配")
                    if k in ("POSITION", "NORMAL", "TANGENT"):
                        a.expect("VEC3")
            keys = {k for k in attrs if k.startswith(("JOINTS_", "WEIGHTS_"))}
            pairs = []
            if keys or i in bindings:
                for k in range(len(keys)//2):
                    j, w = attrs.get(f"JOINTS_{k}"), attrs.get(f"WEIGHTS_{k}")
                    check(j and w, tag+" JOINTS 与 WEIGHTS 需从 0 连续配对")
                    j.expect("VEC4", (5121, 5123))
                    w.expect("VEC4", (5121, 5123, 5126), True)
                    pairs.append((j, w))
                check(len(keys) == 2*len(pairs), tag+" JOINTS 与 WEIGHTS 不成对")
                if i not in bindings:
                    warnings.append(tag+" 有权重但未绑定骨架")
                positive = weights(pairs, pos.n, limit, bindings.get(i, ()), doc["skins"], used, stats, tag, spend)
                if evidence is not None:
                    evidence["positive"].setdefault(i,set()).update(positive)
    stats["unweighted_joints"] = sorted(joints-used)
    helpers = [{"node": i, "name": node["name"][:96], "joint": i in joints, "weighted": i in used}
               for i, node in enumerate(doc["nodes"]) if HELPER.search(node.get("name", ""))]
    stats.update(helper_candidates=helpers[:128], helper_count=len(helpers))
    return used


def motion(doc, acc, relevant, stats, warnings, spend, evidence=None):
    clips = []
    for i, clip in enumerate(doc["animations"]):
        tag = f"animations[{i}]"
        samplers, channels = objects(clip["samplers"], tag), objects(clip["channels"], tag)
        check(channels, tag+" 无通道")
        degrees, translations = {}, {}
        tracks, changed, begin, end = set(), 0, math.inf, 0.
        for ch in channels:
            target = ch["target"]
            key = target["path"]
            if key == "pointer" or "node" not in target:
                raise Incomplete(tag+" 不是节点动画")
            node = get(doc["nodes"], target["node"], tag+".node")
            pair = (target["node"], key)
            check(key in ("translation", "rotation", "scale", "weights") and pair not in tracks, tag+" 重复或非法通道")
            check("matrix" not in node, tag+" 动画节点不能使用 matrix")
            tracks.add(pair)
            sampler = get(samplers, ch["sampler"], tag+".sampler")
            interp = sampler.get("interpolation", "LINEAR")
            check(interp in ("STEP", "LINEAR", "CUBICSPLINE"), tag+" 插值类型错误")
            cubic = interp == "CUBICSPLINE"
            time = get(acc, sampler["input"], tag+".input")
            out = get(acc, sampler["output"], tag+".output")
            time.expect("SCALAR")
            spend(time.n + out.n*out.dim)
            width = 1
            if key == "weights":
                mesh = get(doc["meshes"], node["mesh"], tag+".mesh")
                width = len(mesh["primitives"][0].get("targets", []))
            kind = "SCALAR" if key == "weights" else "VEC4" if key == "rotation" else "VEC3"
            norm = key in ("weights", "rotation")
            out.expect(kind, (5120, 5121, 5122, 5123, 5126) if norm else (5126,), norm)
            check(out.n == time.n*width*(3 if cubic else 1) and (not cubic or time.n >= 2),
                  tag+" 动画帧数不匹配")
            last, varies = -1, False
            for j, (t,) in enumerate(time):
                check(t >= 0 and t > last, tag+" 时间须非负且严格递增")
                last = t
                begin, end = min(begin, t), max(end, t)
                base = j*width*(3 if cubic else 1)
                for k in range(width):
                    f = base+k+(width if cubic else 0)
                    a, b = out.row(k+(width if cubic else 0)), out.row(f)
                    if key == "rotation":
                        scale = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535, 5126: 1}[out.ct]
                        check(abs(math.hypot(*b)/scale-1) < (.015 if scale <= 255 else .001), tag+" 非单位旋转")
                        varies |= a != b and a != tuple(-x for x in b)
                        if evidence is not None:
                            cosine = abs(sum(x*y for x,y in zip(a,b)))/(math.hypot(*a)*math.hypot(*b))
                            angle = math.degrees(2*math.acos(min(1.,cosine)))
                            idx = target["node"]
                            degrees[idx] = max(degrees.get(idx,0.),angle)
                    else:
                        varies |= a != b
                        if evidence is not None and key=="translation":
                            idx=target["node"]
                            translations[idx]=max(translations.get(idx,0.), math.dist(a,b))
                    if cubic:
                        varies |= (j > 0 and any(out.row(f-width))) or (j+1 < time.n and any(out.row(f+width)))
            changed += int(varies and target["node"] in relevant)
        if evidence is not None:
            evidence["clips"].append((clip.get("name",""),end-begin,degrees))
            evidence["moves"].append(translations)
        if not changed:
            warnings.append(tag+" 无能驱动模型的变化轨道")
        clips.append({"name": str(clip.get("name", ""))[:96], "duration_s": end-begin,
                      "channels": len(channels), "moving_channels": changed})
    stats["animations"] = clips


def audit(path, require_skin=False, require_motion=False, max_influences=4, evidence=None):
    stats, errors, warnings, unsupported = {}, [], [], []
    budget = 60_000_000
    def spend(n):
        nonlocal budget
        budget -= n
        if budget < 0:
            raise Incomplete("超过扫描预算，未检查完")
    try:
        d, binary = parse_glb(Path(path))
        integer(max_influences, "max-influences", 1)
        for k in ("nodes", "meshes", "skins", "scenes", "animations", "accessors", "bufferViews",
                  "images", "textures", "samplers", "materials"):
            d[k] = objects(d.get(k, []), k)
        if d.get("extensionsRequired"):
            raise Incomplete("未验证必需扩展 "+str(d["extensionsRequired"])[:256])
        optional=set(d.get("extensionsUsed",[]))-{"KHR_materials_emissive_strength"}
        if optional:
            warnings.append("未验证的可选扩展 "+", ".join(sorted(optional))[:240])
        views = []
        for i, v in enumerate(d["bufferViews"]):
            t = f"bufferViews[{i}]"
            if any("meshopt" in k for k in v.get("extensions", {})):
                raise Incomplete(t+" 使用 meshopt 压缩")
            start = integer(v.get("byteOffset", 0), t+".byteOffset")
            end = start+integer(v["byteLength"], t+".byteLength", 1)
            stride = integer(v["byteStride"], t+".byteStride", 4) if "byteStride" in v else 0
            check(integer(v["buffer"], t+".buffer") == 0 and end <= len(binary), t+" 缓冲越界")
            check(stride <= 252 and not stride % 4, t+" 步长非法")
            views.append((binary[start:end], start, stride))
        acc = [Accessor(a, views, i, spend) for i, a in enumerate(d["accessors"])]
        bindings, joints, parents, relevant, live = hierarchy(d, acc, warnings, stats, spend)
        if evidence is not None:
            evidence.clear()
            evidence.update(doc=d, parents=parents, visible=set(relevant), positive={}, clips=[], moves=[])
        used = geometry(d, acc, bindings, joints, max_influences, stats, warnings, spend, evidence)
        for i in live:
            relevant.update(j for j in d["skins"][i]["joints"] if j in used)
        for i in list(relevant):
            while i in parents and parents[i] not in relevant:
                i = parents[i]
                relevant.add(i)
        motion(d, acc, relevant, stats, warnings, spend, evidence)
        materials(d, views, stats, spend)
        if require_skin and not stats["bound_skins"]:
            errors.append("要求可用蒙皮，但场景网格未绑定骨架")
        if require_motion and not any(a["moving_channels"] for a in stats["animations"]):
            errors.append("要求有效动作，但没有驱动模型的变化轨道")
    except Incomplete as exc:
        unsupported.append(str(exc))
    except OSError as exc:
        unsupported.append("无法读取输入文件 "+str(exc.strerror))
    except (KeyError, TypeError, AttributeError, ValueError, IndexError, OverflowError,
            RecursionError, struct.error) as exc:
        errors.append(f"{type(exc).__name__} {str(exc)[:300]}")
    status = "fail" if errors else "incomplete" if unsupported else "warn" if warnings else "pass"
    return dict(tool="audit_glb", status=status, stats=stats, errors=errors, warnings=warnings[:80], unsupported=unsupported)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--require-skin", action="store_true")
    parser.add_argument("--require-motion", action="store_true")
    parser.add_argument("--max-influences", type=int, default=4)
    parser.add_argument("--json", type=Path, metavar="PATH")
    args = parser.parse_args()
    if args.max_influences < 1:
        parser.error("--max-influences 必须为正整数")
    result = audit(args.input, args.require_skin, args.require_motion, args.max_influences)
    text = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)+"\n"
    content = text.encode("utf-8", errors="backslashreplace")
    if args.json:
        dst = args.json
        tmp = None
        try:
            if dst.resolve() == args.input.resolve() or dst.is_symlink() or (dst.exists() and (
                    dst.samefile(args.input) or dst.suffix.lower() != ".json")):
                parser.error("报告路径会覆盖源文件、符号链接或非 JSON 文件")
            if dst.exists() and dst.stat().st_size:
                with dst.open("rb") as previous:
                    if not previous.read(64).startswith(b'{\n  "tool": "audit_glb",'):
                        parser.error("目标已存在且不是本工具的报告")
            with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as f:
                tmp = Path(f.name)
                f.write(content)
            os.replace(tmp, dst)
        except OSError as exc:
            parser.error("无法保存报告 "+str(exc.strerror))
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    sys.stdout.buffer.write(content)
    return {"pass": 0, "warn": 0, "fail": 1, "incomplete": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
