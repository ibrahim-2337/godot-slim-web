#!/usr/bin/env python3
"""Measures what each engine part adds to the download and writes costs.json, which `scan` and `parts` show.

Builds a reference engine once, then once more per part, so it takes about an hour. Run it for every new Godot version.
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
    "deprecated": ({"deprecated": "yes"}, "reference"),
    "freetype": (FONTS, "reference"),
    "brotli": (FONTS | {"brotli": "yes"}, "freetype"),
    "msdfgen": (FONTS | modules("msdfgen"), "freetype"),
    "text_server_adv": (modules("text_server_adv") | modules("text_server_fb", on=False), "reference"),
    "advanced_gui": ({"disable_advanced_gui": "no"}, "reference"),
    "physics_2d": ({"disable_physics_2d": "no"} | modules("godot_physics_2d"), "reference"),
    "navigation_2d": ({"disable_navigation_2d": "no"} | modules("navigation_2d"), "reference"),
    "tilemap": (modules("tilemap"), "reference"),
    "noise": (modules("noise"), "reference"),
    "visual_shader": (modules("visual_shader"), "reference"),
    "mp3": (modules("mp3"), "reference"),
    "extras": (modules("interactive_music", "jpg") | {"javascript_eval": "yes"}, "reference"),
    "websocket": (modules("websocket"), "reference"),
    "multiplayer": (modules("multiplayer"), "reference"),
    "mbedtls": (modules("mbedtls"), "reference"),
    "basis_universal": (modules("basis_universal"), "reference"),
    "3d": (SPACE, "reference"),
    "physics_3d": (SPACE | {"disable_physics_3d": "no"} | modules("godot_physics_3d", "jolt_physics"), "3d"),
    "navigation_3d": (SPACE | {"disable_navigation_3d": "no"} | modules("navigation_3d"), "3d"),
    "blocks-3d": (SPACE | {"disable_physics_3d": "no"} | modules("godot_physics_3d", "jolt_physics", "csg", "gridmap"), "physics_3d"),
    "vram-textures": (modules("astcenc", "bcdec", "etcpak"), "reference"),
    # Already in the basics, so these are measured by leaving them out.
    "svg": (modules("svg", on=False), "reference"),
    "vorbis": (modules("vorbis", "ogg", on=False), "reference"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=6)
    jobs = parser.parse_args().jobs
    # The other pieces are measured without the code behind "deprecated", which belongs to the basics.
    reference = slim.plan_from_parts(scan.Engine(slim.engine_source()), {}).options | {"deprecated": "no"}
    sizes: dict[str, int] = json.loads(COSTS.read_text())["sizes"] if COSTS.exists() else {}
    for piece, (options, _) in {"reference": ({}, ""), **PIECES}.items():
        if piece in sizes:
            continue
        print(f"== {piece}", flush=True)
        with tempfile.TemporaryDirectory() as folder:
            template = Path(folder) / "template.zip"
            slim.compile_engine(scan.Plan(reference | options, [], {}), False, jobs, False, template)
            sizes[piece] = slim.engine_size(template)[1]
        costs = {"basics": sizes.get("deprecated", sizes["reference"])} | {name: abs(sizes[name] - sizes[on]) for name, (_, on) in PIECES.items() if name in sizes}
        COSTS.write_text(json.dumps({"godot": slim.GODOT_VERSION, "unit": "bytes, gzip -9", "costs": costs, "sizes": sizes}, indent="\t") + "\n")
        print(f"   {sizes[piece]} bytes, costs {costs.get(piece, 0)}", flush=True)


if __name__ == "__main__":
    main()
