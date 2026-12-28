# 把已有动作迁到另一个已绑角色

适用 Blender 5.2 的本地 `.blend`，输入为两套已经蒙皮的简单 FK 骨架。脚本只往目标副本添加动作，保留目标的静止姿态、骨长、命名、旋转模式和网格权重。不会自动识别骨骼、修正脚滑或创建控制器。

## 先跑通一个动作

在技能目录运行，先把两套模型存成独立文件。以 Ember 的同名骨模板为例，复制模板后再改右侧的目标骨名。已存在的输出文件、报告、同名目标动作或轨道都会触发报错。

```sh
cp -n assets/retarget-map.json links.json
blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
  --python scripts/retarget.py -- \
  --source source.blend --target target.blend \
  --map links.json --out retargeted.blend
```

macOS 未设置命令时可将 `blender` 换成 `"/Applications/Blender.app/Contents/MacOS/Blender"`。`--action EmberRush` 和 `--name Reach_v2` 可临时指定源动作和新动作名，`--report check.json` 可更改默认报告 `retargeted.json`。退出码 1 时查看 `RETARGET ERROR`。

打开结果，切到非线性动画编辑器（NLA）。新轨默认独奏，旧活动动作放到单独的静音轨。取消新轨独奏后可按需切回旧轨。场景沿用目标帧率，从第 1 帧开始播放新动作。脚本读取活动槽或 NLA 片段所引用的原始 Action，按源帧逐帧采样，保留秒数，允许目标关键帧落在小数帧。NLA 片段的重复、变速、拼接与叠加不会带过来。要保留这些效果，请先烘焙混合后的可见姿态。

## 编辑映射

```json
{
  "schema": "retarget-map/1",
  "action": "EmberRush",
  "output_action": "Reach",
  "source_armature": "Crane",
  "target_armature": "Lantern",
  "root": "root",
  "translate": ["pelvis"],
  "translation_scale": 1.25,
  "bones": {
    "root": "pedestal",
    "pelvis": "frame",
    "torso": "sensor"
  }
}
```

- 只有一套骨架时可省略两个 armature 字段，有多套时填写对象名。每个动作只支持一个绑定在所选对象上的槽。
- 左列填源骨名，右列填目标骨名，区分大小写。每根骨只对应一次。保留直至根部的完整父链，未使用的末端分支可整支删掉。父链中间有额外扭转骨、辅助骨或层级不同，请先做同层级的中转骨架。
- 两边采用同一单位、正面和上轴，例如朝 −Y、Z 向上。对象旋转归零，缩放为 1，解除外部父级。先在副本上把静止姿态对齐，检查关节弯曲方向和左右侧。脚本用静止姿态基底换算局部旋转以补偿骨骼滚转角。大幅度 A/T 姿差、反向骨或镜像负缩放需要先校正。
- root 和 translate 均填源骨名。只传递指定骨的局部位移，按 translation_scale 调整步幅。可先取目标腿长与源腿长之比，再看实走距离。设 root 为 null 可去掉根位移，保留 translate 里的骨盆仍会传递它的上下与水平摆动。未传的非零位移列在报告的 ignored_translations。缩放设为 0 会同时移除所有指定骨的位移。物体级运动要先转到根骨，连接父尾的骨不能接收非零平移。
- 仅处理无约束和驱动的标准 FK 通道，目标用四元数或欧拉角。IK、拉伸、反向运动学极向控制、扭转分配先在副本烘焙到形变骨，检查后再移除约束，带控制器的目标先用中转 FK 演算，再由控制骨匹配。四足、翅膀、尾部等只映射功能一致的链，不能把人类手臂动作直接当四足承重步态。

## 接地和动作验收

1. 在源片中标出每只脚首次接地、承重和离地三帧。按时间而非帧号对照目标，检查脚底高度、前后滑移、膝盖反折和手掌接触。
2. 先修根运动和骨盆高度。若整段走得过远，调整位移比例，若只有一脚滑，在目标副本放一个空物体到首次落脚点。给小腿加临时 IK，链长 2，膝前另设极向目标。脚掌需要时另加旋转约束。
3. 接地前后给约束影响力打 0→1→0 关键帧，站稳时保持 1。摆动期让脚自由移动。复制动作，选中受影响的腿和脚，执行 Bake Action，步长 1，勾选 Visual Keying。核对后只移除临时约束。慢放复查接触、足尖滚动与起止过渡，再导出。
