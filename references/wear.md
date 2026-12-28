# 服装、发片和护具的蒙皮接入

输入一份可信的本地 `.blend` 副本。身体已绑骨，衣服和发片已经在**静止姿势下对齐**，尚未绑骨。工具把身体表面的权重传给新部件，保留原动作、网格、形态键和遮罩。它不会裁剪衣服、模拟布料或自动消除穿插。

## 使用方法

在项目目录执行，`D` 指向含 SKILL.md 的技能目录。将 [示例计划](../assets/wear-plan.json) 另存为 `hero.wear.json`，把对象名和骨名改成文件中的实际名称。所有名称区分大小写。

~~~sh
python3 "$D/scripts/studio.py" inspect "./hero.blend" --out "./out/before.json"
python3 "$D/scripts/studio.py" fit-wear "./hero.blend" --plan "./hero.wear.json" --out "./out/hero-dressed.blend"
python3 "$D/scripts/studio.py" inspect "./out/hero-dressed.blend" --out "./out/after.json"
~~~

脚本调用 `studio.run("fit_wear.py", input_blend, "--plan", plan_json, "--out", output_blend)`，在独立后台 Blender 中加载出厂配置，关闭自动执行。输出为新的 `hero-dressed.blend` 和同名 `.json` 报告。可用 `--report ./out/check.json` 更换报告路径。任一文件已存在都会停止。选择支持硬链接的本地磁盘。

## 配置示例

~~~json
{
  "schema": "wear-plan/1",
  "source": "Body",
  "armature": "Rig",
  "max_distance": 0.08,
  "max_influences": 4,
  "targets": [
    {"mesh": "Shirt", "bones": ["spine", "chest"]},
    {"mesh": "Hair", "bones": ["head"], "max_distance": 0.18, "max_influences": 1}
  ]
}
~~~

| 字段 | 约束和建议 |
|---|---|
| `source` | 必填，已蒙皮的网格对象名。每件目标可用自己的 `source`，例如同骨架的独立头皮网格。 |
| `armature` | 可省略，自动从源的唯一骨架修改器确定。指定时会核对，所有源须共用同一骨架。 |
| `max_distance` | 必填，静止世界坐标中从目标顶点到最近源三角面的最大距离，单位是 Blender 单位。可逐件改写。先实测衣料间隙，勿盲用样例数值。 |
| `max_influences` | 逐点保留的骨数，整数 1 至 4，默认 4，可逐件改写。关节处建议 4，刚性部件可用 1。 |
| `targets[].mesh` | 目标对象名，不能重复。使用对象模式、单用户、本地网格。保持在活动视图层中。 |
| `targets[].bones` | 可省略，默认所有启用 Deform 的骨。若指定，只接受非空且不重复的骨名列表。肩袖要同时保留躯干、锁骨和对应上臂。 |

## 采样规则与保护

1. 使用原始网格的基础形态和世界变换，跳过动作变形及细分等修改器的显示结果。动作可以停在任意姿态，但需保证当前对象变换对应共同的绑定空间。先准备好对象和父级均无动画、无约束的工作副本，骨架姿态动画可保留。
2. 在源三角面上找最近点。将角点的变形骨权重分别归一化，再按最近点的重心坐标混合。候选骨只过滤这个几何命中，不会自动换到更远的表面。按贡献从大到小截断，同权重时按配置顺序，最后归一化。距离边界允许百万分之一相对浮点误差。
3. 目标已有骨架、骨骼同名组、骨父级、共享网格、其他变形绑定或布料模拟时停止。源需要启用单一骨架修改器及顶点组，关闭包络和修改器遮罩。超距、源角点未蒙皮、候选无有效贡献时整批停止。根据报错对象和顶点编号修正后重试。
4. 全部通过后，给目标添加一个指向源骨架的修改器，置于加厚等效果前，跟随源的体积保持设置。保持对象变换与父子关系，保留非骨骼组。写入后检查每点的影响数和权重误差，失败不发布输出。

## 避免从腋窝和相邻肢体采错权重

给对应项目或单件设置 `min_surface_weight` 和 `min_kept_weight`，范围 0 到 1，默认均为 0。第一项只在三个角点都达到候选骨占比的三角面里寻找最近点。第二项要求插值、截断后的保留总量达标，过低时拒绝归一化。查看报告的 `filtered_source_faces`、`min_kept_weight` 和 `max_distance`。先核对允许骨以及衣物的位置，再改阈值。用于头发时，若发尖离头皮很远，应以发根或独立发辫骨为准。头皮权重不能表达摆动。

## 验收

查看 `wear-report/1` 中每件的 `max_distance` 和 `farthest_vertex`，以及 `min_kept_weight` 和 `least_kept_vertex`。后者记录候选过滤及截断后、重新归一化前保留下来的最小权重及其顶点编号。若只有 0.02，意味着该点仅留下原始贡献的 2%，应检查是否采到了手臂、对侧腿或后背。`truncated_vertices` 是超过影响上限的顶点数。`max_weight_error` 应小于等于 0.000001。顶点编号从 0 开始。

在 Blender 里切换骨架的静止与姿态位置，检查静止时无漂移，再测试抬臂、弯肘、转头、蹲伏。腋下、指间或长发容易错误贴到邻近表面，优先使用局部的已蒙皮源或拆分目标，再微调权重。另存新副本，并复查导出结果。

可用 `python3 "$D/tests/test_fit_wear.py"` 在临时目录生成最小夹具并验证数值、变换、整批失败以及拒绝覆盖。无需安装插件。
