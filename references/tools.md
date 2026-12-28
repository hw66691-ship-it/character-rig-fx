# 可以组合的技能与工具

先看[九项工具接入与实测](ecosystem.md)。本页为扩展阅读，旧清单查阅于 2026-12-27，九项工具更新于 2026-12-28。链接指向上游，使用前先核对版本、许可证、需读取的工程和写入位置。不要把第三方整库、访问凭据、后台服务或来历不明的脚本当成必要依赖。

## 随包能做什么

- 本包使用 Blender 后台 Python 和 NumPy 制作示例，使用 [Blender glTF 导入导出](https://github.com/KhronosGroup/glTF-Blender-IO) 读写运行时角色。随包内置 [Three.js r180](https://github.com/mrdoob/three.js/tree/r180) 的选用模块、GLTFLoader、OrbitControls、RoomEnvironment，MIT 许可在 runtime.js 和预制页面内。网页可直接离线打开，无需另装 npm。
- 编写时使用 Codex 的 skill-creator 组织目录和验证技能，imagegen 制作赤狐概念参考，插件管理用于查找可用连接。建模代码独立构造真实网格。没有把原项目的模型、贴图、专用包格式、声音或用户工程打进技能。下列外部 Skill 作为可选衔接。随附巡航员用到的公开数据与动作许可见[样件来源](pilot.md)。
- 使用方法参见 [Codex Skill 结构](https://developers.openai.com/codex/skills/) 和 [官方安装器目录说明](https://github.com/openai/skills/blob/main/skills/.system/skill-installer/SKILL.md)。把整个 character-rig-fx 文件夹放进用户的 $CODEX_HOME/skills，默认是 ~/.codex/skills。重启或新开 Codex 后用 $character-rig-fx 指名。只复制 SKILL.md 会丢失脚本和预览器。

## 按遇到的瓶颈接入

| 在哪一步需要帮助 | 可选技能 | 交接数据与复验 |
| --- | --- | --- |
| 异形动物、飞行体和肌肉走向 | [creature-artist](https://github.com/arjun988/blender-skills/blob/main/.claude/skills/creature-artist/SKILL.md) | 从轮廓、承重和动作推关节。其交互路径依赖运行中的 Blender 和 MCP，离线可借鉴造型检查方法。将最终骨点写回 rig-plan/1 |
| 高模变低模，UV 密度不一致 | [blender-retopology-uv](https://github.com/EL4CTEO/blender-skills/blob/main/skills/blender-retopology-uv/SKILL.md) | 给独立副本及轮廓保护区，回收布线和贴图。已有表情和权重时先试一处形变，确认可转移 |
| 需要动画师用的控制手柄、Rigify 或极端姿势测试 | [blender-character-rigging](https://github.com/EL4CTEO/blender-skills/blob/main/skills/blender-character-rigging/SKILL.md) | 先手工适配元骨架，检查关节轴和四肢弯曲方向。保留控制母版并另做导出骨架。不可用自动缩放替代关节对齐 |
| 动捕、曲线、约束烘焙、根运动 | [blender-animation](https://github.com/EL4CTEO/blender-skills/blob/main/skills/blender-animation/SKILL.md) | 交接源动作时基、目标骨链和接触表，回收烘焙片段，再用 motion-scan 测脚滑与触点 |
| 接网页游戏、着色器、混合和加载 | [Three.js Skills](https://github.com/CloudAI-X/threejs-skills) 的 threejs-animation、threejs-shaders、threejs-loaders | 指定实际 Three 版本和渲染后端，交接 GLB、挂点表、计时事件与同帧截图。不要把新版 API 直接拼进旧运行库 |

EL4CTEO 的三项技能需配套 [blender-core](https://github.com/EL4CTEO/blender-skills/tree/main/skills/blender-core)。仅复制某一份 SKILL.md 无法调用它的后台脚本。可另读 [combat-animation](https://github.com/arjun988/blender-skills/blob/main/.claude/skills/animation/references/combat-animation.md) 的动作分段，按秒换算自己的帧率，命中以实际判定为准。

## 什么时候值得启动额外工具

- Blender 内置 [Rigify](https://github.com/blender/blender/tree/main/scripts/addons_core/rigify) 适用于需要反复手调姿势的控制层。元骨架、生成骨架和游戏形变骨分开保存。装配后检查手腕、脚掌、极向控制器、扭转与形变骨是否绑对。
- [Khronos glTF Validator](https://github.com/KhronosGroup/glTF-Validator) 可对照 [glTF 2.0 规范](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) 复核互通性。它不评价眼神、力度、穿插、轮廓和重量感。
- 需要反复看 Blender 当前窗口并直接调姿时，可评估 [MCP for Blender](https://github.com/ahujasid/mcp-for-blender)。它允许执行 Python。使用时只连接可信本地实例，核对安全设置和遥测，保存工程副本。批处理与离线网页无需该服务。
