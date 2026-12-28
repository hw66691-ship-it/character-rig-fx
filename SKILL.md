---
name: character-rig-fx
description: 用 Blender 和 glTF 制作、绑定、修复、验证可动画的 3D 游戏角色与机械道具。接收文字、原画、三视图、BLEND、FBX、OBJ、GLB 等，处理建模、Rigify、GameRig、蒙皮权重、动作重定向、手指握持、发片与服装、打击特效、移动端减负、四视图及离线演示。涉及 MPFB、Humanoit、Charbaby、Bob、Mesh-2-Hair、GarmentCode、Handcraft 或 Blender Skills 的角色流程整合时也用它。适合人形、四足和异形。只要二维插画或玩法策划时不必使用。
---

# 角色制作室

让角色动起来后仍保留设计特征。先找原件，再检查骨架、皮肤与接触帧。默认把工作文件放在项目的新目录，保留输入、上次验收稿和可编辑母版。用户只要诊断就只读。

## 快速开始

将整个 `character-rig-fx` 放进 `~/.codex/skills/`，新开 Codex 会话。例句为「用 $character-rig-fx 做这个角色的全身模型、绑骨、握持与攻击，交付母版和能逐帧复查的演示」。已有模型时附文件。制作使用 Python 3.9+ 和 Blender，实测 macOS ARM64、Blender 5.2.2 LTS。

**先看成品**　[巡航员 · 星槎](assets/examples/aster.html) 的「张手特写」「握持特写」可同帧切换。「复位」后选「双脉冲」。[机械信标](assets/examples/beacon.html) 可检查硬表面关节。[赤狐 · 烬](assets/examples/ember.html) 可切换命中、格挡与落空。把 HTML 交给对方即可旋转、慢放、查权重和保存 GLB，需支持 WebGL 2 的浏览器。

**开始制作**　令 `D` 为本文件所在目录。先读[命令手册](references/commands.md)，执行 `python3 "$D/scripts/studio.py" doctor`。在新路径运行 `python3 "$D/scripts/studio.py" pilot --out ./pilot-01`，可用随包样件走完穿戴、手指、动作检测、导出和验收，打开 `pilot-01/aster.html` 查看。[样件复现与授权](references/pilot.md)。不必为使用这一入口安装九套软件，也不上传工程。

## 从哪一步开始

| 输入或目标 | 先做什么 | 按需查阅 |
| --- | --- | --- |
| 一句话、原画、三视图 | 确认比例、关节、剪影与动作。标出不可见部分的假设 | [从零建模](references/modeling.md) |
| 需要选工具或接文件 | 按体型、授权、硬件、导出格式选一个起点。已有动作优先保留 | [九项工具的接入与取舍](references/ecosystem.md) |
| Humanoit、MPFB、Charbaby 的人形 GLB | `human-check` 分清身体和表情运动，查来源、占位、跳过项与适用骨架 | [人形入库](references/human-check.md) |
| 量体与服装纸样 | `pattern-check` 查裁片、缝线和单位，再做垂坠与穿戴 | [纸样检查](references/pattern-check.md) · [点选缝线](assets/examples/seabreeze.html) |
| 无骨静模 | `inspect` 看比例、连通、朝向和部件，`landmarks` 定骨点，`check-plan` 后 `bind`，用 `pose-test` 试弯 | [绑骨](references/rigging.md) · [标骨演示](assets/examples/landmarks.html) |
| 已有骨架、表情或动作 | 记录初始骨名、静姿、权重、材质与最坏一帧。保留控制母版 | [既有资产](references/existing-rigs.md) |
| 服装、护甲、头发 | 已对齐的服饰用 `fit-wear`。发丝转几何用 `hair-cards`。保留原始卡片 GLB，导出后按需 `restore-atlas` | [穿戴](references/wear.md) · [发片](references/hair-cards.md) · [四图集](references/atlas.md) |
| 动作换角色 | 用 `bake-fk` 生成独立无约束动作骨架。EL 的候选表先 `map-check`，查清根位移和父链再 `retarget` | [控制骨烘焙](references/bake-fk.md) · [映射预检](references/map-check.md) · [动作迁移](references/retarget.md) |
| 持物或手势 | 先确认肘腕，再 `finger-map` 校准局部轴，`finger-layer` 烘焙到动作副本。腕部和对侧必须保持 | [手指层](references/fingers.md) |
| 僵硬、打空、反馈太淡 | 先关特效，用 `motion-scan` 查接地、触点与收势，再分结果安排挂点和声画 | [动作](references/motion.md) · [实时特效](references/art-effects.md) |
| 出图、验收、适配手机 | `sheet` 查四面，`export` 后 `gate` 验具体要求，`review` 做单文件演示 | [四视图](references/look-sheet.md) · [交付检查](references/gate.md) · [移动端](references/quality.md) |

## 制作与复验

1. 读[制作单](assets/brief.md)。区分角色母版、游戏版本、预览特效和程序判定。缺少不影响开工的细节时写明假设。只从可信位置读取本地资源，关闭工程附带脚本。外部插件独立使用，逐项核对素材条款。
2. 让中性姿态、形体截面、衣物间隙与骨点共用定位依据。看正侧背和斜面剪影。眼球、刀和装甲围绕真实支点转，肩胯、翼膜和衣摆用连贯渐变。发现夹肉先查轴向、关节、环线与候选骨，再调权重。
3. 控制骨与输出骨分开。换装和握持各建副本。对位、抬臂、深蹲、交叉、转身、接触、收势均要看。记录姿势与问题帧，用同一姿势回测。把可量测的错误写成断言、探针或交付计划。
4. 每招先有一条识别度高的主轨迹。由求解后的世界挂点驱动主光、次级粒子和衰减。命中、格挡和落空分开。实际碰撞由游戏判定。说明哪些演出在预览器中运行，保留特效配置和源码。
5. 按角色实际解剖写 `rig-delivery/1`，在导出前定骨链、动作、阈值与预算。检查输出的活动蒙皮、真正带权的骨骼、动作角度和时长。头发摆动不能代表手臂出招。警告逐条处理，不完整就保留未验证项。新场景回读模型，检查触点与极限姿势，浏览器实测交互并区分模拟和真机。

## 可复用工程

- [巡航员母版](assets/examples/aster.blend) 与[制作脚本](scripts/aster_example.py) 演示 53 骨人形、胸甲、双手与手指对照。[机械信标源文件](assets/beacon.pipe) 展示刚性层级和旋转。
- [赤狐母版](assets/examples/ember.blend) 从[三视图](assets/ember-concept.png)到分件网格、32 骨、待机、格挡和双斩。看[截面建模](scripts/sculpt_ember.py)和[两段 IK](scripts/animate_ember.py)。[修正前后](assets/examples/compare.html) · [关节试弯](assets/examples/pose.html)。
- [星潮鳐](assets/examples/ray.html) 展示翼膜、长尾与离体星屑。[母版](assets/examples/ray.blend) · [脚本](scripts/ray_example.py)。
- [月灯水母](assets/examples/moon.html) 展示八条触须的延迟运动、发光星粒与四处漂迹。[母版](assets/examples/moon.blend) · [造型单](assets/moon-brief.md) · [脚本](scripts/moon_example.py)。

## 交付

示例脚本复现特定角色。换角色需重定形体、骨点、材料、动作与检查标准。按约定交付可编辑母版、骨点或映射、GLB、特效源文件与配置、检查记录和可直接打开的演示。给出最值得看的动作、操作说明与限制。剔除私人路径和凭据，保留必要署名与许可。其他可选协作工具见[扩展清单](references/tools.md)。
