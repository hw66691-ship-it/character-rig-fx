# 在重定向前核对候选骨骼映射

`scripts/map_check.py` 只读取两份 `character-scan/1` 和一份 EL 格式的候选映射。它不打开 Blender、不写动作、不执行场景代码，也不把模型发送给外部服务。正常通过时，可以另存一份 `retarget-map/1` 草稿，供人工核对后交给 [原 FK 重定向流程](retarget.md)。

## 实际使用

先在源、目标两个准备好的 FK 副本上运行 `studio.py inspect`。多骨架文件需要指定源和目标对象的名称。保留原控制工程，在副本上烘焙可见姿态，移除约束和驱动器，再重新导出清单。

```sh
python3 scripts/studio.py map-check \
  --source ./source.json --source-armature SourceFK \
  --target ./target.json --target-armature TargetFK \
  --map ./el.json --direction target-to-source \
  --action Walk --root root --translate pelvis \
  --report ./check.json --draft ./links-draft.json
```

- `--map` 只接受 EL 的目标骨 → 源骨表，例如 `{"base":"root","waist":"pelvis","chest":"spine"}`。也接受 EL 的 `{"ok":true,"map":{…},"hips":"waist","unmapped_key_parts":[]}` 和单个带 `@@JSON@@` 前缀的 JSON 文本。控制台混有日志时，先提取对应的单个 JSON。必须显式声明方向。两套骨名相同或对称时，程序无法根据名称判断真实语义。
- `--root` 和 `--translate` 填源骨名。重复使用 `--translate` 可以加入多个可平移的骨。根位移与骨盆位移要分别验证。明确需要原地动作时将 `--root root` 换成 `--in-place`，仍需映射根骨。`--translation-scale` 为正数，默认 1。`--output-action` 默认在源动作名后加 `_Retarget`。
- 默认要求覆盖所有变形骨。只迁移上半身等片段时，可用 `--allow-partial` 放行未使用的末端分支，遗漏项仍会写入警告。任何已映射骨的直接父骨都必须存在于映射，禁止跳过扭转骨和辅助骨。控制骨、机构骨、带约束骨、额外根和重复映射仍然阻止生成草稿。
- `--report` 必填。`--draft` 可省略。输出必须为现有目录中的新 JSON 文件。工具只在检查通过且明确指定 `--draft` 时，将目标骨 → 源骨的候选表反转为源骨 → 目标骨并写进 `bones`。它不会覆盖任何现有文件。

## 清单和返回值

清单至少提供 `armatures[].name` 和 `armatures[].bones[]`。每根骨需要 `name`、`parent`、`deform` 与 `constraints`。如有 `roots`，同时与实际骨层级交叉核对。可选字段用于进一步排查下列问题。

| 位置 | 核对字段 |
|---|---|
| 清单 | `actions[].name`、`meters_per_unit` |
| 骨架 | `parent`、`constraints`、`has_drivers`、`identity_basis`、`editable`、`pose_position`、`use_tweak_mode`、`tracks[].name` |
| 单骨 | `connected`、`rotation_mode`、`use_inherit_rotation`、`use_local_location` |

`map-check/1` 报告含 `pairs`、`errors`、`warnings`、`pass` 及 `draft_written`。`ok` 与 `pass` 一致。退出码 0 表示结构预检通过，1 表示拒绝该映射并保留问题报告，2 表示输入、参数或输出路径有误。旧清单未提供完整字段时会产生警告。请核对缺失项，勿据此承诺动作可用。

## 两个实测反例

- Blender 5.2.2、Rigify 0.6.10 与 GameRig 2.1 的基本人形实验中，EL4CTEO v2.1.3 的 `auto_map` 将 222 根混合骨映射到 36 根导出代理骨。覆盖数为 36/36、缺失关键部位为空，实际却将 `spine.001` 指向 `torso`、`spine.003` 指向 `DEF-spine.006`。预检阻止了 6 个非变形源骨、10 处直接父链不一致及未烘焙约束。
- 使用两套同名、无约束的 36 骨副本，源根平移 0.25 个场景单位。上游重定向返回 0 度旋转误差，目标根平移却为 0。即使将 `spine` 改名为 `hips`，此例也只有骨盆平移，根骨仍静止。请在带位移的动作上比较起止世界坐标、轨迹和脚底接触，不能拿旋转误差代替位移验收。

结构检查没有读取静止矩阵、局部朝向、逐帧位移、动作槽、权重或接触。即使预检通过，也请先在独立输出上验证左右侧、肩髋弯曲、首尾帧、根运动和场景单位。源码依据见 [EL 的映射实现](https://github.com/EL4CTEO/blender-skills/blob/v2.1.3/skills/blender-animation/scripts/retarget.py#L71-L110) 与 [骨盆平移条件](https://github.com/EL4CTEO/blender-skills/blob/v2.1.3/skills/blender-animation/scripts/retarget.py#L125-L158)。

在技能目录可执行 `python3 -B -m unittest discover -s tests -p test_map_check.py -v` 复测。测试使用自建数据和临时文件，覆盖真实反例的结构特征与 40 组随机树的往返映射、任意顺序和改错一根父骨后的拒绝行为。
