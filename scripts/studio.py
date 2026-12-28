#!/usr/bin/env python3
"""本地角色工具。使用前运行 python3 scripts/studio.py doctor，执行细节见 references/commands.md。"""
import argparse
import base64
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from audit_glb import audit
HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"


def blender_path():
    if os.environ.get("BLENDER"):
        chosen = os.path.expanduser(os.environ["BLENDER"])
        return shutil.which(chosen) or (chosen if Path(chosen).is_file() else None)
    cli = shutil.which("blender")
    if cli:
        return cli
    candidates = [Path("/Applications/Blender.app/Contents/MacOS/Blender"),
                  Path.home()/"Applications/Blender.app/Contents/MacOS/Blender"]
    if os.name == "nt":
        folder = Path(os.environ.get('ProgramFiles',r"C:\Program Files"))/"Blender Foundation"
        candidates.extend(sorted(folder.glob('Blender */blender.exe'),reverse=True))
    return next((str(p) for p in candidates if p.is_file()), None)


def run(script, *args):
    blender = blender_path()
    if not blender:
        raise RuntimeError("未找到 Blender。请指定 BLENDER 可执行文件位置，可先单独运行 review 或 audit_glb.py")
    threads=os.environ.get('CHARACTER_RIG_THREADS','')
    if threads and not (threads.isascii() and threads.isdecimal() and 1<=int(threads)<=1024):
        raise ValueError('CHARACTER_RIG_THREADS 需是 1 到 1024 的整数')
    base = [blender,"--background","--factory-startup","--disable-autoexec",
            *(["--threads",threads] if threads else []),
            "--python-exit-code","1","--python",str(HERE/"share_paths.py"),
            "--python",str(HERE/script),"--"]
    subprocess.run(base+[str(a) for a in args],check=True)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def fresh(path, ext=""):
    path = Path(path).expanduser().absolute()
    if ext and path.suffix.lower()!=ext:
        raise ValueError(f"{path.name} 后缀应为 {ext}")
    if os.path.lexists(path):
        raise FileExistsError(f"为保留原件，请指定新路径 {path}")
    path.parent.mkdir(parents=True,exist_ok=True)
    return path


def write_new(path, value):
    with path.open("x",encoding="utf-8") as f:
        f.write(value)


def html_json(item):
    return json.dumps(item,ensure_ascii=True,allow_nan=False,separators=(",",":")).replace("<","\\u003c")


def check_cues(config,cues):
    if not isinstance(config,dict) or not isinstance(cues,dict):
        raise ValueError("特效配置和时间表都需为 JSON 对象")
    if not (config.get("schema")=="character-preview/1" and cues.get("schema")=="attack-cues/1"
            and cues["timeUnit"]=="s" and 0<cues["duration"]<=60 and isinstance(cues['seed'],int)):
        raise ValueError("需要 character-preview/1 和 attack-cues/1")
    if not (set(config['anchors'])>={'blade_tip','blade_base','hand.R','root'} and
            all(isinstance(k,str) and k for k in config['anchors'].values()) and config['clip']):
        raise ValueError("需指定动作、刃尖、刃根、手和根骨")
    known = {x["id"] for x in cues["cues"]}
    if known!={"windup","charge","slash","hit","block","miss","second","embers"} or len(cues["cues"])!=8:
        raise ValueError("演练场支持双斩预演的八个时段")
    for cue in cues["cues"]:
        if not (0<=cue["start"]<cue["end"]<=cues["duration"] and
                type(cue["count"])==int and 0<=cue["count"]<=256 and
                cue['when'] in ['always','hit','block','miss'] and cue["color"] in cues["palette"]):
            raise ValueError("时段、数量或颜色无效 "+cue["id"])
    first, second = cues["contacts"]
    if not 0<first<second<cues["duration"]:
        raise ValueError("双击时间需在动作内递增")
    phases = {x["id"]:x for x in cues["cues"]}
    for k,when in {'windup':'always','charge':'always','slash':'always','hit':'hit',
                   'block':'block','miss':'miss','second':'hit','embers':'always'}.items():
        if phases[k]['when']!=when:
            raise ValueError('分支不匹配 '+k)
    if any(abs(phases[k]['start']-first)>1e-5 for k in ('hit','miss','block')) or not (
        phases['slash']['start']<first<phases['slash']['end'] and phases['second']['start']<second<phases['second']['end']):
        raise ValueError('请同步 contacts、命中、落空、格挡、挥斩与二段的时刻')
    targets = config.get("targets",[])
    if targets and (len(targets)!=2 or any(len(t)!=3 or not all(math.isfinite(x) for x in t) for t in targets)):
        raise ValueError("targets 需包含两个三维点，坐标使用 glTF 世界单位")


def vector(v):
    return isinstance(v,list) and len(v)==3 and all(type(x) in (float,int) and math.isfinite(x) for x in v)


def check_preview(cfg, info, clips):
    import re
    def validnum(x,lo,hi):
        return type(x) in (int,float) and math.isfinite(x) and lo<=x<=hi
    def color(x):
        return isinstance(x,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',x)
    if not isinstance(cfg,dict) or cfg.get('schema')!='character-preview/1':
        raise ValueError('预览文件需为 character-preview/1')
    if 'startFrame' in cfg and ('fps' not in cfg or type(cfg['startFrame']) is not int or abs(cfg['startFrame'])>10000000):
        raise ValueError('对齐母版帧号需要明确 fps 和有效整数 startFrame')
    if not validnum(cfg.get('fps',30),1,240):
        raise ValueError('fps 需要介于 1 到 240')
    if not isinstance(cfg.get('title'),str) or not cfg['title'].strip():
        raise ValueError('请设置非空 title')
    if 'aliases' in cfg and (not isinstance(cfg['aliases'],dict) or
            not all(isinstance(s,str) for s in cfg['aliases'].values())):
        raise ValueError('aliases 需为动作名与显示名的映射')
    if 'view' in cfg:
        v = cfg['view']
        if (not isinstance(v,dict) or ('target' in v and not vector(v['target'])) or
            ('direction' in v and (not vector(v['direction']) or not any(v['direction']))) or
            not validnum(v.get('ground',0),-1e9,1e9) or not validnum(v.get('zoom',1),.01,100)):
            raise ValueError('view 需使用三维 target、非零 direction、正 zoom 和标量 ground')
    if 'clip' in cfg and cfg['clip'] not in clips:
        raise ValueError('动作名不存在。实际动作 '+', '.join(clips))
    nodes = [o.get('name') for o in info.get('nodes',[])]
    def unique(name):
        if not name or nodes.count(name)!=1:
            raise ValueError('挂点名称不存在或不唯一 '+str(name))
    if 'posePair' in cfg:
        pair=cfg['posePair']
        if (not isinstance(pair,dict) or not isinstance(pair.get('clips'),list) or
                len(pair['clips'])!=2 or not all(isinstance(c,str) and c in clips for c in pair['clips']) or
                pair['clips'][0]==pair['clips'][1] or not isinstance(pair.get('labels'),list) or
                len(pair['labels'])!=2 or not all(isinstance(c,str) and c.strip() for c in pair['labels']) or
                not vector(pair.get('direction')) or not any(pair['direction']) or not vector(pair.get('offset')) or
                not validnum(pair.get('span'),.03,1)):
            raise ValueError('同帧对照需要两个有效片段、两个标签、相机方向、偏移和取景比例')
        unique(pair.get('bone'))
        lengths=[clips[c]['duration_s'] for c in pair['clips']]
        if abs(lengths[0]-lengths[1])>.001 or not validnum(pair.get('time'),0,min(lengths)):
            raise ValueError('同帧对照需要同样时长的动作和合法的起始时刻')
    if 'pins' in cfg:
        if not cfg.get("clip") or not isinstance(cfg["pins"],list) or not 1<=len(cfg["pins"])<=512:
            raise ValueError("试弯定位需要已知动作和至少一个标记")
        for mark in cfg["pins"]:
            if not isinstance(mark,dict) or not validnum(mark.get("time"),0,clips[cfg["clip"]]["duration_s"]+.0001) or not isinstance(mark.get('label'),str):
                raise ValueError("试弯标记需指定有效时间与文字")
            unique(mark.get("bone"))
    if 'wake' in cfg:
        w = cfg['wake']
        if ('fx' in cfg or not cfg.get('clip') or not isinstance(w,dict) or
                not validnum(w.get('seconds'),.01,10) or not vector(w.get('velocity')) or
                type(w.get('loop',False)) is not bool or not 1<=len(w['sources'])<=16):
            raise ValueError('漂迹需指明动作、持续秒数、三维速度和 1 至 16 个挂点，不与双斩共用')
        for src in w['sources']:
            unique(src['node'])
            if not vector(src.get('local',[0,0,0])) or not validnum(src['width'],1e-7,1e6) or not color(src['color']):
                raise ValueError('检查漂迹的局部偏移、宽度和 #RRGGBB 色值')
    if 'fx' in cfg:
        c = cfg['fx']
        for k in ['root','hand.R','blade_base','blade_tip']:
            unique(cfg['anchors'][k])
        if not all(color(c['palette'][k]) for k in ['ink','body','edge','core','guard']):
            raise ValueError('检查五种 #RRGGBB 特效色')
        if abs(clips[cfg['clip']]['duration_s']-c['duration'])>.004:
            raise ValueError('动作时长与时间表不同，请先校准时基')


def review(source, output, config=None, cues=None):
    """Embed only one local binary; this page never needs a user server."""
    if source.suffix.lower()!=".glb":
        raise ValueError("演练页需要单文件 .glb，请先 export")
    out = fresh(output,".html")
    report = audit(source)
    if report['status'] in ('fail','incomplete'):
        raise ValueError("无法直接预览。先解决数据问题或导出未压缩版 "+str(report['errors']+report['unsupported']))
    if cues and not config:
        raise ValueError("带 --cues 时需指定挂点配置 --config")
    with source.open("rb") as f:
        f.seek(12)
        size = int.from_bytes(f.read(4),'little')
        f.seek(20)
        info = json.loads(f.read(size))
    if any('WEIGHTS_1' in p['attributes'] for m in info.get('meshes',[]) for p in m['primitives']):
        raise ValueError("网页最多支持每顶点四个骨影响。请用 --influences 4 单独制作预览副本")
    cfg = dict(config) if isinstance(config,dict) else read(config) if config else {'schema':'character-preview/1','title':source.stem}
    if not isinstance(cfg,dict) or "fx" in cfg:
        raise ValueError("预览配置需为对象，双斩时间表请用 --cues 指定")
    if cues:
        cue = read(cues)
        check_cues(cfg,cue)
        cfg["fx"] = cue
    check_preview(cfg,info,{c["name"]:c for c in report["stats"]["animations"]})
    cfg["stats"] = report["stats"]
    cfg["modelBytes"] = source.stat().st_size
    folder = ASSETS/"player"
    shell = (folder/"stage.html").read_text(encoding="utf-8")
    sections = {"%%CONFIG%%":html_json(cfg),
                "%%MODEL%%":base64.b64encode(source.read_bytes()).decode("ascii"),
                "%%RUNTIME%%":(folder/"runtime.js").read_text(encoding="utf-8"),
                "%%FX%%":(folder/"effects.js").read_text(encoding="utf-8"),
                "%%PLAYER%%":(folder/"player.js").read_text(encoding="utf-8")}
    import re
    page = re.sub(r"%%(?:CONFIG|MODEL|RUNTIME|FX|PLAYER)%%",lambda m: sections[m.group(0)],shell)
    write_new(out,page)
    print("离线演练",out)


def job(code,input_path,out,*args):
    ext = {"landmarks":".html","bind":".blend","export":".glb"}.get(code,".json")
    target = fresh(out,ext)
    run("blender_job.py",code,Path(input_path).resolve(strict=True),"--out",target,*args)
    if not target.is_file() or not target.stat().st_size:
        raise RuntimeError(f"Blender 未产出预期文件 {target}")
    if code=="motion-scan":
        verdict = read(target)
        if verdict["status"]!="pass":
            raise ValueError("动作复查未通过 "+str(verdict["failures"]))
    return target


def demo(folder):
    dest = Path(folder).absolute()
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise FileExistsError("demo 请使用新的空目录以免混入上次结果")
    dest.mkdir(parents=True,exist_ok=True)
    run("sculpt_ember.py","--out",dest)
    src = dest/"ember-static.blend"
    plan = dest/"ember.rig.json"
    job("landmarks",src,dest/"01-landmarks.html","--plan",plan)
    rig = job("bind",src,dest/"02-rigged.blend","--plan",plan)
    motion = dest/"03-ember.blend"
    run("animate_ember.py","--input",rig,"--out",motion)
    job("motion-scan",motion,dest/"04-motion.json","--plan",ASSETS/"ember.probe.json")
    model = job("export",motion,dest/"ember.glb","--mode","nla","--influences","4","--sample-compact")
    report = audit(model,require_skin=True,require_motion=True)
    write_new(dest/"ember.audit.json",json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    if report["status"] not in {"pass","warn"}:
        raise ValueError("样例 GLB 未通过检查 "+str(report["errors"]+report["unsupported"]))
    clips = {a["name"]:a for a in report["stats"]["animations"]}
    for name,seconds in [('Idle',2.4),('EmberRush',1.36),('Guard',1.36)]:
        if name not in clips or not clips[name]['moving_channels'] or abs(clips[name]['duration_s']-seconds)>1e-4:
            raise ValueError(f"样例动作未导出或时长变化 {name}")
    review(model,dest/"05-studio.html",ASSETS/"ember.preview.json",ASSETS/"attack.cues.json")
    print("已完成模型、骨架、动作、触点、权重与演练页。请打开预览检查穿插、眼神与动作力度。")




def pilot(folder,data=None,hands=None):
    """Build a costume, validate the punch and publish one offline rehearsal."""
    dest=Path(folder).expanduser().absolute()
    if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
        raise ValueError('pilot 请使用新目录，避免覆盖母版或旧结果')
    hands=(hands or ASSETS/"takehold-right.glb").resolve(strict=True)
    dest.mkdir(parents=True,exist_ok=True)
    kit=ASSETS/"aster-kit.blend"
    if data:
        kit=dest/"01-kit.blend"
        run("aster_example.py","--data",data.resolve(strict=True),"--out",kit)
    kit=kit.resolve(strict=True)
    base=dest/"02-dressed.blend"
    run("fit_wear.py",kit,"--plan",ASSETS/"aster.wear.json","--out",base,"--report",dest/"02-wear.json")
    gate_plan=read(ASSETS/"aster.gate.json")
    hand_plan=dest/"03-right.json"
    run("finger_map.py",base,"--source",hands,"--plan",ASSETS/"finger-plan-mpfb.json","--out",hand_plan)
    write_new(dest/"handcraft-license.txt",(ASSETS/"handcraft-license.txt").read_text(encoding="utf8"))
    dest_blend=dest/"aster.blend"
    run("finger_layer.py",base,"--source",hands,"--plan",hand_plan,"--out",dest_blend,
        "--report",dest/"04-hand.json")
    base=dest_blend
    job("motion-scan",base,dest/"05-pulse.json","--plan",ASSETS/"aster.probe.json")
    model=job("export",base,dest/"aster.glb","--mode","nla","--influences","4","--sample-compact")
    write_new(dest/"06-contract.json",json.dumps(gate_plan,ensure_ascii=False,indent=2)+"\n")
    gate(model,gate_plan,dest/"07-check.json")
    preview=dest/"aster.preview.json"
    write_new(preview,(ASSETS/"aster.preview.json").read_text(encoding="utf8"))
    review(model,dest/"aster.html",preview)
    (dest/"player").mkdir()
    for source in ("player.js","stage.html","effects.js","runtime.js"):
        write_new(dest/"player"/source,(ASSETS/"player"/source).read_text(encoding="utf8"))
    print("巡航员已完成。打开 aster.html，点「张手特写」「握持特写」看同一帧。复位后选择「双脉冲」。转发请保留 handcraft-license.txt。")


def register_tools(sub):
    for code,label in (
        ("gate","按交付计划核对 GLB 骨链、受权部位、局部转角和预算"),
        ("bake-fk","将动画控制母版的求解姿态烘焙到独立 FK 动作骨架"),
        ("fit-wear","把已对齐的服装或发片绑定到现有骨架"),
        ("finger-map","按目标静止骨架计算手掌和指节的局部轴向候选"),
        ("finger-layer","把 Handcraft 手指动作叠到指定的 FK 动作副本"),
        ("hair-cards","从发丝曲线生成有面数上限的几何发片"),
        ("restore-atlas","核对 UV 并恢复 Mesh-2-Hair 的额外三张图和通道声明"),
        ("sheet","输出正侧背斜四视图与相机记录")):
        p=sub.add_parser(code,help=label,description=label)
        p.add_argument("input",type=Path)
        p.add_argument("--out",type=Path,required=True)
        if code in ("gate","bake-fk","fit-wear","finger-map","finger-layer","hair-cards"):
            p.add_argument("--plan",type=Path,required=(code!="hair-cards"))
        if code in ("finger-map","finger-layer","restore-atlas"):
            p.add_argument("--source",type=Path,required=True)
        if code=="restore-atlas":
            p.add_argument("--material")
            p.add_argument("--source-material")
        if code not in ("sheet","gate","finger-map"):
            p.add_argument("--report",type=Path)
        if code=="sheet":
            p.add_argument("--frame",type=float)
            p.add_argument("--track")
            p.add_argument("--front",choices=("neg-y","pos-y","neg-x","pos-x"))
            p.add_argument("--width",type=int)
            p.add_argument("--height",type=int)
            p.add_argument("--samples",type=int)
            p.add_argument("--transparent",action="store_true")
    sub.add_parser("human-check",help="识别人形主链，区分身体和表情动画，复核来源记录")
    sub.add_parser("pattern-check",help="检查服装纸样与缝线并生成可独立查看的技术图")
    sub.add_parser("map-check",help="预检外来骨映射、控制骨和父链，生成待审查草稿")
    p=sub.add_parser("pilot",help="制作随包人形样机，演示穿戴、实招、验收与演练")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--data",type=Path,help="可选 MPFB 2.0.18 的 data 目录，重建完整教学样机")
    p.add_argument("--hands",type=Path,help="默认用随包的握持片段，也可指定 Handcraft 的 library/hands.glb")


def gate(source,plan,out):
    from delivery import test_contract
    dest=fresh(out,".json")
    verdict=test_contract(source,plan)
    write_new(dest,json.dumps(verdict,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    print("交付检查",verdict['status'],dest)
    if verdict["status"] not in ("pass","warn"):
        raise ValueError("交付检查未通过 "+str(verdict["errors"]+verdict["unsupported"])[:600])
    return verdict


def run_bridge(a):
    module={"bake-fk":"bake_fk.py","fit-wear":"fit_wear.py","finger-map":"finger_map.py","finger-layer":"finger_layer.py","sheet":"look_sheet.py"}[a.cmd]
    source=a.input.resolve(strict=True)
    opts=[]
    for k,v in vars(a).items():
        if k in ("input","cmd","out") or v is None or v is False:
            continue
        opts.append("--"+k.replace("_","-"))
        if v is not True:
            opts.append(v.absolute() if isinstance(v,Path) else v)
    result=a.out.absolute()
    sidecar=getattr(a,"report",None) or result.with_suffix(".json")
    run(module,source,"--out",result,*opts)
    if not result.is_file() or not sidecar.is_file():
        raise RuntimeError("未产出成品与检查报告")
    print("已输出",result,sidecar if sidecar!=result else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd',required=True)
    sub.add_parser("doctor",help="检测本地 Python 与 Blender")
    desc = {"demo":"从零生成赤狐样例和两个离线工作台","inspect":"列出网格、材质、骨架和动作",
            "landmarks":"生成双视图骨点编辑器","bind":"静模绑定并检查权重","check-plan":"核对骨点计划",
            "pose-test":"在已绑无动作的副本生成关节压力测试","motion-scan":"量测脚滑、刀刃接触和穿地","export":"导出单文件 glTF",
            "review":"生成单文件 GLB 的离线演练页","retarget":"按两套骨架的映射烘焙动作"}
    for code,label in desc.items():
        p = sub.add_parser(code,help=label)
        if code!="demo":
            p.add_argument("input",type=Path)
        p.add_argument("--out",type=Path,required=True)
        if code in {"landmarks","bind","check-plan","motion-scan","pose-test"}:
            p.add_argument("--plan",type=Path,required=code not in {"landmarks","pose-test"})
        if code=="pose-test":
            p.add_argument("--web",action="store_true",help="同时产出四权重 GLB 和能跳转到各关节最大弯曲帧的离线网页")
        if code=="bind":
            p.add_argument("--method",choices=("envelope","heat"),default="envelope")
            p.add_argument("--smooth",type=int,choices=range(6),default=1)
        if code=="export":
            p.add_argument("--mode",choices=("actions","nla","none","scene"),default="actions")
            p.add_argument("--influences",choices=("4","8","all"),default="all")
        if code=="review":
            p.add_argument("--config",type=Path)
            p.add_argument("--cues",type=Path)
        if code=="retarget":
            p.add_argument("--target",type=Path,required=True)
            p.add_argument("--map",type=Path,required=True)
            p.add_argument("--action")
            p.add_argument("--name")
    register_tools(sub)
    if sys.argv[1:2]==["human-check"]:
        import human_check
        return human_check.main(sys.argv[2:])
    if sys.argv[1:2]==["pattern-check"]:
        import pattern_check
        return pattern_check.main(sys.argv[2:])
    if sys.argv[1:2]==["map-check"]:
        import map_check
        return map_check.main(sys.argv[2:])
    a = ap.parse_args()
    if a.cmd=="doctor":
        exe = blender_path()
        print("Python",sys.version.split()[0],"| Blender",exe or "未找到")
        if exe:
            print(subprocess.check_output([exe,"--version"],text=True).splitlines()[0])
        else:
            print("无需 Blender 即可检查未压缩单文件 GLB 及制作演练页")
            return 2
    elif a.cmd=="demo":
        demo(a.out)
    elif a.cmd=="gate":
        gate(a.input,a.plan,a.out)
    elif a.cmd=="pilot":
        pilot(a.out,a.data,a.hands)
    elif a.cmd in ("bake-fk","fit-wear","finger-map","finger-layer","sheet"):
        run_bridge(a)
    elif a.cmd=="hair-cards":
        from hair_cards import convert
        convert(a.input,a.out,a.plan,a.report)
        print("几何发片",a.out)
    elif a.cmd=="restore-atlas":
        from restore_atlas import restore
        restore(a.input,a.source,a.out,material=a.material,source_material=a.source_material,report=a.report)
        print("四图集已恢复",a.out)
    elif a.cmd=="review":
        review(a.input,a.out,a.config,a.cues)
    elif a.cmd=="pose-test":
        extra = ["--plan",a.plan.resolve(strict=True)] if a.plan else []
        out = fresh(a.out,".blend")
        fresh(out.with_suffix(".pose.json"))
        if a.web:
            for ext in (".html",".glb"):
                fresh(out.with_suffix(ext))
        run("pose_test.py","--input",a.input.resolve(strict=True),"--out",out,*extra)
        if not out.is_file() or not out.with_suffix(".pose.json").is_file():
            raise RuntimeError("未产出姿势或报告")
        if a.web:
            report = read(out.with_suffix(".pose.json"))
            pins = [{"time":s["peak_s"],"bone":s["bone"],
                     "label":f'{s["peak_s"]:.2f}s  {s["bone"]} · {s["axis"]} {s["degrees"]:+g}°'}
                    for s in report["steps"]]
            cfg = {"schema":"character-preview/1","title":report["armature"]+" · 关节试弯",
                   "clip":report["clip"],"aliases":{report["clip"]:"关节压力测试"},
                   "weightBone":pins[0]["bone"],"fps":report["fps"],"pins":pins}
            glb = job("export",out,out.with_suffix(".glb"),"--mode","nla","--influences","4")
            review(glb,out.with_suffix(".html"),cfg)
    elif a.cmd=="retarget":
        extra = [item for arg in ("action","name") if getattr(a,arg) for item in ("--"+arg,getattr(a,arg))]
        run("retarget.py","--source",a.input.resolve(strict=True),"--target",a.target.resolve(strict=True),
            "--map",a.map.resolve(strict=True),"--out",fresh(a.out,".blend"),*extra)
    else:
        extra = []
        for key in ['plan','method','smooth','mode','influences']:
            v = getattr(a,key,None)
            if v is not None:
                extra.extend(["--"+key,v.absolute() if isinstance(v,Path) else v])
        job(a.cmd,a.input,a.out,*extra)
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,KeyError,AttributeError,RuntimeError,TypeError,OSError,subprocess.CalledProcessError) as exc:
        print("未完成",exc,file=sys.stderr)
        sys.exit(1)
