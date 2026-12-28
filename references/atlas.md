# Blender 绑骨后保留 Mesh-2-Hair 四图集

Mesh-2-Hair 的发片材质会把主色与透明度放在一张标准底色图中，再通过材质的 `extras.hairCardAtlases` 记录四个纹理索引。Blender 导入再导出后，主色图通常还在，另外三张图与自定义索引可能已经丢失。保留原始 GLB 和仅做过绑骨的导出副本，在最终导出后、压缩之前执行恢复。

## 使用

在 Skill 目录运行。工具与同目录的 `scripts/audit_glb.py` 配合，只用 Python 标准库。文件名可以带空格，输出和报告必须是新文件。

```sh
python3 scripts/studio.py restore-atlas bound.glb --source original.glb --out final.glb
```

在原文件中按四图集标记找唯一材质，在回转文件中按主色图内容找唯一材质。材质名可能已经变化。出现多个候选时在相应一端指定唯一、区分大小写的名称。以下命令中的名称应换成实际材质名。

```sh
python3 scripts/studio.py restore-atlas "hero bound.glb" \
  --source "hair original.glb" --material "Hair.001" \
  --source-material "HairCardsMaskedMaterial" \
  --out "hero final.glb" --report "hero atlas.json"
```

默认报告与输出同名，扩展名为 `.json`。成功时退出码为 0，标准输出也含报告。拒绝处理时返回非零值。不会覆盖输入、旧结果或既有报告。发布新文件使用同目录临时文件和硬链接，请选支持硬链接的本地文件系统。

## 怎么确认没套错图

1. 两份输入都需通过基础审计。工具只读单个内嵌 BIN 的 GLB 2.0，图片限内嵌 PNG 或 JPEG，禁止外部路径、必需扩展、网格压缩及纹理压缩扩展。可选材质和灯光扩展可保留，原审计器仍会提示这些扩展未经验证。每个 GLB 上限 256 MiB，JSON 上限 16 MiB，另受原审计器扫描预算限制。
2. 主色图字节必须一致。四个源纹理索引应各自独立、尺寸相同，`colorAlphaTexture` 对应标准底色。只接受无变换的 `TEXCOORD_0` 和 [0, 1] 范围内的非退化三角形。最多核对 50 万个发片三角形。
3. 工具比较带重复次数与绕序的 UV 三角形。允许顶点重编号、同向循环移位和面顺序变化。V 坐标按 Blender 翻转两次的 float32 精度核对。图像重编码、换 UV 层、镜像、反转绕序、重新三角化或已有冲突索引都会触发拒绝。请回到原始副本，以未重采样的原图重新导出。
4. 内容相同的图像复用现有数据，参数相同的采样器复用已有索引。必要时新增纹理并仅更新目标材质的底色索引及四图索引。不会替换共享采样器、其他材质、骨骼、权重和动作。输出重新解析、审计并检查原 BIN 前缀和四个纹理引用。

这组核对能区分大多数误配。若两个不同对象刻意共享完全相同的主色图和 UV 排布，工具无法判断业务归属。只处理来源可追溯的原件和对应导出，必要时先在 Blender 区分材质名。图像检查覆盖容器、PNG 块校验和 JPEG 帧头及结束标记，不做整图像素解码。

## 报告与验收

- `uv_triangles` 记录材质对应的三角形数。`atlases` 列出 `colorAlphaTexture`、`alphaTexture`、`flowTexture`、`depthTexture` 的纹理、图像、采样器、原始字节 SHA-256 和是否复用已有图像。
- `added` 列出新增资源数及 BIN 增量。`binary_prefix_preserved` 表示原始缓冲字节保留。`before` 与 `audit.stats` 可比对绑定数、关节、权重和动作。出现 `warn` 时读取 `audit.warnings`。
- 工具既可处理纯发片，也可处理完整的带骨角色。需要骨架和身体动作时，另跑下方命令并检查指定动作真的驱动身体。四图索引属于自定义约定，目标引擎需自行读取。标准查看器只显示主色图也可能正常。先在目标引擎核对透明遮罩、移动时的发丝方向与深度，再定稿。

```sh
python3 scripts/audit_glb.py final.glb --require-skin --require-motion
python3 -I -B tests/test_restore_atlas.py -v
```

默认测试在临时目录建立带蒙皮、动作、第二材质的最小配对。若另有配套的 `synthetic.glb` 与 `reimport.glb`，可设置 `ATLAS_SAMPLE_DIR` 指向其目录，启用额外的只读真实配对测试。该测试针对 480 个三角形及四张 512×512 图的固定样本，普通项目无需此目录。
