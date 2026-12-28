#!/usr/bin/env python3
"""在 Blender 仅绑骨回转后，按主色图和 UV 三角形核实并补回 Mesh-2-Hair 四图集。"""
import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import zlib

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_glb import Accessor, Incomplete, audit, check, get, image_size, parse_glb


ROLES = ("colorAlphaTexture", "alphaTexture", "flowTexture", "depthTexture")
ATLAS = "hairCardAtlases"
SAMPLE = {"magFilter": {9728, 9729}, "minFilter": {9728, 9729, 9984, 9985, 9986, 9987},
          "wrapS": {33071, 33648, 10497}, "wrapT": {33071, 33648, 10497}}
DEFAULT_SAMPLER = {"wrapS": 10497, "wrapT": 10497}
F32 = struct.Struct("<f")
POINT = struct.Struct("<2f")


def audited(path):
    result = audit(path)
    check(result["status"] in ("pass", "warn"),
          f"{path.name} 未通过检查 " + " ".join(result["errors"] + result["unsupported"]))
    return result


def checked_image(data, mime):
    """不解码像素，额外排除截断的图像和 PNG 块损坏。"""
    size = image_size(data, mime)
    if mime == "image/png":
        i, seen, end = 8, False, False
        while i + 12 <= len(data):
            n, kind = struct.unpack_from(">I4s", data, i)
            crc = i + 8 + n
            check(crc + 4 <= len(data) and zlib.crc32(data[i+4:crc]) == struct.unpack_from(">I", data, crc)[0],
                  "PNG 区块损坏")
            seen |= kind == b"IDAT" and n > 0
            i = crc + 4
            if kind == b"IEND":
                end = n == 0
                break
        check(seen and end and i == len(data), "PNG 缺少图像数据或结束块")
    else:
        check(mime == "image/jpeg" and data[-2:] == b"\xff\xd9", "JPEG 截断或编码不支持")
        i = 2
        while i + 4 <= len(data):
            check(data[i] == 255, "JPEG 帧标记错误")
            marker = data[i+1]
            if marker == 255:
                i += 1
                continue
            n, = struct.unpack_from(">H", data, i+2)
            i += 2+n
            check(n >= 2 and i < len(data)-2, "JPEG 区段越界")
            if marker == 218:
                check(n >= 8, "JPEG 扫描头截断")
                break
        else:
            raise ValueError("JPEG 缺少扫描数据")
    return size


class Glb:
    def __init__(self, path):
        self.audit = audited(path)
        self.doc, self.binary = parse_glb(path)
        d = self.doc
        check(d.get("images") and d.get("textures") and d.get("materials"), "缺少内嵌图像、纹理或材质")
        # parse_glb 容许附加块，改写时不可静默丢弃它们。
        with path.open("rb") as f:
            f.seek(12)
            size, = struct.unpack("<I", f.read(4))
            f.seek(20 + size)
            count, kind = struct.unpack("<I4s", f.read(8))
            check(kind == b"BIN\0" and f.tell() + count == path.stat().st_size, "GLB 含额外区块")
        check(not d.get("extensionsRequired") and
              all(e.startswith("KHR_materials_") or e == "KHR_lights_punctual"
                  for e in d.get("extensionsUsed", [])), "只处理标准未压缩 GLB 与可选材质、灯光扩展")
        self.views = []
        for v in d["bufferViews"]:
            start = v.get("byteOffset", 0)
            check(not v.get("extensions"), "不处理扩展缓冲视图")
            self.views.append((self.binary[start:start+v["byteLength"]], start, v.get("byteStride", 0)))
        self.images, self.keys = [], []
        for img in d["images"]:
            check(not img.get("extensions"), "不处理扩展图像")
            data = get(self.views, img["bufferView"], "image.bufferView")[0]
            mime = img["mimeType"]
            self.images.append(data)
            self.keys.append((mime, len(data), hashlib.sha256(data).hexdigest()))
        self.samplers = [self.sampler_key(s) for s in d.get("samplers", [])]
        self.textures = [self.texture_key(t) for t in d["textures"]]

    @staticmethod
    def sampler_key(s):
        check(not s.get("extensions"), "不处理扩展采样器")
        for k, values in SAMPLE.items():
            if k in s:
                check(type(s[k]) is int and s[k] in values, "采样参数非法 " + k)
        return tuple(s.get(k, DEFAULT_SAMPLER.get(k)) for k in SAMPLE)

    def texture_key(self, tex):
        check(not tex.get("extensions"), "不处理扩展纹理")
        sampler = get(self.samplers, tex["sampler"], "sampler") if "sampler" in tex else self.sampler_key({})
        return get(self.keys, tex["source"], "image"), sampler

    def select(self, name, color_key=None):
        possible = []
        for i, m in enumerate(self.doc["materials"]):
            base = m.get("pbrMetallicRoughness", {}).get("baseColorTexture", {})
            extras = m.get("extras", {})
            if name is not None:
                match = m.get("name") == name
            elif color_key is None:
                match = isinstance(extras, dict) and ATLAS in extras
            else:
                match = "index" in base and self.textures[base["index"]][0] == color_key
            if match:
                possible.append((i, m, base))
        arg = "--material" if color_key else "--source-material"
        check(len(possible) == 1, f"{arg} 未唯一定位发片材质，需指定唯一名称并核对主色图")
        i, m, base = possible[0]
        check(isinstance(m.get("extras", {}), dict), "材质 extras 须为对象")
        check("index" in base and type(base.get("texCoord", 0)) is int and base.get("texCoord", 0) == 0
              and not base.get("extensions"), "需要使用 TEXCOORD_0 且无变换的主色图")
        self.index, self.mat, self.base = i, m, base
        return self.textures[base["index"]][0]

    def atlas(self):
        idx = self.mat.get("extras", {}).get(ATLAS)
        check(isinstance(idx, dict) and set(idx) == set(ROLES), "hairCardAtlases 必须完整包含四个图集索引")
        sizes = set()
        for key in ROLES:
            tex = get(self.doc["textures"], idx[key], key)
            image = tex["source"]
            sizes.add(checked_image(self.images[image], self.keys[image][0]))
        check(idx[ROLES[0]] == self.base["index"], "主色图和 colorAlphaTexture 索引不一致")
        check(len(set(idx.values())) == 4, "四个图集索引应彼此独立")
        check(len(sizes) == 1, "四张图集尺寸不一致")
        return idx

    def triangles(self):
        """计入重复次数和方向。允许换顶点编号、换面顺序及同向循环移位。"""
        d, cache = self.doc, {}
        def acc(i):
            if i not in cache:
                row = get(d["accessors"], i, "accessor")
                check("bufferView" in row and not row.get("extensions"), "需要普通内嵌 UV 或索引")
                cache[i] = Accessor(row, self.views, i, lambda n: None)
            return cache[i]

        stack = list(d["scenes"][d["scene"]].get("nodes", [])) if "scene" in d else list(range(len(d["nodes"])))
        active, visited = set(), set()
        while stack:
            i = stack.pop()
            if i not in visited:
                visited.add(i)
                node = d["nodes"][i]
                if "mesh" in node:
                    active.add(node["mesh"])
                stack.extend(node.get("children", []))
        count = 0
        for m, mesh in enumerate(d["meshes"]):
            for p in mesh["primitives"]:
                if p.get("material") != self.index:
                    continue
                check(m in active and p.get("mode", 4) == 4 and not p.get("extensions"),
                      "发片须为场景网格的未压缩 TRIANGLES")
                check("TEXCOORD_0" in p["attributes"], "发片缺 TEXCOORD_0")
                uv = acc(p["attributes"]["TEXCOORD_0"])
                div = {5121: 255, 5123: 65535, 5126: 1}[uv.ct]
                indices = acc(p["indices"]) if "indices" in p else None
                n = indices.n if indices else uv.n
                count += n // 3
                check(count <= 500000, "发片三角形超过核对预算 500000")
                ids = (r[0] for r in indices) if indices else iter(range(n))
                for a, b, c in zip(ids, ids, ids):
                    pts = []
                    for i in (a, b, c):
                        u, v = (x / div for x in uv.row(i))
                        check(0 <= u <= 1 and 0 <= v <= 1, "UV 超出单张图集范围")
                        # Blender 导入导出会做两次 V 轴翻转，归一到同一 float32 精度。
                        v = 1 - F32.unpack(F32.pack(1 - v))[0]
                        pts.append(POINT.pack(u or 0.0, v))
                    a0, a1, a2 = map(POINT.unpack, pts)
                    check((a1[0]-a0[0])*(a2[1]-a0[1]) != (a1[1]-a0[1])*(a2[0]-a0[0]), "UV 三角形退化")
                    start = pts.index(min(pts))
                    yield b"".join(pts[start:] + pts[:start])
        check(count > 0, "材质没有实际发片三角形")

def verify_pair(src, dst):
    check(src.keys[src.doc["textures"][src.base["index"]]["source"]] ==
          dst.keys[dst.doc["textures"][dst.base["index"]]["source"]], "两端主色图字节不同，不能确认来自同一发片")
    pending = Counter(src.triangles())
    total = sum(pending.values())
    for tri in dst.triangles():
        check(pending.get(tri, 0) > 0, "UV 三角形不匹配，核对材质、UV 及三角化方向")
        pending[tri] -= 1
    check(not any(pending.values()), "目标缺少原始 UV 三角形")
    return total


def transplant(src, dst, original):
    d, s = dst.doc, src.doc
    parts, length = [dst.binary], len(dst.binary)
    materials = dst.mat.setdefault("extras", {})
    prior = dst.atlas() if ATLAS in materials else None
    links, entries = {}, {}
    before = {k: len(d.get(k, [])) for k in ("samplers", "images", "textures", "bufferViews")}
    for role in ROLES:
        i = original[role]
        key, tex = src.textures[i], s["textures"][i]
        buf = src.images[tex["source"]]
        if prior is not None:
            t = prior[role]
            check(dst.textures[t] == key, "目标已有不同的图集或采样器，拒绝覆盖 " + role)
        elif role == ROLES[0] and key == dst.textures[dst.base["index"]]:
            t = dst.base["index"]
        elif (existing := next((n for n, k in enumerate(dst.textures)
                                if k == key and n not in links.values()), None)) is not None:
            t = existing
        else:
            if key[0] in dst.keys:
                image = dst.keys.index(key[0])
            else:
                pad = (-length) % 4
                parts.extend([b"\0"*pad, buf])
                length += pad
                image = len(dst.keys)
                img = s["images"][tex["source"]]
                d["images"].append({**img, "bufferView": len(d["bufferViews"])})
                d["bufferViews"].append({"buffer": 0, "byteOffset": length, "byteLength": len(buf)})
                length += len(buf)
                dst.images.append(buf)
                dst.keys.append(key[0])
            new_tex = {**tex, "source": image}
            if "sampler" in tex:
                if key[1] not in dst.samplers:
                    d.setdefault("samplers", []).append(s["samplers"][tex["sampler"]])
                    dst.samplers.append(key[1])
                new_tex["sampler"] = dst.samplers.index(key[1])
            t = len(dst.textures)
            d["textures"].append(new_tex)
            dst.textures.append(key)
        actual = d["textures"][t]
        image = actual["source"]
        check(dst.images[image] == buf, "图像内容校验失败 " + role)
        entries[role] = {"texture": t, "image": image, "sampler": actual.get("sampler"),
                         "bytes": len(buf), "sha256": key[0][2], "image_reused": image < before["images"]}
        links[role] = t
    dst.base["index"] = links[ROLES[0]]
    materials[ATLAS] = links
    d["buffers"][0]["byteLength"] = length
    counts = {k: len(d.get(k, [])) - old for k, old in before.items()}
    counts["bin_bytes"] = length - len(dst.binary)
    return parts, entries, counts


def write_glb(stream, doc, parts):
    js = json.dumps(doc, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    js += b" " * ((-len(js)) % 4)
    size = doc["buffers"][0]["byteLength"]
    pad = (-size) % 4
    total = 28 + len(js) + size + pad
    check(len(js) <= 16 << 20 and total <= 256 << 20, "恢复结果超过 GLB 检查上限")
    stream.write(struct.pack("<4sIIII", b"glTF", 2, total, len(js), 0x4e4f534a))
    stream.write(js)
    stream.write(struct.pack("<I4s", size + pad, b"BIN\0"))
    for part in parts:
        stream.write(part)
    stream.write(b"\0" * pad)


def restore(target, source, out, *, material=None, source_material=None, report=None):
    target, source, out = map(Path, (target, source, out))
    report = Path(report) if report is not None else out.with_suffix(".json")
    check(all(p.suffix.lower() == ".glb" for p in (target, source, out)), "目标、源与输出须为 .glb")
    check(report.suffix.lower() == ".json", "报告须为 .json")
    for p in (out, report):
        check(not os.path.lexists(p), "文件已存在，拒绝覆盖 " + str(p))
    check(not target.samefile(source), "请分别提供原始四图文件及回转文件")
    src, dst = Glb(source), Glb(target)
    color = src.select(source_material)
    original = src.atlas()
    dst.select(material, color)
    triangles = verify_pair(src, dst)
    parts, records, added = transplant(src, dst, original)
    with ExitStack() as stack:
        def stage(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            folder = stack.enter_context(tempfile.TemporaryDirectory(prefix=".atlas-", dir=path.parent))
            return Path(folder) / path.name

        model, note = stage(out), stage(report)
        with model.open("xb") as f:
            write_glb(f, dst.doc, parts)
        checked = Glb(model)
        check(checked.doc == dst.doc and checked.binary[:len(dst.binary)] == dst.binary,
              "输出改变了目标数据或二进制前缀")
        checked.select(material, color)
        for role, index in checked.atlas().items():
            check(checked.textures[index] == src.textures[original[role]], "回读图集失败 " + role)
        result = {"tool": "restore_atlas", "status": checked.audit["status"],
                  "source": source.name, "target": target.name, "output": out.name,
                  "source_material": src.mat.get("name"), "material": dst.mat.get("name"),
                  "material_index": dst.index, "uv_triangles": triangles, "atlases": records,
                  "added": added, "output_bytes": model.stat().st_size, "binary_prefix_preserved": True,
                  "before": dst.audit["stats"], "audit": checked.audit}
        note.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        # 同卷硬链接一次性发布，目标若被别的进程抢先创建则永不覆盖。
        os.link(model, out)
        try:
            os.link(note, report)
        except OSError:
            if out.exists() and not out.is_symlink() and out.samefile(model):
                out.unlink()
            raise
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", type=Path, help="Blender 回转的 GLB，保留其骨架、动作与材质")
    ap.add_argument("--source", required=True, type=Path, help="原始四图集 GLB")
    ap.add_argument("--out", required=True, type=Path, help="新建的 .glb，不能覆盖")
    ap.add_argument("--material", metavar="NAME", help="目标发片材质的唯一名称")
    ap.add_argument("--source-material", metavar="NAME", help="原始发片材质的唯一名称")
    ap.add_argument("--report", type=Path, help="新建 JSON，默认与 --out 同名")
    args = ap.parse_args(argv)
    try:
        data = restore(**vars(args))
    except (Incomplete, OSError, ValueError, TypeError, AttributeError, KeyError,
            IndexError, OverflowError, RecursionError, struct.error) as exc:
        print("图集恢复失败，" + str(exc)[:400], file=sys.stderr)
        return 1
    print(json.dumps(data, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
