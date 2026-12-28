# 巡航员与机械信标

这两个样件各回答一个制作问题。巡航员让护甲随躯干、手指跟随已有表演。机械信标让底座、转台和镜片按真实支点独立转动。它们共用同一条导出检查和演示路径。

## 先看样件，再离线复现

直接打开[巡航员](../assets/examples/aster.html)。在「动作回放」下先点「张手特写」，再点「握持特写」。第一次定位到 1.30 秒，对应 30 fps 母版第 40 帧。点进一帧后再切换，时刻与镜头相同。拖动转视角看指尖和拇指。点「复位」后选择「双脉冲」，用定位菜单逐帧查两只手。点「保存 GLB」得到演示中实际使用的模型。拖尾和标签由预览器实时生成，作品工程另存[配置](../assets/aster.preview.json)与[播放器](../assets/player/player.js)。

在空目录运行，`D` 设置为解压后含 SKILL.md 的实际路径。Windows 用户可将 `python3` 设为 `py -3`，在 PowerShell 中赋值 `$D` 和 `$S`。

~~~sh
D="$HOME/.codex/skills/character-rig-fx"
S="$D/scripts/studio.py"
python3 "$S" doctor
python3 "$S" pilot --out ./pilot-01
python3 "$D/tests/pilot_roundtrip.py" ./pilot-01
python3 "$S" sheet ./pilot-01/aster.blend --track Pulse --frame 21 --transparent --out ./pilot-01/contact.png
~~~

在 Blender 5.2.2 完整复测。`pilot` 默认不联网，不下载插件。新输出目录中的 02-wear.json 记录服饰采样距离、允许骨、最差保留权重及顶点编号。03-right.json 是新求出的指节局部轴。04-hand.json 给出原片段与烘焙区间。05-pulse.json 记录两手路径、脚滑、地面和衣片拉伸。06-contract.json 记录交付要求，07-check.json 记录输出判定。保留 `aster.blend`、`aster.glb` 和 `aster.html`。输出也附有独立署名、`aster.preview.json` 与 `player` 文件夹中的演出源码。

### 检查标准

- 只用 `spine_01` 至 `spine_03` 影响[胸甲](../assets/aster.wear.json)。先从供体中去掉受上臂牵引的三角面，避免归一化后看不出误采。实测 332 个顶点，最少保留原权重约 86.32%，最多 3 个影响。此为当前样件记录，换衣物需按实际厚度和关节重设。
- `Signal` 和 `TakeHold` 均为 2 秒。原 60 Hz 的右手握持 1.5 秒，重定时到 30 fps 的第 1 到 61 帧。每帧比对母版及 GLB 回读后的姿势，只有 15 根右手指骨变化。其余 38 根含腕骨、对侧和躯干保持。回读测试还比较四段动作的 17 组姿势，在世界坐标找双向最近顶点，阈值 0.2 毫米。它允许 UV 接缝拆点，不检查拓扑同构、颜色或表情。
- `Pulse` 的[探针](../assets/aster.probe.json)按 30 fps 取 49 帧。使用[交付计划](../assets/aster.gate.json)验证主链、动作局部角度、字节、面数、绘制分组和最多四影响。巡航员专用合批在导出副本进行，保留分件母版。这个合批条件仅适用于本样件，不能直接用来合并有形态键、约束或可替换装备的通用模型。

## 从原始开放数据重建样件

可选。取得 [MPFB 2.0.18 源码](https://github.com/makehumancommunity/mpfb2/tree/v2.0.18/src/mpfb/data) 后，把 `--data` 指向其 `src/mpfb/data`。脚本按内容核对 `3dobjs/base.obj`、`rigs/standard/rig.game_engine.json` 与 `weights.game_engine.json`。按关节辅助几何中心定位骨点，用紧身服代理和手部表面制作战斗服与手套。头盔和装备为独立造型。三份文件任一不符就停止，以免把另一版顶点编号套上来。默认从随包的[待穿戴工程](../assets/aster-kit.blend)开始。

~~~sh
python3 "$S" pilot --data ./mpfb2-2.0.18/src/mpfb/data --out ./from-source
~~~

原始 [Handcraft 库](https://github.com/kevintngo/handcraft/tree/af2c578e6489afe88bf5dcc092a5da5cac11be68/library)也可通过 `--hands ./library/hands.glb` 传入。仍只选 `TakeHold_r`。换其他动作或目标骨用 [finger-map 与 finger-layer](fingers.md)。随包节选[15 条右手轨道](../assets/takehold-right.glb)，保留 [MIT 署名与许可](../assets/handcraft-license.txt)。二次转发动作、派生工程或模型时带上该文件。MPFB 数据依据[仓库的素材许可](https://github.com/makehumancommunity/mpfb2/blob/v2.0.18/LICENSE.md)使用。未打包扩展程序或第三方服装库。预览使用 Three.js，许可随运行时代码保留。

## 机械信标

无需 Bob 也能打开[信标演示](../assets/examples/beacon.html)，保存 GLB 后即可跑 `gate`。制作变体时才需要单独的 [Bob](https://github.com/Bndrwe/bob/releases/tag/v1.3.3)。以下按已将可信可执行文件放进 PATH 并命名为 bob 编写。

~~~sh
bob eval "$D/assets/beacon.pipe" --out ./beacon.glb
python3 "$S" gate ./beacon.glb --plan "$D/assets/beacon.gate.json" --out ./beacon-check.json
python3 "$S" review ./beacon.glb --config "$D/assets/beacon.preview.json" --out ./beacon.html
~~~

先写几何变换，再 `bind`，最后指定材质。保留[程序母版](../assets/beacon.pipe)。[信标计划](../assets/beacon.gate.json)要求底座、转台、镜片都有实际权重，`sweep` 用时 2 秒，转台相对首帧至少转 50°、镜片至少转 32°。实测 52°、34°。若有 `bind last` 警告，即使生成了文件也要检查皮肤和动作。

## 换成自己的角色

从 `inspect` 开始，记录单位、骨轴和握点。制作新的穿戴计划、动作映射和接触探针。对无手指模型跳过握持，对非人形按实际根链编写检查。沿用旧造型接口与衣装拆件。用真实场景中的代表动作验收，切勿把巡航员尺寸与骨名作为全体要求。
