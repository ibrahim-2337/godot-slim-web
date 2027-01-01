# godot-slim-web

Makes Godot 4.8 and 4.7 web games start sooner by shrinking the engine they download.

A Godot web game ships the whole engine, 9.52 MB with gzip, even the parts it never touches. This tool reads your project, works out which parts it uses, compiles unmodified Godot source with only those, and plays your game on both engines to check that nothing broke.

![Engine download size for five open-source projects](sizes.svg)

| Project | Engine, gzip | Smaller by | Tested as far as |
|---|---|---|---|
| Official engine | 9.52 MB | | |
| [City Builder](https://github.com/KenneyNL/Starter-Kit-City-Builder) (3D) | 4.21 MB | 56% | placing roads |
| [Tactical RPG](https://github.com/ramaureirac/godot-tactical-rpg) (3D) | 4.60 MB | 52% | the first battle map |
| [Outpost Assault](https://github.com/quiver-dev/tower-defense-godot4) | 4.64 MB | 51% | the first wave |
| [Open RPG](https://github.com/gdquest-demos/godot-open-rpg) | 5.56 MB | 42% | the intro and walking around |
| [Pixelorama](https://github.com/Orama-Interactive/Pixelorama) (drawing app) | 6.02 MB | 37% | drawing and menus |

None showed a new error, and all looked the same as on the official engine. Frame rates stayed the same: the gain is the download. A game that is mostly art and music gains less overall, because its own files don't shrink.

**Three ways to use it**, from least to most work:

1. [Download a ready-made engine](#use-a-ready-made-engine). Nothing to install.
2. [Build one on GitHub](#build-one-on-github-without-installing-anything) for your game, or from the parts you tick.
3. [Build one on your own computer](#build-one-for-your-game).

## Use a ready-made engine

Get one from the [releases](../../releases). Don't unzip it.

| File | 4.8, gzip | 4.7, gzip | For |
|---|---|---|---|
| `2d_web_release.zip` | 6.12 MB | 6.69 MB | most 2D games: physics, navigation, tile maps, any font, every UI node, MP3 and Ogg |
| `3d_web_release.zip` | 7.31 MB | 8.02 MB | most 3D games: both physics engines, navigation, GridMap, CSG, compressed textures, any font, every UI node |
| `tiny_web_release.zip` | 4.33 MB | none yet | 2D games without physics, tile maps or large UI nodes such as `RichTextLabel` and `OptionButton`, drawn with a bitmap font |

Pick the release for your Godot version: an engine for 4.8 can't run a game exported with 4.7. In Godot, open Project > Export > Web, turn off Thread Support and Extensions Support, and set Custom Template > Release to the zip. Export without debug.

None of them has XR, WebSocket, WebRTC, multiplayer, or languages such as Arabic, Hindi, Chinese and Japanese. `HTTPRequest` works. The tiny one can't draw Godot's built-in font, so set a bitmap font under Project Settings > GUI > Theme > Custom Font. Some letters can sit up to a pixel off from the official engine. If you need something that is missing, build your own.

The official engine is 9.52 MB for 4.8 and 10.05 MB for 4.7. All sizes here are with gzip. Most hosts compress files when they send them; if yours doesn't, players download the full 15 to 33 MB instead of 32 to 40 MB.

## Build one on GitHub, without installing anything

1. Fork this repo and open its **Actions** tab.
2. Choose **Build an engine**, then **Run workflow**.
3. Tick the parts you want, or start from a ready-made set and add to it. Or type the name of a public game repo, and its parts are found for you and the result is tested.
4. When the run is done, download `slim-engine` from its page and unzip it once. `slim_web_release.zip` inside is the template.

For a game in a repo of its own, private ones included, add a step to your workflow:

```yaml
- uses: ibrahim-2337/godot-slim-web@main
  with:
    project: .
    keys: Enter wait:1000 ArrowRight
```

## Pick the parts yourself

The basics are always in: GDScript, 2D drawing, simple UI, bitmap fonts, WebP and SVG pictures, WAV and Ogg sound. Everything else is a part you can add. List as many as you like and they are built into one engine:

```bash
python3 slim.py parts                                   # every part, and what it adds
python3 slim.py parts physics-2d languages              # the size of a mix, before you build it
python3 slim.py build --with physics-2d,languages       # the basics and those parts
python3 slim.py build path/to/project --with languages  # what the game uses now, and one more part
```

| Part | Adds | What it is |
|---|---|---|
| always in | 4.33 MB | the basics |
| `fonts` | 0.42 MB | TrueType, OpenType and WOFF2 fonts, and Godot's built-in one |
| `languages` | 0.49 MB | Arabic, Hebrew, Hindi, Thai, Chinese, Japanese and others that join letters, run right to left or wrap without spaces (brings `fonts`) |
| `ui` | 0.51 MB | RichTextLabel, TextEdit, Tree, OptionButton, menus, dialogs and other large UI nodes |
| `physics-2d` | 0.32 MB | 2D bodies, areas and rays, and on-screen touch buttons |
| `navigation-2d` | 0.11 MB | 2D pathfinding |
| `tilemap` | 0.10 MB | TileMapLayer and TileSet |
| `noise` | 0.03 MB | FastNoiseLite and noise textures |
| `visual-shaders` | 0.16 MB | shaders made in the visual editor |
| `mp3` | 0.02 MB | MP3 sound |
| `extras` | 0.11 MB | JPEG loading, interactive music and JavaScriptBridge.eval |
| `3d` | 0.42 MB | 3D scenes, lights and materials |
| `physics-3d` | 0.76 MB | 3D bodies, areas and rays, with both physics engines (brings `3d`) |
| `navigation-3d` | 0.12 MB | 3D pathfinding (brings `3d`) |
| `blocks-3d` | 0.11 MB | GridMap and CSG shapes (brings `physics-3d`) |
| `vram-textures` | 0.03 MB | VRAM compressed textures, which Godot picks for most 3D games |
| `websocket` | 0.02 MB | WebSocket connections |
| `multiplayer` | 0.06 MB | RPCs and synchronized scenes over WebSocket (brings `websocket`) |
| `encryption` | 0.26 MB | Crypto, certificates and TLS settings |
| `basis-textures` | 0.22 MB | Basis Universal textures |

Parts share some code, so a mix can differ from the sum by about 0.1 MB.

`2d` and `3d-games` are bundles: short names for the parts in the ready-made engines. You can mix them with others, as in `--with 2d,languages`. Your own bundles go in `parts.json`.

**Languages.** English, Spanish, Russian, Greek, Turkish, Vietnamese, Korean and others that put spaces between words need no extra part. Arabic, Hebrew, Hindi, Thai, Chinese, Japanese and similar ones share a single part, because Godot has no switch for just one of them. What does differ per language is the font, and that is a file in your game, not in the engine.

**Why parts are joined when you build.** Godot can also load engine pieces while a game starts, but its template for that is larger before you add anything: 10.42 MB instead of 9.52 MB.

## Build one for your game

You need Python 3.14 (or 3.12 and newer with `pip install zstandard`), Node.js, about 3 GB of disk space for the tools and up to 6 GB for the build cache, and a Mac or Linux (WSL on Windows).

Open the project in Godot once before you build. The tool then reads what your imported 3D files contain instead of assuming the worst.

```bash
python3 slim.py setup                     # downloads the build tools once, about 340 MB
python3 slim.py scan  path/to/project     # shows what it would keep, and why
python3 slim.py build path/to/project     # 3 to 15 minutes
python3 slim.py test  path/to/project     # plays the game on both engines and compares
```

`scan` names the first place that needs each part, so you can see what one node costs you:

```
Kept, what it adds to the download where measured, and the first place that needs it:
  physics_2d          0.32 MB   CollisionObject2D in entities/enemies/enemy.gd:2
  freetype            0.25 MB   assets/fonts/akashi.ttf.import
  navigation_2d       0.11 MB   NavigationAgent2D in entities/enemies/enemy.gd:16
  tilemap             0.10 MB   TileSet in scenes/maps/assets/tilesets/field.tres:1
```

Useful options:

- `install path/to/project` copies the template into your project and sets it in the Web export preset.
- `build --keep NAME` keeps a class or module the scan can't see. Repeat it for more.
- `build --keep text_server_adv` spaces letters exactly like the official engine. Without it, some move by up to a pixel, unless the game needs that part anyway for right-to-left or complex scripts.
- `build --smallest` shaves off a few more percent (4% in one test game, with no slowdown measured).
- `build --all-classes` only drops whole parts and keeps every single node type.
- `test --keys Enter wait:1000 KeyD click:576,324` presses keys and clicks while it plays. `tap:195,420` is a finger, and `--size 390x844` a phone-sized page. `--browser PATH` uses Firefox instead of Chrome.
- `test --until "ALL DONE"` waits until your game prints that, for games that can play themselves.

The Godot version comes from your `project.godot`. To choose it yourself, add `--godot-version 4.7` to any command, `setup` included.

`test` needs that Godot, its official export templates and Chrome or Firefox. It works on a copy, so your project stays as it is. It fails if the slim engine shows an error the official one doesn't, plays no sound where the official one does, or misses a line you gave with `--until`. If only the pictures differ it asks you to look at them. Games with moving parts never look exactly the same twice, so it plays the official engine twice to see how much is normal.

## How it decides

- **Scenes, resources and scripts** name the classes a game uses. Comments don't count. A class name inside a string does, because of calls like `ClassDB.instantiate("Timer")`.
- **Import settings** tell which font, sound and texture formats have to load.
- **The Godot source** supplies the rest: what each class inherits, what its methods return, which module it is in, and which classes it creates behind the scenes.
- When in doubt, it keeps the part.

It can't see class names your game puts together while running, or data it downloads later. Name those with `--keep`, and play your game on the new engine before you ship it.

## Limits

- Godot 4.8 and 4.7.2 only. An engine only runs games exported with the same version, so each new Godot version has to be added to `versions.json`, tested, and given its own release.
- GDScript only: no C# and no GDExtension.
- Every change is tested in Chrome and Firefox on Linux, with a 2D, a 3D and a threaded demo on 4.8 and a 2D demo on 4.7. The five projects above were tested in Chrome on a Mac, and two of them in Safari's engine. Touch was tested at phone size, but not on a real phone.
- The tests cover the first minutes of each project. Play your own game through before you ship it.

## Using it with an AI agent

`AGENTS.md` has the steps an agent should follow to slim a game and check the result. Point your agent at this folder and name your project.

## Working on it

```bash
python3 tests/test_scan.py                # the scanner's tests, a few seconds (--godot 4.7 for that version)
python3 tests/make_demo.py demo           # writes the 24-feature demo, needs ffmpeg (--3d or --threads for the others)
```

`parts.json` holds the basics, the parts and the bundles. `tests/measure_costs.py` measures what each part adds. `versions.json` lists the Godot versions, with the checksum of every file `setup` downloads. To add one, copy an entry, fill in its values, and run the tests with it.

## Similar projects

- [gdslim](https://github.com/KevinTCoughlin/gdslim) has the same goal and started a little earlier. It also covers Android and explains in detail what each part costs. Following calls to classes a script never names is an idea from there.
- [godot_export_pipeline](https://github.com/univeous/godot_export_pipeline) also leaves unused files out of the exported game, and works for desktop.
- Godot's own Engine Compilation Configuration editor detects used classes from inside the editor. Its rules are the base of the detection here.

This one is for the web only. It downloads its own build tools, needs nothing beyond Python and Node.js to build, and has ready-made templates for people who don't want to build at all.

## Licence

The scripts are MIT, see `LICENSE`. The templates are Godot Engine, also MIT, with third-party parts under their own licences: see `GODOT_LICENSE.txt` and `GODOT_COPYRIGHT.txt`. Ship Godot's licence text with your game, as you would with the official template.

This is not an official Godot project.
