# Instructions for AI agents

`slim.py` builds a smaller Godot web engine (an export template) for one game, for the Godot versions in `versions.json`. Two jobs bring you here: slimming a game, or changing this tool. `README.md` explains the ready-made engines and the limits, and `docs/parts.md` the parts; `python3 slim.py COMMAND --help` lists every option.

## Slim a game

**Quick way:** a ready-made engine, when it covers what the game uses and the user wants no build. Pick the zip from the table in `README.md`, in the release for the game's Godot version, then do steps 5 to 7 with it. Test and install work without `setup`.

**Smallest engine:** all the steps.

1. **Set up.** Run `python3 slim.py setup GAME` (about 340 MB, so tell the user first). It reads the Godot version from `project.godot`; `godot` in the steps below has to be that same version. Done when it prints `Ready in`.
2. **Import.** Run `godot --headless --path GAME --import`, so the scan can read what 3D files contain.
3. **Scan.** Run `python3 slim.py scan GAME`. Each line names a part and the first file that needs it. Done when you have dealt with every `Warning:` and with everything the scan can't see: class names the game puts together at run time, and scenes, fonts or sounds it downloads. Pass each of those to `build` as `--keep NAME`.
4. **Build.** Run `python3 slim.py build GAME --out slim.zip`. It takes minutes and prints nothing meanwhile, so run it in the background and follow `slim.log` beside the zip. A second build waits for the first. Add `--smallest` when size matters more than speed.
5. **Test.** Run `python3 slim.py test GAME --template slim.zip --keys Enter wait:1000 ArrowRight click:576,324`. `--size 390x844` with `tap:195,420` tests a phone-sized page and touch. It plays an exported copy in headless Chrome, on the official engine and on yours. Choose keys and clicks that reach real gameplay: only what appears on screen gets tested, and input that does nothing still passes. The strongest check is a game that prints a line when it gets there, with `--until "THAT LINE"`. Done at `PASS` (exit code 0) for every distinct screen or level type.
   - `Only with the slim engine: ... "Tree"` names the missing class. Add `--keep Tree`, then build and test again.
   - `Printed only with the official engine: ...` or a feature that does nothing is a missing part too. Some calls into a part that was left out return nothing instead of an error, so look up what the code there uses in `docs/parts.md` and add it with `--with`.
   - At `LOOK` (exit code 2) open `slim_test/official.png` and `slim_test/slim.png`. Missing text or objects are a real failure; an animation caught at another moment is not.
6. **Install.** Run `python3 slim.py install GAME --template slim.zip`. This changes the game: it adds `slim_engine/` and sets the release template in `export_presets.cfg`.
7. **Export.** Run `godot --headless --path GAME --export-release Web OUT/index.html`. Put an empty `.gdignore` in OUT if it is inside the project, and ship `GODOT_LICENSE.txt` with the game.

Report the size that `build` printed for this game, and which screens the test reached. The sizes in `README.md` belong to other games.

Without a project, or to add something the game doesn't use yet, pick parts by name: `python3 slim.py parts`, then `build --with physics-2d,languages`.

## Keep a new game small

Draw with lines, shapes and colours where that looks good. Any text node brings in Godot's built-in font (about 0.40 MB) unless the project sets a bitmap font of its own; `python3 slim.py parts` lists what the other parts add.

## Change this tool

- **When the scan is unsure, keep the part.** A wrong "used" costs kilobytes; a wrong "unused" breaks a game.
- **Read facts about the engine from the Godot source**, as `scan.Engine` does, so they follow the version being built. Hard-code only what the source doesn't say, with the reason beside it.
- **A game that breaks becomes a test** in `tests/test_scan.py`. Run `python3 tests/test_scan.py`, and again with `--godot 4.7` (each needs `setup` for that version), then `test` on a real project.
- **Demos play the features for you.** `python3 tests/make_demo.py FOLDER` writes one (`--3d`, `--threads` and `--tiny` write the others; needs ffmpeg). Build for it, then `test FOLDER --until "DEMO 24/24"`. `.github/workflows/check.yml` has the line each demo ends on, and runs them all in Chrome and Firefox on every push to `main` and every pull request.
- **A new Godot version** is an entry in `versions.json`, its demo and its tiny engine in `.github/workflows/check.yml`, and a choice in `build.yml`. It is done when the tests pass with it, the Check run plays both, and its release has all three ready-made engines: 2d, 3d and tiny. If it becomes the newest, `costs.json` (delete it and run `tests/measure_costs.py`, about an hour), the sizes in `README.md`, `docs/parts.md` and `sizes.svg` change too.
- **Parts name modules and options, and classes too when a class moved between a module and the core**, as `TileMapLayer` did in 4.8: `classes` in `parts.json` keeps it in both.
- **The form in `build.yml` is full.** GitHub allows 25 inputs and it has 25, so a new part needs room made there. Its tick boxes repeat the descriptions in `parts.json`: change both.
