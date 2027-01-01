# Parts you can pick

Most people don't need this page: give `slim.py build` a project and it picks the parts itself. Use it to build an engine without a project, or to add something your game doesn't use yet.

```bash
python3 slim.py parts                                   # every part, and what it adds
python3 slim.py parts physics-2d languages              # the size of a mix, before you build it
python3 slim.py build --with physics-2d,languages       # the basics and those parts
python3 slim.py build path/to/project --with languages  # what the game uses now, and one more part
```

The basics are in every engine: GDScript, 2D drawing, simple UI, bitmap fonts, WebP and SVG pictures, WAV and Ogg sound.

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
| `extras` | 0.11 MB | JPEG loading, interactive music, calling JavaScript, and RegEx in 4.7 (4.8 always has it) |
| `3d` | 0.42 MB | 3D scenes, lights and materials |
| `physics-3d` | 0.76 MB | 3D bodies, areas and rays, with both physics engines (brings `3d`) |
| `navigation-3d` | 0.12 MB | 3D pathfinding (brings `3d`) |
| `blocks-3d` | 0.11 MB | GridMap and CSG shapes (brings `physics-3d`) |
| `vram-textures` | 0.03 MB | VRAM compressed textures, which Godot picks for most 3D games |
| `websocket` | 0.02 MB | WebSocket connections |
| `multiplayer` | 0.06 MB | RPCs and synchronized scenes over WebSocket (brings `websocket`) |
| `encryption` | 0.26 MB | Crypto, certificates and TLS settings |
| `basis-textures` | 0.22 MB | Basis Universal textures |

Sizes are for Godot 4.8, with gzip. Parts share some code, so a mix can differ from the sum by about 0.1 MB.

## Ready-made sets

`2d` and `3d-games` are short names for the parts in the ready-made engines. You can mix them with others, as in `--with 2d,languages`. Add your own sets to `parts.json`.

## Languages

English, Spanish, Russian, Greek, Turkish, Vietnamese, Korean and others that put spaces between words need no extra part.

Arabic, Hebrew, Hindi, Thai, Chinese, Japanese and similar ones share the `languages` part, because Godot has no switch for just one of them. The font for each language is a file in your game, not in the engine.

## Why not load parts while the game starts?

Godot can do that, but its template for it is larger before you add anything: 10.42 MB instead of 9.52 MB.
