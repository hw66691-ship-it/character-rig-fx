# 将已求解动作转成独立 FK 骨架

`bake-fk` 从一个本地 `.blend` 的活动场景逐整数帧读取骨骼求解结果，另存只含单根骨架和一个动作的 `.blend`。适合从 GameRig、Rigify 或已跟随控制骨的导出骨架提取动作。原始模型、权重、材料、控制器、驱动和约束留在原工程。新文件用于检查和重定向，本身没有角色网格。

## 先用自己的控制工程

在控制工程副本上选好动作、NLA 开关、IK、根运动及起止帧，启用姿态位置，保存后退出 NLA 片段编辑。若它依赖外部 Python 才能解算，请在可信创作环境里先把必要运动烘焙成可独立求值的状态。后台始终禁用自动执行。

先运行 `python3 scripts/studio.py inspect ./solved.blend --out ./source.json`，核对骨架对象名、控制根与变形骨。示例计划 `step-plan.json` 对应 GameRig 的简单人形。

```json
{
  "schema": "bake-fk/1",
  "armature": "rig",
  "root": "root",
  "action": "QuarterStep",
  "frames": [1, 13],
  "output_armature": "CleanRig",
  "strip_prefix": "DEF-"
}
```

```sh
python3 scripts/studio.py bake-fk ./solved.blend \
  --plan ./step-plan.json --out ./step-fk.blend
python3 scripts/studio.py inspect ./step-fk.blend --out ./step-scan.json
```

默认报告为 `step-fk.json`，可用 `--report ./step-check.json` 指定。所有输出必须用新文件名。临时文件回读通过后才会写出结果。输出没有网格，检查时 `mesh_count=0` 符合预期。

| 计划字段 | 用法 |
|---|---|
| `armature` | 活动视图层中精确匹配的骨架对象名。可直接用控制骨架，也可用已求解的 `GAME_rig` |
| `root` | 一根无父级的源运动根，可为非变形骨。不要把 `MCH-` 跟随辅助根或角色骨盆随意当成运动根 |
| `action` | 新动作的名称。脚本读取源场景当前求解结果，**不会按此名称切换源动作** |
| `frames` | 两个递增整数，包含首尾帧。负起始帧在新文件平移至第 1 帧，时长和原帧率不变。报告分别列 `frames` 和 `output_frames` |
| `output_armature` | 可选，新骨架名，默认 `BakedFK` |
| `strip_prefix` | 可选，精确剥离一次名称前缀，默认保留骨名 |
| `rename` | 可选，源骨名 → 最终骨名。优先于前缀处理。重名或被 Blender 截断会中止 |
| `parents` | 可选，源骨名 → 源父骨名，均使用重命名前的名称。用于明确跨越控制器后的直接父级 |
| `allow_bbone_frames` | 默认 false。只有明确接受丢弃多段 B-Bone 曲线蒙皮时才设 true，输出只保留刚性骨坐标和首尾姿态 |

## 选择层级

输出保留选定根和所有 `use_deform` 骨，默认向上查找最近保留的祖先。独立的单条变形链会接到选定运动根。出现多条独立变形链时，必须给每条链头指定 `parents`。脚本对所有父级查存在性和环。若需要保留非变形挂点，请先在工作副本中建立可单独验收的导出骨架。

下列补充字段只适用于本次 Blender 5.2.2 内置 Rigify 的默认 `basic_human`。这里有 10 根链头需要配父级，另有 22 根多段 B-Bone。请对照自己的静止骨架逐项核实。

```json
{
  "allow_bbone_frames": true,
  "parents": {
    "DEF-pelvis.L": "DEF-spine",
    "DEF-pelvis.R": "DEF-spine",
    "DEF-thigh.L": "DEF-spine",
    "DEF-thigh.R": "DEF-spine",
    "DEF-shoulder.L": "DEF-spine.003",
    "DEF-shoulder.R": "DEF-spine.003",
    "DEF-breast.L": "DEF-spine.003",
    "DEF-breast.R": "DEF-spine.003",
    "DEF-upper_arm.L": "DEF-shoulder.L",
    "DEF-upper_arm.R": "DEF-shoulder.R"
  }
}
```

## 验收与重定向

1. 查看 `root_source` 和 `root_output` 的世界坐标起点、终点、位移向量 `delta` 和累计路程 `length`。往返动作的净位移可为零，累计路程仍应符合预期。`static_pose=true` 表示采样区间没有明显的骨骼运动，请检查源动作和帧段。
2. 查看 `verification` 的最差帧、骨名、首尾位置误差与旋转弧度误差。临时文件保存后会重新打开并逐帧逐骨验证。位置容差为静止骨架范围乘以 0.00002，最低为 0.0000001 个场景单位，精确值见 `unit_tolerance`，旋转容差为 0.00005 弧度。`max_position_error` 使用场景单位，`max_position_error_m` 按 `meters_per_unit` 换算。
3. 用 [映射预检](map-check.md) 检查两个干净 FK 清单。`root` 使用报告中的输出根名，`translate` 中列出其余实际有位移的输出骨，每项分别传一次 `--translate`。IK 和跨辅助层求解后的局部平移有时包含手腕或前臂。只保留根平移会损失接触位置。目标连接父尾的骨不能接收任意位移。
4. 人工核对映射草稿，按 [重定向](retarget.md) 迁入已绑定且无约束的目标副本，核查 `ignored_translations`，再量脚底与道具漂移。父链、骨长或朝向不同的目标需要额外动作修正。此工具不负责重新绑定网格或替换原件。

## 已测范围与限制

- 采样使用依赖图求值后的骨矩阵。源对象的固定正均匀缩放纳入静止骨长，第一帧对象朝向和位置纳入静止骨架，随后对象运动归到根和局部通道。输出对象使用单位矩阵，原帧率及单位设置保留。
- 输出按整数帧保存四元数和必要的位移键。四元数相邻键保持同半球，采用线性插值。帧间轨迹、形态键、布料、物理模拟、曲线蒙皮和渲染效果不在此验证范围内。请先缓存非确定性模拟。
- 镜像、奇异变换、显著剪切或缩放、失效驱动或约束、场景时间重映射、缺失根、错误父链都会阻止交付。严格的刚性检查不能替代目视检查。模型依赖缺失但未被 Blender 标记为无效时，仍需人工确认。
- Blender 5.2.2 LTS 实测 GameRig 简单人形 222 骨，提取 36 骨，13 帧共 468 组姿态。根沿 X 平移 0.25 个单位。再经独立 EL 代理和原 FK 重定向，对比 35 根变形骨的逐帧首尾坐标，最大欧氏距离约 0.00000067 个单位。母版与代理的非形变根长度不同，根只比较头部位置和方向。
- 离线复测执行 `python3 tests/bake_fk_test.py`。如需保留检查文件，使用 `python3 tests/bake_fk_test.py --out ./new-bake-fixture` 并提供新目录。测试从零创建含约束、辅助根、既有蒙皮、负起始帧、单位换算及对象运动的工程，核对原件未改变，并执行检查、映射和重定向。无需安装插件或下载模型。
