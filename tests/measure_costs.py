#!/usr/bin/env python3
"""Measures what each engine part adds to the download and writes costs.json, which `slim.py scan` shows.

Builds the tiny preset once, then once more per part, so it takes about an hour. Run it for every new Godot version.
A finished part is skipped, so it can be stopped and started again.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scan
import slim

COSTS = slim.HERE / "costs.json"


def modules(*names: str, on: bool = True) -> dict[str, str]:
    return {f"module_{name}_enabled": "yes" if on else "no" for name in names}


FONTS = modules("freetype")
SPACE = {"disable_3d": "no"}
# part: (options to change, the part it is measured on top of)
PARTS: dict[str, tuple[dict[str, str], str]] = {
    "freetype": (FONTS, "tiny"),
    "brotli": (FONTS | {"brotli": "yes"}, "freetype"),
    "tilemap": (modules("tilemap"), "tiny"),
    "mp3": (modules("mp3"), "tiny"),
    "visual_shader": (modules("visual_shader"), "tiny"),
    "websocket": (modules("websocket"), "tiny"),
    "multiplayer": (modules("multiplayer"), "tiny"),
    "mbedtls": (modules("mbedtls"), "tiny"),
    "basis_universal": (modules("basis_universal"), "tiny"),
    "text_server_adv": (modules("text_server_adv") | modules("text_server_fb", on=False), "tiny"),
    # Already in the tiny engine, so these are measured by leaving them out.
    "svg": (modules("svg", on=False), "tiny"),
    "vorbis": (modules("vorbis", "ogg", on=False), "tiny"),
    "advanced ui": ({"disable_advanced_gui": "no"}, "tiny"),
    "physics_2d": ({"disable_physics_2d": "no"} | modules("godot_physics_2d"), "tiny"),
    "navigation_2d": ({"disable_navigation_2d": "no"} | modules("navigation_2d"), "tiny"),
    "3d": (SPACE, "tiny"),
    "physics_3d": (SPACE | {"disable_physics_3d": "no"} | modules("godot_physics_3d", "jolt_physics"), "3d"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=6)
    jobs = parser.parse_args().jobs
    base, _ = slim.plan_for(argparse.Namespace(preset="tiny"))
    sizes: dict[str, int] = json.loads(COSTS.read_text())["sizes"] if COSTS.exists() else {}
    for part, (options, _) in {"tiny": ({}, ""), **PARTS}.items():
        if part in sizes:
            continue
        print(f"== {part}", flush=True)
        sizes[part] = slim.engine_size(slim.compile_engine(scan.Plan(base.options | options, [], {}), False, jobs, False))[1]
        costs = {name: abs(sizes[name] - sizes[on]) for name, (_, on) in PARTS.items() if name in sizes and on in sizes}
        COSTS.write_text(json.dumps({"godot": slim.GODOT_VERSION, "unit": "bytes, gzip -9", "costs": costs, "sizes": sizes}, indent="\t") + "\n")
        print(f"   {sizes[part]} bytes, costs {costs.get(part, 0)}", flush=True)


if __name__ == "__main__":
    main()
