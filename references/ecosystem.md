# 九项工具怎样接入同一个角色工程

2026-12-28 查阅。以下是各项目在此流程中的最合适用途和复查方法。除随包注明的开放数据和节选动作，外部工具均按需使用。安装、导入素材与发布导出物分别核对来源和许可。固定提交用于复现，换版本后先在副本复测。

## 先做判断

- **已有成品**　优先 `inspect` 并复现问题帧。改手势时不用重新捏人，换衣服时不用重绑身体。控制母版、导出副本和预览工程分开。
- **新建人形**　常规人形选 MPFB。美术需要边看边捏时可用 Humanoit。需要按授权照片拟合才评估 Charbaby。
- **异形和怪物**　先设计承重和运动方式。近似四足、鸟、鲨可从 GameRig 模板试起。多翼、长尾、无脊椎见[自定义骨点](rigging.md)。机械件可先用 Bob。
- **验收**　先比肩胯、握点和接地。再看拖尾、冲击和音效时点。保存关节映射、动作用时、极限帧、绑定报告、GLB 及[离线演示配置](../assets/aster.preview.json)。

## 01　Bob · 原创机械件、结构变体、灯光草案

[上游 v1.3.3](https://github.com/Bndrwe/bob/releases/tag/v1.3.3) · [语言规格](https://github.com/Bndrwe/bob/blob/7534cf796d80b7f8e25a39d527825c07d521bb35/src/spec.txt) · [绑定顺序测试](https://github.com/Bndrwe/bob/blob/7534cf796d80b7f8e25a39d527825c07d521bb35/bench/test_rig.py#L416-L427)

本机运行 arm64 文件，共 1,251,712 字节。该体积指单个引擎，作品、贴图和 Blender 单独计算。适合脚本迭代。[信标](pilot.md)采用米、Z 向上和真实旋转支点。对已绑定部件追加几何变换的对照中，命令能结束，输出却没有蒙皮。把变换前置，用 `gate` 校验骨链和转角。引擎采用 MIT，随包保留原创脚本，未含引擎。

## 02　Humanoit · 浏览器捏人、衣装与表情

[使用条件](https://github.com/azakhary/humanoit/blob/b802c2a8429c640fa871c23e3491e76a5778f9f4/README.md#L51-L63) · [导出路径](https://github.com/azakhary/humanoit/blob/b802c2a8429c640fa871c23e3491e76a5778f9f4/src/rig/local.js#L65-L117) · [资产清单](https://github.com/azakhary/humanoit/blob/b802c2a8429c640fa871c23e3491e76a5778f9f4/LICENSES.md)

从[游戏骨架模块](https://github.com/azakhary/humanoit/blob/b802c2a8429c640fa871c23e3491e76a5778f9f4/src/rig/game.js#L78-L126)实测 4 种命名与保留或移除扭转骨的 8 个配置。合成骨架保留 52 或 60 根骨，挂件位置不变。另 8 个缺骨和重名反例均停止。未安装内容包。可用[人形入库](human-check.md)复核主链。源码预览需 Node ≥22.12 及独立内容包。保留可编辑的 .humanoit、镜头与标尺。导出前检查下颌、牙齿、眼球、发际线与衣物。当前外观选 Rigged model。要身体片段，选择 Animation rig，先 Build rig 再选动作及时段。Three.js 先试 Portable · 4 weights。Game-ready GLB 可输出 A 姿简化骨架和面部形态键。单有[表情动画](https://github.com/azakhary/humanoit/blob/b802c2a8429c640fa871c23e3491e76a5778f9f4/src/studio/rig-export.js#L294-L325)不能证明身体在动。检查指定肩、腕、足骨运动。MIT 代码之外，素材和导出数据另有条件，勿把内容包或配对信息随作品转发。

## 03　Charbaby · 授权照片的人形拟合实验

[前提](https://github.com/directed-games/charbaby/blob/cc93f6225e5e929a9e40f76e92c49c9fb28e04a9/README.md) · [最终导出](https://github.com/directed-games/charbaby/blob/cc93f6225e5e929a9e40f76e92c49c9fb28e04a9/blender/apply_hair.py#L255-L264) · [占位分支](https://github.com/directed-games/charbaby/blob/cc93f6225e5e929a9e40f76e92c49c9fb28e04a9/src/charbaby/mcp_server.py#L157-L179) · [依赖许可](https://github.com/directed-games/charbaby/blob/cc93f6225e5e929a9e40f76e92c49c9fb28e04a9/LICENSES.md)

核对流程与六份[发片样本](https://github.com/directed-games/charbaby/tree/cc93f6225e5e929a9e40f76e92c49c9fb28e04a9/benchmarks/hair/library/v5)，未跑照片重建。优先同一姿态的正、斜、侧、背四图。主验证环境为 Windows 与 NVIDIA，开发版本 Blender 5.3，默认底模依赖 MPFB2。保留 04_hair/character_final.blend 和 05_eval 的对照图与指标。源中两处导出都关闭动作。本机实测上游网格查找函数，空工程回退到 554 顶点和 1,104 三角的 synthetic_preview_humanoid。用 [human-check](human-check.md) 检查来源与导出记录。发现文件也要查退出码、three 检查及实机打开结果。六份发片都有两秒 WindSway，均能过普通结构检查，均未通过巡航员的人体计划。不要以附件、表情或转台充当角色招式。

## 04　MPFB · 可反复修改的标准人形底模

[扩展 2.0.18](https://github.com/makehumancommunity/mpfb2/releases/tag/v2.0.18) · [游戏骨架数据](https://github.com/makehumancommunity/mpfb2/blob/v2.0.18/src/mpfb/data/rigs/standard/rig.game_engine.json) · [许可分层](https://github.com/makehumancommunity/mpfb2/blob/v2.0.18/LICENSE.md)

已在 Blender 中实际使用其游戏架、网格组和权重制作[巡航员](pilot.md)。通过辅助几何中心定位，按同版顶点编号和单位转入。先定五官、肢体、手掌和服装轮廓，再设骨架和衣物。保留身体形变的可编辑版本，导出副本移除看不到的辅助面。此处实测为数据适配，未覆盖扩展的全部面板。程序 GPL，仓库所列随附素材 CC0。其他下载物另查。

## 05　Mesh-2-Hair · 从发型体积到曲线与发片

[固定版本](https://github.com/vibegameengine/mesh-2-hair/tree/7024f0399b3382e0c490a2a0fcf12e113f9886e9) · [图集映射](https://github.com/vibegameengine/mesh-2-hair/blob/7024f0399b3382e0c490a2a0fcf12e113f9886e9/packages/plugin-mesh2hair/src/mesh2hair/hairCardsExporter.ts#L2899-L2913)

原工具需要头部、已有发型体积、UV 和贴图等输入。在副本上分离皮肤颜色，优先将发型回接原脸和表情。完整 WebGPU 编辑器另装。实测上游纯导出函数，96 条合成曲线转出 15 张发片、480 三角面、四张 512² 贴图。没有骨架。Blender 回转只保留一张图，`restore-atlas` 对照源图与 UV 补回三个通道。用原着色器重新接线。另有[本地几何发片](hair-cards.md)和[恢复说明](atlas.md)。短发绑定头骨，长发做根部跟随与末端链。主插件 MIT，编辑器子模块 GPL，分别核对。

## 06　GarmentCode · 有尺寸和裁片需求时使用

[样例流程](https://github.com/maria-korosteleva/GarmentCode/blob/3b3c23cff7fb541238da3bfa3dbe8263ab8a97eb/test_garmentcode.py) · [安装说明](https://github.com/maria-korosteleva/GarmentCode/blob/3b3c23cff7fb541238da3bfa3dbe8263ab8a97eb/docs/Installation.md) · [定制 Warp 的第 3.3 节](https://github.com/maria-korosteleva/NvidiaWarp-GarmentCode/blob/63baf6855efdd89b2834b74640f84b3bb0d86b50/LICENSE.md#L21)

保留量体与款式 YAML、纸样、边序和缝合关系。确认单位、左右和弧线，复核拼接长度，再进行缝合、垂坠与重拓扑。主仓 MIT，示例人体、仿真和特定依赖另有条款。定制 Warp 限研究或评估。商业工程可用许可清楚的纸样与独立获准的布料工具。[纸样检查](pattern-check.md) 实测四份上游纸样、32 片、268 边、110 条缝合。未运行完整仿真。`fit-wear` 只接收已对齐的三维服装，见[穿戴与错绑排查](wear.md)。

## 07　GameRig · 适合持续调姿的控制母版

[GameRig 2.1](https://github.com/Arminando/GameRig/tree/v2.1) · [根骨处理](https://github.com/Arminando/GameRig/blob/v2.1/gamerig_generate.py#L47-L65) · [许可](https://github.com/Arminando/GameRig/blob/v2.1/LICENSE.txt)

在独立 Blender 5.2.2 进程中通过 Rigify 创建了基础人、全人、基础四足、马、狼、猫、鸟、鲨鱼八种模板。每个变形骨层级都能归一到单根，控制层仍有多个顶层骨。先拟合元骨架，再使用 GameRig 生成，避免重复造 root。预置根在对照中曾多出 root.001。核对骨架数量、根名和父链。控制母版可用 [bake-fk](bake-fk.md) 烘焙独立动作。模板成功只说明生成成立。必须给实际网格做权重、表演与导出检查。GPL 插件独立安装。

## 08　Handcraft · 手指精演与持物

[已测版本](https://github.com/kevintngo/handcraft/tree/af2c578e6489afe88bf5dcc092a5da5cac11be68) · [物件交互](https://github.com/kevintngo/handcraft/blob/af2c578e6489afe88bf5dcc092a5da5cac11be68/library/interactions.md) · [许可](../assets/handcraft-license.txt)

实读库中 64 种动作，按左右手与手指层、腕层共 256 片段。47 条独立时间轴的 8,177 个间隔符合 60 Hz 采样。游戏帧率另测。选单手手指层以保留表演的手腕轨迹。用[校轴与烘焙](fingers.md)检查解剖方向。最后核对抓住道具的帧、虎口、指尖、释放帧和道具运动。样件只分发右手节选及署名。

## 09　Blender Skills · 通用工序覆盖最广

[2.1.3 的技能树](https://github.com/EL4CTEO/blender-skills/tree/v2.1.3/skills) · [工具发现规则](https://github.com/EL4CTEO/blender-skills/blob/v2.1.3/skills/blender-core/scripts/run_in_blender.py#L64-L81) · [导出骨架](https://github.com/EL4CTEO/blender-skills/blob/v2.1.3/skills/blender-character-rigging/scripts/rigify_build.py#L83-L152) · [重定向](https://github.com/EL4CTEO/blender-skills/blob/v2.1.3/skills/blender-animation/scripts/retarget.py#L90-L109)

核对 28 个技能目录和 45 个可发现的后台工具。[上游 2.1.3](https://github.com/EL4CTEO/blender-skills/blob/v2.1.3/README.md)列出 Blender 5.2 LTS 和 5.3，原生高斯泼溅功能需要 5.3。本轮在 5.2.2 实测模板生成、导出代理、骨架检查和重定向子集。导出代理可能重新指定蒙皮修改器和顶点组。使用副本，记录变更清单。基础人 36/36 自动配对仍有 6 项来自非变形源骨、10 项直接父链不匹配。显式写出方向，运行 [map-check](map-check.md) 后复核根位移，避免角色原地滑行。两侧独立烘焙、核对 36 对骨、明确平移通道后，实测保留了对照中丢失的 0.25 米根位移。通用场景、UV、材质、灯光可选用上游相应模块，已有角色的特效和验收继续使用本技能。MIT 工具未整体转载。
