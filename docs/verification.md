# v2.0.0 验证记录 · Verification

[中文](../README.md) · [English](../README.en.md) · [可下载的完整记录](https://github.com/hw66691-ship-it/character-rig-fx/releases/download/v2.0.0/verification.json) · [发行文件校验值](https://github.com/hw66691-ship-it/character-rig-fx/releases/download/v2.0.0/SHA256SUMS)

## 在同一帧核对三种视图

| 模型 · Shaded | 骨架 · Rig | 胸椎影响 · Weights |
| :---: | :---: | :---: |
| ![Aster with armor](media/aster.jpg) | ![Aster armature](media/aster-rig.jpg) | ![Influence of spine_03](media/aster-weights.jpg) |

在[星槎演示](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html)中选择「双脉冲」，定位到 0.67 秒。切换「骨架」与「权重」时保留镜头，核对右手前送时胸甲是否被手臂带走。权重视图仅表示所选骨骼对网格的影响。

## 这次检查了什么

| 项目 | v2.0.0 结果 | 复查依据 |
| --- | --- | --- |
| 工程完整性 | 6 份 Blender 工程在 5.2.2 LTS 中重新打开，网格、顶点和面数量、骨骼列表、动作列表与发布前相同 | [可编辑样件](../assets/examples/) · [制作套件](../assets/aster-kit.blend) |
| Python | 81 项通过，包含外部发片样件。未提供该样件的机器会跳过该项 | [测试目录](../tests/) |
| 动作 | 对照 61 帧手势，导出前后复查 17 对姿势。样件最大双向最近顶点距离约 0.00165 mm | [回读脚本](../tests/pilot_roundtrip.py) |
| 分支特效 | 3 条分支，正向与反向各检查 4,080 个时刻，记录 45 次事件派发 | [事件表](../assets/attack.cues.json) · [测试](../tests/test_cues.cjs) |
| 格式 | 从 6 个播放器保存 GLB，Khronos glTF Validator 报告均为 0 错误、0 警告。Aster 有 9 条未使用对象的信息提示 | [验证 JSON](https://github.com/hw66691-ship-it/character-rig-fx/releases/download/v2.0.0/verification.json) |
| 浏览器 | Chrome 和 Playwright WebKit 均通过 1280×800、390×844、320×640、844×390 四种窗口的操作检查 | [交互测试](../tests/preview_test.cjs) |
| 编辑辅助 | 骨点页导出 32 根骨骼，纸样页检查 10 对接缝联动，对照页检查 6 组视角 | [标骨](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/landmarks.html) · [纸样](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/seabreeze.html) · [对照](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/compare.html) |

这组数值只适用于上述样件和环境。双向最近顶点距离允许 UV 接缝拆点，不能证明拓扑完全相同。接触感、服装穿插、发丝透明度仍需要在目标引擎和设备中复查。浏览器触控模拟没有测量真机帧率。

## 最小复测

从解压后的 Skill 目录运行，使用全新的输出路径。第一条命令在缺少 Blender 或外部样件时会显示跳过项。反例测试会主动触发检查失败，以测试进程的退出码和最后的 unittest 汇总为准。

~~~sh
python3 -B -m unittest discover -s tests -v
node tests/test_cues.cjs
python3 scripts/studio.py doctor
python3 scripts/studio.py pilot --out ./pilot-verify
python3 tests/pilot_roundtrip.py ./pilot-verify
~~~

- 环境为 macOS ARM64、Python 3.9.6、Blender 5.2.2 LTS。`BLENDER` 可指定 Blender 可执行文件路径。只看网页演示无需安装这些工具。
- `node tests/test_cues.cjs` 使用 Node 内置模块。交互测试另需 Playwright 和对应浏览器。见[完整命令手册](../references/commands.md)。
- `ATLAS_SAMPLE_DIR` 可指向包含 `synthetic.glb` 与 `reimport.glb` 的 Mesh-2-Hair 外部样件目录。独立手指库测试需要包含左右手的完整上游文件。详见[上游接入记录](../references/ecosystem.md)。
- 公开包未附第三方插件、完整手势库、照片重建模型或通用布料模拟器。`pilot` 不需要联网或安装上述工具。

## Release integrity

The Skill ZIP contains one top-level `character-rig-fx/` folder. From a clean Git checkout, run `python3 tools/build_release.py` to create `dist/character-rig-fx.zip`. The builder checks packaged Markdown links and reads back every archived file. It refuses to overwrite an existing ZIP. Compression can vary across zlib versions.

From a directory containing all five release files and `SHA256SUMS`, run `shasum -a 256 -c SHA256SUMS` on macOS or `sha256sum -c SHA256SUMS` on Linux. Use the published hashes to verify the downloaded files.
