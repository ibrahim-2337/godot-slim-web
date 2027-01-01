#!/usr/bin/env python3
"""Writes a small Godot project that uses many engine features and checks each one while running.

Run: python3 tests/make_demo.py FOLDER [--3d], then: python3 slim.py test FOLDER --template TEMPLATE --until "DEMO "
Every feature prints "ok: name" or "MISSING: name", and the last line counts them.
"""
import math
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import slim

PROJECT = """config_version=5

[application]

config/name="Slim demo"
run/main_scene="res://main.tscn"
config/features=PackedStringArray("4.8", "GL Compatibility")

[rendering]

renderer/rendering_method="gl_compatibility"
"""

PRESET = """[preset.0]

name="Web"
platform="Web"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path=""

[preset.0.options]

custom_template/debug=""
custom_template/release=""
variant/extensions_support=false
variant/thread_support=false
vram_texture_compression/for_desktop=true
"""

SCENE = """[gd_scene format=3]

[ext_resource type="Script" path="res://main.gd" id="1"]
[ext_resource type="Texture2D" path="res://dot.png" id="2"]
[ext_resource type="FontFile" path="res://font.woff2" id="3"]

[sub_resource type="CircleShape2D" id="ball"]
radius = 8.0

[sub_resource type="RectangleShape2D" id="ground"]
size = Vector2(400, 20)

[sub_resource type="ParticleProcessMaterial" id="dust"]
gravity = Vector3(0, 98, 0)

[sub_resource type="Animation" id="slide"]
length = 0.3
tracks/0/type = "value"
tracks/0/path = NodePath("Dot:position")
tracks/0/interp = 1
tracks/0/keys = {
"times": PackedFloat32Array(0, 0.3),
"transitions": PackedFloat32Array(1, 1),
"update": 0,
"values": [Vector2(0, 0), Vector2(100, 0)]
}

[sub_resource type="AnimationLibrary" id="library"]
_data = {
&"slide": SubResource("slide")
}

[node name="Main" type="Node2D"]
script = ExtResource("1")

[node name="Dot" type="Sprite2D" parent="."]
texture = ExtResource("2")

[node name="Ball" type="RigidBody2D" parent="."]
position = Vector2(500, 200)
contact_monitor = true
max_contacts_reported = 2

[node name="Shape" type="CollisionShape2D" parent="Ball"]
shape = SubResource("ball")

[node name="Ground" type="StaticBody2D" parent="."]
position = Vector2(500, 260)

[node name="Shape" type="CollisionShape2D" parent="Ground"]
shape = SubResource("ground")

[node name="Particles" type="GPUParticles2D" parent="."]
position = Vector2(700, 200)
process_material = SubResource("dust")
texture = ExtResource("2")

[node name="Lamp" type="PointLight2D" parent="."]
position = Vector2(700, 300)
texture = ExtResource("2")

[node name="Player" type="AnimationPlayer" parent="."]
libraries/ = SubResource("library")

[node name="Text" type="RichTextLabel" parent="."]
offset_left = 40.0
offset_top = 300.0
offset_right = 440.0
offset_bottom = 400.0
theme_override_fonts/normal_font = ExtResource("3")
bbcode_enabled = true
text = "Rich [b]text[/b] with a [color=yellow]TrueType[/color] font"

[node name="Choice" type="OptionButton" parent="."]
offset_left = 40.0
offset_top = 420.0
offset_right = 240.0
offset_bottom = 460.0
item_count = 1
popup/item_0/text = "One"

[node name="Edit" type="TextEdit" parent="."]
offset_left = 260.0
offset_top = 420.0
offset_right = 460.0
offset_bottom = 480.0
"""

SCRIPT = '''extends Node2D

const FONT: Font = preload("res://font.woff2")
const MP3: AudioStream = preload("res://tone.mp3")
const WAV: AudioStream = preload("res://tone.wav")

var passed: int = 0
var total: int = 0


func check(feature: String, works: bool) -> void:
	total += 1
	if works:
		passed += 1
	print("%s: %s" % ["ok" if works else "MISSING", feature])


func _ready() -> void:
	var hits: Array[Node] = []
	$Ball.body_entered.connect(func(body: Node) -> void: hits.append(body))
	$Player.play("slide")

	var tiles: TileMapLayer = make_tiles()
	var walker: CharacterBody2D = CharacterBody2D.new()
	var shape: CollisionShape2D = CollisionShape2D.new()
	shape.shape = CircleShape2D.new()
	walker.add_child(shape)
	walker.position = Vector2(40, 120)
	add_child(walker)
	for i: int in 40:
		await get_tree().physics_frame
		walker.velocity = Vector2(200, 0)
		walker.move_and_slide()
	check("tile map collision stops a character", walker.position.x > 60.0 and walker.position.x < 128.0)
	check("tile map cells", tiles.get_used_cells().size() == 3)

	var ray: RayCast2D = RayCast2D.new()
	ray.position = Vector2(500, 100)
	ray.target_position = Vector2(0, 400)
	add_child(ray)
	ray.force_raycast_update()
	check("raycast", ray.is_colliding())

	await get_tree().create_timer(0.8).timeout
	check("rigid body falls onto a body", hits.has($Ground))
	check("animation player", $Dot.position.is_equal_approx(Vector2(100, 0)))
	check("particles", $Particles.emitting and $Particles.process_material is ParticleProcessMaterial)
	check("light", $Lamp.is_visible_in_tree())
	check("rich text", $Text.get_parsed_text() == "Rich text with a TrueType font")
	check("dynamic font", FONT.get_string_size("Hello").x > 20.0 and FONT.has_char("é".unicode_at(0)))
	check("option button", $Choice.get_item_text(0) == "One")
	$Edit.text = "a\\nb"
	check("text edit", $Edit.get_line_count() == 2)

	for sound: AudioStream in [MP3, WAV]:
		var player: AudioStreamPlayer = AudioStreamPlayer.new()
		player.stream = sound
		add_child(player)
		player.play()
		check("%s plays" % sound.get_class(), player.playing and sound.get_length() > 0.2)

	var noise: FastNoiseLite = FastNoiseLite.new()
	check("noise", noise.get_noise_2d(10.5, 3.25) != 0.0)
	var tween: Tween = create_tween()
	tween.tween_property($Dot, "rotation", 1.0, 0.1)
	await tween.finished
	check("tween", is_equal_approx($Dot.rotation, 1.0))

	var picture: Image = Image.create(8, 8, false, Image.FORMAT_RGB8)
	picture.fill(Color.RED)
	for kind: String in ["jpg", "webp", "png"]:
		var bytes: PackedByteArray = picture.call("save_%s_to_buffer" % kind)
		var copy: Image = Image.new()
		check("%s image" % kind, copy.call("load_%s_from_buffer" % kind, bytes) == OK and copy.get_pixel(4, 4).r > 0.9)

	var file: ConfigFile = ConfigFile.new()
	file.set_value("a", "b", 3)
	file.save("user://demo.cfg")
	var again: ConfigFile = ConfigFile.new()
	check("saving", again.load("user://demo.cfg") == OK and again.get_value("a", "b") == 3)
	check("json", JSON.parse_string('{"a": [1, 2]}')["a"].size() == 2)
	check("regex", RegEx.create_from_string("b+").search("abbc").get_string() == "bb")
	check("javascript", JavaScriptBridge.eval("6 * 7") == 42)

	var request: HTTPRequest = HTTPRequest.new()
	add_child(request)
	request.request(str(JavaScriptBridge.eval("location.origin")) + "/index.html")
	var answer: Array = await request.request_completed
	check("http request", answer[1] == 200)

	check("navigation", await find_path())
	if OS.has_feature("threads"):
		var worker: Thread = Thread.new()
		worker.start(func() -> int: return 42)
		check("thread", worker.wait_to_finish() == 42)
	print("DEMO %d/%d" % [passed, total])


func make_tiles() -> TileMapLayer:
	var atlas: TileSetAtlasSource = TileSetAtlasSource.new()
	atlas.texture = preload("res://dot.png")
	atlas.texture_region_size = Vector2i(16, 16)
	atlas.create_tile(Vector2i.ZERO)
	var tile_set: TileSet = TileSet.new()
	tile_set.tile_size = Vector2i(16, 16)
	tile_set.add_physics_layer()
	tile_set.add_source(atlas, 0)
	var data: TileData = atlas.get_tile_data(Vector2i.ZERO, 0)
	data.add_collision_polygon(0)
	data.set_collision_polygon_points(0, 0, PackedVector2Array([Vector2(-8, -8), Vector2(8, -8), Vector2(8, 8), Vector2(-8, 8)]))
	var layer: TileMapLayer = TileMapLayer.new()
	layer.tile_set = tile_set
	for y: int in 3:
		layer.set_cell(Vector2i(8, 6 + y), 0, Vector2i.ZERO)
	add_child(layer)
	return layer


func find_path() -> bool:
	var ground: NavigationPolygon = NavigationPolygon.new()
	ground.vertices = PackedVector2Array([Vector2(0, 0), Vector2(200, 0), Vector2(200, 200), Vector2(0, 200)])
	ground.add_polygon(PackedInt32Array([0, 1, 2, 3]))
	var region: NavigationRegion2D = NavigationRegion2D.new()
	region.navigation_polygon = ground
	add_child(region)
	var map: RID = get_world_2d().navigation_map
	for i: int in 300:  # the map is built on another thread if there is one
		await get_tree().physics_frame
		if NavigationServer2D.map_get_path(map, Vector2(10, 10), Vector2(190, 190), true).size() >= 2:
			return true
	return false
'''

SCENE_3D = """[gd_scene format=3]

[ext_resource type="Script" path="res://main.gd" id="1"]

[sub_resource type="SphereMesh" id="ball_mesh"]

[sub_resource type="SphereShape3D" id="ball"]

[sub_resource type="BoxShape3D" id="ground"]
size = Vector3(10, 1, 10)

[sub_resource type="StandardMaterial3D" id="paint"]
albedo_color = Color(1, 0.5, 0.2, 1)

[node name="Main" type="Node3D"]
script = ExtResource("1")

[node name="Eye" type="Camera3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 6)

[node name="Sun" type="DirectionalLight3D" parent="."]
shadow_enabled = true

[node name="Ball" type="RigidBody3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 2, 0)
contact_monitor = true
max_contacts_reported = 2

[node name="Mesh" type="MeshInstance3D" parent="Ball"]
mesh = SubResource("ball_mesh")
material_override = SubResource("paint")

[node name="Shape" type="CollisionShape3D" parent="Ball"]
shape = SubResource("ball")

[node name="Ground" type="StaticBody3D" parent="."]

[node name="Shape" type="CollisionShape3D" parent="Ground"]
shape = SubResource("ground")

[node name="Title" type="Label" parent="."]
text = "3D"
"""

SCRIPT_3D = '''extends Node3D

var passed: int = 0
var total: int = 0


func check(feature: String, works: bool) -> void:
	total += 1
	if works:
		passed += 1
	print("%s: %s" % ["ok" if works else "MISSING", feature])


func _ready() -> void:
	var hits: Array[Node] = []
	$Ball.body_entered.connect(func(body: Node) -> void: hits.append(body))
	await get_tree().create_timer(1.5).timeout
	check("rigid body falls onto a body", hits.has($Ground))
	check("mesh", $Ball/Mesh.get_aabb().size.x > 0.9)
	check("camera", $Eye.is_current() and not $Eye.is_position_behind(Vector3.ZERO))
	var hit: Dictionary = get_world_3d().direct_space_state.intersect_ray(PhysicsRayQueryParameters3D.create(Vector3(3, 5, 3), Vector3(3, -5, 3)))
	check("raycast", hit.get("collider") == $Ground)
	var tool: SurfaceTool = SurfaceTool.new()
	tool.begin(Mesh.PRIMITIVE_TRIANGLES)
	for point: Vector3 in [Vector3.ZERO, Vector3.RIGHT, Vector3.UP]:
		tool.add_vertex(point)
	check("mesh made in code", tool.commit().get_surface_count() == 1)
	print("DEMO %d/%d" % [passed, total])
'''


def main() -> None:
    out = Path(sys.argv[1])
    solid = "--3d" in sys.argv
    if "--godot" in sys.argv:
        slim.choose_version(sys.argv[sys.argv.index("--godot") + 1])
    preset = PRESET.replace("thread_support=false", "thread_support=true") if "--threads" in sys.argv else PRESET
    out.mkdir(parents=True)
    for name, text in (("project.godot", PROJECT), ("export_presets.cfg", preset), ("main.tscn", SCENE_3D if solid else SCENE), ("main.gd", SCRIPT_3D if solid else SCRIPT)):
        (out / name).write_text(text, encoding="utf-8")
    if not solid:
        shutil.copy(slim.engine_source() / "thirdparty/fonts/Inter_Regular.woff2", out / "font.woff2")
        shutil.copy(slim.engine_source() / "tests/data/images/icon.png", out / "dot.png")
        with wave.open(str(out / "tone.wav"), "wb") as tone:
            tone.setnchannels(1)
            tone.setsampwidth(2)
            tone.setframerate(22050)
            tone.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i * 0.125))) for i in range(11025)))
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(out / "tone.wav"), str(out / "tone.mp3")], check=True)
    godot = shutil.which("godot")
    if godot:  # writes the .import files that `slim.py scan` reads
        subprocess.run([godot, "--headless", "--path", str(out), "--import"], capture_output=True)
    print(f"Demo project in {out}")


if __name__ == "__main__":
    main()
