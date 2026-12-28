# 在现有动作上烘焙单手握姿

适用于已有肩、肘、腕动作的本地 Blender FK 角色。样件可直接用[随附的右手握持](../assets/takehold-right.glb)（[许可](../assets/handcraft-license.txt)）。其他动作请提供有权使用的 [Handcraft](https://github.com/kevintngo/handcraft) 仓库文件 `library/hands.glb`。工具离线读取所选动作的 15 条手指旋转曲线。手腕轨、另一只手、参考网格和库中其他动作均不导入。随包只节选 TakeHold_r，保留原始 60 Hz 的 15 条指骨旋转轨。

## 先准备角色和计划

1. 用 `inspect` 核对骨架对象名、动作名和父子层级。选择一个已绑定到该对象活动槽或 NLA 片段的单槽、单层本地 Action。保留未改动的输入。
2. 复制[右手模板](../assets/finger-plan.json)。改 `armature`、`base_action`、`output_action` 和 `wrist`。新动作与轨道不能重名。源动作 `TakeHold_r` 是右手握紧，`TakeHold_l` 是左手。用动作库里的完整名称，`side` 分别填 `R` 或 `L`。带 `_wrist` 的片段会被拒绝。
3. `bones` 左边填源骨名，右边填目标骨名。五指各三节，01 的父级必须是指定腕骨，02 和 03 逐节相连。目标腕骨和指骨都要有明确侧别，例如 `.R`、`_l` 或 `RightHandIndex1`。换左手时同步改动全部源、目标骨名和轴向。只靠名字无法验证模型本身是否被镜像，仍需核对解剖方向。
4. 核对下节轴向。可选 `"frames": [13, 58], "fade": 4` 把整个源片段映射到基础 Action 的第 13 至 58 帧，两端各用 4 帧渐入、渐出。30 fps 下 45 个帧间隔正好是 1.5 秒，与 `TakeHold_r` 原时长相同。省略 `frames` 时拉伸到整个基础动作，省略 `fade` 时不混合。要保留收尾握紧，使用 `fade=0`。

~~~sh
python3 "$D/scripts/studio.py" finger-layer ./actor.blend \
  --source ./library/hands.glb --plan ./my-fingers.json --out ./out/grip.blend
python3 "$D/scripts/studio.py" export ./out/grip.blend --mode nla --influences 4 --out ./out/grip.glb
python3 "$D/scripts/studio.py" review ./out/grip.glb --out ./out/grip.html
~~~

## 先校准滚转角

源库的局部 +X 指向指尖，+Y 朝拇指一侧，+Z 在右手朝手背、左手朝掌心。Blender 骨沿局部 +Y。打开骨架的轴向显示，在静止姿态逐节确认伸展方向和屈曲方向，尤其注意拇指掌指关节。

- 必填 `axis_wxyz` 是从源骨局部到目标骨局部的单位四元数 C，顺序为 W、X、Y、Z。它必须把源 +X 变到目标 +Y。模板绕 Z 轴旋转 90°，适用于源 +Y 对应目标 −X、源 +Z 对应目标 +Z 的骨。不要把模板当作通用轴向。
- `axes_wxyz` 按**源骨名**覆盖 C。比如某节的 +Z 与上述模板相反，能确认只差绕目标 Y 轴转 180°，可用 `"axes_wxyz": {"index_02_r":[0,0.70710678,0.70710678,0]}`。每项填写完整转换。手指伸直但弯向手背时，先查滚转角。
- 工具先将 glTF 的 XYZW 转成 WXYZ。令 R 为节点静止局部旋转，Q 为源采样旋转，目标局部姿态为 `C · R⁻¹ · Q · C⁻¹`。源第一帧可能已经在握物，不能用它代替 R。按目标整帧做球面插值，保持目标帧率和骨长。
## 给自定义手掌生成候选轴向

复制模板，填好目标骨名、腕骨、左右侧、基础动作和片段。保留模板中格式正确的轴向字段。运行下列命令生成新的候选计划，再把上方 `finger-layer` 命令中的 `--plan` 改为 `./out/axes.json`。

~~~sh
python3 "$D/scripts/studio.py" finger-map ./actor.blend \
  --source ./library/hands.glb --plan ./my-fingers.json --out ./out/axes.json
~~~

脚本按映射读取静止骨架，重算全部 15 个指节的 `axes_wxyz` 和默认 `axis_wxyz`，不写入模型。它以腕到中指根为掌长，取小指根到食指根垂直于掌长的分量为掌宽。沿手指累积源库静止旋转，求每节源指向到目标骨头尾方向的最短转角，最后用目标静止矩阵的逆转入局部，补偿骨骼滚转。掌长与掌宽接近平行、指根排序异常或某节静止朝向差异达到 90° 时会停止。请使用自然展开的中性手姿。源、目标手掌的解剖弯曲轴有差异时仍需人工修正。先查指尖朝向和掌心侧，再看拇指握合。

[MPFB 游戏骨架右手计划](../assets/finger-plan-mpfb.json) 适用于 MPFB 2.0.18 的 `3dobjs/base.obj` 与 `rigs/standard/rig.game_engine.json`。原 OBJ 坐标转成 `(x/10, -z/10, y/10+0.85)`。头尾策略为 CUBE 时，按对应 `joint-*` 组的面去重顶点索引后对顶点位置取算术平均。MEAN 取 `vertex_indices` 中零基索引的位置均值。保留原 `roll`。若按 `default_position` 建骨，实测右腕会偏约 53 毫米，需要重新生成轴向。该例将 `AsterRig` 的 `Signal` 第 1 至 61 帧复制为 `TakeHold`，30 fps 下把 1.5 秒握姿放慢至 2 秒。改变指长、掌形或滚转后请重新校准。

## 验收与限制

输出保留原 Action，复制后只改映射指节的旋转通道。原活动动作如未存入 NLA，会放入静音轨。新轨独奏，可在 NLA 编辑器切回原轨。指节按整段逐帧重采样，指定区间外保留整帧姿态，帧间曲线可与原来不同。未映射部位保留基础动作的原始曲线。报告默认为同名 `.json`，记录帧率、源和目标时长及轴向。已有输出或报告均拒绝覆盖。

使用对象模式、姿态位置、已应用旋转和缩放、无父物体的 FK 骨架，指骨使用纯旋转的四元数或欧拉角。基础动作需要非负整数帧，跨度 1 到 14400 帧。带控制约束、驱动器、IK、NLA 叠加、变速、片段裁剪或多层槽的角色，先将需要的可见结果烘到独立的 FK 动作。工具以原始 Action 帧为准。掌骨中转、少指、机械夹具和自定义弯曲控制器需另做中间骨架。

重新打开输出，逐帧核对起手、最大张开、指腹接触和收紧。检查原肩肘腕、另一只手和握物点。工具不解算碰撞或自动贴合道具。导出后在演练页切换新旧动作复核。Blender 5.2.2 的 glTF 导出在 `fps_base=1.001` 时实测有微小时长偏差，非整数帧率请按报告回读核对。可在可写工作目录运行以下回归。

~~~sh
python3 "$D/tests/finger_map_test.py" ./library/hands.glb
python3 "$D/tests/finger_layer_test.py" ./library/hands.glb
~~~
