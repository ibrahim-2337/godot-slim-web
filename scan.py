"""Works out which parts of the Godot engine a project uses, from its scenes, scripts, resources and import settings.

The class list, inheritance and class-to-module mapping come from the Godot source itself (its class reference and the
tables behind the editor's Engine Compilation Configuration), so they follow the engine version you build.

Everything here errs on the side of keeping a part: a wrong "used" costs a few kilobytes, a wrong "unused" breaks a game.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

NAME = re.compile(r"\b[A-Z][A-Za-z0-9_]*\b")
TAG_TYPE = re.compile(r'^\[(?:node|sub_resource|ext_resource|gd_resource)\b[^\n]*?\btype="([A-Za-z0-9_@]+)"', re.M)
IMPORT_VALUE = r'^{}="?([^"\n]*)"?$'
TEXT_SUFFIXES = {".gd", ".tscn", ".tres", ".gdshader", ".csv", ".json", ".po", ".txt", ".cfg"}
IMAGE_MODULES = {"jpg": "jpg", "webp": "webp", "svg": "svg", "bmp": "bmp", "tga": "tga", "ktx": "ktx", "dds": "dds"}
# Scripts that run right to left, change the shape of letters, or wrap without spaces. Only the advanced text server
# handles those: the small one breaks lines at spaces.
COMPLEX_SCRIPT = re.compile("[\u0590-\u08ff\u0900-\u0dff\u0e00-\u0eff\u0f00-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\ufb1d-\ufdff\ufe70-\ufeff]")
COMPLEX_LOCALE = re.compile(r"\b(?:ar|he|fa|ur|hi|bn|ta|te|ml|kn|gu|pa|mr|ne|si|th|lo|my|km|bo|zh|ja)(?:_\w+)?\b")
# Crypto classes live in core, but only the mbedtls module makes them work.
CRYPTO = {"Crypto", "CryptoKey", "X509Certificate", "HMACContext", "TLSOptions", "StreamPeerTLS", "PacketPeerDTLS", "DTLSServer"}
# Godot keeps these with everything that inherits them: disabling them clashes with unrelated classes, or the engine
# creates them by itself. The first five are from Godot's own detector.
ALWAYS_KEEP = ("Font", "InputEvent", "ShaderInclude", "StyleBox", "Window")
# Resources the engine hands to a script without the project ever naming them.
ENGINE_MADE = (
    "Image", "ImageTexture", "CompressedTexture2D", "PlaceholderTexture2D", "DPITexture", "AtlasTexture", "Theme", "World2D",
    "World3D", "ViewportTexture", "ButtonGroup", "PackedScene", "GDScript", "Shader", "ShaderMaterial", "Environment",
)
# What an imported 3D scene can contain, for a project Godot hasn't imported yet.
SCENE_3D = (
    "Node3D", "MeshInstance3D", "ArrayMesh", "Skeleton3D", "Skin", "BoneAttachment3D", "Camera3D", "DirectionalLight3D",
    "OmniLight3D", "SpotLight3D", "AnimationPlayer", "AnimationLibrary", "Animation", "StandardMaterial3D", "ORMMaterial3D",
    "StaticBody3D", "RigidBody3D", "AnimatableBody3D", "Area3D", "VehicleBody3D", "VehicleWheel3D", "CollisionShape3D",
    "BoxShape3D", "SphereShape3D", "CapsuleShape3D", "CylinderShape3D", "ConvexPolygonShape3D", "ConcavePolygonShape3D",
    "NavigationRegion3D", "NavigationMesh", "OccluderInstance3D", "ArrayOccluder3D", "MultiMeshInstance3D", "MultiMesh",
)


class ScanError(Exception):
    pass


@dataclass
class ClassInfo:
    parent: str = ""
    module: str = ""
    links: set[str] = field(default_factory=set)  # classes in the types of its methods and properties
    members: dict[str, set[str]] = field(default_factory=dict)  # the same, by method and property
    makes: set[str] = field(default_factory=set)  # what it creates for itself, such as PopupMenu's ScrollContainer


class Engine:
    """What one Godot source tree contains."""

    def __init__(self, source: Path) -> None:
        self.classes: dict[str, ClassInfo] = {}
        self.text_classes: set[str] = set()  # those that draw text with a font from the theme
        for path in [*source.glob("doc/classes/*.xml"), *source.glob("modules/*/doc_classes/*.xml")]:
            root = ET.parse(path).getroot()
            if root.tag != "class" or root.get("api_type") == "editor":
                continue
            info = ClassInfo(root.get("inherits", ""), path.parts[-3] if path.parts[-2] == "doc_classes" else "")
            for member in [*root.iter("method"), *root.iter("member"), *root.iter("signal")]:
                types = {name for element in member.iter() for name in NAME.findall(element.get("type", ""))}
                if types:
                    info.members.setdefault(member.get("name", ""), set()).update(types)
                    info.links |= types
            self.classes[root.get("name", "")] = info
            if root.find(".//theme_item[@data_type='font']") is not None or root.find("./members/member[@type='Font']") is not None:
                self.text_classes.add(root.get("name", ""))
        if not self.classes:
            raise ScanError(f"No class reference in {source}: is this the Godot source?")
        for header in [*source.glob("scene/**/*.h"), *source.glob("modules/**/*.h")]:
            names = re.findall(r"\bGDCLASS\((\w+),", header.read_text(errors="ignore"))
            code = header.with_suffix(".cpp")
            if names and code.exists():
                made = set(re.findall(r"\bmemnew\((\w+)", code.read_text(errors="ignore"))) & set(self.classes)
                for name in names:
                    if name in self.classes:
                        self.classes[name].makes = made
        self.modules = sorted(p.parent.name for p in source.glob("modules/*/config.py"))

        profile = (source / "editor/settings/editor_build_profile.cpp").read_text()
        table = profile[profile.index("EditorBuildProfile::build_option_classes = {"):]
        table = table[: table.index("\n};")]
        self.option_classes = {
            name: re.findall(r'"(\w+)"', body)
            for name, body in re.findall(r"\{ BUILD_OPTION_(\w+), \{(.*?)\} \},", table, re.S)
        }
        registered = (source / "scene/register_scene_types.cpp").read_text()
        blocks = re.findall(r"#ifndef ADVANCED_GUI_DISABLED\n(.*?)#endif", registered, re.S)
        self.advanced_gui = set(re.findall(r"GDREGISTER_\w*CLASS\((\w+)\)", "".join(blocks)))
        theme = (source / "scene/theme/default_theme.cpp").read_text()
        self.icon_classes = set(re.findall(r'set_icon\([^;]*?"([A-Z]\w+)", ', theme)) & set(self.classes)
        self.icon_classes |= set(re.findall(r'set_icon\([^;]*?, "([A-Z]\w+)"', theme)) & set(self.classes)
        for name, found in (("option table", self.option_classes), ("advanced UI", self.advanced_gui), ("icons", self.icon_classes)):
            if not found:
                raise ScanError(f"Could not read the {name} from this Godot version: scan.py needs an update.")

    def ancestors(self, name: str) -> list[str]:
        """The class itself first, then what it inherits."""
        line = []
        while name in self.classes:
            line.append(name)
            name = self.classes[name].parent
        return line

    def is_a(self, name: str, base: str) -> bool:
        return base in self.ancestors(name)


@dataclass
class Usage:
    """Everything a project needs, each with the first place that asked for it."""

    classes: dict[str, str] = field(default_factory=dict)
    options: dict[str, str] = field(default_factory=dict)  # build options and modules that must stay on
    words: set[str] = field(default_factory=set)  # every name in the scripts, to follow calls such as a.b().c
    warnings: list[str] = field(default_factory=list)
    not_imported: list[str] = field(default_factory=list)  # 3D scenes whose content had to be guessed
    threads: bool = False
    physics_3d: tuple[str, ...] = ("godot_physics_3d",)  # the 3D physics engine named in the project settings
    own_font: bool = False  # the project sets a font for all its text, so Godot's built-in one is never drawn

    def need(self, option: str, why: str) -> None:
        self.options.setdefault(option, why)


def code_and_strings(source: str) -> tuple[str, list[str]]:
    """GDScript without comments and strings, and the strings on their own. Line numbers are kept."""
    code, strings, i = [], [], 0
    while i < len(source):
        ch = source[i]
        if ch == "#":
            while i < len(source) and source[i] != "\n":
                i += 1
            continue
        if ch in "\"'":
            quote = ch * 3 if source.startswith(ch * 3, i) else ch
            end = i + len(quote)
            while end < len(source) and not source.startswith(quote, end):
                end += 2 if source[end] == "\\" else 1  # raw strings pair up backslashes too
            text = source[i + len(quote) : end]
            strings.append(text)
            code.append('""' + "\n" * text.count("\n"))
            i = end + len(quote)
            continue
        code.append(ch)
        i += 1
    return "".join(code), strings


def setting(text: str, key: str) -> str:
    match = re.search(IMPORT_VALUE.format(re.escape(key)), text, re.M)
    return match.group(1) if match else ""


def web_preset(project: Path) -> tuple[list[str], bool, bool]:
    """(exclude patterns, threads, GDExtension support) of the first Web export preset."""
    path = project / "export_presets.cfg"
    if not path.exists():
        return [], False, False
    text = path.read_text(encoding="utf-8")
    for match in re.finditer(r"^\[preset\.(\d+)\]\n(.*?)(?=^\[preset\.\d+\]|\Z)", text, re.M | re.S):
        body = match.group(2)
        if setting(body, "platform") == "Web":
            patterns = [p.strip().removeprefix("res://") for p in setting(body, "exclude_filter").split(",") if p.strip()]
            return patterns, setting(body, "variant/thread_support") == "true", setting(body, "variant/extensions_support") == "true"
    return [], False, False


def project_files(project: Path, exclude: list[str]) -> list[Path]:
    found: list[Path] = []

    def walk(folder: Path) -> None:
        if (folder / ".gdignore").exists():
            return
        for path in sorted(folder.iterdir()):
            relative = path.relative_to(project).as_posix()
            if path.name.startswith(".") or path.is_symlink():
                continue
            if path.is_dir():
                walk(path)
            elif not any(fnmatch.fnmatch(relative.lower(), pattern.lower()) for pattern in exclude):
                found.append(path)

    walk(project)
    return found


def scan_script(source: str, where: str, engine: Engine, usage: Usage, first_line: int = 1) -> None:
    code, strings = code_and_strings(source)
    usage.words.update(re.findall(r"[a-z_]\w*", code), *(re.findall(r"[a-z_]\w*", text) for text in strings))
    for number, line in enumerate(code.split("\n"), first_line):
        for name in NAME.findall(line):
            if name in engine.classes:
                usage.classes.setdefault(name, f"{where}:{number}")
    for text in strings:
        # Class names handed over as text: ClassDB.instantiate("Timer"), find_children("*", "Label").
        if text in engine.classes:
            usage.classes.setdefault(text, f'{where} ("{text}")')

    def calls(pattern: str) -> bool:
        return re.search(pattern, code) is not None

    if calls(r"@rpc\b|\brpc(?:_id)?\s*\(|\bmultiplayer\s*\."):
        usage.need("module_multiplayer_enabled", where)
    # Godot's javascript_eval option is more than eval: without it, get_interface, create_callback and the rest quietly return nothing.
    if calls(r"\bJavaScriptObject\b|\bJavaScriptBridge\b(?!\s*\.\s*(?:download_buffer|force_fs_sync|pwa_\w+)\b)") or "JavaScriptBridge" in strings:
        usage.need("javascript_eval", where)
    if calls(r"\bload_resource_pack\s*\("):
        usage.need("minizip", where)
    for kind, module in IMAGE_MODULES.items():
        if calls(rf"\bload_{kind}_from_\w+\s*\("):
            usage.need(f"module_{module}_enabled", where)
    if calls(r"\bsave_(?:jpg|webp|exr|dds)\w*\s*\("):
        for kind, module in (("jpg", "jpg"), ("webp", "webp"), ("exr", "tinyexr"), ("dds", "dds")):
            if calls(rf"\bsave_{kind}\w*\s*\("):
                usage.need(f"module_{module}_enabled", where)
    if calls(r"\bImage\b") and calls(r"\bload_from_file\s*\(|\.load\s*\("):
        for module in ("jpg", "webp"):
            usage.need(f"module_{module}_enabled", f"{where} (loads images while running)")
    if calls(r"\bFontFile\b") and calls(r"\bload_dynamic_font\s*\(|\.data\s*="):
        usage.need("module_freetype_enabled", f"{where} (loads fonts while running)")
    if calls(r"\bget_theme_(?:default_)?font\s*\(|\bfallback_font\b|\btooltip_text\b"):
        usage.classes.setdefault("Label", f"{where} (draws text)")
    if calls(r"\bopentype_features\b|\bfont_features\b|\bTEXT_DIRECTION_RTL\b"):
        usage.need("module_text_server_adv_enabled", where)


def imported_scene(path: Path, settings: str) -> bytes | None:
    """What Godot made of an imported 3D scene, if it has imported the file as it is now."""
    project = next((folder for folder in path.parents if (folder / "project.godot").exists()), None)
    source, name = path.with_suffix(""), setting(settings, "path").removeprefix("res://")
    if not project or not name or not source.exists():
        return None
    scene, sums = project / name, (project / name).with_suffix(".md5")
    if not scene.exists() or not sums.exists():
        return None
    if setting(sums.read_text(), "source_md5") != hashlib.md5(source.read_bytes()).hexdigest():
        return None
    return resource_bytes(scene)


def scan_import(path: Path, where: str, engine: Engine, usage: Usage) -> None:
    text = path.read_text(encoding="utf-8")
    importer, kind = setting(text, "importer"), setting(text, "type")
    if importer in ("keep", "skip"):
        return
    if kind in engine.classes:
        usage.classes.setdefault(kind, where)
    if importer == "font_data_dynamic":
        usage.need("module_freetype_enabled", where)
        if path.name.lower().endswith(".woff2.import"):
            usage.need("brotli", where)
        if setting(text, "multichannel_signed_distance_field") == "true":
            usage.need("module_msdfgen_enabled", where)
        if setting(text, "opentype_features") not in ("", "{}"):
            usage.need("module_text_server_adv_enabled", where)
    elif importer in ("mp3", "oggvorbisstr"):
        usage.need("module_mp3_enabled" if importer == "mp3" else "module_vorbis_enabled", where)
    elif importer in ("texture", "2d_array_texture", "3d_texture", "cubemap_texture", "cubemap_array_texture"):
        mode = setting(text, "compress/mode")
        if mode in ("0", "1", ""):
            usage.need("module_webp_enabled", where)
        elif mode == "2":
            # Browsers without the format unpack it in software.
            for module in ("bcdec", "etcpak", "astcenc"):
                usage.need(f"module_{module}_enabled", f"{where} (VRAM compressed)")
        elif mode == "4":
            usage.need("module_basis_universal_enabled", where)
    elif importer == "scene" or kind == "PackedScene":
        content = imported_scene(path, text)
        names = class_names(content, engine) if content is not None else SCENE_3D
        if content is None:
            usage.not_imported.append(where.removesuffix(".import"))
        for name in names:
            usage.classes.setdefault(name, f"{where} (imported 3D scene)")
        usage.need("module_webp_enabled", f"{where} (embedded textures)")
        if "2" in (setting(text, "gltf/embedded_image_handling"), setting(text, "fbx/embedded_image_handling")):
            usage.need("module_basis_universal_enabled", f"{where} (embedded textures)")


def scan_resource(path: Path, where: str, engine: Engine, usage: Usage) -> None:
    text = path.read_text(encoding="utf-8")
    for match in TAG_TYPE.finditer(text):
        name = match.group(1)
        if name in engine.classes:
            usage.classes.setdefault(name, f"{where}:{text.count(chr(10), 0, match.start()) + 1}")
    for match in re.finditer(r'^script/source = "(.*?)(?<!\\)"$', text, re.M | re.S):
        source = match.group(1).replace('\\"', '"').replace("\\\\", "\\")
        scan_script(source, where, engine, usage, text.count("\n", 0, match.start()) + 1)
    if re.search(r"^tooltip_text = ", text, re.M):
        usage.classes.setdefault("Label", f"{where} (tooltip)")
    if re.search(r"^physics_layer_\d+/", text, re.M):
        usage.classes.setdefault("StaticBody2D", f"{where} (tile collisions)")
    if re.search(r"^navigation_layer_\d+/", text, re.M):
        usage.classes.setdefault("NavigationRegion2D", f"{where} (tile navigation)")
    if re.search(r"^(?:opentype_features|text_direction = 2|layout_direction = 3)", text, re.M):
        usage.need("module_text_server_adv_enabled", where)


def unzstd(data: bytes, size: int) -> bytes:
    try:
        from compression import zstd  # Python 3.14
    except ImportError:
        import zstandard
        return zstandard.ZstdDecompressor().decompress(data, max_output_size=size)
    return zstd.decompress(data)


def resource_bytes(path: Path) -> bytes | None:
    """The content of a binary scene or resource, or None if it can't be unpacked. The layout is in file_access_compressed.cpp."""
    data = path.read_bytes()
    if data[:4] != b"RSCC":
        return data
    try:
        mode, block, total = struct.unpack_from("<III", data, 4)
        if mode != 2 or not block:  # Godot only writes Zstandard here
            return None
        count = total // block + 1
        start, parts = 16 + 4 * count, []
        for length in struct.unpack_from(f"<{count}I", data, 16):
            parts.append(unzstd(data[start : start + length], block) if length else b"")
            start += length
    except Exception:  # each Zstandard package has its own error type
        return None
    return b"".join(parts)


def class_names(data: bytes, engine: Engine) -> list[str]:
    return sorted({raw.decode() for raw in re.findall(rb"[A-Z][A-Za-z0-9_]{2,}", data)} & set(engine.classes))


def scan_binary(path: Path, where: str, engine: Engine, usage: Usage) -> None:
    data = resource_bytes(path)
    if data is None:
        usage.warnings.append(f"{where} could not be read. Save it as .tscn or .tres, or name what it uses with --keep.")
        return
    for name in class_names(data, engine):
        usage.classes.setdefault(name, where)


def is_binary_resource(path: Path) -> bool:
    """Godot also saves binary resources as .material, .mesh, .theme, .anim and others."""
    with path.open("rb") as file:
        return file.read(4) in (b"RSRC", b"RSCC")


def scan_project(project: Path, engine: Engine, keep: list[str] | None = None) -> Usage:
    config = project / "project.godot"
    if not config.exists():
        raise ScanError(f"No project.godot in {project}")
    usage = Usage()
    exclude, usage.threads, extensions = web_preset(project)
    if extensions:
        raise ScanError("The Web preset has Extensions Support on. GDExtension needs a different kind of build, which this tool doesn't make.")

    for path in project_files(project, exclude):
        where = path.relative_to(project).as_posix()
        suffix = path.suffix.lower()
        if suffix == ".gdextension":
            raise ScanError(f"{where}: GDExtension needs a different kind of build. Exclude it from the Web preset or use the official template.")
        if suffix == ".cs":
            raise ScanError(f"{where}: this tool builds GDScript games only.")
        if suffix == ".import":
            scan_import(path, where, engine, usage)
        elif suffix == ".gd":
            scan_script(path.read_text(encoding="utf-8"), where, engine, usage)
        elif suffix in (".tscn", ".tres"):
            scan_resource(path, where, engine, usage)
        elif suffix in (".scn", ".res") or is_binary_resource(path):
            scan_binary(path, where, engine, usage)
        if suffix in TEXT_SUFFIXES and COMPLEX_SCRIPT.search(path.read_text(encoding="utf-8", errors="ignore")):
            usage.need("module_text_server_adv_enabled", f"{where} (Arabic, Hindi, Chinese or a similar script)")

    text = config.read_text(encoding="utf-8")
    locales = re.findall(r'locale/translations=PackedStringArray\((.*?)\)', text)
    if locales and COMPLEX_LOCALE.search(" ".join(re.findall(r"\.(\w+)\.translation", locales[0]))):
        usage.need("module_text_server_adv_enabled", "project.godot (translations)")
    if re.search(r"force_right_to_left_layout_direction=true", text):
        usage.need("module_text_server_adv_enabled", "project.godot (right-to-left layout)")

    engine_name = setting(text, "3d/physics_engine")
    usage.physics_3d = {"": ("godot_physics_3d",), "DEFAULT": ("godot_physics_3d",), "GodotPhysics3D": ("godot_physics_3d",),
                        "Jolt Physics": ("jolt_physics",)}.get(engine_name, ("godot_physics_3d", "jolt_physics"))
    usage.own_font = setting(text, "theme/custom_font") != ""
    theme = project / setting(text, "theme/custom").removeprefix("res://")
    if theme.is_file():
        usage.own_font |= re.search(rb"\bdefault_font\b(?!_)", resource_bytes(theme) or b"") is not None
    if usage.not_imported:
        usage.warnings.append(f"Godot hasn't imported {usage.not_imported[0]} yet, so this assumes it contains everything a 3D scene can. "
                              "Open the project in Godot once for a smaller engine.")

    for name in keep or []:
        if name in engine.classes:
            usage.classes[name] = "--keep"
        elif name in engine.modules:
            usage.need(f"module_{name}_enabled", "--keep")
        else:
            raise ScanError(f"--keep {name}: no engine class or module has that name.")
    return usage


def add_parts(engine: Engine, usage: Usage, parts: dict[str, dict]) -> None:
    """Keeps parts of parts.json that the project itself doesn't use, with their classes."""
    chosen = {option for part in parts.values() for option in part.get("options", [])}
    modules = {module for part in parts.values() for module in part.get("modules", [])}
    # Most 3D physics nodes are 3D nodes too: without this, 3D alone would bring physics along.
    others = {base for option in ("3D", "PHYSICS_2D", "PHYSICS_3D", "NAVIGATION_2D", "NAVIGATION_3D", "XR")
              if option.lower() not in chosen for base in engine.option_classes[option]}
    for name, part in parts.items():
        why = f"--with {name}"
        for module in part.get("modules", []):
            usage.need(f"module_{module}_enabled", why)
        bases = set()
        for option in part.get("options", []):
            if option.upper() in engine.option_classes:
                bases.update(engine.option_classes[option.upper()])
            elif option == "advanced_gui":
                bases |= engine.advanced_gui
            else:
                usage.need(option, why)
        for cls in part.get("classes", []):  # in a module in one Godot version and in the core in another
            if cls in engine.classes:
                usage.classes.setdefault(cls, why)
        for cls, info in engine.classes.items():
            line = set(engine.ancestors(cls))
            if (info.module in part.get("modules", []) or line & bases) and not line & others and (not info.module or info.module in modules):
                usage.classes.setdefault(cls, why)


@dataclass
class Plan:
    options: dict[str, str]  # scons options
    disabled_classes: list[str]
    kept: dict[str, str]  # kept part -> why


def make_plan(engine: Engine, usage: Usage, trim_classes: bool = True) -> Plan:
    # A class is needed with everything it inherits, and with what its methods and properties hand out.
    named: dict[str, str] = {}
    for name, where in usage.classes.items():
        for step in engine.ancestors(name):
            named.setdefault(step, where)
    reachable = set(named)
    for name in list(named):
        for link in engine.classes[name].links:
            reachable.update(engine.ancestors(link))
    for name in ENGINE_MADE:
        reachable.update(engine.ancestors(name))
    for name in engine.classes:
        if any(engine.is_a(name, base) for base in ALWAYS_KEEP):
            reachable.update(engine.ancestors(name))

    # A script can get at classes it never names: get_viewport().get_camera_2d() needs Camera2D, and Godot refuses a
    # script whose calls involve a class the engine doesn't have. The idea is from KevinTCoughlin/gdslim.
    pending = list(reachable)
    while pending:
        info = engine.classes[pending.pop()]
        named_types = {name for member in info.members.keys() & usage.words for name in info.members[member]}
        for name in info.makes | named_types:
            fresh = set(engine.ancestors(name)) - reachable
            reachable |= fresh
            pending.extend(fresh)

    kept: dict[str, str] = {}

    def used(option: str) -> bool:
        for name in engine.option_classes.get(option, []):
            if name in named:
                kept[option.lower()] = f"{name} in {named[name]}"
                return True
        return False

    options: dict[str, str] = {}
    for option in ("2D", "3D", "PHYSICS_2D", "PHYSICS_3D", "NAVIGATION_2D", "NAVIGATION_3D", "XR"):
        if option in engine.option_classes:  # 4.7 can't leave out 2D
            options[f"disable_{option.lower()}"] = "no" if used(option) else "yes"
    if options["disable_xr"] == "no" or options["disable_physics_3d"] == "no" or options["disable_navigation_3d"] == "no":
        options["disable_3d"] = "no"
    if options["disable_3d"] == "yes" and "disable_2d" in options:
        options["disable_2d"] = "no"  # a game with neither draws its UI with the 2D part
    fancy = sorted(engine.advanced_gui & set(named))
    options["disable_advanced_gui"] = "no" if fancy else "yes"
    if fancy:
        kept["advanced_gui"] = f"{fancy[0]} in {named[fancy[0]]}"

    wanted = dict(usage.options)
    for name, where in named.items():
        module = engine.classes[name].module
        if module:
            wanted.setdefault(f"module_{module}_enabled", f"{name} in {where}")
        if name in CRYPTO:
            wanted.setdefault("module_mbedtls_enabled", f"{name} in {where}")
        if name == "DPITexture":
            wanted.setdefault("module_svg_enabled", f"{name} in {where}")
        if name in engine.icon_classes:
            wanted.setdefault("module_svg_enabled", f"icons of {name} in {where}")
    text = sorted(engine.text_classes & set(named))
    if text and not usage.own_font:
        why = f"Godot's built-in font ({text[0]} in {named[text[0]]}); a font of your own in GUI > Theme > Custom Font replaces it"
        wanted.setdefault("module_freetype_enabled", why)
        wanted.setdefault("brotli", why)
    if options["disable_physics_2d"] == "no":
        wanted.setdefault("module_godot_physics_2d_enabled", kept["physics_2d"])
    if options["disable_physics_3d"] == "no":
        for module in usage.physics_3d:
            wanted.setdefault(f"module_{module}_enabled", kept["physics_3d"])
    for dimension in ("2d", "3d"):
        if options[f"disable_navigation_{dimension}"] == "no":
            wanted.setdefault(f"module_navigation_{dimension}_enabled", kept[f"navigation_{dimension}"])
    for module, needs in (
        ("theora", ("ogg", "vorbis")), ("vorbis", ("ogg",)), ("msdfgen", ("freetype",)), ("ktx", ("basis_universal",)),
        ("webxr", ()), ("gridmap", ()), ("csg", ()), ("zip", ()),
    ):
        if f"module_{module}_enabled" in wanted:
            for need in needs:
                wanted.setdefault(f"module_{need}_enabled", f"needed by {module}")
    if "module_zip_enabled" in wanted:
        wanted.setdefault("minizip", wanted["module_zip_enabled"])
    wanted["module_gdscript_enabled"] = "always kept"
    advanced_text = "module_text_server_adv_enabled"
    wanted.setdefault(advanced_text if advanced_text in wanted else "module_text_server_fb_enabled", "always kept")

    for module in engine.modules:
        option = f"module_{module}_enabled"
        options[option] = "yes" if option in wanted else "no"
    for option in ("minizip", "brotli", "javascript_eval"):
        options[option] = "yes" if option in wanted else "no"
    for option, why in wanted.items():
        kept[option.removeprefix("module_").removesuffix("_enabled")] = why

    disabled = []
    if trim_classes:
        for name in sorted(engine.classes):
            line = engine.ancestors(name)
            if name in reachable or not ({"Node", "Resource"} & set(line)) or name in ("Node", "Resource"):
                continue
            if len(line) < 2 or line[1] in reachable:  # its own children go with it
                disabled.append(name)
    return Plan(options, disabled, kept)


def godot_profile(plan: Plan) -> str:
    """The class list in the format of Godot's own build profiles."""
    return json.dumps({"type": "build_profile", "disabled_classes": plan.disabled_classes}, indent="\t") + "\n"
