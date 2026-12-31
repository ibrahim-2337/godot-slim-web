# godot-slim-web

Builds the smallest Godot 4.8 web engine that still runs your game.

A Godot web game ships the whole engine, even the parts it never touches. This tool reads your project, works out which parts it uses, compiles unmodified Godot source with only those, and then plays your game on both engines to check that nothing broke.

![Engine download size of the official template and five slim ones](sizes.svg)

| Engine | Download (gzip) | Uncompressed | Checked with |
|---|---|---|---|
| Official 4.8 template | 9.52 MB | 32.0 MB | |
| Ready-made `2d` | 6.12 MB | 21.2 MB | a demo with 24 engine features |
| Ready-made `tiny` | 4.27 MB | 15.0 MB | a puzzle game with bitmap fonts |
| Built for the 24-feature demo | 5.13 MB | 17.5 MB | that demo |
| Built for a small 3D demo | 4.28 MB | 15.3 MB | that demo |
| Built for the puzzle game | 3.78 MB | 13.2 MB | all 37 levels, played by a script |

Frame rate and time per frame stayed the same in every test. The gain is the download.

## Use a ready-made template

Get it from the [releases](../../releases). Don't unzip it.

- **`2d_web_release.zip`** fits most 2D games: physics, navigation, tile maps, any font, every UI node, MP3 and Ogg.
- **`tiny_web_release.zip`** is for games with bitmap fonts and no physics or tile maps.

In Godot 4.8, open Project > Export > Web, turn off Thread Support and Extensions Support, and set Custom Template > Release to the zip. Export without debug.

Neither has 3D, XR, WebSocket, WebRTC, multiplayer, VRAM compressed textures, or right-to-left and complex scripts. `HTTPRequest` works. If you need any of those, build your own.

## Build one for your game

You need Python 3.12 or newer, Node.js, about 3 GB of disk space, and a Mac or Linux (WSL on Windows).

```bash
python3 slim.py setup                     # downloads the build tools once, about 340 MB
python3 slim.py scan  path/to/project     # shows what it would keep, and why
python3 slim.py build path/to/project     # about 5 minutes on an 8-core Mac
python3 slim.py test  path/to/project     # plays the game on both engines and compares
```

`scan` names the first place that needs each part, so you can see what one node costs you:

```
Kept, and the first place that needs it:
  brotli                 font.woff2.import
  mp3                    tone.mp3.import
  noise                  FastNoiseLite in main.gd:62
  tilemap                TileMapLayer in main.gd:23
```

Useful options:

- `build --install` copies the template into your project and sets it in the Web export preset.
- `build --keep NAME` keeps a class or module the scan can't see. Repeat it for more.
- `build --smallest` shaves off a few more percent (4% on the puzzle game, with no slowdown measured there).
- `build --all-classes` only drops whole parts and keeps every single node type.
- `test --keys Enter wait:1000 ArrowRight KeyD` presses keys while it plays.
- `test --until "ALL DONE"` waits until your game prints that, for games that can play themselves.

`test` needs Godot 4.8, its official export templates and Chrome. It works on a copy, so your project stays as it is. An error only counts if the official engine doesn't show it too.

## How it decides

- **Scenes, resources and scripts** name the classes a game uses. Comments don't count. A class name inside a string does, because of calls like `ClassDB.instantiate("Timer")`.
- **Import settings** tell which font, sound and texture formats have to load.
- **The Godot source** supplies the rest: what each class inherits, what its methods return, which module it is in, and which classes it creates behind the scenes.
- When in doubt, it keeps the part.

It can't see class names your game puts together while running, or data it downloads later. Name those with `--keep`, and play your game on the new engine before you ship it.

## Limits

- Godot 4.8 stable only. An engine only runs games exported with the same version.
- GDScript games only: no C# and no GDExtension.
- Tested on an Apple silicon Mac with Chrome. Linux should work and is untested, as are Safari, Firefox and phones.
- 3D games: only a small physics demo has been tested, which came to 4.28 MB.

## Working on it

```bash
python3 -m unittest discover tests        # the scanner's tests, a few seconds
python3 tests/make_demo.py demo           # writes the 24-feature demo, needs ffmpeg (--3d for the 3D one)
```

`presets/` holds the ready-made selections. `build --preset NAME` builds one.

## Similar projects

- [gdslim](https://github.com/KevinTCoughlin/gdslim) has the same goal and started a little earlier. It also covers Android and explains in detail what each part costs. Following calls to classes a script never names is an idea from there.
- [godot_export_pipeline](https://github.com/univeous/godot_export_pipeline) also leaves unused files out of the exported game, and works for desktop.
- Godot's own Engine Compilation Configuration editor detects used classes from inside the editor. Its rules are the base of the detection here.

This one is for the web only. It downloads its own build tools, needs nothing beyond Python and Node.js to build, and has ready-made templates for people who don't want to build at all.

## Licence

The scripts are MIT, see `LICENSE`. The templates are Godot Engine, also MIT, with third-party parts under their own licences: see `GODOT_LICENSE.txt` and `GODOT_COPYRIGHT.txt`. Ship Godot's licence text with your game, as you would with the official template.

This is not an official Godot project.
