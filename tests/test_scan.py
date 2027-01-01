"""Run: python3 -m unittest discover tests   (needs the Godot source from slim.py setup)"""
import base64
import http.server
import functools
import hashlib
import re
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scan
import slim
import webtest

if "--godot" in sys.argv:  # python3 tests/test_scan.py --godot 4.7
    slim.choose_version(sys.argv.pop(sys.argv.index("--godot") + 1))
    sys.argv.remove("--godot")
ENGINE = scan.Engine(slim.engine_source())
FONT = 'importer="font_data_dynamic"\ntype="FontFile"\n'


class ScanTest(unittest.TestCase):
    def plan(self, files: dict[str, str | bytes], keep: list[str] | None = None) -> scan.Plan:
        with tempfile.TemporaryDirectory() as folder:
            for name, content in {"project.godot": "", **files}.items():
                path = Path(folder) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content if isinstance(content, bytes) else content.encode())
            self.usage = scan.scan_project(Path(folder), ENGINE, keep)
            return scan.make_plan(ENGINE, self.usage)

    def assertOn(self, plan: scan.Plan, *modules: str) -> None:
        for name in modules:
            self.assertEqual(plan.options.get(f"module_{name}_enabled", "yes"), "yes", name)

    def assertOff(self, plan: scan.Plan, *modules: str) -> None:
        for name in modules:
            self.assertEqual(plan.options.get(f"module_{name}_enabled", "no"), "no", name)

    def assertRegistered(self, plan: scan.Plan, name: str, expected: bool = True) -> None:
        dropped = set(ENGINE.ancestors(name)) & set(plan.disabled_classes)
        self.assertEqual(not dropped, expected, f"{name}: {dropped}")

    def test_empty_project_drops_everything(self) -> None:
        plan = self.plan({"a.gd": "extends Node\n"})
        self.assertTrue(all(v == "yes" for k, v in plan.options.items() if k.startswith("disable_") and k != "disable_2d"))
        self.assertEqual(plan.options.get("disable_2d", "no"), "no")
        self.assertOff(plan, "freetype", "tilemap", "mp3", "websocket", "svg", "webp", "godot_physics_2d")
        self.assertOn(plan, "gdscript", "text_server_fb")
        self.assertRegistered(plan, "Sprite2D", False)

    def test_comments_and_strings_do_not_count(self) -> None:
        plan = self.plan({"a.gd": 'extends Node\n# RigidBody2D would be nice\nvar a = "a RigidBody2D here" # TileMapLayer\n'})
        self.assertEqual(plan.options["disable_physics_2d"], "yes")
        self.assertOff(plan, "tilemap")

    def test_class_name_as_text_counts(self) -> None:
        plan = self.plan({"a.gd": 'extends Node\nfunc f():\n\treturn ClassDB.instantiate("Sprite2D")\n'})
        self.assertRegistered(plan, "Sprite2D")

    def test_strings_with_escapes_and_hashes(self) -> None:
        code, strings = scan.code_and_strings('var a = "\\"#" + r"\\\\" + \'\'\'x\n#y\'\'\'\nTimer.new() # Label\n')
        self.assertIn("Timer.new()", code)
        self.assertNotIn("Label", code)
        self.assertEqual(len(strings), 3)
        self.assertEqual(code.count("\n"), 3)

    def test_physics_from_a_scene(self) -> None:
        plan = self.plan({"a.tscn": '[gd_scene format=3]\n\n[node name="P" type="CharacterBody2D"]\n'})
        self.assertEqual(plan.options["disable_physics_2d"], "no")
        self.assertEqual(plan.options.get("disable_2d", "no"), "no")
        self.assertOn(plan, "godot_physics_2d")
        self.assertOff(plan, "navigation_2d")
        self.assertRegistered(plan, "CollisionObject2D")

    def test_tile_collisions_need_physics(self) -> None:
        tiles = '[gd_resource type="TileSet" format=3]\n\n[resource]\n'
        self.assertEqual(self.plan({"t.tres": tiles}).options["disable_physics_2d"], "yes")
        plan = self.plan({"t.tres": tiles + "physics_layer_0/collision_layer = 1\n"})
        self.assertOn(plan, "tilemap", "godot_physics_2d")

    def test_fonts(self) -> None:
        self.assertOn(self.plan({"f.ttf.import": FONT}), "freetype")
        self.assertEqual(self.plan({"f.ttf.import": FONT}).options["brotli"], "no")
        self.assertEqual(self.plan({"f.woff2.import": FONT}).options["brotli"], "yes")
        self.assertOn(self.plan({"f.ttf.import": FONT + "multichannel_signed_distance_field=true\n"}), "msdfgen", "freetype")

    def test_right_to_left_text_needs_the_advanced_text_server(self) -> None:
        plan = self.plan({"a.gd": 'extends Label\nfunc _ready():\n\ttext = "\u0645\u0631\u062d\u0628\u0627"\n'})
        self.assertOn(plan, "text_server_adv")
        self.assertOff(plan, "text_server_fb")

    def test_sound_and_texture_imports(self) -> None:
        self.assertOn(self.plan({"a.mp3.import": 'importer="mp3"\ntype="AudioStreamMP3"\n'}), "mp3")
        self.assertOn(self.plan({"a.ogg.import": 'importer="oggvorbisstr"\ntype="AudioStreamOggVorbis"\n'}), "vorbis", "ogg")
        self.assertOn(self.plan({"a.png.import": 'importer="texture"\ncompress/mode=0\n'}), "webp")
        self.assertOn(self.plan({"a.png.import": 'importer="texture"\ncompress/mode=2\n'}), "bcdec", "etcpak")
        self.assertOn(self.plan({"a.png.import": 'importer="texture"\ncompress/mode=4\n'}), "basis_universal")

    def test_calls_that_need_a_module(self) -> None:
        self.assertOn(self.plan({"a.gd": "extends Node\n@rpc func f(): pass\n"}), "multiplayer")
        self.assertOn(self.plan({"a.gd": "extends Node\nvar s := WebSocketPeer.new()\n"}), "websocket")
        self.assertOn(self.plan({"a.gd": "extends Node\nvar c := Crypto.new()\n"}), "mbedtls")
        self.assertOn(self.plan({"a.gd": "extends Node\nfunc f(b): Image.new().load_jpg_from_buffer(b)\n"}), "jpg")

    def test_talking_to_the_web_page(self) -> None:
        for line, kept in (
            ('JavaScriptBridge.eval("1")', "yes"), ('JavaScriptBridge.get_interface("window").alert("hi")', "yes"),
            ("var page = JavaScriptBridge", "yes"), ('Engine.get_singleton("JavaScriptBridge").eval("1")', "yes"),
            ('JavaScriptBridge.download_buffer(data, "a.txt")', "no"), ("print(1)", "no"),
        ):
            with self.subTest(line):
                self.assertEqual(self.plan({"a.gd": f"extends Node\nfunc f(data): {line}\n"}).options["javascript_eval"], kept)

    def test_imported_3d_scene(self) -> None:
        plan = self.plan({"m.glb.import": 'importer="scene"\ntype="PackedScene"\n'})
        self.assertEqual(plan.options["disable_3d"], "no")
        self.assertRegistered(plan, "MeshInstance3D")

    def test_script_inside_a_scene(self) -> None:
        plan = self.plan({"a.tscn": '[gd_scene format=3]\n\n[sub_resource type="GDScript" id="1"]\nscript/source = "extends Node\nvar s = \\"x\\"\nvar w = WebSocketPeer.new()\n"\n'})
        self.assertOn(plan, "websocket")

    def test_binary_scene_is_read_or_reported(self) -> None:
        self.assertEqual(self.plan({"a.scn": b"RSRC\0\0\x0c\0\0\0RigidBody2D\0"}).options["disable_physics_2d"], "no")
        self.plan({"a.scn": b"RSCC\0\0"})
        self.assertEqual(len(self.usage.warnings), 1)

    def test_excluded_and_ignored_files(self) -> None:
        preset = '[preset.0]\n\nname="Web"\nplatform="Web"\nexclude_filter="tests/*, *.bak.gd"\n\n[preset.0.options]\n\nvariant/thread_support=true\n'
        body = "extends RigidBody2D\n"
        plan = self.plan({"export_presets.cfg": preset, "tests/a.gd": body, "b.bak.gd": body, "raw/.gdignore": "", "raw/c.gd": body})
        self.assertEqual(plan.options["disable_physics_2d"], "yes")
        self.assertTrue(self.usage.threads)

    def test_gdextension_is_refused(self) -> None:
        with self.assertRaises(scan.ScanError):
            self.plan({"a.gdextension": ""})

    def test_classes_the_engine_creates_by_itself(self) -> None:
        plan = self.plan({"a.gd": "extends OptionButton\n"})
        for name in ("PopupMenu", "ScrollContainer", "VScrollBar"):
            self.assertRegistered(plan, name)

    def test_classes_a_script_reaches_without_naming_them(self) -> None:
        self.assertRegistered(self.plan({"a.gd": "extends Node\n"}), "Camera2D", False)
        plan = self.plan({"a.gd": "extends Node\nfunc f():\n\treturn get_viewport().get_camera_2d().zoom\n"})
        self.assertRegistered(plan, "Camera2D")

    def test_built_in_font_stays_until_the_project_sets_its_own(self) -> None:
        scene = '[gd_scene format=3]\n\n[node name="A" type="Label"]\n'
        plan = self.plan({"a.tscn": scene})
        self.assertEqual((plan.options["module_freetype_enabled"], plan.options["brotli"]), ("yes", "yes"))
        plan = self.plan({"a.tscn": scene, "project.godot": '[gui]\n\ntheme/custom_font="res://f.fnt"\n'})
        self.assertEqual((plan.options["module_freetype_enabled"], plan.options["brotli"]), ("no", "no"))
        theme = '[gd_resource type="Theme" format=3]\n\n[resource]\ndefault_font{} = 1\n'
        config = '[gui]\n\ntheme/custom="res://t.tres"\n'
        self.assertEqual(self.plan({"a.tscn": scene, "t.tres": theme.format(""), "project.godot": config}).options["brotli"], "no")
        self.assertEqual(self.plan({"a.tscn": scene, "t.tres": theme.format("_size"), "project.godot": config}).options["brotli"], "yes")
        self.assertEqual(self.plan({"a.gd": "extends Node2D\n"}).options["brotli"], "no")

    def test_compressed_scene_and_other_binary_resources_are_read(self) -> None:
        try:
            from compression import zstd
            pack = zstd.compress
        except ImportError:
            import zstandard
            pack = zstandard.ZstdCompressor().compress
        content = b"\0" * 5000 + b"GridMap\0"
        blocks = [pack(content[:4096]), pack(content[4096:])]
        header = b"RSCC" + struct.pack("<III", 2, 4096, len(content)) + struct.pack("<2I", *map(len, blocks))
        self.assertRegistered(self.plan({"a.scn": header + b"".join(blocks)}), "GridMap")
        self.assertRegistered(self.plan({"a.material": b"RSRC\0ORMMaterial3D\0"}), "ORMMaterial3D")

    def test_imported_3d_scene_is_read_when_up_to_date(self) -> None:
        settings = '[remap]\n\nimporter="scene"\ntype="PackedScene"\npath="res://.godot/imported/a.glb-1.scn"\n'
        files = {"a.glb": b"glb", "a.glb.import": settings, ".godot/imported/a.glb-1.scn": b"RSRC\0MeshInstance3D\0"}
        fresh = f'source_md5="{hashlib.md5(b"glb").hexdigest()}"\n'
        self.assertRegistered(self.plan(files | {".godot/imported/a.glb-1.md5": fresh}), "VehicleBody3D", False)
        self.assertEqual(self.usage.warnings, [])
        self.assertRegistered(self.plan(files | {".godot/imported/a.glb-1.md5": 'source_md5="old"\n'}), "VehicleBody3D")
        self.assertIn("a.glb", self.usage.warnings[0])

    def test_part_joined_to_a_project_brings_its_classes(self) -> None:
        def plan(*names: str) -> scan.Plan:
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "project.godot").touch()
                usage = scan.scan_project(Path(folder), ENGINE)
                scan.add_parts(ENGINE, usage, slim.choose_parts(list(names)))
                return scan.make_plan(ENGINE, usage)

        self.assertRegistered(plan(), "CharacterBody2D", False)
        self.assertRegistered(plan("physics-2d"), "CharacterBody2D")
        self.assertRegistered(plan("tilemap"), "TileMapLayer")
        self.assertRegistered(plan("extras"), "RegEx")
        self.assertRegistered(plan("ui"), "RichTextLabel")
        self.assertEqual(plan("3d").options["disable_physics_3d"], "yes")
        self.assertRegistered(plan("3d"), "MeshInstance3D")
        self.assertRegistered(plan("physics-3d"), "RigidBody3D")
        self.assertEqual(plan("physics-3d").options["disable_navigation_3d"], "yes")

    def test_languages_that_wrap_without_spaces_need_the_big_text_engine(self) -> None:
        self.assertOn(self.plan({"a.tscn": '[node name="A" type="Label"]\ntext = "\u3053\u3093\u306b\u3061\u306f"\n'}), "text_server_adv")
        self.assertOn(self.plan({"project.godot": 'locale/translations=PackedStringArray("res://t.zh_CN.translation")\n'}), "text_server_adv")
        self.assertOff(self.plan({"a.tscn": '[node name="A" type="Label"]\ntext = "\u041f\u0440\u0438\u0432\u0435\u0442"\n'}), "text_server_adv")

    def test_only_the_3d_physics_engine_in_use_is_kept(self) -> None:
        body = {"a.gd": "extends RigidBody3D\n"}
        plan = self.plan(body | {"project.godot": '[physics]\n\n3d/physics_engine="Jolt Physics"\n'})
        self.assertOn(plan, "jolt_physics")
        self.assertOff(plan, "godot_physics_3d")
        plan = self.plan(body)
        self.assertOn(plan, "godot_physics_3d")
        self.assertOff(plan, "jolt_physics")

    def test_3d_scene_drops_2d(self) -> None:
        plan = self.plan({"a.tscn": '[gd_scene format=3]\n\n[node name="B" type="RigidBody3D"]\n'})
        self.assertEqual((plan.options.get("disable_2d", "yes"), plan.options["disable_3d"], plan.options["disable_physics_2d"]), ("yes", "no", "yes"))
        self.assertOn(plan, "godot_physics_3d")

    def test_keep(self) -> None:
        plan = self.plan({}, ["websocket", "Sprite2D"])
        self.assertOn(plan, "websocket")
        self.assertRegistered(plan, "Sprite2D")
        with self.assertRaises(scan.ScanError):
            self.plan({}, ["Nonsense"])

    def test_disabled_classes_never_include_a_kept_one(self) -> None:
        plan = self.plan({"a.gd": "extends Sprite2D\nvar t := Timer.new()\n"})
        for name in ("Sprite2D", "Timer", "Node2D", "CanvasItem", "Texture2D", "StyleBoxFlat", "Window"):
            self.assertRegistered(plan, name)


class ToolTest(unittest.TestCase):
    def test_parts_match_this_godot(self) -> None:
        known = slim.part_list()
        for piece in [known["basics"], *known["parts"].values()]:
            self.assertLessEqual(set(piece.get("modules", [])), set(ENGINE.modules) | {"regex", "tilemap"})  # one version each
        self.assertGreater(slim.part_costs()["basics"], 1_000_000)
        self.assertGreater(slim.part_cost("fonts", slim.part_costs()), 100_000)

    def test_build_form_offers_every_part(self) -> None:
        form = (slim.HERE / ".github/workflows/build.yml").read_text()
        for name in slim.part_list()["parts"]:
            self.assertIn(f"\n      {name}:\n", form)
            self.assertIn(f"inputs['{name}'] && '{name},'", form)
        self.assertIn(f"options: [none, {', '.join(slim.part_list()['bundles'])}]", form)
        self.assertLessEqual(len(re.findall(r"^      [\w-]+:\n        description:", form, re.M)), 25)  # GitHub's limit

    def test_deprecated_features_always_stay(self) -> None:
        # Without them a SpinBox silently loses its prefix, and scenes lose properties saved under older names.
        self.assertEqual(slim.plan_from_parts(ENGINE, {}).options["deprecated"], "yes")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "project.godot").touch()
            self.assertNotEqual(scan.make_plan(ENGINE, scan.scan_project(Path(folder), ENGINE)).options.get("deprecated"), "no")

    def test_version_comes_from_the_project(self) -> None:
        before = slim.release
        with tempfile.TemporaryDirectory() as folder:
            for features, expected in (('"4.7", "GL Compatibility"', "4.7.2-stable"), ('"4.8"', "4.8-stable")):
                Path(folder, "project.godot").write_text(f"[application]\n\nconfig/features=PackedStringArray({features})\n")
                slim.choose_version(None, Path(folder))
                self.assertEqual(slim.release.name, expected)
            slim.choose_version("4.7", Path(folder))
            self.assertEqual(slim.release.name, "4.7.2-stable")
        slim.release = before

    def test_parts_join(self) -> None:
        alone = slim.plan_from_parts(ENGINE, {}).options
        self.assertEqual((alone["disable_physics_2d"], alone["module_freetype_enabled"], alone["brotli"]), ("yes", "no", "no"))
        joined = slim.plan_from_parts(ENGINE, slim.choose_parts(["physics-3d", "languages"])).options
        self.assertEqual((joined["disable_3d"], joined["disable_physics_3d"], joined["module_jolt_physics_enabled"]), ("no", "no", "yes"))
        self.assertEqual((joined["module_text_server_adv_enabled"], joined["module_text_server_fb_enabled"], joined["module_freetype_enabled"]), ("yes", "no", "yes"))
        with self.assertRaises(slim.SlimError):
            slim.choose_parts(["physics"])

    def test_only_web_presets_get_the_template(self) -> None:
        text = ('[preset.0]\n\nname="Mac"\nplatform="macOS"\n\n[preset.0.options]\n\ncustom_template/release=""\n\n'
                '[preset.1]\n\nname="Web"\nplatform="Web"\n\n[preset.1.options]\n\ncustom_template/debug=""\ncustom_template/release="old"\n')
        changed = webtest.set_template(text, "new.zip")
        self.assertEqual(changed.count('"new.zip"'), 1)
        self.assertIn('[preset.0.options]\n\ncustom_template/release=""', changed)
        self.assertIn('custom_template/debug=""', changed)

    def test_project_without_a_web_preset_gets_one(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "export_presets.cfg"
            path.write_text('[preset.0]\n\nname="Mac"\nplatform="macOS"\n\n[preset.0.options]\n\n')
            self.assertEqual(webtest.web_preset_name(Path(folder)), "Web")
            self.assertEqual(path.read_text().count("[preset.1]"), 1)
            self.assertEqual(webtest.web_preset_name(Path(folder)), "Web")
            self.assertEqual(path.read_text().count('platform="Web"'), 1)

    def test_pictures_may_shift_a_little_but_nothing_may_vanish(self) -> None:
        width, height = webtest.SMALL

        def picture(*marks: tuple[int, int]) -> str:
            cells = bytearray(b"\x20\x20\x20\xff" * (width * height))
            for x, y in marks:
                for column in range(10):
                    cells[(y * width + x + column) * 4 : (y * width + x + column) * 4 + 3] = b"\xf0\xf0\xf0"
            return base64.b64encode(cells).decode()

        both = picture((20, 20), (50, 60))
        self.assertEqual(webtest.difference(both, both), 0)
        self.assertEqual(webtest.difference(both, picture((21, 20), (50, 60))), 0)
        self.assertGreater(webtest.difference(both, picture((20, 20))), 0.02)
        self.assertGreater(webtest.difference(picture((20, 20)), both), 0.02)

    def test_download_is_checked(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            site, folder = Path(temp) / "site", Path(temp) / "dl"
            site.mkdir()
            (site / "file.bin").write_bytes(b"hello" * 1000)
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site))
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            handler.func.log_message = lambda *_: None
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}/file.bin"
            good = hashlib.sha256(b"hello" * 1000).hexdigest()
            self.assertEqual(slim.fetch(url, good, folder).read_bytes(), b"hello" * 1000)
            with self.assertRaises(slim.SlimError):
                slim.fetch(url, "0" * 64, folder)
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
