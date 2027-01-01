# godot-slim-web

Smaller engine downloads for Godot 4.8 and 4.7 web games.

Every Godot web game makes its players download the whole engine, even the parts the game never uses. This tool finds out what your game uses, builds an engine with only that, and plays your game on it to check that it still works.

![Engine download size for five open-source projects](sizes.svg)

There are two ways to use it:

- **[Use a ready-made engine](#use-a-ready-made-engine).** A quarter to a half smaller, and nothing to install.
- **[Build one for your game](#build-one-for-your-game).** 37% to 56% smaller in five real projects. Works on your computer or on GitHub.

## Use a ready-made engine

1. Download the zip that fits your game from the [releases](../../releases). Take it from the release for your Godot version, and don't unzip it.

   | File | Godot 4.8 | Godot 4.7 | For |
   |---|---|---|---|
   | `2d_web_release.zip` | 6.12 MB | 6.69 MB | most 2D games |
   | `3d_web_release.zip` | 7.31 MB | 8.02 MB | most 3D games |
   | `tiny_web_release.zip` | 4.33 MB | 4.78 MB | 2D games with a bitmap font and no physics, tile maps or large UI nodes |
   | Godot's own, to compare | 9.52 MB | 10.05 MB | |

2. In Godot, open Project > Export > Web. Turn off Thread Support and Extensions Support, and choose the zip under Custom Template > Release.
3. Export without debug, and play your game through before you publish it.

**What they leave out.** None of the three has multiplayer, WebSocket, WebRTC, VR, or text in Arabic, Hindi, Chinese, Japanese and similar languages. The tiny one also lacks TrueType fonts, so set a bitmap font under Project Settings > GUI > Theme > Custom Font. It can't call JavaScript either, and on 4.7 it has no `RegEx`. If your game needs any of these, build your own engine.

## How it gets smaller

A Godot web game is two downloads: your game, and the engine that runs it. The engine is the same file for every game. A puzzle game with no physics still ships two 3D physics engines, pathfinding, VR support and Arabic text layout.

Godot's source code has switches to leave such things out, but you have to know which ones your game can live without. Get one wrong and the game breaks. This tool works that out, and doesn't change any engine code:

1. **It reads your project.** Scenes, scripts and import settings show which node types, fonts, sounds and textures the game uses. The Godot source shows what those need in turn.
2. **It leaves out whole parts** that nothing in the game needs, such as physics or video.
3. **It leaves out single node types** the game doesn't use from the parts that stay.
4. **It lets the compiler clean up harder.** Full link-time optimization looks at the whole engine at once and removes code that nothing calls any more. Godot's own build uses a faster, lighter version of this.
5. **It plays the game** on the official engine and on the new one, and compares errors, sound and pictures.

Here is what each step saves for City Builder, a small 3D game:

| Engine | Size | Saved |
|---|---|---|
| Godot's own | 9.52 MB | |
| Everything kept, cleaned up harder (step 4) | 9.23 MB | 0.29 MB |
| And unused parts left out (step 2) | 5.02 MB | 4.21 MB |
| And unused node types left out (step 3) | 4.21 MB | 0.81 MB |

When the tool isn't sure whether the game needs something, it keeps it. The ready-made engines only go through steps 2 and 4, because they have to fit many games.

## Build one for your game

### On your computer

You need a Mac or Linux (WSL on Windows), Node.js, Python 3.14 (or 3.12 and newer with `pip install zstandard`), and up to 9 GB of disk space. Open your project in Godot once first, so its files are imported.

```bash
python3 slim.py setup                     # once: downloads the build tools, about 340 MB
python3 slim.py scan    path/to/project   # shows what it would keep, and why
python3 slim.py build   path/to/project   # 3 to 15 minutes
python3 slim.py test    path/to/project   # plays the game on both engines and compares
python3 slim.py install path/to/project   # sets the new engine in your Web export
```

`scan` names the first place that needs each part, so you can see what a single node costs you:

```
physics_2d          0.32 MB   CollisionObject2D in entities/enemies/enemy.gd:2
freetype            0.25 MB   assets/fonts/akashi.ttf.import
navigation_2d       0.11 MB   NavigationAgent2D in entities/enemies/enemy.gd:16
```

`test` needs Godot, its export templates, and Chrome or Firefox. Only what appears on screen gets tested, so tell it what to press: `--keys Enter wait:1000 KeyD click:576,324`.

The scan can't see class names your game puts together while it runs, or files it downloads later. Name those with `build --keep NAME`. Add `--help` to any command for the other options.

### On GitHub, without installing anything

1. Fork this repo, open its **Actions** tab and choose **Build an engine**.
2. Type the name of a public game repo, or tick the [parts](docs/parts.md) you want.
3. When the run is done, download `slim-engine` from its page and unzip it once. The `slim_web_release.zip` inside is the template.

To do this for your own repo, private ones included, add a step to its workflow:

```yaml
- uses: ibrahim-2337/godot-slim-web@main
  with:
    project: .
    keys: Enter wait:1000 ArrowRight
```

### With an AI agent

Point it at this folder and name your project. `AGENTS.md` has the steps.

## What has been tested

| Project | Engine | Smaller by | Played as far as |
|---|---|---|---|
| [City Builder](https://github.com/KenneyNL/Starter-Kit-City-Builder) (3D) | 4.21 MB | 56% | placing roads |
| [Tactical RPG](https://github.com/ramaureirac/godot-tactical-rpg) (3D) | 4.60 MB | 52% | the first battle map |
| [Outpost Assault](https://github.com/quiver-dev/tower-defense-godot4) | 4.64 MB | 51% | the first wave |
| [Open RPG](https://github.com/gdquest-demos/godot-open-rpg) | 5.56 MB | 42% | the intro and walking around |
| [Pixelorama](https://github.com/Orama-Interactive/Pixelorama) (drawing app) | 6.02 MB | 37% | drawing and menus |

None of them showed a new error, and they looked and ran the same as on the official engine. These were played in Chrome on a Mac with Godot 4.8. Every change to this repo is also tested with small demo games in Chrome and Firefox, on 4.8 and 4.7.

Not tested yet: a real phone, the Safari app, whole playthroughs, and other people's games on 4.7.

## Limits

- **The download gets smaller, not the game.** Frame rates stay the same, and a game that is mostly art and music gains less overall.
- **Godot 4.8 and 4.7.2 only.** An engine only runs games exported with the same version.
- **GDScript only.** No C# and no GDExtension.
- **Letters can sit up to a pixel off**, because a smaller text system replaces the full one. `build --keep text_server_adv` avoids that.
- **Sizes here are with gzip**, which most hosts use when they send files. Without it, both engines are about three to four times larger.

## Working on the tool

```bash
python3 tests/test_scan.py        # the scanner's tests, a few seconds
python3 tests/make_demo.py demo   # writes a demo game that checks 24 features, needs ffmpeg
```

`AGENTS.md` explains the rules for changes and how to add a Godot version.

## Similar projects

- [gdslim](https://github.com/KevinTCoughlin/gdslim) has the same goal, started a little earlier and also covers Android. Following calls to classes a script never names is an idea from there.
- [godot_export_pipeline](https://github.com/univeous/godot_export_pipeline) also leaves unused files out of the exported game, and works for desktop.
- Godot's own Engine Compilation Configuration editor detects used classes inside the editor. Its rules are the base of the detection here.

## Licence

The scripts are MIT, see `LICENSE`. The engines are Godot, also MIT, with third-party parts under their own licences: see `GODOT_LICENSE.txt` and `GODOT_COPYRIGHT.txt`. Ship Godot's licence text with your game, as you would with the official engine.

This is not an official Godot project.
