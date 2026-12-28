#!/usr/bin/env python3
"""Offline GarmentCode specification checker, Python 3.9+. No simulation, no add-on."""
import argparse
import cmath
import hashlib
import html
import json
import math
import os
from pathlib import Path
import sys
import textwrap
import unicodedata

SCHEMA = "garment-pattern-check/1"
MAX_BYTES = 8 * 1024 * 1024
EPS = 1e-9


def number(x):
    return type(x) in (int, float) and -1e9 <= x <= 1e9


def vector(v, n):
    return isinstance(v, list) and len(v) == n and all(number(x) for x in v)


def index(i, n):
    return type(i) is int and 0 <= i < n


def cross(a, b):
    return a.real * b.imag - a.imag * b.real


def bezier_length(pts):
    """de Casteljau bisection. Chord and control polygon bound the true length."""
    stack = [(pts, max(0.0005, abs(pts[-1] - pts[0]) * 1e-5), 0)]
    lower = upper = 0.0
    while stack:
        p, tol, depth = stack.pop()
        chord = abs(p[-1] - p[0])
        polygon = sum(abs(a - b) for a, b in zip(p, p[1:]))
        if polygon - chord <= 2 * tol:
            lower += chord
            upper += polygon
            continue
        if depth >= 16:
            raise ValueError("贝塞尔曲线未达到弧长精度，请核对控制点")
        left, right = [p[0]], [p[-1]]
        while len(p) > 1:
            p = [(a + b) * 0.5 for a, b in zip(p, p[1:])]
            left.append(p[0])
            right.append(p[-1])
        stack.extend([(left, tol * 0.5, depth + 1), (right[::-1], tol * 0.5, depth + 1)])
    return (lower + upper) * 0.5, max(0, upper - lower) * 0.5


def curve(a, b, spec, mode, scale):
    """Measure in the local, Y-up pattern frame. Relative offsets follow the left normal."""
    chord = abs(b - a)
    if chord < EPS:
        raise ValueError("边的两端重合")
    if isinstance(spec, list):
        spec = {"type": "quadratic", "params": [spec]}
    if not isinstance(spec, dict):
        raise ValueError("curvature 需要曲线对象或旧式二次控制点")
    kind, ps = spec.get("type"), spec.get("params")
    if kind == "circle":
        if (not isinstance(ps, list) or len(ps) != 3 or not number(ps[0]) or ps[0] <= 0
                or not all(type(v) in (bool, int) and v in (0, 1) for v in ps[1:])):
            raise ValueError("圆弧参数应为正半径、大弧标志和方向标志，标志取 0 或 1")
        r, large, right = ps[0] * scale, int(ps[1]), int(ps[2])
        if r > 1e8:
            raise ValueError("圆弧半径超出量测范围")
        if r + EPS < chord / 2:
            raise ValueError("圆弧直径小于弦长")
        r = max(chord / 2, r)
        angle = 2 * math.asin(chord / (2 * r))
        angle = (math.tau - angle if large else angle) * (1 if right else -1)
        normal = 1j * (b - a) / chord
        center = (a + b) * 0.5 + normal * math.sqrt(max(0, r*r - chord*chord/4)) * (1 if right != large else -1)
        count = max(16, math.ceil(abs(angle) * 16))
        points = [a] + [center + (a-center)*cmath.exp(1j * angle*k/count) for k in range(1, count)] + [b]
        return kind, r*abs(angle), 0.0, points, (r, large, right)
    if kind not in ("quadratic", "cubic"):
        raise ValueError("未知曲线类型，未以直线长度代替")
    if mode not in ("relative", "absolute"):
        raise ValueError("请在 properties.curvature_coords 指定控制点坐标系")
    if not isinstance(ps, list) or len(ps) != (1 if kind == "quadratic" else 2) or not all(vector(p, 2) for p in ps):
        raise ValueError("二次曲线需 1 个二维控制点，三次曲线需 2 个")
    controls = [complex(*p) for p in ps]
    controls = [a + (b-a)*c if mode == "relative" else c*scale for c in controls]
    if any(abs(c) > 1e8 for c in controls):
        raise ValueError("控制点超出量测范围")
    knots = [a] + controls + [b]
    length, err = bezier_length(knots)
    n = len(knots) - 1
    points = [sum(math.comb(n, j)*t**j*(1-t)**(n-j)*p for j,p in enumerate(knots))
              for t in (k / 40 for k in range(41))]
    return kind, length, err, points, controls


def crossed(paths):
    """Detect transverse crossings of the display polylines, never certify collision freedom."""
    segments = sorted([(min(a.real,b.real), max(a.real,b.real), i, k, a, b)
                       for i,pts in enumerate(paths) for k,(a,b) in enumerate(zip(pts,pts[1:]))],
                      key=lambda e:e[:4])
    active = []
    comparisons = 0
    for x0, x1, i, _, a, b in segments:
        active = [s for s in active if s[0] >= x0]
        for _, j, c, d in active:
            comparisons += 1
            if comparisons > 120000:
                return "limit"
            if max(c.imag,d.imag) < min(a.imag,b.imag) or min(c.imag,d.imag) > max(a.imag,b.imag):
                continue
            if (cross(b-a,c-a)*cross(b-a,d-a) < -1e-13 and
                    cross(d-c,a-c)*cross(d-c,b-c) < -1e-13):
                return f"E{j} 与 E{i}"
        active.append((x1,i,a,b))
    return None


class Pattern:
    def __init__(self, data, source):
        if not isinstance(data,dict) or not isinstance(data.get("pattern"),dict):
            raise ValueError("需要包含 pattern.panels 的 GarmentCode specification JSON")
        pattern = data["pattern"]
        raw, stitches = pattern.get("panels"), pattern.get("stitches", [])
        if not isinstance(raw,dict) or not raw:
            raise ValueError("pattern.panels 必须是非空的裁片字典")
        props = data.get("properties", {})
        if not isinstance(props,dict):
            raise ValueError("properties 应为对象")
        self.issues, self.panels, self.seams, self.geometry = [], [], [], []
        self.units = props.get("units_in_meter")
        if not number(self.units) or self.units < 1e-6:
            self.issue("invalid_units", "properties.units_in_meter", "请写明每米的正数单位数。无法确定厘米长度")
            self.units = None
        self.scale = 100 / self.units if self.units else 1
        self.mode = props.get("curvature_coords")
        if self.mode is not None and self.mode not in ("relative","absolute"):
            self.issue("invalid_coords", "properties.curvature_coords", "坐标系需为 relative 或 absolute")
            self.mode = None
        if not isinstance(stitches,list):
            self.issue("invalid_stitches","pattern.stitches","缝合关系应为数组")
            stitches = []
        order = pattern.get("panel_order",list(raw))
        if (not isinstance(order,list) or not all(isinstance(k,str) for k in order)
                or len(raw)!=len(order) or set(order)!=set(raw)):
            self.issue("panel_order","pattern.panel_order","顺序表与裁片名不一致，已按文件顺序编号",True)
            order = list(raw)
        if len(raw)>512 or len(stitches)>8192:
            raise ValueError("请按单件拆分。每份最多 512 个裁片和 8192 条缝合关系")
        self.ids = {name:i for i,name in enumerate(order)}
        self.total = 0
        for i, name in enumerate(order):
            self.parse_panel(i, name, raw[name])
        seen = {}
        pairs = set()
        for i, sides in enumerate(stitches, 1):
            self.parse_seam(i, sides, seen, pairs)
        if data.get("parameters"):
            self.issue("parameters", "parameters", "仅读取当前顶点与边，未重新求解款式参数", True)
        errors = sum(k["severity"]=="error" for k in self.issues)
        warnings = len(self.issues) - errors
        self.report = {
            "schema":SCHEMA, "source":source, "status":"fail" if errors else "warn" if warnings else "pass",
            "units_in_meter":self.units, "curvature_coords":self.mode,
            "summary":{"panels":len(self.panels),"edges":self.total,"stitches":len(stitches),
                       "referenced_edges":len(seen),"unreferenced_edges":self.total-len(seen),
                       "errors":errors,"warnings":warnings},
            "policy":{"mismatch":"abs(delta) - sum(error_bounds) > max(0.5 cm, 5% of longer seam edge)",
                      "length_unit":"cm","edge_index_base":0,"stitch_number_base":1},
            "panels":self.panels, "stitches":self.seams, "issues":self.issues,
        }

    def issue(self,code,location,message,warn=False):
        self.issues.append({"severity":"warning" if warn else "error","code":code,"location":location,"message":message})

    def parse_panel(self,i,name,panel):
        tag = f"P{i+1:02d}"
        p = {"id":tag,"name":name,"closed":False,"perimeter_cm":None,"edges":[]}
        self.panels.append(p)
        geom = {"curves":[],"bounds":None,"orientation":1}
        self.geometry.append(geom)
        if not name.strip() or len(name)>256:
            self.issue("panel_name",tag,"裁片名应为 1 至 256 个字符")
        if not isinstance(panel,dict):
            self.issue("invalid_panel",tag,"裁片应为对象")
            return
        verts, edges = panel.get("vertices"), panel.get("edges")
        if not isinstance(verts,list) or len(verts)<2:
            self.issue("invalid_vertices",tag,"需要至少两个二维顶点")
            verts = []
        if not isinstance(edges,list) or len(edges)<2:
            self.issue("invalid_edges",tag,"需要至少两条边围成闭环")
            edges = edges if isinstance(edges,list) else []
        self.total += len(edges)
        if self.total>8192 or len(verts)>16384:
            raise ValueError("请拆分。总边数上限 8192，单裁片顶点上限 16384")
        for key in ("translation","rotation"):
            value = panel.get(key)
            if key in panel and not vector(value,3) and not (
                    key=="rotation" and isinstance(value,list) and len(value)==3 and all(vector(v,3) for v in value)):
                self.issue("transform",tag,f"{key} 的坐标分量无效，图中仅使用二维顶点")
        coords = []
        for j,v in enumerate(verts):
            z = complex(*v)*self.scale if vector(v,2) else None
            if z is None or abs(z)>1e8:
                self.issue("invalid_point",f"{tag}.V{j}","二维坐标无效或超出范围")
                z = None
            coords.append(z)
        refs, paths = [], []
        area = 0
        for j,e in enumerate(edges):
            loc = f"{tag}.E{j}"
            row = {"index":j,"kind":"invalid","length_cm":None,"error_bound_cm":None,"stitches":[]}
            p["edges"].append(row)
            pts = e.get("endpoints") if isinstance(e,dict) else None
            if not isinstance(pts,list) or len(pts)!=2 or not all(index(k,len(coords)) for k in pts):
                self.issue("bad_endpoints",loc,"端点须为有效的两个顶点索引")
                continue
            refs.append(pts)
            row["endpoints"] = pts
            a,b = (coords[k] for k in pts)
            if a is None or b is None:
                continue
            if abs(b-a)<EPS:
                self.issue("zero_edge",loc,"零长边或两个端点重合")
                continue
            try:
                if "curvature" in e:
                    kind,length,err,points,params = curve(a,b,e["curvature"],self.mode,self.scale)
                else:
                    kind,length,err,points,params = "line",abs(b-a),0,[a,b],()
                row["kind"] = kind
                if self.units:
                    row.update(length_cm=length,error_bound_cm=err)
            except ValueError as exc:
                self.issue("bad_curve",loc,str(exc))
                kind, points, params = "invalid",[a,b],()
            geom["curves"].append((j,kind,points,params))
            paths.append(points)
            area += sum(cross(u,v) for u,v in zip(points,points[1:]))
        if len(refs)==len(edges) and len(refs)>=2:
            gaps = [k for k,pt in enumerate(refs) if refs[k-1][1]!=pt[0]]
            if gaps:
                self.issue("open_loop",tag,"起点未连接上一条边的终点，涉及 " + "、".join(f"E{k}" for k in gaps[:8]))
            elif len({r[0] for r in refs}) != len(refs):
                self.issue("repeated_vertex",tag,"同一个起点出现多次，检查分叉或重复边")
            elif len(paths)==len(edges):
                p["closed"] = True
            used = {v for edge in refs for v in edge}
            if len(used)<len(verts):
                self.issue("unused_vertices",tag,f"有 {len(verts)-len(used)} 个顶点未被使用",True)
        all_pts = [z for path in paths for z in path] or [z for z in coords if z is not None]
        if all_pts:
            xs,ys = zip(*((z.real,z.imag) for z in all_pts))
            geom["bounds"] = (min(xs),min(ys),max(xs),max(ys))
            geom["orientation"] = 1 if area>=0 else -1
        if p["closed"] and all(row["kind"]!="invalid" for row in p["edges"]):
            if self.units:
                p["perimeter_cm"] = sum(row["length_cm"] for row in p["edges"])
            if abs(area)<EPS:
                self.issue("zero_area",tag,"轮廓有向面积为零，检查重叠或交叉")
            hit = crossed(paths)
            if hit=="limit":
                self.issue("cross_limit",tag,"复杂轮廓超出交叉筛查范围，需人工复核",True)
            elif hit:
                self.issue("crossing",tag,hit+" 采样轮廓相交，请检查自交",True)

    def parse_seam(self,i,sides,seen,pairs):
        tag = f"S{i:02d}"
        seam = {"id":tag,"sides":[],"status":"fail","difference_cm":None}
        self.seams.append(seam)
        if not isinstance(sides,list) or len(sides) not in (2,3):
            self.issue("bad_stitch",tag,"每条缝需引用两个裁片边")
            return
        if len(sides)==3 and sides[2]!="right_wrong":
            self.issue("bad_flag",tag,"第三项仅支持 right_wrong")
            return
        seam["right_wrong"] = len(sides)==3
        keys = []
        for k, side in enumerate(sides[:2],1):
            name = side.get("panel") if isinstance(side,dict) else None
            if not isinstance(name,str) or name not in self.ids:
                self.issue("unknown_panel",tag,f"第 {k} 侧的裁片不存在")
                continue
            pid = self.ids[name]
            p = self.panels[pid]
            j = side.get("edge")
            if not index(j,len(p["edges"])):
                self.issue("unknown_edge",tag,f"第 {k} 侧引用了 {p['id']} 范围外的边或非整数索引")
                continue
            row = p["edges"][j]
            keys.append((pid,j))
            seam["sides"].append({"panel":name,"panel_id":p["id"],"edge":j,"length_cm":row["length_cm"]})
        if len(keys)!=2:
            return
        if keys[0]==keys[1]:
            self.issue("self_stitch",tag,"同一条边不能与自身缝合")
            return
        pair = tuple(sorted(keys))
        duplicate = pair in pairs
        pairs.add(pair)
        rows = [self.panels[p]["edges"][j] for p,j in keys]
        conflict = False
        for key,row in zip(keys,rows):
            row["stitches"].append(tag)
            if key in seen:
                conflict = True
                first = seen[key]
                first["status"]="fail"
                if not duplicate:
                    self.issue("edge_reused",tag,f"P{key[0]+1:02d}.E{key[1]} 已用于 {first['id']}")
            else:
                seen[key] = seam
        if duplicate:
            self.issue("duplicate_pair",tag,"两侧组合与之前的缝合关系重复")
        if conflict:
            return
        la, lb = (r["length_cm"] for r in rows)
        if la is None or lb is None:
            self.issue("unmeasured_stitch",tag,"单位或几何异常，无法比较两侧边长")
            return
        diff = abs(la-lb)
        tol = max(0.5,0.05*max(la,lb))
        err = sum(r["error_bound_cm"] for r in rows)
        warn = diff - err > tol
        seam.update(status="warn" if warn else "pass",difference_cm=diff,
                    difference_percent=100*diff/max(la,lb),threshold_cm=tol)
        if warn:
            self.issue("length_mismatch",tag,
                       f"相差 {diff:.2f} cm（{seam['difference_percent']:.1f}%），超过 {tol:.2f} cm。请核对抽褶、吃势或裁片尺寸",True)


INK = "#183541"
GREY = "#526e78"
LINE = "#cfdbda"
TEAL = "#006c66"
PAPER = "#fcfcf9"
WARN = "#b14a15"
RED = "#af263a"
COLORS = {"pass":TEAL,"warn":WARN,"fail":RED}
BADGES = {"pass":"校核通过","warn":"人工复核","fail":"检查异常"}


def safe(s):
    return html.escape("".join(ch if ch >= " " and ch not in "\ufffe\uffff" else " " for ch in str(s)))


def clip(s, units):
    used = 0
    for j,c in enumerate(s):
        used += 2 if unicodedata.east_asian_width(c) in "FW" else 1
        if used > units:
            return s[:max(0,j-1)]+"…"
    return s


def fmt(v):
    return "—" if v is None else f"{v:.2f}" if v<10000 else f"{v:.1e}"


def seam_color(seam):
    if seam and seam["status"]=="pass":
        return ("#00736c","#325f9e","#6c5495","#23708e")[int(seam["id"][1:])%4]
    return COLORS[seam["status"]] if seam else GREY


def txt(x,y,s,size=15,color=INK,bold=400,align="start",mono=False):
    cls = ' class="mono"' if mono else ''
    return (f'<text{cls} x="{x:.2f}" y="{y:.2f}" text-anchor="{align}" font-size="{size}" '
            f'font-weight="{bold}" fill="{color}">{safe(s)}</text>')


def line(x,y,w,color=LINE):
    return f'<path d="M{x} {y}h{w}" stroke="{color}" />'


def box(x,y,w,h,color,r=0):
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r}" fill="{color}"/>'


def point(z):
    return f"{z.real:.3f} {z.imag:.3f}"


def segment(kind,points,params,project,scale):
    end = point(project(points[-1]))
    if kind=="circle":
        r,large,right = params
        return f"A{r*scale:.4f} {r*scale:.4f} 0 {large} {1-right} {end}"
    if kind in ("quadratic","cubic"):
        return ("Q" if kind=="quadratic" else "C")+" ".join([*(point(project(p)) for p in params),end])
    return "L"+end


def marker_anchor(z,normal,occupied,frame,width):
    """Try several leader positions. Hide a badge if it would cover a previous one."""
    left,top,right,bottom = frame
    for shift in (0,18,-18,36,-36,54,-54,72,-72,90,-90):
        for dist in (27,42,-27,57,-42,72,-57,87,-72):
            p = z + normal*complex(dist,shift)
            if left+width/2<p.real<right-width/2 and top+9<p.imag<bottom-9:
                if not any(abs(p.real-q.real)<(width+w)/2+3 and abs(p.imag-q.imag)<21 for q,w in occupied):
                    occupied.append((p,width))
                    return p
    return None


def draw_panel(p,geom,by_tag,x,y,w,h,scale):
    items = [txt(x+13,y+25,p["id"],14,TEAL,600,mono=True),
             txt(x+54,y+25,clip(p["name"],int((w-184)/9)),16,INK,600),
             txt(x+w-14,y+25,"周长 "+fmt(p["perimeter_cm"])+(" cm" if p["perimeter_cm"] is not None else ""),
                 13,GREY,400,"end")]
    if not geom["curves"]:
        return "".join(items)+txt(x+w/2,y+h/2,"暂无有效轮廓，请核对顶点和边",15,RED,500,"middle")
    lo,bt,hi,tp = geom["bounds"]
    def project(z):
        return complex(x+w/2+(z.real-(lo+hi)/2)*scale,y+(h+30)/2-(z.imag-(tp+bt)/2)*scale)
    curves = [(k,kind,points,segment(kind,points,params,project,scale)) for k,kind,points,params in geom["curves"]]
    if p["closed"] and all(kind!="invalid" for k,kind,points,d in curves):
        contour = "M"+point(project(curves[0][2][0]))+" "+" ".join(elt[-1] for elt in curves)+" Z"
        items.append(f'<path d="{contour}" fill="#e8f1ef"/>')
    dots,marks,occupied = [],[],[]
    for k,kind,points,d in curves:
        row=p["edges"][k]
        tag=next(iter(row["stitches"]),None)
        seam=by_tag.get(tag)
        color = RED if kind=="invalid" else seam_color(seam)
        a = project(points[0])
        path = "M"+point(a)+" "+d
        dot = f'<circle cx="{a.real:.2f}" cy="{a.imag:.2f}" r="2.35" fill="{PAPER}" stroke="{INK}" stroke-width="1.1"/>'
        dots.append(dot)
        if tag:
            title = f"{tag} · {p['name']} · E{k} · {fmt(row['length_cm'])} cm"
            start = f'<g class="pair" data-seam="{tag}"><title>{safe(title)}</title>'
        else:
            title = f"{p['name']} · E{k} · {fmt(row['length_cm'])} cm"
            start = f'<g><title>{safe(title)}</title>'
        dash = ' stroke-dasharray="4 4"' if kind=="invalid" else ""
        thick = 2.7 if tag else 1.5
        items.append(start+f'<path class="cut" d="{path}" stroke="{color}" stroke-width="{thick}" fill="none"{dash}/>'
                     +f'<path d="{path}" fill="none" stroke="transparent" stroke-width="10"/></g>')
        if not tag:
            continue
        j = len(points)//2
        z = project(points[j] if len(points)>2 else (points[0]+points[1])*0.5)
        tangent = project(points[min(len(points)-1,j+1)])-project(points[j-1])
        normal = 1j*geom["orientation"]*(tangent/abs(tangent) if abs(tangent)>EPS else 1)
        width = max(34,8*len(tag)+8)
        target = marker_anchor(z,normal,occupied,(x+4,y+35,x+w-4,y+h-3),width)
        if target is not None:
            mx,my = target.real,target.imag
            marks.append(start+f'<path d="M{point(z)} L{point(target)}" stroke="{color}" stroke-width="1"/>'
                         +box(mx-width/2,my-9,width,18,color,5)
                         +txt(mx,my+4,tag,12,"#ffffff",650,"middle",True)+'</g>')
    return "".join(items+dots+marks)


def draw_table(seams,issues,x,y,w,interactive):
    items=[txt(x,y+6,"拼缝清单",19,INK,650),txt(x+w,y+5,"长度与差值 · cm",13,GREY,400,"end")]
    y+=22
    items.append(box(x,y,w,35,"#e9efed"))
    cols = (x+10,x+75,x+211,x+234,x+370,x+w-12)
    for i,heading in enumerate(("缝号","裁片·边","边长","裁片·边","边长","差值")):
        items.append(txt(cols[i],y+23,heading,13,GREY,550,"end" if i in (2,4,5) else "start"))
    y+=35
    if not seams:
        items.append(txt(x+10,y+26,"未列出需配对的边",15,GREY))
        y+=40
    for s in seams:
        color = seam_color(s)
        bg = {"pass":"#fcfcf9","warn":"#fff2e6","fail":"#ffedf0"}[s["status"]]
        label=s["id"]+" "+" / ".join(f"{q['panel']} E{q['edge']}" for q in s["sides"])
        attrs = f' role="button" tabindex="0" aria-label="{safe(label)}" aria-pressed="false"' if interactive else ""
        items.append(f'<g class="pair row" data-seam="{s["id"]}"{attrs}><title>{safe(label)}</title>'
                     +box(x,y,w,39,bg)+box(x+10,y+10,39,19,color,5)
                     +txt(x+29,y+24,s["id"],12,"white",650,"middle",True))
        for i,side in enumerate(s["sides"]):
            items.append(txt(cols[1+2*i],y+25,side["panel_id"]+"·"+str(side["edge"]),14,INK,500,mono=True))
            items.append(txt(cols[2+2*i],y+25,fmt(side["length_cm"]),14,INK,400,"end",True))
        items.append(txt(cols[5],y+25,fmt(s["difference_cm"]),14,color,650,"end",True)+line(x,y+39,w)+"</g>")
        y+=39
    if issues:
        y+=40
        items.append(txt(x,y,f"校核记录   {len(issues)}",17,INK,650))
        y+=14
        for issue in sorted(issues,key=lambda q:q["severity"]=="warning"):
            color = WARN if issue["severity"]=="warning" else RED
            name = issue["location"]
            items.append(txt(x,y+21,clip(name,11),13,color,650,mono=True))
            if len(name)>11:
                items[-1] = txt(x,y+21,name,13,color,650,mono=True)
                y+=22
            for chunk in textwrap.wrap(issue["message"],width=26,break_on_hyphens=False):
                items.append(txt(x+94,y+21,chunk,14,INK))
                y+=21
            y+=12
    y+=36
    items.extend([line(x,y-16,w),txt(x,y+15,"读图说明",16,INK,650),
                  txt(x,y+43,"同号彩边为一对缝线。灰边未配对，可作为领口或下摆。",14,GREY),
                  txt(x,y+66,"边索引从 0 开始。长度差同时超过 0.5 cm 与较长边的 5% 时复核。",14,GREY),
                  txt(x,y+89,"差值按原始精度计算，显示时才四舍五入。",14,GREY),
                  txt(x,y+112,"图示按共同尺度缩放，仅供校核。打版前请另核缝份与放量。",14,GREY)])
    return "".join(items), y+122


INTERACTION = """
const sheet = document.querySelector('svg');
const groupList = Array.from(sheet.querySelectorAll('[data-seam]'));
let selection = null;
function select(group){
  const key = group && group.dataset.seam;
  selection = key === selection ? null : key;
  sheet.classList.toggle('selecting', Boolean(selection));
  for(const entry of groupList){
    const active = entry.dataset.seam === selection;
    entry.classList.toggle('active', active);
    if(entry.hasAttribute('aria-pressed')) entry.setAttribute('aria-pressed',String(active));
  }
}
sheet.addEventListener('click', e => select(e.target.closest('[data-seam]')));
document.addEventListener('keydown', e => {
  if(e.key === 'Escape') select(null);
  if((e.key === 'Enter' || e.key === ' ') && e.target.closest('.row')){
    e.preventDefault(); select(e.target.closest('.row'));
  }
});
"""


def drawing(pattern,interactive):
    r = pattern.report
    summary = r["summary"]
    title = Path(r["source"]).stem.removesuffix("_specification") or "纸样"
    status = r["status"]
    color = COLORS[status]
    w = 1440
    left, top, field, right = 44, 194, 838, 912
    table, bottom = draw_table(pattern.seams,pattern.issues,right,top,w-right-44,interactive)
    cols = min(2,len(pattern.panels))
    rows = math.ceil(len(pattern.panels)/cols)
    cell = field/cols
    rowh = 338 if rows>1 else 455
    bounds = [g["bounds"] for g in pattern.geometry if g["bounds"]]
    scale = min((cell-120)/max([1]+[b[2]-b[0] for b in bounds]),
                (rowh-119)/max([1]+[b[3]-b[1] for b in bounds]))
    start = top+22
    heights = []
    for j in range(rows):
        parts = pattern.geometry[j*cols:(j+1)*cols]
        max_h = max([0] + [g["bounds"][3]-g["bounds"][1] for g in parts if g["bounds"]])
        heights.append(min(rowh,max(228,math.ceil(max_h*scale)+119)))
    chart_end = start+sum(heights)
    height = max(chart_end,bottom)+86
    by_tag = {s["id"]:s for s in pattern.seams}
    elements = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {height}" width="{w}" height="{height}" lang="zh-CN">',
                f'<title>{safe(title)} · 二维纸样校核</title>',
                '<desc>同号的缝线成对对应。长度单位为厘米，边号从零开始。</desc>',
                """<style>
text{font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}
.mono{font-family:"SF Mono",Menlo,Consolas,monospace}
path{stroke-linecap:round;stroke-linejoin:round}
.pair{transition:opacity .12s}
.row:focus-visible{outline:2px solid #167f82}
.selecting .pair:not(.active){opacity:.35}
.row.active rect:first-of-type{fill:#d5ebe6}
.active .cut{stroke-width:5}
@media print{.selecting .pair:not(.active){opacity:1}}
</style>""",
                '<defs><pattern id="dots" x="0" y="0" width="16" height="16" patternUnits="userSpaceOnUse"><circle cx="8" cy="8" r=".85" fill="#d1ddda"/></pattern></defs>',
                box(0,0,w,height,PAPER),box(left,29,5,15,TEAL),txt(left+14,42,"GARMENTCODE   /   PATTERN CHECK",14,TEAL,650,mono=True),
                txt(left,94,clip(title,27),34,INK,700),txt(left,129,"二维纸样校核",16,GREY),
                txt(652,54,"裁片",14,GREY),txt(652,96,str(summary["panels"]),32,INK,600,mono=True),
                txt(786,54,"轮廓边",14,GREY),txt(786,96,str(summary["edges"]),32,INK,600,mono=True),
                txt(926,54,"拼缝",14,GREY),txt(926,96,str(summary["stitches"]),32,INK,600,mono=True),
                txt(1060,54,"未配对边",14,GREY),txt(1060,96,str(summary["unreferenced_edges"]),32,INK,600,mono=True),
                box(1243,39,153,43,color,6),txt(1320,67,BADGES[status],19,"white",650,"middle"),
                txt(1396,111,f"{summary['errors']} 处异常  /  {summary['warnings']} 处提醒",14,color,500,"end"),
                line(left,153,w-2*left,INK),
                txt(left,top+6,"裁片与缝线",19,INK,650),
                txt(left+field,top+5,"点选缝号或清单行，对照两侧。按 Esc 取消" if interactive else "相同缝号对应两侧 · 灰线为自由边",14,GREY,400,"end"),
                box(left,start,field,chart_end-start,"#f5f8f6"),box(left,start,field,chart_end-start,"url(#dots)"),
                line(left,start,field),line(left,chart_end,field)]
    if cols==2:
        elements.append(f'<path d="M{left+cell} {start}V{chart_end}" stroke="{LINE}"/>')
    for i,(p,g) in enumerate(zip(pattern.panels,pattern.geometry)):
        x,y = left+(i%cols)*cell,start+sum(heights[:i//cols])
        if i and i%cols==0:
            elements.append(line(left,y,field))
        elements.append(draw_panel(p,g,by_tag,x,y,cell,heights[i//cols],scale))
    if pattern.units and bounds:
        cm = 10**math.floor(math.log10(125/scale))
        cm *= 5 if 5*cm*scale<=125 else 2 if 2*cm*scale<=125 else 1
        x0, y0 = 631,height-31
        elements.append(line(x0,y0,cm*scale,GREY))
        for k in range(6):
            tick = 11 if k in (0,5) else 6
            elements.append(box(x0+k*cm*scale/5,y0-tick/2,1,tick,GREY))
        elements.append(txt(x0+cm*scale+10,y0+5,f"{cm:g} cm",13,GREY,500))
    units = f"每米 {pattern.units:g} 个原单位" if pattern.units else "单位未确认，未输出厘米长度"
    elements.extend([table,line(left,height-58,w-2*left),
                     txt(left,height-27,units+"   /   "+clip(r["source"],43),13,GREY),
                     txt(w-left,height-27,"SHA-256  "+r["sha256"][:16],13,GREY,400,"end",True),"</svg>"])
    svg = "".join(elements)
    if not interactive:
        return svg
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{safe(title)} · 二维纸样校核</title>'
            '<style>body{margin:0;background:#e5eae8}svg{display:block;width:100%;min-width:1050px;max-width:1700px;height:auto;margin:auto}'
            '.pair{cursor:pointer}.row:hover rect:first-of-type{fill:#e0eee9}'
            '@media print{svg{min-width:0}body{background:white}}</style></head><body>'
            +svg+"<script>"+INTERACTION+"</script></body></html>")


def unique_keys(pairs):
    record = {}
    for k,v in pairs:
        if k in record:
            raise ValueError("JSON 键重复，无法可靠解析")
        record[k] = v
    return record


def reject_number(value):
    raise ValueError("JSON 数值必须有限")


def check_file(source,out,report=None):
    source = Path(source).expanduser()
    out = Path(out).expanduser()
    report = Path(report).expanduser() if report else out.with_suffix(".json")
    if out.suffix.lower() not in (".html",".svg") or report.suffix.lower()!=".json":
        raise ValueError("--out 需用 .svg 或 .html，--report 需用 .json")
    for path in (out,report):
        if os.path.lexists(path):
            raise FileExistsError(f"请指定新路径，保留原件 {path}")
    if not source.is_file():
        raise ValueError(f"请提供本机 JSON 文件 {source}")
    with source.open("rb") as stream:
        raw = stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("单个纸样文件上限 8 MiB，请拆分")
    data = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=unique_keys,parse_constant=reject_number)
    pattern = Pattern(data,source.name)
    pattern.report["sha256"] = hashlib.sha256(raw).hexdigest()
    text = drawing(pattern,out.suffix.lower()==".html")
    encoded = json.dumps(pattern.report,ensure_ascii=False,allow_nan=False,indent=2)+"\n"
    files = [(out,text.encode("utf-8")),(report,encoded.encode("utf-8"))]
    created = []
    try:
        for path,blob in files:
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as stream:
                created.append(path)
                stream.write(blob)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return pattern.report


def main(argv=None):
    parser = argparse.ArgumentParser(description="检查 GarmentCode 纸样，生成二维图和 JSON 报告")
    parser.add_argument("source")
    parser.add_argument("--out",required=True,help="新的 .svg 或 .html 文件")
    parser.add_argument("--report",help="新的 .json 报告，默认使用图件同名文件")
    args = parser.parse_args(argv)
    try:
        r = check_file(args.source,args.out,args.report)
        print(json.dumps({"status":r["status"],**r["summary"],"out":args.out,
                          "report":args.report or str(Path(args.out).with_suffix(".json"))},ensure_ascii=False))
        return int(r["status"]=="fail")
    except (OSError,ValueError,RecursionError,OverflowError) as exc:
        print("纸样检查未执行。"+str(exc),file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
