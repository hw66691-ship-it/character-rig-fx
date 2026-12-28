# 反馈与贡献 · Contributing

欢迎提交能复现的问题、跨平台测试结果和文档改进。请在 [Issues](https://github.com/hw66691-ship-it/character-rig-fx/issues) 搜索相近问题，再附上最小复现步骤。

- 记录版本、平台、Blender 或浏览器版本、实际命令、动作名、对应帧和预期结果。
- 优先使用附带的样件重现。公开日志前移除本机路径和个人信息。请勿上传无权公开的角色工程、参考照片或第三方插件。
- 修改脚本时同时给出能复现原问题的测试。涉及动作或特效，请附同帧、同机位的对照和检查记录。涉及导出，请重新打开 GLB，检查骨链与动作。
- 保持可编辑母版和导出副本分离。不要在生成的 HTML 内直接修改播放器代码。源文件位于 [assets/player](assets/player/)。
- 从仓库根目录按[验证说明](docs/verification.md)运行相关测试，说明哪些未运行及原因。发布资产不需要提交到 Git。

Please include your platform, tool versions, input command, expected behavior and failing frame. Reproduce with a bundled sample when possible. Remove personal paths from logs and only include material you can share. For a fix, add a regression test and state exactly what you ran. Use [source files](assets/player/) for player changes and keep generated assets separate. See the [usage notes](THIRD_PARTY_NOTICES.md).
