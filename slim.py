#!/usr/bin/env python3
"""Builds the smallest Godot web engine that still runs your game.

  slim.py setup [PROJECT]    download the build tools for its Godot version (about 340 MB, once)
  slim.py scan  PROJECT      show which engine parts a project uses, and why
  slim.py parts [NAME ...]   list the parts you can pick yourself, and what they add
  slim.py build PROJECT      build a web export template with only those parts
  slim.py install PROJECT    use a built template in the project's Web export
  slim.py test  PROJECT      play the game on the official and the slim engine in headless Chrome and compare

Needs Python 3.14, or 3.12 with the zstandard package, Node.js, and for `test` Godot and Chrome.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import gzip
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import scan
import webtest

HERE = Path(__file__).resolve().parent
TOOLS = Path(os.environ.get("GODOT_WEB_BUILD", Path.home() / "godot-web-build"))

SCONS = (
    "https://files.pythonhosted.org/packages/8e/43/d6285848e893c19682c06e92679dc1a07d37ff7ea148747b1df681ec496c/scons-4.11.1-py3-none-any.whl",
    "454cef364348053422696e3d2ecb4fa593c96a624f955842eaaea64f95c8d11d",
)


@dataclass(frozen=True)
class Version:
    """One Godot release, from versions.json. An engine only runs games exported by the same version."""

    name: str
    source: str  # SHA-256 sums of Godot's files, from its GitHub release
    editor: str  # the Linux editor and the export templates, which only the test on a build server downloads
    templates: str
    emscripten: str  # the compiler version in Godot's own .github/workflows/web_builds.yml
    emscripten_build: str  # its build and sums, from github.com/emscripten-core/emsdk/blob/main/bazel/revisions.bzl
    compilers: dict[str, str]
    official_gzip: int  # gzip -9 of the engine in Godot's own web_nothreads_release.zip, or 0 if not measured

    @property
    def folder(self) -> Path:
        return TOOLS / self.name


VERSIONS = {name: Version(**data) for name, data in json.loads((HERE / "versions.json").read_text()).items()}
NEWEST = next(iter(VERSIONS))
release = VERSIONS[NEWEST]  # the one this run works with


def choose_version(wanted: str | None, project: Path | None = None) -> None:
    """Uses the version asked for, else the one in project.godot, else the newest."""
    global release
    if wanted:
        release = VERSIONS[wanted]
        return
    config = project / "project.godot" if project else None
    if not config or not config.exists():
        return
    found = re.search(r"^config/features=PackedStringArray\((.*?)\)", config.read_text(encoding="utf-8"), re.M)
    saved = re.search(r'"(\d+\.\d+)"', found[1]) if found else None
    if saved and saved[1] in VERSIONS:
        release = VERSIONS[saved[1]]
    elif saved:
        print(f"This project was last saved with Godot {saved[1]}, which this tool has no engine for. Using {release.name}: "
              "open and export the project with that version.", file=sys.stderr)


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


def check_python() -> None:
    """Godot's build scripts and packed scenes need Zstandard, which Python has had since 3.14."""
    if sys.version_info < (3, 12):
        raise SlimError("Python 3.12 or newer is needed.")
    if sys.version_info < (3, 14) and not importlib.util.find_spec("zstandard"):
        raise SlimError(f"Python before 3.14 needs one package: {sys.executable} -m pip install zstandard")


def setup() -> None:
    machine = f"{platform.system()} {platform.machine()}"
    if machine not in release.compilers:
        raise SlimError(f"No Emscripten build for {machine}. On Windows, use WSL.")
    system = "mac" if machine.startswith("Darwin") else "linux"
    archive = f"wasm-binaries{'-arm64' if machine.endswith(('arm64', 'aarch64')) else ''}.tar.xz"
    downloads = TOOLS / "dl"
    source = fetch(f"https://github.com/godotengine/godot/releases/download/{release.name}/godot-{release.name}.tar.xz", release.source, downloads / "godot")
    scons = fetch(*SCONS, downloads / "scons")
    compiler = fetch(f"https://storage.googleapis.com/webassembly/emscripten-releases-builds/{system}/{release.emscripten_build}/{archive}",
                     release.compilers[machine], downloads / f"emscripten-{release.emscripten}")
    release.folder.mkdir(parents=True, exist_ok=True)
    unpack(source, release.folder / "src")
    unpack(scons, TOOLS / "scons")
    unpack(compiler, release.folder / "em")
    print(f"Ready in {TOOLS}, for Godot {release.name}")


def engine_source() -> Path:
    source = release.folder / "src"
    if not (source / "SConstruct").exists():
        raise SlimError(f"The build tools for Godot {release.name} are missing. Run: slim.py setup --godot-version {release.name[:3]}")
    return source


def part_list() -> dict:
    return json.loads((HERE / "parts.json").read_text())


def choose_parts(names: list[str]) -> dict[str, dict]:
    """The named parts and bundles, joined together with everything they need."""
    known = part_list()
    chosen: dict[str, dict] = {}

    def add(name: str) -> None:
        if name in known["bundles"]:
            for part in known["bundles"][name]:
                add(part)
        elif name not in known["parts"]:
            raise SlimError(f"No part is called {name}. Choose from: {', '.join([*known['bundles'], *known['parts']])}")
        elif name not in chosen:
            for part in known["parts"][name].get("needs", []):
                add(part)
            chosen[name] = known["parts"][name]

    for name in names:
        add(name)
    return chosen


def plan_from_parts(engine: scan.Engine, parts: dict[str, dict]) -> scan.Plan:
    """An engine for no project in particular: the basics and the chosen parts, with every class they have."""
    pieces = [part_list()["basics"], *parts.values()]
    modules = {module for piece in pieces for module in piece.get("modules", [])}
    chosen = {option for piece in pieces for option in piece.get("options", [])}
    if "text_server_adv" in modules:
        modules.remove("text_server_fb")  # one or the other
    # A module this Godot version doesn't have is skipped: in 4.7, tile maps are always there.
    options = {f"module_{name}_enabled": "yes" if name in modules else "no" for name in engine.modules}
    for name in ("3d", "physics_2d", "physics_3d", "navigation_2d", "navigation_3d", "xr", "advanced_gui"):
        options[f"disable_{name}"] = "no" if name in chosen else "yes"
    for name in ("deprecated", "minizip", "brotli", "javascript_eval"):
        options[name] = "yes" if name in chosen else "no"
    return scan.Plan(options, [], {})


def plan_for(args: argparse.Namespace) -> tuple[scan.Plan, bool]:
    engine = scan.Engine(engine_source())
    parts = choose_parts(args.parts)
    if not args.project:
        return plan_from_parts(engine, parts), False
    usage = scan.scan_project(args.project.resolve(), engine, args.keep)
    scan.add_parts(engine, usage, parts)
    for warning in usage.warnings:
        print(f"Warning: {warning}")
    return scan.make_plan(engine, usage, not args.all_classes), usage.threads


def part_costs() -> dict[str, int]:
    """Bytes each piece adds, and the basics alone, measured by tests/measure_costs.py."""
    path = HERE / "costs.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return data["costs"]  # measured on one version; the others come close


def part_cost(name: str, costs: dict[str, int]) -> int:
    """A part is measured as a whole or as its pieces. A physics engine counts as one with the nodes that use it."""
    part = part_list()["parts"][name]
    return costs.get(name) or sum(costs.get(piece, 0) for piece in {*part.get("modules", []), *part.get("options", [])})


def show_parts(names: list[str]) -> None:
    known, costs = part_list(), part_costs()
    parts = choose_parts(names) if names else known["parts"]
    print(f"  {'basics':16}{costs.get('basics', 0) / 1e6:>5.2f} MB   {known['basics']['about']}")
    for name, part in parts.items():
        needs = f" (brings {', '.join(part['needs'])})" if "needs" in part else ""
        print(f"  {name:16}{f'{part_cost(name, costs) / 1e6:.2f}' if part_cost(name, costs) else '?':>5} MB   {part['about']}{needs}")
    if names:
        total = costs.get("basics", 0) + sum(part_cost(name, costs) for name in parts)
        print(f"Joined together: about {total / 1e6:.1f} MB with gzip. The official engine is {VERSIONS[NEWEST].official_gzip / 1e6:.2f} MB.")
    else:
        for name, members in known["bundles"].items():
            print(f"\nBundle {name}: {', '.join(members)}")


def show(plan: scan.Plan) -> None:
    if plan.kept:
        costs = part_costs()
        print("Kept, what it adds to the download where measured, and the first place that needs it:")
        for name, why in sorted(plan.kept.items(), key=lambda item: (-costs.get(item[0], 0), item[0])):
            cost = f"{costs[name] / 1e6:.2f} MB" if name in costs else ""
            print(f"  {name:18}{cost:>9}   {why}")
    off = [o.removeprefix("disable_") for o, v in plan.options.items() if o.startswith("disable_") and v == "yes"]
    print(f"Left out: {', '.join(off)}")
    print(f"          {sum(v == 'no' for o, v in plan.options.items() if o.startswith('module_'))} modules, "
          f"{len(plan.disabled_classes)} unused node and resource types with everything that inherits them")


@contextlib.contextmanager
def one_build_at_a_time() -> Iterator[None]:
    """All builds use the same source folder, so a second one waits for the first."""
    with (TOOLS / "build.lock").open("w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another build is running. Waiting for it to finish...", flush=True)
            fcntl.flock(file, fcntl.LOCK_EX)
        yield


def compile_engine(plan: scan.Plan, threads: bool, jobs: int, smallest: bool, target: Path) -> None:
    """Builds the engine and puts the export template in `target`."""
    source = engine_source()
    with one_build_at_a_time():
        target.parent.mkdir(parents=True, exist_ok=True)
        built = run_scons(source, plan, threads, jobs, smallest, target.with_suffix(".log"))
        shutil.copy(built, target)


def run_scons(source: Path, plan: scan.Plan, threads: bool, jobs: int, smallest: bool, log: Path) -> Path:
    node = shutil.which("node")
    if not node:
        raise SlimError("Node.js is needed to build: https://nodejs.org")
    compiler = release.folder / "em"
    config = release.folder / "emscripten_config"
    config.write_text(f"LLVM_ROOT = {str(compiler / 'bin')!r}\nBINARYEN_ROOT = {str(compiler)!r}\nNODE_JS = {node!r}\n")
    profile = release.folder / "slim.gdbuild"
    profile.write_text(scan.godot_profile(plan))
    options = {
        "platform": "web", "target": "template_release", "production": "yes", "lto": "full", "scu_build": "yes",
        "threads": "yes" if threads else "no", "optimize": "size_extra" if smallest else "size",
        "progress": "no", "build_profile": str(profile),
        "cache_path": str(release.folder / "cache"), "cache_limit": "6",  # GiB; a part compiled once is reused by the next build
    } | plan.options
    environment = os.environ | {
        "EM_CONFIG": str(config), "PYTHONPATH": str(TOOLS / "scons"),
        "PATH": f"{compiler / 'emscripten'}{os.pathsep}{os.environ['PATH']}",
    }
    command = [sys.executable, "-c", "import SCons.Script; SCons.Script.main()", f"-j{jobs}", *(f"{k}={v}" for k, v in options.items())]
    print(f"Building with {jobs} jobs. This takes a few minutes. Log: {log.resolve()}", flush=True)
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
    smaller = f" ({100 - 100 * packed / release.official_gzip:.0f}% smaller than the official one)" if release.official_gzip else ""
    print(f"{template}\nEngine file for Godot {release.name}: {plain / 1e6:.1f} MB, {packed / 1e6:.2f} MB with gzip{smaller}")


def build(args: argparse.Namespace) -> None:
    plan, threads = plan_for(args)
    show(plan)
    target = args.out or Path("slim_web_release.zip")
    compile_engine(plan, threads, args.jobs, args.smallest, target)
    report(target.resolve())
    if args.install:
        if not args.project:
            raise SlimError("--install needs a project folder.")
        install(args.project, target)


def install(project: Path, template: Path) -> None:
    if not (project / "project.godot").exists():
        raise SlimError(f"No project.godot in {project}")
    if not template.exists():
        raise SlimError(f"{template} doesn't exist. Run build first, or pass --template.")
    folder = project / "slim_engine"
    folder.mkdir(exist_ok=True)
    (folder / ".gdignore").touch()
    shutil.copy(template, folder / "web_release.zip")
    webtest.web_preset_name(project)  # adds a Web preset if there is none
    presets = project / "export_presets.cfg"
    presets.write_text(webtest.set_template(presets.read_text(encoding="utf-8"), "res://slim_engine/web_release.zip"), encoding="utf-8")
    print(f"{presets} now exports with {folder / 'web_release.zip'}. Reopen the project if the editor is open.")


def test(args: argparse.Namespace) -> None:
    godot = shutil.which(args.godot)
    if not godot:
        raise SlimError(f"{args.godot} not found. Pass the Godot {release.name} program with --godot.")
    version = subprocess.run([godot, "--version"], capture_output=True, text=True).stdout.strip()
    if not version.startswith(release.name.replace("-", ".")):
        raise SlimError(f"{godot} is {version}, but this engine is for {release.name}. Pass that program with --godot, or choose with --godot-version.")
    if not args.template.exists():
        raise SlimError(f"{args.template} doesn't exist. Run build first, or pass --template.")
    size = re.fullmatch(r"(\d+)x(\d+)", args.size)
    if not size:
        raise SlimError("--size needs a width and height, such as 390x844.")
    sys.exit(webtest.compare(args.project.resolve(), args.template, args.pictures.resolve(), godot, args.chrome, args.keys, args.seconds,
                             args.until, (int(size[1]), int(size[2])), args.patience))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup", help="download the build tools for the project's Godot version, else the newest") \
        .add_argument("project", type=Path, nargs="?")
    for name in ("scan", "build"):
        command = commands.add_parser(name)
        command.add_argument("project", type=Path, nargs="?")
        command.add_argument("--keep", action="append", default=[], metavar="NAME", help="keep a class or module the scan can't see; repeatable")
        command.add_argument("--all-classes", action="store_true", help="only leave out whole parts, not single unused node types")
        command.add_argument("--with", dest="parts", type=lambda text: text.split(","), default=[], metavar="PART,PART",
                             help="join these parts of parts.json to the engine; without a project, to just the basics")
        if name == "build":
            command.add_argument("--out", type=Path, help="where to put the template (default: slim_web_release.zip here)")
            command.add_argument("--install", action="store_true", help="copy it into the project and set it in the Web export preset")
            command.add_argument("--smallest", action="store_true", help="trade a little speed for size")
            command.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    commands.add_parser("parts").add_argument("names", nargs="*", metavar="NAME")
    command = commands.add_parser("install")
    command.add_argument("project", type=Path)
    command.add_argument("--template", type=Path, default=Path("slim_web_release.zip"))
    command = commands.add_parser("test")
    command.add_argument("project", type=Path)
    command.add_argument("--template", type=Path, default=Path("slim_web_release.zip"))
    command.add_argument("--keys", nargs="*", default=[], metavar="KEY", help="keys, clicks and taps, such as Enter KeyD wait:1000 click:576,324 tap:576,324")
    command.add_argument("--size", default="1152x648", help="size of the game on the page (default: 1152x648)")
    command.add_argument("--until", default="", metavar="TEXT", help="wait until the game prints this, for games that can play themselves")
    command.add_argument("--patience", type=float, default=900, metavar="SECONDS", help="how long to wait for --until (default: 900)")
    command.add_argument("--seconds", type=float, default=5, help="how long to measure after the keys")
    command.add_argument("--pictures", type=Path, default=Path("slim_test"))
    command.add_argument("--godot", default="godot")
    command.add_argument("--browser", "--chrome", dest="chrome", metavar="PATH", help="Chrome, Chromium or Firefox (default: Chrome)")
    commands.add_parser("version", help="print the version for a project, with the checksums of its Linux editor and templates") \
        .add_argument("project", type=Path, nargs="?")
    for command in commands.choices.values():
        command.add_argument("--godot-version", choices=VERSIONS, help="default: the one in project.godot, else the newest")
    args = parser.parse_args()
    check_python()
    choose_version(args.godot_version, getattr(args, "project", None))
    if args.command == "setup":
        setup()
    elif args.command == "scan":
        show(plan_for(args)[0])
    elif args.command == "version":
        print(release.name, release.editor, release.templates)
    elif args.command == "install":
        install(args.project, args.template)
    elif args.command == "parts":
        show_parts(args.names)
    elif args.command == "build":
        build(args)
    else:
        test(args)


if __name__ == "__main__":
    try:
        main()
    except (SlimError, scan.ScanError, webtest.TestError) as error:
        sys.exit(f"Error: {error}")
