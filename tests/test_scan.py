"""Run: python3 -m unittest discover tests   (needs the Godot source from slim.py setup)"""
import http.server
import functools
import hashlib
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scan
import slim
import webtest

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
            self.assertEqual(plan.options[f"module_{name}_enabled"], "yes", name)

    def assertOff(self, plan: scan.Plan, *modules: str) -> None:
        for name in modules:
            self.assertEqual(plan.options[f"module_{name}_enabled"], "no", name)

    def assertRegistered(self, plan: scan.Plan, name: str, expected: bool = True) -> None:
        dropped = set(ENGINE.ancestors(name)) & set(plan.disabled_classes)
        self.assertEqual(not dropped, expected, f"{name}: {dropped}")

    def test_empty_project_drops_everything(self) -> None:
        plan = self.plan({"a.gd": "extends Node\n"})
        self.assertTrue(all(v == "yes" for k, v in plan.options.items() if k.startswith("disable_") and k != "disable_2d"))
        self.assertEqual(plan.options["disable_2d"], "no")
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
        self.assertEqual(plan.options["disable_2d"], "no")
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
        self.assertEqual(self.plan({"a.gd": 'extends Node\nfunc f(): JavaScriptBridge.eval("1")\n'}).options["javascript_eval"], "yes")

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

    def test_3d_scene_drops_2d(self) -> None:
        plan = self.plan({"a.tscn": '[gd_scene format=3]\n\n[node name="B" type="RigidBody3D"]\n'})
        self.assertEqual((plan.options["disable_2d"], plan.options["disable_3d"], plan.options["disable_physics_2d"]), ("yes", "no", "yes"))
        self.assertOn(plan, "godot_physics_3d", "jolt_physics")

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
    def test_presets_match_this_godot(self) -> None:
        for path in (slim.HERE / "presets").glob("*.json"):
            args = slim.argparse.Namespace(preset=path.stem)
            self.assertIn("module_gdscript_enabled", slim.plan_for(args)[0].options)

    def test_only_web_presets_get_the_template(self) -> None:
        text = ('[preset.0]\n\nname="Mac"\nplatform="macOS"\n\n[preset.0.options]\n\ncustom_template/release=""\n\n'
                '[preset.1]\n\nname="Web"\nplatform="Web"\n\n[preset.1.options]\n\ncustom_template/debug=""\ncustom_template/release="old"\n')
        changed = webtest.set_template(text, "new.zip")
        self.assertEqual(changed.count('"new.zip"'), 1)
        self.assertIn('[preset.0.options]\n\ncustom_template/release=""', changed)
        self.assertIn('custom_template/debug=""', changed)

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
