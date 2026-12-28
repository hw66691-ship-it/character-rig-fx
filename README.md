[![Character Rig FX · Blender 与 Codex 角色制作室](docs/media/cover.png)](https://hw66691-ship-it.github.io/character-rig-fx/)

# Character Rig FX · 角色制作室

[**在线演示**](https://hw66691-ship-it.github.io/character-rig-fx/)　·　[**下载 Skill**](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/character-rig-fx.zip)　·　[九项工具实测报告](https://github.com/hw66691-ship-it/character-rig-fx/releases/download/v2.0.0/character-rig-fx-research.zh-CN.pdf)　·　[English](README.en.md)

**用 Blender 制作角色，在浏览器里逐帧验收。** 这套 Codex Skill 把骨骼绑定、蒙皮、动作重定向、握持和打击特效放进同一条制作流程。把单个 HTML 发给合作者，对方就能转动模型、查看骨架、检查权重，或保存演示里的 GLB。

## 先看一刀是怎么打中的

[![赤狐挥刀。刀尖的弧线跟随骨骼，火星出现在实际接触帧](docs/media/ember.gif)](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ember.html)

[打开赤狐 · 烬](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ember.html)，点 **命中** 定位到第 0.46 秒，再切到 **格挡** 和 **落空**。留意第 0.82 秒的第二段命中只在哪个分支出现。关掉特效，可以单独检查刀尖的轨迹。

## 同一帧，单独换手势

| 张手 · 第 40 帧 | 握持 · 第 40 帧 |
| :---: | :---: |
| [![张手特写](docs/media/hands0.jpg)](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html) | [![握持特写](docs/media/hands1.jpg)](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html) |

[打开巡航员 · 星槎](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html)，在 **张手特写** 和 **握持特写** 之间切换。相机和时间保持一致。对这份样件的 61 帧逐帧比较，只有右手的 15 根指骨改变，其余 38 根骨骼保持原动作。完整过程见[样件复现](references/pilot.md)。

## 选一个起点

| 现在有什么 | 可以先试 | 对应制作步骤 |
| --- | --- | --- |
| 设定图或无骨静模 | [双视图标骨](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/landmarks.html) · [关节试弯](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/pose.html) | [建模](references/modeling.md) · [骨点、蒙皮与试弯](references/rigging.md) |
| 已有角色和表演 | [同帧手势](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html) · [六视角对照](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/compare.html) | [保留母版](references/existing-rigs.md) · [重定向](references/retarget.md) · [手指层](references/fingers.md) |
| 战斗动作 | [赤狐双斩](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ember.html) | [动作检查](references/motion.md) · [特效事件](references/art-effects.md) |
| 翼膜、长尾或触须 | [星潮鳐](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ray.html) · [月灯水母](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/moon.html) | [非人形骨链](references/rigging.md) · [导出验收](references/gate.md) |
| 服饰、头发、机械件 | [交互纸样](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/seabreeze.html) · [巡航探灯](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/beacon.html) | [穿戴](references/wear.md) · [发片](references/hair-cards.md) · [转轴检查](references/pilot.md) |

## 安装与使用

**只看演示**　用支持 WebGL 2 的浏览器[打开演示库](https://hw66691-ship-it.github.io/character-rig-fx/)。离线使用可下载 [aster.html](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/aster.html) 或 [ember.html](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/ember.html)，保存到本地后双击打开。预览无需安装 Blender、Python 或 Node。

**在 Codex 里制作**　下载 [character-rig-fx.zip](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/character-rig-fx.zip)，解压后把整个 `character-rig-fx` 文件夹放进 `~/.codex/skills/`。确认入口是 `~/.codex/skills/character-rig-fx/SKILL.md`。已有旧版时先把原目录移到其他位置保留。新开会话，附上设定图或模型，试试这条指令。

> 用 $character-rig-fx 检查这个角色，保留原件。先完成骨架和蒙皮，做一个待机和一次攻击。检查握点、脚滑和接触帧。给我可编辑的 Blender 母版、GLB、检查报告和能逐帧看的离线演示。

**直接跑命令**　制作需要 Python 3.9+ 和 Blender。以下命令从安装目录运行。也可克隆本仓库后直接在仓库根目录运行后三行。请使用新的输出目录。

~~~sh
cd "$HOME/.codex/skills/character-rig-fx"
python3 scripts/studio.py doctor
python3 scripts/studio.py pilot --out ./pilot-01
python3 tests/pilot_roundtrip.py ./pilot-01
~~~

打开 `pilot-01/aster.html` 查看结果。`pilot` 默认使用随包工程，在本地完成胸甲穿戴、右手动作、导出和检查。可编辑工程与预览配置会同时保留。GLB 包含模型、蒙皮与动作，粒子和分支反馈由网页播放器实现。

## 开发与复验

- [Skill 入口](SKILL.md) · [23 条命令手册](references/commands.md) · [九项工具的接入与取舍](references/ecosystem.md)
- [验证范围与复测步骤](docs/verification.md) · [发布记录](CHANGELOG.md) · [反馈与贡献](CONTRIBUTING.md)
- [第三方素材及许可](THIRD_PARTY_NOTICES.md) · [完整发布包与校验值](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest)

制作流程在 macOS ARM64、Blender 5.2.2 LTS 上复验。浏览器测试使用 Chrome 与 Playwright WebKit 的桌面和触控模拟窗口。其他设备请先用随包样件核对导出和播放效果。
