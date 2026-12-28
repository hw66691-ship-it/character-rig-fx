# 用四视图复核角色

在绑骨前看轮廓和衣物层次，在绑骨后看接触帧、弯曲和大动作。输入为本地 .blend 或 .glb。后台只读原件，在独立场景里用 Cycles CPU 渲染当前姿势。输出一张 PNG 和同名 JSON。任何一个路径已存在，包括断开的符号链接，都会停止。请给下一版取新文件名。

## 先做两张对照

在终端把 D 设为角色制作室的安装目录。第一张保留保存时的帧和动作设置。第二张单独打开指定名称的 NLA 轨道，按源工程帧号取样。

```sh
D="$HOME/.codex/skills/character-rig-fx"
python3 "$D/scripts/studio.py" sheet "$D/assets/examples/ember.blend" \
  --out review/current.png
python3 "$D/scripts/studio.py" sheet "$D/assets/examples/ember.blend" \
  --track EmberRush --frame 23 --width 640 --height 560 \
  --samples 12 --transparent --out review/contact.png
```

四格按阅读顺序为正面、侧面、背面、斜面。前三格为平视，斜面水平转 40°、俯视 10°。相机会分别按姿势的真实顶点取景。刀尖、尾巴、翅膀伸展时，某一格人物可能显得较小。比较比例请以各格的 projected_size 和 ortho_scale 为准。

| 参数 | 用法 |
|---|---|
| --frame | Blender 实际帧号，支持小数。未指定轨道和帧时保留文件当前帧。 |
| --track | 精确匹配 NLA 名称，同时选择骨架、物体及形态键上的同名轨道。省略帧号时使用首段起点。找不到名称或帧在所有有效片段之外会报错。 |
| --width、--height | 每格独立宽、高，默认各 640，允许 128 至 2048。成图宽和高各为参数的两倍。 |
| --samples | 每像素采样数，默认 12，允许 1 至 128。先用 4 快检，金属高光、透明材质或发丝较多时可提高到 24。 |
| --front | 角色面向的世界轴，默认 neg-y。可选 pos-y、neg-x、pos-x，竖直方向始终为 +Z。 |
| --transparent | 导出带透明通道的 PNG，省略时合成到浅灰背景。两种模式都先在透明底上验边。 |

对比 GLB 时先核对两份报告的 fps 和轨道起点。例中赤狐 EmberRush 首击在 0.46 秒。母版每秒 50 帧，从第 0 帧开始，取第 23 帧。样例 GLB 导入 Blender 5.2.2 后每秒 24 帧，从第 1 帧开始，需取 `--track EmberRush --frame 12.04`。其他工程按自己的时基重新计算。已有动作重映射或变速时还要看实际片段时间。

## 读报告

- 先看 frame、fps、active_tracks、active_actions 和 track_intervals，确认开的是目标动作。meshes 记录参与取景的网格名、三角面、材质、UV 和顶点色层。excluded 列出未纳入的场景网格。找不到服装先查隐藏和集合设置，角色太小先查地面或布景是否混入。
- views 中 tile_xy 为单格在整张图里的左上角。alpha_box_px 是以该格左上角为原点的可见像素框，顺序为左、上、右、下，右下边界不包含在内。min_margin_px 是最窄的实测留边。无可见像素或触及边缘时会报错，成功时 unclipped 为真。
- 逐格查看耳尖、脚底、武器、衣摆。对照正背纹理走向与侧面接缝，再比对同一时刻的导出模型。图像正常仍需分别验证 UV 重叠、穿插、权重与动作接触。

只提取当前视图层可求值、允许渲染的网格表面，包含骨骼、形态键和视口修饰器结果。场景灯光、相机、合成器、未转网格的曲线、毛发与体积不会随角色复制。依赖原场景对象的材质、只在最终渲染时启用的修饰器或材质位移，应在母版中补查。只打开可信文件。所有中间图保存在目标旁的临时目录，完成后移除。

在安装目录运行 `python3 tests/test_look_sheet.py -v`，用随附赤狐母版与内嵌 GLB 复查默认姿势、跨帧率取样、独立宽高、最终 PNG 的透明边界、无效参数、原文件不变与双文件防覆盖。

控制器的独立显示网格按骨骼上的实际引用排除，排除结果见 JSON 的 excluded。没有按名称删球体，名为 Icosphere 的真实部件仍能显示。兼作部件且已绑定的网格会保留。
