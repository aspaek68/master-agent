"""Outils Godot 4 : vérification, création, prototype 2.5D et export Windows."""
from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path

from langchain_core.tools import tool
from PIL import Image

from config.settings import settings

GODOT_EXE = Path(os.getenv("GODOT_PATH", str(Path(__file__).resolve().parents[2] / "tools" / "godot.exe")))


def _write(path: Path, content: str) -> None:
    """Écrit sans BOM (Godot rejette les fichiers .tscn avec BOM)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


@tool
def run_godot(project_dir: str, scene: str = "main.tscn") -> str:
    """Lance Godot 4 en mode headless pour vérifier un projet (compilation, erreurs)."""
    if not GODOT_EXE.exists():
        return f"Godot non trouvé à {GODOT_EXE}. Installez Godot 4 dans tools/godot.exe"
    try:
        r = subprocess.run(
            [str(GODOT_EXE), "--headless", "--quit", "--path", project_dir],
            capture_output=True,
            text=True,
            timeout=180,
        )
        out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        if r.returncode != 0:
            out += f"\n[EXIT CODE {r.returncode}]"
        return out[:8000] or "(aucune sortie — projet valide)"
    except subprocess.TimeoutExpired:
        return "TIMEOUT (3 min)"
    except Exception as e:
        return f"Erreur: {e}"


@tool
def create_godot_project(project_dir: str, name: str = "MonJeu") -> str:
    """Crée la structure de base d'un projet Godot 4."""
    p = Path(project_dir)
    p.mkdir(parents=True, exist_ok=True)
    _write(
        p / "project.godot",
        f'[application]\nconfig/name="{name}"\nrun/main_scene="res://main.tscn"\n',
    )
    return f"Projet Godot '{name}' créé dans {p}"


@tool
def export_godot_windows(
    project_dir: str,
    exe_path: str,
    preset_name: str = "Windows Desktop",
    embed_pck: bool = True,
) -> str:
    """Exporte un projet Godot en EXE Windows autonome (tout dans un seul fichier)."""
    if not GODOT_EXE.exists():
        return f"Godot non trouvé à {GODOT_EXE}"
    project = Path(project_dir)
    exe = Path(exe_path)
    exe.parent.mkdir(parents=True, exist_ok=True)
    preset = f'''[preset.0]

name="{preset_name}"
platform="Windows Desktop"
runnable=true
advanced_options=false
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path="{exe.as_posix()}"
encryption_include_filters=""
encryption_exclude_filters=""
encrypt_pck=false
encrypt_directory=false

[preset.0.options]

custom_template/debug=""
custom_template/release=""
debug/export_console_wrapper=0
binary_format/embed_pck={str(bool(embed_pck)).lower()}
texture_format/s3tc_bptc=true
texture_format/etc2_astc=false
binary_format/architecture="x86_64"
'''
    _write(project / "export_presets.cfg", preset)
    try:
        r = subprocess.run(
            [str(GODOT_EXE), "--headless", "--path", str(project),
             "--export-release", preset_name, str(exe)],
            capture_output=True,
            text=True,
            timeout=900,
        )
    except subprocess.TimeoutExpired:
        return "TIMEOUT export (15 min)"
    except Exception as e:
        return f"Erreur export: {e}"
    out = ((r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else ""))[-2500:]
    if not exe.exists():
        return f"Échec export (exit {r.returncode}).\n{out}"
    return (f"✅ EXE exporté: {exe} ({exe.stat().st_size} octets, "
            f"{'PCK intégré' if embed_pck else 'PCK séparé'})\n{out}")


GDSCRIPT_TEMPLATE = '''extends Node2D

# Prototype 2.5D généré par le Master Agent à partir de tuiles SNES réelles,
# upscalées neuronalement. Manette universelle (Xbox / DualSense / Switch Pro / générique).

const ARENA_PATH := "__ARENA__"
const FIGHTER1_PATH := "__FIGHTER1__"
const FIGHTER2_PATH := "__FIGHTER2__"
const TITLE_TEXT := "__TITLE__"
const GROUND_Y := 560.0
const FIGHTER_H := 300.0

var player: Sprite2D
var enemy: Sprite2D
var camera: Camera2D
var hud: CanvasLayer
var player_bar: ProgressBar
var enemy_bar: ProgressBar
var status_label: Label
var timer_label: Label
var hint_label: Label
var velocity := Vector2.ZERO
var on_floor := true
var player_hp := 100.0
var enemy_hp := 100.0
var elapsed := 0.0
var shake := 0.0
var enemy_timer := 1.5
var projectiles: Array = []
var sparks: Array = []
var sfx_jump: AudioStreamPlayer
var sfx_blast: AudioStreamPlayer
var sfx_hit: AudioStreamPlayer
var joypad_name := "aucune"


func _ready() -> void:
	randomize()
	setup_input()
	build_sounds()
	build_world()
	build_hud()
	camera = Camera2D.new()
	add_child(camera)
	camera.make_current()
	refresh_joypad()


func setup_input() -> void:
	_act("move_left")
	_add_motion("move_left", 0, -1.0)
	_add_button("move_left", 13)
	_add_key("move_left", KEY_LEFT)
	_act("move_right")
	_add_motion("move_right", 0, 1.0)
	_add_button("move_right", 14)
	_add_key("move_right", KEY_RIGHT)
	_act("jump")
	_add_button("jump", 0)
	_add_button("jump", 11)
	_add_key("jump", KEY_Z)
	_add_key("jump", KEY_SPACE)
	_act("dash")
	_add_button("dash", 2)
	_add_button("dash", 1)
	_add_key("dash", KEY_X)
	_act("blast")
	_add_button("blast", 3)
	_add_button("blast", 10)
	_add_key("blast", KEY_C)
	_act("restart")
	_add_button("restart", 6)
	_add_key("restart", KEY_R)


func _act(action: String) -> void:
	if not InputMap.has_action(action):
		InputMap.add_action(action)


func _add_key(action: String, code: int) -> void:
	var e := InputEventKey.new()
	e.physical_keycode = code
	InputMap.action_add_event(action, e)


func _add_button(action: String, index: int) -> void:
	var e := InputEventJoypadButton.new()
	e.device = -1
	e.button_index = index
	InputMap.action_add_event(action, e)


func _add_motion(action: String, axis: int, value: float) -> void:
	var e := InputEventJoypadMotion.new()
	e.device = -1
	e.axis = axis
	e.axis_value = value
	InputMap.action_add_event(action, e)


func build_sounds() -> void:
	sfx_jump = _sound("res://audio/jump.wav")
	sfx_blast = _sound("res://audio/blast.wav")
	sfx_hit = _sound("res://audio/hit.wav")


func _sound(path: String) -> AudioStreamPlayer:
	var p := AudioStreamPlayer.new()
	var s = load(path)
	if s:
		p.stream = s
	add_child(p)
	return p


func build_world() -> void:
	# Vrai fond d'arène : capture d'écran SNES réelle, upscalée en local.
	var arena_tex = load(ARENA_PATH)
	if arena_tex:
		var bg := TextureRect.new()
		bg.texture = arena_tex
		bg.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_COVERED
		bg.anchor_right = 1.0
		bg.anchor_bottom = 1.0
		add_child(bg)
	var shade := ColorRect.new()
	shade.color = Color(0.0, 0.0, 0.0, 0.08)
	shade.anchor_right = 1.0
	shade.anchor_bottom = 1.0
	add_child(shade)

	var ground := ColorRect.new()
	ground.color = Color(0.02, 0.01, 0.03, 0.32)
	ground.position = Vector2(0, GROUND_Y + 8)
	ground.size = Vector2(1280, 160)
	add_child(ground)
	var stripe := ColorRect.new()
	stripe.color = Color(1.0, 0.76, 0.26, 0.5)
	stripe.position = Vector2(0, GROUND_Y + 8)
	stripe.size = Vector2(1280, 3)
	add_child(stripe)

	# Vrais sprites détourés depuis les captures d'écran de l'émulateur.
	player = _fighter(FIGHTER1_PATH, 280.0, false)
	enemy = _fighter(FIGHTER2_PATH, 900.0, true)
	_shadow(player.position.x, Color(0, 0, 0, 0.38))
	_shadow(enemy.position.x, Color(0, 0, 0, 0.38))


func _fighter(path: String, x: float, flipped: bool) -> Sprite2D:
	var tex = load(path)
	if tex == null:
		tex = load(FIGHTER1_PATH)
	var s := Sprite2D.new()
	s.texture = tex
	s.centered = true
	var k := FIGHTER_H / maxf(1.0, float(tex.get_height()))
	s.scale = Vector2(k * (-1.0 if flipped else 1.0), k)
	s.position = Vector2(x, GROUND_Y - FIGHTER_H * 0.5)
	add_child(s)
	return s


func _mountain(points: PackedVector2Array, color: Color) -> void:
	var p := Polygon2D.new()
	p.polygon = points
	p.color = color
	add_child(p)


func _shadow(x: float, color: Color) -> void:
	var s := Polygon2D.new()
	var pts := PackedVector2Array()
	for i in range(16):
		var a := TAU * float(i) / 16.0
		pts.append(Vector2(x + 44.0 * cos(a), GROUND_Y + 9.0 + 9.0 * sin(a)))
	s.polygon = pts
	s.color = color
	add_child(s)


func build_hud() -> void:
	hud = CanvasLayer.new()
	add_child(hud)
	var title := Label.new()
	title.text = TITLE_TEXT
	title.position = Vector2(24, 18)
	title.add_theme_font_size_override("font_size", 26)
	title.add_theme_color_override("font_color", Color(1, 0.86, 0.32))
	hud.add_child(title)

	timer_label = Label.new()
	timer_label.position = Vector2(560, 20)
	timer_label.add_theme_font_size_override("font_size", 22)
	hud.add_child(timer_label)

	status_label = Label.new()
	status_label.position = Vector2(24, 54)
	status_label.add_theme_font_size_override("font_size", 16)
	hud.add_child(status_label)

	hint_label = Label.new()
	hint_label.position = Vector2(24, 666)
	hint_label.add_theme_font_size_override("font_size", 15)
	hint_label.text = "MANETTE : stick/d-pad = bouger | A/Cross = saut | X/Square = dash | Y/Triangle = attaque | Start = rejouer"
	hud.add_child(hint_label)

	var name1 := Label.new()
	name1.text = "GUERRIER"
	name1.position = Vector2(24, 88)
	name1.add_theme_font_size_override("font_size", 15)
	hud.add_child(name1)
	player_bar = ProgressBar.new()
	player_bar.position = Vector2(24, 110)
	player_bar.size = Vector2(340, 20)
	player_bar.max_value = 100.0
	player_bar.value = 100.0
	hud.add_child(player_bar)

	var name2 := Label.new()
	name2.text = "RIVAL"
	name2.position = Vector2(916, 88)
	name2.add_theme_font_size_override("font_size", 15)
	hud.add_child(name2)
	enemy_bar = ProgressBar.new()
	enemy_bar.position = Vector2(916, 110)
	enemy_bar.size = Vector2(340, 20)
	enemy_bar.max_value = 100.0
	enemy_bar.value = 100.0
	hud.add_child(enemy_bar)


func refresh_joypad() -> void:
	var pads := Input.get_connected_joypads()
	if pads.size() > 0:
		joypad_name = Input.get_joy_name(pads[0])
		status_label.text = "MANETTE CONNECTÉE : " + joypad_name
	else:
		status_label.text = "MANETTE NON DÉTECTÉE — branche un pad puis appuie sur un bouton"


func _process(delta: float) -> void:
	elapsed += delta
	timer_label.text = "TEMPS %02d:%02d" % [int(elapsed) / 60, int(elapsed) % 60]
	if Input.get_connected_joypads().size() > 0 and status_label.text.begins_with("MANETTE NON"):
		refresh_joypad()
	if player == null or enemy == null:
		return

	var axis := Input.get_axis("move_left", "move_right")
	velocity.x = axis * 360.0
	if Input.is_action_just_pressed("jump") and on_floor:
		velocity.y = -640.0
		on_floor = false
		_sfx(sfx_jump)
	if Input.is_action_just_pressed("dash"):
		velocity.x += 520.0 * (1.0 if axis >= 0.0 else -1.0)
		shake = 6.0
	if Input.is_action_just_pressed("blast"):
		_spawn_projectile(player.position + Vector2(150, 70), 1.0, Color(0.35, 0.8, 1.0), "player")
		_sfx(sfx_blast)

	velocity.y += 1550.0 * delta
	player.position += velocity * delta
	player.position.x = clampf(player.position.x, 40.0, 1240.0)
	var floor_y := GROUND_Y - FIGHTER_H * 0.5
	if player.position.y >= floor_y:
		player.position.y = floor_y
		velocity.y = 0.0
		on_floor = true

	enemy_timer -= delta
	if enemy_timer <= 0.0 and absf(enemy.position.x - player.position.x) < 520.0:
		enemy_timer = 1.7
		var dir := -1.0 if enemy.position.x > player.position.x else 1.0
		var ek := FIGHTER_H / maxf(1.0, float(enemy.texture.get_height()))
		enemy.scale.x = ek * dir
		_spawn_projectile(enemy.position + Vector2(80.0 if dir < 0.0 else 0.0, 70), dir,
			Color(1.0, 0.42, 0.16), "enemy")

	var target_x := player.position.x + (250.0 if enemy.position.x > player.position.x else -250.0)
	enemy.position.x = move_toward(enemy.position.x, clampf(target_x, 40.0, 1240.0), 105.0 * delta)

	if camera:
		# Caméra fixe : le fond réel reste parfaitement cadré, comme dans le jeu SNES.
		camera.position = Vector2(640.0, 360.0)
		if shake > 0.0:
			camera.position += Vector2(randf_range(-shake, shake), randf_range(-shake, shake))
			shake = maxf(0.0, shake - delta * 35.0)

	_update_projectiles(delta)
	_update_sparks(delta)
	player_bar.value = maxf(0.0, player_hp)
	enemy_bar.value = maxf(0.0, enemy_hp)

	if player_hp <= 0.0 or enemy_hp <= 0.0:
		status_label.text = ("K.O. — VICTOIRE ! Appuie sur START pour rejouer" if enemy_hp <= 0.0
			else "K.O. — DÉFAITE. Appuie sur START pour rejouer")
		if Input.is_action_just_pressed("restart"):
			get_tree().reload_current_scene()


func _spawn_projectile(pos: Vector2, dir: float, color: Color, owner: String) -> void:
	var img := Image.create(24, 24, false, Image.FORMAT_RGBA8)
	for y in range(24):
		for x in range(24):
			var d := Vector2(x - 12, y - 12).length()
			if d < 11.0:
				img.set_pixel(x, y, Color(color.r, color.g, color.b, 1.0 - d / 14.0))
	var s := Sprite2D.new()
	s.texture = ImageTexture.create_from_image(img)
	s.position = pos
	add_child(s)
	projectiles.append({"node": s, "dir": dir, "speed": 640.0, "owner": owner})


func _update_projectiles(delta: float) -> void:
	for i in range(projectiles.size() - 1, -1, -1):
		var pr: Dictionary = projectiles[i]
		var node: Sprite2D = pr["node"]
		node.position.x += float(pr["speed"]) * float(pr["dir"]) * delta
		var hit := false
		if pr["owner"] == "player" and node.position.distance_to(enemy.position + Vector2(80, 80)) < 65.0:
			enemy_hp = maxf(0.0, enemy_hp - 12.0)
			hit = true
		elif pr["owner"] == "enemy" and node.position.distance_to(player.position + Vector2(80, 80)) < 65.0:
			player_hp = maxf(0.0, player_hp - 9.0)
			hit = true
		if hit:
			_burst(node.position, Color(1.0, 0.85, 0.3))
			_sfx(sfx_hit)
			shake = 8.0
		if hit or node.position.x < -120.0 or node.position.x > 1400.0:
			node.queue_free()
			projectiles.remove_at(i)


func _burst(pos: Vector2, color: Color) -> void:
	for i in range(10):
		var c := ColorRect.new()
		c.color = color
		c.size = Vector2(6, 6)
		c.position = pos
		add_child(c)
		sparks.append({"node": c, "vel": Vector2(randf_range(-220, 220), randf_range(-260, 60)), "life": 0.5})


func _update_sparks(delta: float) -> void:
	for i in range(sparks.size() - 1, -1, -1):
		var sp: Dictionary = sparks[i]
		var node: ColorRect = sp["node"]
		node.position += sp["vel"] * delta
		sp["vel"] += Vector2(0, 900 * delta)
		sp["life"] -= delta
		if sp["life"] <= 0.0:
			node.queue_free()
			sparks.remove_at(i)


func _sfx(p: AudioStreamPlayer) -> void:
	if p and p.stream:
		p.play()
'''


def _make_wav(path: Path, freq: float, duration: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        import math
        frames = bytearray()
        n = int(22050 * duration)
        for i in range(n):
            env = 1.0 - i / n
            val = int(9000 * env * math.sin(2 * math.pi * freq * i / 22050))
            frames += val.to_bytes(2, "little", signed=True)
        w.writeframes(bytes(frames))


def _upscale_rgba(src: Path, dst: Path, scale: int, model: str) -> str:
    """Upscale neuronal en conservant l'alpha détouré (Real-ESRGAN travaille en RGB)."""
    import tempfile
    from src.tools.upscale_tool import upscale_image

    with Image.open(src) as im:
        rgba = im.convert("RGBA")
    if rgba.getchannel("A").getextrema() == (255, 255):
        return upscale_image.invoke({
            "input_path": str(src), "output_path": str(dst),
            "scale": int(scale), "model": model,
        })
    tmp = Path(tempfile.mkdtemp(prefix="upscale_alpha_", dir=tempfile.gettempdir()))
    try:
        rgb_src = tmp / "rgb.png"
        rgba.convert("RGB").save(rgb_src)
        rgb_dst = tmp / "rgb_hd.png"
        msg = upscale_image.invoke({
            "input_path": str(rgb_src), "output_path": str(rgb_dst),
            "scale": int(scale), "model": model,
        })
        if not rgb_dst.exists():
            return msg
        with Image.open(rgb_dst) as hd:
            rgb_hd = hd.convert("RGB")
        alpha_hd = rgba.getchannel("A").resize(rgb_hd.size, Image.Resampling.LANCZOS)
        out = rgb_hd.convert("RGBA")
        out.putalpha(alpha_hd)
        dst.parent.mkdir(parents=True, exist_ok=True)
        out.save(dst)
        return f"RGBA upscalé {scale}x ({rgb_hd.size[0]}x{rgb_hd.size[1]}): {dst}"
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


@tool
def build_snes_25d_game(
    rom_path: str,
    project_dir: str,
    exe_path: str,
    title: str = "DRAGON BALL Z — HYPER DIMENSION 2.5D",
    sprite_limit: int = 8,
    scale: int = 4,
) -> str:
    """Construit un prototype Godot 2.5D jouable à la manette depuis une ROM SNES, puis exporte un EXE Windows.

    Les sprites sont extraits de la ROM (référence), upscalés par Real-ESRGAN en local,
    puis intégrés dans une scène de combat avec HUD, projectiles et manette universelle.
    """
    from src.safety.asset_policy import audit_assets
    from src.tools.emulation_capture_tool import capture_snes_emulation_assets
    from src.tools.upscale_tool import upscale_image

    # Mode test (run_full_game_test.py sans --live) : un agent LLM peut ignorer
    # les chemins de la requête et réécrire le livrable du bureau. Les variables
    # d'environnement ci-dessous sont la source de vérité et neutralisent ce
    # risque : le test ne touche jamais le prototype validé.
    smoke_project = os.environ.get("DBZ_SMOKE_PROJECT")
    smoke_exe = os.environ.get("DBZ_SMOKE_EXE")
    if smoke_project and smoke_exe:
        project_dir = smoke_project
        exe_path = smoke_exe

    project = Path(project_dir)
    exe = Path(exe_path)
    project.mkdir(parents=True, exist_ok=True)
    exe.parent.mkdir(parents=True, exist_ok=True)
    for sub in ("reference/emulation", "reference/snes", "textures", "audio"):
        (project / sub).mkdir(parents=True, exist_ok=True)

    logs: list[str] = []
    # Vrais écrans émulés : arène et personnages réels, pas des tuiles heuristiques.
    cap = capture_snes_emulation_assets.invoke({
        "rom_path": rom_path,
        "output_dir": str(project / "reference" / "emulation"),
    })
    logs.append(str(cap))
    ref = project / "reference" / "emulation"
    arena_src, f1_src, f2_src = ref / "arena.png", ref / "fighter.png", ref / "fighter2.png"
    if not (arena_src.exists() and f1_src.exists() and f2_src.exists()):
        # Repli : ancien extracteur de tuiles (tourne encore, mais rendu moins fidèle).
        from src.tools.snes_tool import extract_snes_sprites
        legacy = extract_snes_sprites.invoke({
            "rom_path": rom_path,
            "output_dir": str(project / "reference" / "snes"),
            "limit": int(sprite_limit),
            "min_run": 6,
        })
        logs.append("Repli tuiles: " + str(legacy))
        sheets = sorted((project / "reference" / "snes").glob("snes_*.png"))
        if not sheets:
            return "Échec: aucune capture émulée ni spritesheet extraite.\n" + "\n".join(logs)
        f1_src = sheets[0]
        f2_src = sheets[min(1, len(sheets) - 1)]
        arena_src = f1_src

    model = "realesrgan-x4plus-anime"
    arena_hd = project / "textures" / "arena_hd.png"
    f1_hd = project / "textures" / "fighter1_hd.png"
    f2_hd = project / "textures" / "fighter2_hd.png"
    logs.append("Arène: " + str(upscale_image.invoke({
        "input_path": str(arena_src), "output_path": str(arena_hd),
        "scale": int(scale), "model": model,
    })))
    logs.append("Fighter 1: " + str(_upscale_rgba(f1_src, f1_hd, int(scale), model)))
    logs.append("Fighter 2: " + str(_upscale_rgba(f2_src, f2_hd, int(scale), model)))
    arena = arena_hd if arena_hd.exists() else arena_src
    fighter1 = f1_hd if f1_hd.exists() else f1_src
    fighter2 = f2_hd if f2_hd.exists() else f2_src
    rel_arena = "res://" + arena.relative_to(project).as_posix()
    rel_f1 = "res://" + fighter1.relative_to(project).as_posix()
    rel_f2 = "res://" + fighter2.relative_to(project).as_posix()

    _write(project / "project.godot", f'''[application]
config/name="{title}"
run/main_scene="res://main.tscn"
config/features=PackedStringArray("4.7", "GL Compatibility")

[display]
display/window/size/viewport_width=1280
display/window/size/viewport_height=720

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
''')
    _write(project / "main.tscn", '''[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://main.gd" id="1_main"]

[node name="Main" type="Node2D"]
script = ExtResource("1_main")
''')
    script = (GDSCRIPT_TEMPLATE
              .replace("__ARENA__", rel_arena)
              .replace("__FIGHTER1__", rel_f1)
              .replace("__FIGHTER2__", rel_f2)
              .replace("__TITLE__", title.replace('"', "'")))
    _write(project / "main.gd", script)
    _make_wav(project / "audio" / "jump.wav", 720, 0.12)
    _make_wav(project / "audio" / "blast.wav", 320, 0.18)
    _make_wav(project / "audio" / "hit.wav", 150, 0.22)
    _write(project / "README.md", f"""# {title}

Prototype LOCAL généré par le Master Agent.

- Vrais écrans SNES capturés via Mesen 2 (arène + personnages détourés), upscalés neuronalement (×{scale}).
- **Manette universelle** : stick gauche / D-pad, A ou Cross = saut, X ou Square = dash,
  Y ou Triangle = attaque, Start = rejouer. Clavier en secours.
- Exécutable : `{exe.name}`

⚠️ Prototype privé : voir `ASSET_NOTICE.md` avant toute diffusion.
""")

    check = run_godot.invoke({"project_dir": str(project), "scene": "main.tscn"})
    logs.append("Vérification Godot: " + str(check)[:1200])
    exported = export_godot_windows.invoke({"project_dir": str(project), "exe_path": str(exe)})
    logs.append(str(exported))
    logs.append(str(audit_assets.invoke({"project_dir": str(project)}))[:800])
    if not exe.exists():
        return "ÉCHEC export.\n" + "\n".join(logs)
    return ("✅ Prototype 2.5D terminé et exporté.\n"
            f"EXE: {exe} ({exe.stat().st_size} octets)\n"
            f"Projet: {project}\n"
            f"ArèneHD: {rel_arena}\n"
            f"FightersHD: {rel_f1} | {rel_f2}\n"
            + "\n".join(logs))
