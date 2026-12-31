#!/usr/bin/env python3
"""Builds the smallest Godot web engine that still runs your game.

  slim.py setup              download the build tools (about 340 MB, once)
  slim.py scan  PROJECT      show which engine parts a project uses, and why
  slim.py build PROJECT      build a web export template with only those parts
  slim.py test  PROJECT      play the game on the official and the slim engine in headless Chrome and compare

Needs Python 3.12 or newer, Node.js, and for `test` Godot and Chrome.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

import scan
import webtest

HERE = Path(__file__).resolve().parent
TOOLS = Path(os.environ.get("GODOT_WEB_BUILD", Path.home() / "godot-web-build"))

# One Godot version at a time: an engine only runs games exported by the same version.
GODOT_VERSION = "4.8-stable"
EMSCRIPTEN_VERSION = "6.0.12"  # the version Godot 4.8 is built with
EMSCRIPTEN_BUILD = "https://storage.googleapis.com/webassembly/emscripten-releases-builds/{}/6e9f6885cb17a3d6c8fd488a5cff730f50aba61d/{}"
GODOT = (
    f"https://github.com/godotengine/godot/releases/download/{GODOT_VERSION}/godot-{GODOT_VERSION}.tar.xz",
    "c2686fa37cee39830d25424722d9d17a2c942e062efab5792cc0faeae43303d4",
)
SCONS = (
    "https://files.pythonhosted.org/packages/8e/43/d6285848e893c19682c06e92679dc1a07d37ff7ea148747b1df681ec496c/scons-4.11.1-py3-none-any.whl",
    "454cef364348053422696e3d2ecb4fa593c96a624f955842eaaea64f95c8d11d",
)
# SHA-256 sums from Emscripten's own list: github.com/emscripten-core/emsdk/blob/main/bazel/revisions.bzl
EMSCRIPTEN = {
    ("Darwin", "arm64"): ("mac", "wasm-binaries-arm64.tar.xz", "8e91c0eca2b8728aa2babb32b805318eaf5e8d6652c6535163d0ea467a6d907c"),
    ("Darwin", "x86_64"): ("mac", "wasm-binaries.tar.xz", "2a36ac0619ad5e065d8b520c62ca8228ddf18aaf9624d4e1959b06fc4b9ebfab"),
    ("Linux", "x86_64"): ("linux", "wasm-binaries.tar.xz", "7b073a102b07eca5a0fe344037681e53162639f3540432456874c0446a5e8fa7"),
    ("Linux", "aarch64"): ("linux", "wasm-binaries-arm64.tar.xz", "207b288eef73de3aeb3e5e492b76e3e395d049eee9f6c96bfc4396ba275a9bac"),
}
OFFICIAL_WASM_GZIP = 9_519_873  # gzip -9 of the engine in Godot 4.8's own web_nothreads_release.zip


class SlimError(Exception):
    pass


def fetch(url: str, expected: str, folder: Path) -> Path:
    """Downloads a file once and checks it every time."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / url.rsplit("/", 1)[1]
    if not target.exists():
        print(f"Downloading {target.name}", flush=True)
        partial = target.with_name(target.name + ".part")
        with urllib.request.urlopen(url) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
        partial.rename(target)
    digest = hashlib.sha256()
    with target.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise SlimError(f"{target} does not match its published checksum. Delete it and run setup again.")
    print(f"{target.name}: checksum ok")
    return target


def unpack(archive: Path, target: Path) -> None:
    """Unpacks into a new folder, without the archive's own top folder."""
    if target.exists():
        return
    print(f"Unpacking {archive.name}", flush=True)
    partial = target.with_name(target.name + ".part")
    shutil.rmtree(partial, ignore_errors=True)
    if archive.suffix == ".whl":
        with zipfile.ZipFile(archive) as wheel:
            wheel.extractall(partial)
        partial.rename(target)
        return
    with tarfile.open(archive) as tar:
        tar.extractall(partial, filter="data")
    (top,) = partial.iterdir()
    top.rename(target)
    partial.rmdir()


def setup() -> None:
    machine = (platform.system(), platform.machine())
    if machine not in EMSCRIPTEN:
        raise SlimError(f"No Emscripten build for {' '.join(machine)}. On Windows, use WSL.")
    system, name, checksum = EMSCRIPTEN[machine]
    downloads = TOOLS / "dl"
    godot = fetch(*GODOT, downloads / "godot")
    scons = fetch(*SCONS, downloads / "scons")
    emscripten = fetch(EMSCRIPTEN_BUILD.format(system, name), checksum, downloads / "emscripten")
    unpack(godot, TOOLS / "src")
    unpack(scons, TOOLS / "scons")
    unpack(emscripten, TOOLS / "em")
    print(f"Ready in {TOOLS}")


def engine_source() -> Path:
    source = TOOLS / "src"
    if not (source / "SConstruct").exists():
        raise SlimError("The build tools are missing. Run: slim.py setup")
    return source


def plan_for(args: argparse.Namespace) -> tuple[scan.Plan, bool]:
    engine = scan.Engine(engine_source())
    if args.preset:
        preset = json.loads((HERE / "presets" / f"{args.preset}.json").read_text())
        options = {f"module_{name}_enabled": "yes" if name in preset["modules"] else "no" for name in engine.modules}
        unknown = set(preset["modules"]) - set(engine.modules)
        if unknown:
            raise SlimError(f"presets/{args.preset}.json names modules this Godot doesn't have: {', '.join(sorted(unknown))}")
        return scan.Plan(options | preset["options"], [], {}), False
    if not args.project:
        raise SlimError("Name a project folder, or a ready-made --preset.")
    usage = scan.scan_project(args.project.resolve(), engine, args.keep)
    for warning in usage.warnings:
        print(f"Warning: {warning}")
    return scan.make_plan(engine, usage, not args.all_classes), usage.threads


def part_costs() -> dict[str, int]:
    """What each part adds, measured by tests/measure_costs.py on a small engine. Parts share code, so sums run high."""
    path = HERE / "costs.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return data["costs"] if data["godot"] == GODOT_VERSION else {}


def show(plan: scan.Plan) -> None:
    if plan.kept:
        costs = part_costs()
        print("Kept, what it adds to the download, and the first place that needs it:")
        for name, why in sorted(plan.kept.items(), key=lambda item: (-costs.get(item[0], 0), item[0])):
            cost = f"{costs[name] / 1e6:.2f} MB" if name in costs else ""
            print(f"  {name:18}{cost:>9}   {why}")
    off = [o.removeprefix("disable_") for o, v in plan.options.items() if o.startswith("disable_") and v == "yes"]
    print(f"Left out: {', '.join(off)}")
    print(f"          {sum(v == 'no' for o, v in plan.options.items() if o.startswith('module_'))} modules, "
          f"{len(plan.disabled_classes)} unused node and resource types with everything that inherits them")


def compile_engine(plan: scan.Plan, threads: bool, jobs: int, smallest: bool) -> Path:
    source = engine_source()
    node = shutil.which("node")
    if not node:
        raise SlimError("Node.js is needed to build: https://nodejs.org")
    config = TOOLS / "emscripten_config"
    config.write_text(f"LLVM_ROOT = {str(TOOLS / 'em/bin')!r}\nBINARYEN_ROOT = {str(TOOLS / 'em')!r}\nNODE_JS = {node!r}\n")
    profile = TOOLS / "slim.gdbuild"
    profile.write_text(scan.godot_profile(plan))
    options = {
        "platform": "web", "target": "template_release", "production": "yes", "lto": "full", "scu_build": "yes",
        "threads": "yes" if threads else "no", "optimize": "size_extra" if smallest else "size",
        "progress": "no", "build_profile": str(profile),
        "cache_path": str(TOOLS / "cache"), "cache_limit": "6",  # GiB; a part compiled once is reused by the next build
    } | plan.options
    environment = os.environ | {
        "EM_CONFIG": str(config), "PYTHONPATH": str(TOOLS / "scons"),
        "PATH": f"{TOOLS / 'em/emscripten'}{os.pathsep}{os.environ['PATH']}",
    }
    command = [sys.executable, "-c", "import SCons.Script; SCons.Script.main()", f"-j{jobs}", *(f"{k}={v}" for k, v in options.items())]
    log = TOOLS / "build.log"
    print(f"Building with {jobs} jobs. This takes a few minutes. Log: {log}", flush=True)
    with log.open("w") as out:
        run = subprocess.run(["nice", "-n", "10", *command], cwd=source, env=environment, stdout=out, stderr=subprocess.STDOUT)
    if run.returncode:
        raise SlimError(f"The build failed. The end of {log}:\n" + "\n".join(log.read_text(errors="replace").splitlines()[-25:]))
    return source / "bin" / f"godot.web.template_release.wasm32{'' if threads else '.nothreads'}.zip"


def engine_size(template: Path) -> tuple[int, int]:
    """Bytes of the engine file, plain and with gzip -9."""
    with zipfile.ZipFile(template) as archive:
        wasm = archive.read("godot.wasm")
    return len(wasm), len(gzip.compress(wasm, 9))


def report(template: Path) -> None:
    plain, packed = engine_size(template)
    print(f"{template}\nEngine file: {plain / 1e6:.1f} MB, {packed / 1e6:.2f} MB with gzip "
          f"({100 - 100 * packed / OFFICIAL_WASM_GZIP:.0f}% smaller than the official one)")


def build(args: argparse.Namespace) -> None:
    plan, threads = plan_for(args)
    show(plan)
    built = compile_engine(plan, threads, args.jobs, args.smallest)
    target = args.out or Path(f"{args.preset or 'slim'}_web_release.zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(built, target)
    report(target.resolve())
    if args.install:
        if not args.project:
            raise SlimError("--install needs a project folder.")
        folder = args.project / "slim_engine"
        folder.mkdir(exist_ok=True)
        (folder / ".gdignore").touch()
        shutil.copy(built, folder / "web_release.zip")
        presets = args.project / "export_presets.cfg"
        presets.write_text(webtest.set_template(presets.read_text(encoding="utf-8"), "res://slim_engine/web_release.zip"), encoding="utf-8")
        print(f"{presets} now exports with {folder / 'web_release.zip'}. Reopen the project if the editor is open.")


def test(args: argparse.Namespace) -> None:
    godot = shutil.which(args.godot)
    if not godot:
        raise SlimError(f"{args.godot} not found. Pass the Godot {GODOT_VERSION} program with --godot.")
    version = subprocess.run([godot, "--version"], capture_output=True, text=True).stdout.strip()
    if not version.startswith(GODOT_VERSION.replace("-", ".")):
        raise SlimError(f"{godot} is {version}, but this engine is for {GODOT_VERSION}.")
    if not args.template.exists():
        raise SlimError(f"{args.template} doesn't exist. Run build first, or pass --template.")
    if not webtest.compare(args.project.resolve(), args.template, args.pictures.resolve(), godot, args.chrome, args.keys, args.seconds, args.until):
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    for name in ("scan", "build"):
        command = commands.add_parser(name)
        command.add_argument("project", type=Path, nargs="?")
        command.add_argument("--keep", action="append", default=[], metavar="NAME", help="keep a class or module the scan can't see; repeatable")
        command.add_argument("--all-classes", action="store_true", help="only leave out whole parts, not single unused node types")
        command.add_argument("--preset", choices=sorted(p.stem for p in (HERE / "presets").glob("*.json")), help="a ready-made selection instead of a project")
        if name == "build":
            command.add_argument("--out", type=Path, help="where to put the template (default: slim_web_release.zip here)")
            command.add_argument("--install", action="store_true", help="copy it into the project and set it in the Web export preset")
            command.add_argument("--smallest", action="store_true", help="trade a little speed for size")
            command.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    command = commands.add_parser("test")
    command.add_argument("project", type=Path)
    command.add_argument("--template", type=Path, default=Path("slim_web_release.zip"))
    command.add_argument("--keys", nargs="*", default=[], metavar="KEY", help="keys to press, such as Enter ArrowRight KeyD wait:1000")
    command.add_argument("--until", default="", metavar="TEXT", help="wait until the game prints this, for games that can play themselves")
    command.add_argument("--seconds", type=float, default=5, help="how long to measure after the keys")
    command.add_argument("--pictures", type=Path, default=Path("slim_test"))
    command.add_argument("--godot", default="godot")
    command.add_argument("--chrome")
    args = parser.parse_args()
    if args.command == "setup":
        setup()
    elif args.command == "scan":
        show(plan_for(args)[0])
    elif args.command == "build":
        build(args)
    else:
        test(args)


if __name__ == "__main__":
    try:
        main()
    except (SlimError, scan.ScanError, webtest.TestError) as error:
        sys.exit(f"Error: {error}")
