# 本地工具与命令

## 环境

用系统 Python 3.9+ 运行 `scripts/studio.py`。它会按 `BLENDER` 环境变量、PATH、macOS 常用路径、Windows Program Files 的顺序查找 Blender。后台进程使用出厂配置并关闭自动执行。保存时将文件浏览器的目录记录改为相对路径。贴图、库和工程内文本需在转发前另查。实测 macOS ARM64 和 Blender 5.2.2 LTS。其他版本先跑 `demo` 核对动画槽、NLA 和 glTF 导出选项。建模与绑定使用 Blender 自带的 bpy 与 NumPy，系统 Python 无需安装它们。

以下命令在项目目录运行。将 `D` 指向实际含 SKILL.md 的文件夹。让 agent 自行定位。Windows 可把 `python3` 换成 `py -3`，用 PowerShell 的 `$D` 指向技能目录，调用 Python 时脚本路径加引号。路径有空格也要加引号。每次新建输出文件名或空目录。

~~~sh
D="/absolute/path/to/character-rig-fx"
S="$D/scripts/studio.py"
python3 "$S" doctor
python3 "$S" pilot --out "./out/aster-01"
python3 "$S" demo --out "./out/ember-01"
python3 "$D/scripts/ray_example.py" --out "./out/ray-01"
python3 "$D/scripts/moon_example.py" --out "./out/moon-01"
~~~

若 Blender 未在搜索路径，先运行 `export BLENDER="/path/to/blender"` 或 `$env:BLENDER="C:\path\to\blender.exe"`。只检查 GLB 或制作离线演示时不需要 Blender。预制示例直接用现代浏览器打开即可。

## 新增流程

命令可独立运行。先在新目录试样件，再按工作需求阅读相应页面。

| 目标 | 命令与用法 |
| --- | --- |
| 完整人形练习与机械转台 | [pilot 与信标](pilot.md) |
| 核对身体动作、占位与跳过项 | [human-check](human-check.md) |
| 独立动作骨架、骨名映射和父链 | [bake-fk](bake-fk.md) · [map-check](map-check.md) |
| 纸样与服饰、护甲权重 | [pattern-check](pattern-check.md) · [fit-wear](wear.md) |
| 五指校轴和握持层 | [finger-map、finger-layer](fingers.md) |
| 从曲线生成发片、恢复已丢图集 | [hair-cards](hair-cards.md) · [restore-atlas](atlas.md) |
| 对照外观与验收动作 | [sheet](look-sheet.md) · [gate](gate.md) |

## 拿到新角色

`inspect` 读活动场景。支持 .blend、.glb、.gltf、.fbx、.obj。外部贴图、.bin 和 .mtl 保持原相对路径。对于 .blend，先隔离角色副本，避免把场景里的背景、碰撞代理和隐藏备份一并导出。

~~~sh
python3 "$S" inspect "./hero.fbx" --out "./out/scan.json"
python3 "$S" landmarks "./hero.fbx" --out "./out/mark.html"
~~~

先读 scan.json 中的 armatures、actions、images、meshes、issues。纯动作骨架允许 mesh_count 为 0 且 bounds 为空，不能据此声称已完成蒙皮。骨骼显示控件在 excluded_widgets 中单列。已含骨架直接转到动作或导出。静模按 [rigging.md](rigging.md) 编写 `hero.rig.json`，也可在 mark.html 里调整后导出。已有方案可将 `--plan "./hero.rig.json"` 传给 landmarks。标骨页只保存方案，不写模型。

~~~sh
python3 "$S" check-plan "./hero.fbx" --plan "./hero.rig.json" --out "./out/plan-check.json"
python3 "$S" bind "./hero.fbx" --plan "./hero.rig.json" --method envelope --smooth 1 --out "./out/bound.blend"
python3 "$S" pose-test "./out/bound.blend" --web --out "./out/poses.blend"
~~~

`check-plan` 核对名称、父级、候选和静态条件，不评价视觉质量。`bind` 另写 bound.weights.json。`pose-test` 只接受已绑无动作的 .blend，另写 poses.pose.json。加 `--web` 会同时生成 poses.glb 和 poses.html。在页面里选择“定位最大弯曲帧”，再切换到“权重”就能检查对应骨骼。默认检查至多四根非根形变骨，正式复查应传入自己的 `--plan` 指定高负荷动作。把正式动画加在 **bound.blend 的副本** 上，勿把测试循环当表演。

## 动作和导出

~~~sh
python3 "$S" retarget "./source.blend" --target "./out/bound.blend" --map "./links.json" --out "./out/performance.blend"
python3 "$S" motion-scan "./out/performance.blend" --plan "./probe.json" --out "./out/motion.json"
python3 "$S" export "./out/performance.blend" --mode nla --influences 4 --out "./out/hero.glb"
python3 "$D/scripts/audit_glb.py" "./out/hero.glb" --require-skin --require-motion --max-influences 4 --json "./out/hero.audit.json"
python3 "$S" review "./out/hero.glb" --out "./out/hero.html"
~~~

- `retarget` 在另存件新增同层级 FK 动作与同名 .json 报告。可加 `--action` 选源和 `--name` 指定新名。映射见 [retarget.md](retarget.md)。自行制作动作时跳过这一步。
- `motion-scan` 默认检验场景时间段，可在计划中指定 armature 和 track。报告出现 fail 时命令退出非零，保留证据。详见 [motion.md](motion.md)。
- `export` 的 `--mode` 选 actions（默认）、nla（轨道）、scene（整场）、none（无动作）。`--influences` 可用 all（默认）、4、8。保留形态键与非形变骨，排除相机与灯光。不要指望约束、材质节点、程序粒子和特效自动带入 GLB。
- `audit_glb.py` 可独立运行。pass、warn 的退出码为 0，fail 为 1，incomplete 为 2。检查 warnings 和 unsupported，不能只看返回码。仅静模省略两个 require 选项。报告目录需存在。
- `review` 处理单文件 GLB 2.0，演示页无需服务器、Node 或 CDN。支持四影响预览版，用 Blender 验原始高影响版。网页只加载自包含的常规模型，额外导入本地文件限制 128 MiB。不支持 Draco、网格压缩、KTX2 解码时，保留发布版并另导预览副本。

## 重现随包结果

赤狐的产物依次是静模 ember-static.blend、骨点 ember.rig.json、标骨页 01-landmarks.html、绑定稿 02-rigged.blend、动作稿 03-ember.blend、04-motion.json、ember.glb、审核 ember.audit.json 和 05-studio.html。星潮鳐对应 ray-static.blend、ray.rig.json、ray-markers.html、ray-bound.blend、ray.blend、ray.glb、ray.audit.json、ray.loop.json 和 ray-studio.html。

~~~sh
E="./out/ember-01"
python3 "$S" pose-test "$E/02-rigged.blend" --plan "$D/assets/ember.pose-test.json" --web --out "$E/bend.blend"
python3 "$S" retarget "$E/03-ember.blend" --target "$E/02-rigged.blend" --map "$D/assets/retarget-map.json" --out "$E/rebound.blend"
python3 "$S" review "$E/ember.glb" --config "$D/assets/ember.preview.json" --cues "$D/assets/attack.cues.json" --out "$E/slash.html"
python3 "$S" review "./out/ray-01/ray.glb" --config "$D/assets/ray.preview.json" --out "./out/ray-01/wake.html"
~~~

单独调用 `python3 "$S" 子命令 --help` 查看参数。当前目录可与技能分离。输出建议放在本机普通磁盘，避免同步客户端锁住 .blend。发生失败先记录日志和已生成文件，换新输出路径重跑，勿清空原目录。

## 复测命令

在解压后的 Skill 目录运行。第一组使用本地 Python 和 Blender。设置 ATLAS_SAMPLE_DIR 指向含 synthetic.glb 与 reimport.glb 的 Mesh-2-Hair 样本时还会运行实物回转测试。其余图集测试自行建立小样。没有这些样本时，这一项会标为跳过。

~~~sh
python3 -B -m unittest discover -s tests -v
python3 tests/test_fit_wear.py
python3 tests/bake_fk_test.py
python3 scripts/studio.py pilot --out ./out/check-pilot
python3 tests/pilot_roundtrip.py ./out/check-pilot
~~~

已安装 Node 时可运行 `node tests/test_cues.cjs` 对照命中、格挡和落空。可选的 [浏览器交互检查](../tests/preview_test.cjs) 读取已有 Playwright 与浏览器，覆盖桌面、竖屏、窄屏和横屏的真实点击与模拟触摸。脚本不下载运行库。默认读取 playwright 包，装在其他目录时设置 PW_PACKAGE 为该包的绝对路径。使用系统 Chrome 可运行 `PW_CHANNEL=chrome node tests/preview_test.cjs`，使用已装的 Playwright WebKit 可运行 `PW_ENGINE=webkit node tests/preview_test.cjs`。模拟触摸不能替代手机实测。
