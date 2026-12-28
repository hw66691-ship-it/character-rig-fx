# 按交付要求验收角色

先用 `inspect` 查实际导出骨名。由角色简报决定必须存在的关节、动作和尺寸预算，再写 JSON。演示前执行 `gate`，用 `motion-scan`、`sheet` 和 `review` 复核极限帧、接地、材质与表演。预览支持未压缩、自包含的四影响 GLB。

~~~sh
D="$HOME/.codex/skills/character-rig-fx"
python3 "$D/scripts/studio.py" gate ./pilot-01/aster.glb --plan "$D/assets/aster.gate.json" --out ./verdict.json
~~~

使用[巡航员计划](../assets/aster.gate.json)或[机械信标计划](../assets/beacon.gate.json)作参考。下面是用于单个有权重铰链的最小例子。只要求骨架时可省略 `actions`。

~~~json
{
  "schema":"rig-delivery/1",
  "chains":[["base","hinge"]],
  "weighted":["hinge"],
  "actions":{"open":{"seconds":1.5,"tolerance":0.01,"turn_deg":{"hinge":25}}},
  "no_controls":true,
  "limits":{"triangles":20000,"primitives":12,"influences":4,"bytes":2500000}
}
~~~

- `chains` 每条至少两个不同骨名，从同一指定起点按祖先到后代写。允许中间有未列出的扭转骨。这里的起点是待检骨链的第一个节点，无法据此推断场景只有一个根。属于不同蒙皮的零散骨不能凑成合格结果。出现多套同名骨架应另导副本。
- `weighted` 是链中必须直接驱动顶点的骨名，至少一根。无权重但传递变换的父骨可只出现在链里。`no_controls` 只筛查控制、机构、原始骨常见前缀。`map-check` 对准备重定向的 Blender 清单另查变形标志和约束。
- 每个指定动作只应出现一次。时长使用全部通道首末采样时间差，默认允许偏差 0.001 秒。`turn_deg` 为局部旋转关键值相对首个关键值的最大最短角，单位度，需在 0.01 到 180 之间。四元数 q 与 −q 表示同一姿态。骨须有权或是有权骨的祖先。计算不覆盖两键之间的曲线极值、全局转角或几何接触。
- 要求根位移时可写 `"move_local":{"Root":0.24}`。这是相对首个关键值的最大局部平移距离，要求骨名出现在链中，单位沿用导出坐标。父级缩放、位移方向、往返后终点与世界路径要另查。每个指定动作至少填一个角度或位移条件。表情和布料用专门探针复核。
- `limits` 中各上限为正整数。`primitives` 是文件的几何分组数，不能直接视为一帧的 draw call。`bytes` 为 GLB 文件长度，不代表显存。电脑和手机另测峰值。默认每顶点 4 个影响。
- 结果为 `rig-verdict/1`。`pass` 和 `warn` 会返回 0，警告须复核。`fail` 或 `incomplete` 会留下报告并返回非零。无法解析、计划无效、输出重名时停止，不把旧报告当本轮结果。

## 典型反例

只有毛发的骨骼和摆动可通过一般的 `--require-skin --require-motion`。为战斗角色指定骨盆到腕骨的链、终端受权、招式名及转角，便能拦住错误附件。另一个例子是根骨平移丢失但关节角度正确。这里需要查 `motion-scan` 中根骨的位移和脚底接触，不能仅凭旋转验收。

## 同帧对照

[预览配置](../assets/aster.preview.json)里的 `posePair` 可用于换装前后、握持或动作修正。填唯一骨名 `bone`、两条时长相同的 `clips`、两段标签 `labels`、首个定位秒数 `time`、镜头方向 `direction`、从该骨原点开始的世界偏移 `offset` 和相对角色尺寸的 `span`。坐标用预览器的 glTF 世界坐标，Y 向上。第二次切换保留当前时间和视角，镜头跟随选定骨骼。母版统一以整数帧起播时可设 `fps` 与 `startFrame`，预览会显示最近整帧的编号。点击复位退出。
