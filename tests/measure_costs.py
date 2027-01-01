#!/usr/bin/env python3
"""Measures what each engine part adds to the download and writes costs.json, which `scan` and `parts` show.

Builds the basics once, then once more per part, so it takes about an hour. Run it for every new Godot version.
A finished part is skipped, so it can be stopped and started again.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scan
import slim

COSTS = slim.HERE / "costs.json"


def modules(*names: str, on: bool = True) -> dict[str, str]:
    return {f"module_{name}_enabled": "yes" if on else "no" for name in names}


FONTS = modules("freetype")
SPACE = {"disable_3d": "no"}
# piece: (options to change, the piece it is measured on top of)
PIECES: dict[str, tuple[dict[str, str], str]] = {
    "freetype": (FONTS, "basics"),
    "brotli": (FONTS | {"brotli": "yes"}, "freetype"),
    "msdfgen": (FONTS | modules("msdfgen"), "freetype"),
    "text_server_adv": (modules("text_server_adv") | modules("text_server_fb", on=False), "basics"),
    "advanced_gui": ({"disable_advanced_gui": "no"}, "basics"),
    "physics_2d": ({"disable_physics_2d": "no"} | modules("godot_physics_2d"), "basics"),
    "navigation_2d": ({"disable_navigation_2d": "no"} | modules("navigation_2d"), "basics"),
    "tilemap": (modules("tilemap"), "basics"),
    "noise": (modules("noise"), "basics"),
    "visual_shader": (modules("visual_shader"), "basics"),
    "mp3": (modules("mp3"), "basics"),
    "extras": (modules("interactive_music", "jpg") | {"deprecated": "yes", "javascript_eval": "yes"}, "basics"),
    "websocket": (modules("websocket"), "basics"),
    "multiplayer": (modules("multiplayer"), "basics"),
    "mbedtls": (modules("mbedtls"), "basics"),
    "basis_universal": (modules("basis_universal"), "basics"),
    "3d": (SPACE, "basics"),
    "physics_3d": (SPACE | {"disable_physics_3d": "no"} | modules("godot_physics_3d", "jolt_physics"), "3d"),
    "navigation_3d": (SPACE | {"disable_navigation_3d": "no"} | modules("navigation_3d"), "3d"),
    "blocks-3d": (SPACE | {"disable_physics_3d": "no"} | modules("godot_physics_3d", "jolt_physics", "csg", "gridmap"), "physics_3d"),
    "vram-textures": (modules("astcenc", "bcdec", "etcpak"), "basics"),
    # Already in the basics, so these are measured by leaving them out.
    "svg": (modules("svg", on=False), "basics"),
    "vorbis": (modules("vorbis", "ogg", on=False), "basics"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=6)
    jobs = parser.parse_args().jobs
    basics = slim.plan_from_parts(scan.Engine(slim.engine_source()), {}).options
    sizes: dict[str, int] = json.loads(COSTS.read_text())["sizes"] if COSTS.exists() else {}
    for piece, (options, _) in {"basics": ({}, ""), **PIECES}.items():
        if piece in sizes:
            continue
        print(f"== {piece}", flush=True)
        with tempfile.TemporaryDirectory() as folder:
            template = Path(folder) / "template.zip"
            slim.compile_engine(scan.Plan(basics | options, [], {}), False, jobs, False, template)
            sizes[piece] = slim.engine_size(template)[1]
        costs = {"basics": sizes["basics"]} | {name: abs(sizes[name] - sizes[on]) for name, (_, on) in PIECES.items() if name in sizes}
        COSTS.write_text(json.dumps({"godot": slim.GODOT_VERSION, "unit": "bytes, gzip -9", "costs": costs, "sizes": sizes}, indent="\t") + "\n")
        print(f"   {sizes[piece]} bytes, costs {costs.get(piece, 0)}", flush=True)


if __name__ == "__main__":
    main()
