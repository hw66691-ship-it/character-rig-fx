# 人形主链入库

面向约定好命名的人形 GLB。对非人形、机械、胸像或只有手部的资产，直接按[实际交付要求](gate.md)写计划。

~~~sh
D="$HOME/.codex/skills/character-rig-fx"
S="$D/scripts/studio.py"
python3 "$S" human-check ./pilot-01/aster.glb --require-body-motion --out ./entry.json --draft ./body.json
~~~

默认识别骨盆、脊柱、颈头与四肢组成的 16 骨子集。支持 MPFB game_engine 和常见 UE5 风格的下划线名称、Godot、Mixamo、带冒号前缀的 Mixamo。按“所需骨链出现在同一蒙皮”匹配，不按总骨数猜测。四肢末端和头要带实际权重。可跳过中间扭转和锁骨。出现同名骨架或不支持的命名，先用 `inspect` 找实际骨名，再传 `--plan ./custom.json`。自定义时，计划列出的所有祖先链共同定义所需的运动部位。按业务保留主链，别把附件也列作身体证据。

`--require-body-motion` 要求至少一段在主链上有局部旋转变化达到 0.5° 或局部平移达到 0.001 单位。只看有权骨及其祖先。内置规则排除头颈、指骨与表情。原地 A 姿模型可省略该项，结果会提示无身体运动。`body_clips` 给出有证据的片段和驱动骨，`other_clips` 给出其余片段。这个筛查只能拦截典型缺失，不能评价动作力度、足滑或是否真的命中。

`--draft` 可选。通过或带警告才写结构草稿。它保留检测到的主链，不用实际测出的值反向定义成功。请按制作单手工补上 `actions`、`limits`、`no_controls` 和真实需要的手指、尾巴或武器链。用 `gate` 正式验证。非标准名称用定制计划也必须复核来源和驱动骨。

## Humanoit

保留本地 .humanoit 工程与完整表情。A 姿底模交付允许仅有表情片段。要角色表演时请在 Animation rig 中明确选片。通过动作检查后，核对姿态轴、眼睛、牙齿、衣服、发片透明和肤色。四种姿态骨命名都可能保留额外扭转骨。重定向还需核对父级与静止方向。

## Charbaby

可选接入实际生成流程的两份原始记录。第一份是含 `mesh_source` 的 MCP 导出结果 JSON，第二份是 `export_checks.json`。可分别传入。仅接收本地文件，不执行其中脚本或跟随里面的路径。

~~~sh
python3 "$S" human-check ./character.glb --manifest ./lod-result.json --export-checks ./export_checks.json --out ./intake.json
~~~

`mesh_source` 缺失、`ok` 为假、`synthetic_preview_humanoid` 会拦截。对于导出检查，总结果为真且 `checks.gltf_spec.ok`、`checks.three.ok`、`checks.blender_import.ok` 均明确为真才算这些环节有证据。上游有时跳过一项仍返回通过。三项复查是本技能面向浏览器和 Blender 双交付的约定。记录无法证明它针对当前文件。核对运行目录和模型版本，不得把旧报告当作新报告。缺少上游记录时报告明确标记 `source_report` 或 `export_report` 为假。

输出 `human-check/1`，0 表示通过或需人工复核，1 表示拒绝或未能完整审核，2 表示输入或写入出错。不要跳过警告。
