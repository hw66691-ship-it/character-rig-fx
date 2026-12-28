# 纸样校核

双击 [海风短袖](../assets/examples/seabreeze.html)，点 **S05** 对照前衣片与左袖片，点 **S09** 查看同一片袖子的两条拼缝。再点一次或按 Esc 取消。清单可用 Tab 定位、回车选中。[原创输入](../assets/seabreeze.pattern.json) · [测量报告](../assets/examples/seabreeze.json)

## 运行

Python 3.9+ 标准库即可。命令只读取本地 GarmentCode 成品纸样 JSON，保留源件和已有输出。交互版用 `.html`，静态技术图用 `.svg`。省略 `--report` 时写入图件同目录同名的 `.json`，若与输入同名请另指定新报告名。

```sh
python3 scripts/studio.py pattern-check assets/seabreeze.pattern.json --out out/短袖.html
python3 scripts/studio.py pattern-check assets/seabreeze.pattern.json --out out/复查.svg --report out/复查记录.json
python3 -m unittest discover -s tests -p 'test_pattern_check.py' -v
```

报告格式为 `garment-pattern-check/1`。

| 结果 | 解释 |
|---|---|
| 0，`pass` 或 `warn` | 已生成图件和报告。遇到 warn 请看 issues 与缝号 |
| 1，`fail` | 存在结构、单位或曲线异常，仍输出定位图和报告。无法可靠测量的长度记为 null |
| 2 | 参数、输入容器、重复 JSON 键、资源上限或路径问题，未完成校核 |

## 读图与边界

- `pattern.panels` 为以裁片名索引的字典。按 `panel_order` 或文件顺序编号 P01 起。检查顶点、边首尾闭合、退化、重复起点与采样轮廓交叉。缝号 S01 起，顶点和边索引从 0 起。允许同片不同边缝合、未配对自由边以及 `right_wrong` 标记。负索引、缺片、同边自缝、重复配对和一边多用均报错。
- `properties.units_in_meter` 表示每米的原单位数，100 对应厘米。控制点支持 `relative` 和 `absolute`。量测直线、旧式二次控制点、二次和三次贝塞尔、圆弧。贝塞尔递归细分，以弦长和控制折线之差给出误差界。未知曲线显示红色虚线，长度留空。
- 两侧长度差扣除误差界后，同时超过 0.5 cm 和较长侧的 5% 才提示人工复核。此值是本工具的筛查选择。抽褶、吃势或松量可能有意造成长差。交叉筛查仅检测采样线段的横穿，不能排除所有相切或重叠。
- 输入上限为 8 MiB、512 片、8192 条边和 8192 条缝。图面按共同尺度缩放。仅校核已装配的二维几何与缝合引用，不重新求解设计参数，不包含人体、布料求解器、垂坠、缝份或三维合身验证。

## 验证

依据上游固定提交 [3b3c23c 的四份纸样](https://github.com/maria-korosteleva/GarmentCode/tree/3b3c23cff7fb541238da3bfa3dbe8263ab8a97eb/assets/Patterns)、[曲线规范实现](https://github.com/maria-korosteleva/GarmentCode/blob/3b3c23cff7fb541238da3bfa3dbe8263ab8a97eb/pygarment/pattern/core.py#L198-L233) 与 [缝合关系](https://github.com/maria-korosteleva/GarmentCode/blob/3b3c23cff7fb541238da3bfa3dbe8263ab8a97eb/pygarment/garmentcode/connector.py#L146-L175) 做了独立解析。仅留摘要和输入哈希，未打包原始上游纸样。

四份输入共 32 片、268 条边、110 条缝，结构错误为 0。连衣裙提示 8 处长差，连体衣提示 2 处，连帽衫和上衣均为 0。离线 Chrome 159 逐行验证 110 对联动，220 个缝号标记无相互遮挡。按同图直线校准比例后，浏览器 SVG 路径测长与 JSON 的最大差约 0.00235 cm。此项验证图文一致性。另有 18 项标准库测试覆盖解析、几何、异常与文件保护。
