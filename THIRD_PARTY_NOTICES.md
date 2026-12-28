# Credits and usage notes · 来源与使用说明

Character Rig FX combines original examples and tooling with the following components. Their notices apply to the named materials. No blanket open-source license has been granted for the author's own code, models, or documentation. For additional distribution or commercial permissions regarding those materials, contact the [repository owner](https://github.com/hw66691-ship-it).

本仓库公开展示并提供下载。下列许可仅对应列明的第三方内容。作者自制代码、模型与文档尚未采用统一的开源许可证。如需进一步分发或商用，请先与[作者](https://github.com/hw66691-ship-it)确认授权范围。

## Three.js · browser preview

The player embeds a subset of [Three.js r180](https://github.com/mrdoob/three.js/tree/r180) including GLTFLoader, OrbitControls and RoomEnvironment. The [MIT notice](https://github.com/mrdoob/three.js/blob/r180/LICENSE) is preserved at the start of [runtime.js](assets/player/runtime.js) and inside the six 3D viewers in [assets/examples](assets/examples/). Retain this notice when sharing the viewers.

## Handcraft · finger animation

The right-hand sample [takehold-right.glb](assets/takehold-right.glb) uses 15 finger rotation channels from `TakeHold_r` by Kevin Ngo at [af2c578](https://github.com/kevintngo/handcraft/tree/af2c578e6489afe88bf5dcc092a5da5cac11be68). The [full MIT notices](assets/handcraft-license.txt) include the [upstream Three.js notice](https://github.com/kevintngo/handcraft/blob/af2c578e6489afe88bf5dcc092a5da5cac11be68/NOTICE), which belongs to that distribution and differs in year from the player runtime notice. Preserve both. The demonstration shows a grasp gesture without a physical prop.

## MPFB · human base data

The Aster kit derives from the [MPFB 2.0.18](https://github.com/makehumancommunity/mpfb2/tree/v2.0.18/src/mpfb/data) base mesh and game-engine rig and weights. See [bundled assets, CC0 1.0](https://github.com/makehumancommunity/mpfb2/blob/v2.0.18/LICENSE.md#c-the-license-for-the-bundled-assets), [data checks](scripts/aster_example.py) and the [build notes](references/pilot.md). The MPFB Blender add-on is separate.

## Additional material

The Ember three-view concept is AI-generated reference art. The gallery uses actual example renders and player captures. The [integration guide](references/ecosystem.md) records the nine projects evaluated and which steps were tested. Links, test results and file-format interoperability do not imply an endorsement or a grant to redistribute third-party plug-ins, model weights, datasets, or other optional assets.
