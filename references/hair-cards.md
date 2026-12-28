# 将曲线转换成可绑骨的发片

已有 [Mesh-2-Hair](https://github.com/vibegameengine/mesh-2-hair) 的导线，且需要控制**三角面上限**时，优先导出曲线 JSON。用此命令离线生成带 UV 的 OBJ，可用 Python 3.9+，无需 Blender 插件。已经拿到带图集的发片 GLB 时直接保留它，见下方取舍。

```sh
python3 "$D/scripts/studio.py" hair-cards ./guides.json --out ./out/strips.obj
python3 "$D/scripts/studio.py" hair-cards ./guides.obj --plan ./plan.json --out ./out/small.obj
```

输入与输出使用不同文件名。自动生成同名报告 `strips.json`，可用 `--report ./out/check.json` 更名。任一目标已存在均停止。报告中的 `groups` 给出各区的原线数、取样类型、实际片数和对象名。

## 可选计划

```json
{
  "schema": "hair-cards/1",
  "maxTriangles": 2400,
  "segments": 6,
  "widthMm": 12,
  "tipRatio": 0.12,
  "role": "auto",
  "groups": {
    "eyebrows": {"widthMm": 1.8, "weight": 1.4},
    "stubble": {"enabled": false}
  }
}
```

- 一张发片消耗 `2 × segments` 个三角面。默认 6 段、最多 200 片。有效分区各留一片，再按可用线数平方根和 `weight` 分配，沿发根最宽方向反复切分选样。预算过小时先减段，仍不足则报错。
- `widthMm` 是发根片宽，单位毫米。上唇、胡须、胡茬和眉毛默认各取头发宽度的 24%、46%、9%、18%，可逐区改写。急弯或短线自动缩窄。梢宽为实际根宽乘 `tipRatio`。沿弧长重采样，用局部切线传递宽度方向。
- `role` 默认逐区选 `strands` 可见线，缺少时取 `guides` 仿真线。也可明确只选其中一类。两套同时存在时避免把导线副本再做一遍。

## 输入与坐标

按 [7024f03 的曲线导出定义](https://github.com/vibegameengine/mesh-2-hair/blob/7024f0399b3382e0c490a2a0fcf12e113f9886e9/packages/plugin-mesh2hair/src/mesh2hair/serializers.ts) 核对。JSON 的 `format` 为 `mesh2hair.curves.v3`。`strands[].points` 是从根到梢的扁平 XYZ 数组，首点对应 `rootOrigin`。`groom_group_id` 的 0 到 4 依次为 `head_hair`、`mustache`、`beard`、`stubble`、`eyebrows`。`groom_guide` 为 1 代表仿真线。

读取 `coordinateSpace` 和 `unitScaleToMeters`。已写进点的缩放和平移不再重复应用。下面是转成 **OBJ 米制、Y 向上** 时的映射。

| 源坐标 | 写入 OBJ |
| --- | --- |
| `blenderZUpMeters` | `(x, z, -y)` |
| `ue5MetaHumanCentimeters` | `(-y, z, x) × 0.01` |
| `threeYUpNormalized` | 普通预览按单位换算。源网格模式先按 `normalization` 恢复原点。选择 `ue5InterchangeXZY` 时再映射为 `(-z, y, x)`，其他已知模式保留 XYZ。 |

OBJ 输入应有 `v` 和 `l`，例如 `o groom_head_hair_strands` 或 `g groom_eyebrows_guides`。未分区的折线按头发处理。缺少坐标声明时默认 Blender Z 向上、米，也可在计划声明 `coordinateSpace`。归一化 OBJ 须另给 `unitScaleToMeters`，仅保留预览原点。需要原头部精确位置时选 JSON。

## 接入与验收

1. 在已绑角色的静止姿势中按 Blender 默认 Wavefront 方向导入，前向 −Z、向上 Y。检查头顶、眉尾、发际线比例与贴合，再保存新 `.blend`。
2. 各片共用 0–1 UV，U 横向，V 从根部 0 到发梢 1。配双面发束材质并检查透明裁切。需要细发图集、颜色与材质通道时，选择[上游的 GLB 发片导出器](https://github.com/vibegameengine/mesh-2-hair/blob/7024f0399b3382e0c490a2a0fcf12e113f9886e9/packages/plugin-mesh2hair/src/mesh2hair/hairCardsExporter.ts)。本脚本只生成几何和条带 UV，两条路线都需后续蒙皮。
3. 按[部件权重接入](wear.md)将 `Hair_head_hair` 等对象加入 `fit-wear` 计划。检查左右转头、低头、抬头时的发根漂移和发尾穿插。长发摆动还需要相应骨链或物理求解。

复测可运行 `python3 "$D/tests/test_hair_cards.py"`。追加 `--sample ./fan-study` 可在新目录生成原创发束 `fan.obj`、曲线源、计划和报告。
