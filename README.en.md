[![Character Rig FX · Blender and Codex](docs/media/cover.png)](https://hw66691-ship-it.github.io/character-rig-fx/?lang=en)

# Character Rig FX

[**Explore the demos**](https://hw66691-ship-it.github.io/character-rig-fx/?lang=en) · [**Download the Skill**](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/character-rig-fx.zip) · [Field report in Chinese](https://github.com/hw66691-ship-it/character-rig-fx/releases/download/v2.0.0/character-rig-fx-research.zh-CN.pdf) · [简体中文](README.md)

**Rig in Blender. Check the result frame by frame in a browser.** Character Rig FX is a Codex Skill and a collection of Python tools for character rigging, skinning, motion transfer and combat effects. Send a reviewer one self-contained HTML file. They can orbit the model, inspect joints and weights, slow down the action and save the GLB.

## See exactly where a strike lands

[![Ember swings a blade, leaving a short trail, with sparks at contact](docs/media/ember.gif)](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ember.html)

Open [Ember](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ember.html). Jump to the first contact at **0.46 s**. Switch between hit (命中), block (格挡) and miss (落空). Only a hit triggers the second impact at **0.82 s**. Turn the effects off to inspect the blade path on its own.

## Change the fingers. Keep the performance.

| Open hand · frame 40 | Grasp · frame 40 |
| :---: | :---: |
| [![Aster with an open hand](docs/media/hands0.jpg)](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html) | [![Aster with a closed hand](docs/media/hands1.jpg)](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html) |

In [Aster](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html), switch between 张手特写 and 握持特写 at the same time and camera angle. Across 61 frames in this example, only the 15 right-hand finger bones changed. The other 38 bones retained their motion. See the [reproduction guide](references/pilot.md) for what the round-trip test checks.

## Start with an example

| Task | Interactive example | Technique |
| --- | --- | --- |
| Build a rig for a static mesh | [Landmarks](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/landmarks.html) · [Bend test](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/pose.html) | [Modeling](references/modeling.md) · [Rigging](references/rigging.md) |
| Adapt a performance | [Aster](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/aster.html) · [Six viewing angles](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/compare.html) | [Retargeting](references/retarget.md) · [Finger layers](references/fingers.md) |
| Check strike timing | [Ember](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ember.html) | [Motion checks](references/motion.md) · [Effect cues](references/art-effects.md) |
| Animate wings, tails and tentacles | [Ray](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/ray.html) · [Moon](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/moon.html) | [Custom skeletons](references/rigging.md) · [Delivery checks](references/gate.md) |
| Work with clothing and props | [Seam viewer](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/seabreeze.html) · [Beacon](https://hw66691-ship-it.github.io/character-rig-fx/assets/examples/beacon.html) | [Wardrobe](references/wear.md) · [Hair cards](references/hair-cards.md) · [Mechanical pivots](references/pilot.md) |

## Getting started

**For reviewers** · Visit the [gallery](https://hw66691-ship-it.github.io/character-rig-fx/?lang=en) in a WebGL 2 browser. For offline viewing, save [aster.html](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/aster.html) or [ember.html](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/ember.html) and open it locally. No Blender, Python or Node installation is needed to view the demos. The player controls and technical guides are in Chinese.

**For Codex** · Download [character-rig-fx.zip](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest/download/character-rig-fx.zip). Extract the single `character-rig-fx` folder into `~/.codex/skills/`. Move any previous installation to a backup location first. Check that `~/.codex/skills/character-rig-fx/SKILL.md` exists. Open a new session, attach your model or concept sheet and try this prompt.

> Use $character-rig-fx on a copy of my character. Build a rig, skin the mesh and create an idle and a strike. Check the hand contact, foot slide and impact frames. Deliver the editable Blender file, a GLB, a review report and a standalone HTML preview.

**For the command line** · Use Python 3.9+ and Blender. Run the following from the installed folder or use the last three commands from the root of a Git checkout. Pick a fresh output directory.

~~~sh
cd "$HOME/.codex/skills/character-rig-fx"
python3 scripts/studio.py doctor
python3 scripts/studio.py pilot --out ./pilot-01
python3 tests/pilot_roundtrip.py ./pilot-01
~~~

Open `pilot-01/aster.html`. The default build works offline with the supplied kit. It fits the chest armor, layers the right-hand motion, exports the model and checks the result. The GLB carries geometry, skinning and animation. The browser player handles trails, particles and hit feedback.

## More

[Skill entry point](SKILL.md) · [CLI guide](references/commands.md) · [Nine-tool comparison](references/ecosystem.md) · [Validation](docs/verification.md) · [Changes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Credits and terms](THIRD_PARTY_NOTICES.md) · [Releases and checksums](https://github.com/hw66691-ship-it/character-rig-fx/releases/latest)

The authoring workflow was tested on macOS ARM64 with Blender 5.2.2 LTS. Chrome and Playwright WebKit were exercised with desktop and simulated touch viewports. Run the sample on your target platform before starting production.
