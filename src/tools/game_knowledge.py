"""Aide mémoire de rendu 3D moderne injecté dans les prompts des agents jeux."""

GODOT_3D_PLAYBOOK = """PIPELINE DE CRÉATION D'UN JEU 3D MODERNE (Godot 4) :
1. Modèles : create_3d_model(kind, output_dir=.<jeu>/models) -> .glb (glTF 2.0 importé nativement par Godot).
2. Textures : generate_texture(material, output_dir=.<jeu>/textures) -> *_albedo.png, *_normal.png, *_roughness.png, *_metallic.png.
3. Audio : generate_sound(kind, output_dir=.<jeu>/audio) -> .wav importés comme AudioStream.
4. Référence PS1 (analyse seulement) : inspect_pbp / extract_pbp / bin_to_iso / list_ps1_files / extract_ps1_file.
   Ne redistribue jamais d'assets extraits d'un jeu commercial : sert uniquement d'inspiration.
5. Vérification : run_godot(project_dir) après chaque lot de fichiers.

RENDU MODERNE :
- Matériau PBR : StandardMaterial3D avec albedo_texture, normal_texture, roughness_texture, metallic_texture ;
  metallic=0.9 et roughness=0.25 pour le métal, roughness=0.8 pour le béton/roche.
- Éclairage : DirectionalLight3D (shadow_enabled=true) + WorldEnvironment : sky procedurale, ambient_light,
  tonemap ACES, glow_enabled, ssao_enabled, fog_enabled. Ajouter 2-3 OmniLight3D colorés pour le drame.
- Caméra : Camera3D fov=70, near=0.1, far=2000 ; spring arm (CollisionShape3D) pour un suivi fluide.
- Post-traitement et ambiance : glow, bloom, vignette, nuages volumétriques (GPUParticles3D), brouillard.
- Terrain : FastNoiseLite -> heightmap -> ArrayMesh ; 3 niveaux de détail (LOD) ; couleurs par pente/altitude.
- Physique de vol arcade : RigidBody3D, force de portance ~ v², traînée ~ v², couple de tangage ;
  ou CharacterBody3D + move_and_slide pour un contrôle plus simple.
- IA : machine à états PATROL/CHASE/ATTACK/EVADE, NavigationAgent3D ou steering simple.
- HUD : CanvasLayer + Control, Label, TextureProgressBar, croix de visée en TextureRect.
- Audio : AudioStreamPlayer3D pour les effets spatialisés, AudioStreamPlayer pour la musique, bus Master.

RÈGLES DE CODE :
- GDScript 4 (typage : var vitesse: float = 10.0), jamais GDScript 3.
- Chemins res:// relatifs au projet ; noms de fichiers sans accents ni espaces.
- Après ajout d'assets, lancer Godot en headless pour forcer l'import :
  godot --headless --editor --quit --path <projet>
- Ne promets pas des graphismes AAA : les modèles générés restent stylisés.

LIMITES COMBLÉES :
- Plus de dépendance obligatoire à une clé HF : generate_image essaie HF, puis Pollinations (sans clé),
  puis generate_image_local (skybox/landscape/sprite/UI, hors réseau).
- Détail supérieur : sculpt_model (subdivision + displacement) et heightmap_to_model (image -> relief).
- Assets libres : list_free_asset_sources + download_free_asset (manifeste LICENSES.md) + import_free_model (.obj/.fbx/.glb).
- Formats PS1 : tim_to_png / extract_tim_from_binary (images TIM) et xa_to_wav (audio CD-XA ADPCM).
- Légal : prototype local = check_asset_source/audit_assets par défaut écrivent ASSET_NOTICE.md et n'bloquent PAS
  le test 2.5D (sprites res://reference/snes/*.png utilisables pour ton chrono). Distribution = audit_assets(strict=True)
  puis remplacement par des assets originaux/CC0.
- ROM SNES (analyse) : inspect_snes_rom -> extract_snes_sprites/extract_snes_tiles -> upscale_image
  (Real-ESRGAN ncnn-vulkan, GPU local, x4) : vrais sprites HD neuronaux, aucun bruit procédural.
  Le binaire et les modèles se téléchargent une fois puis tournent hors ligne.
- Prototype 2.5D complet : build_snes_25d_game(rom_path, project_dir, exe_path) -> scène Godot jouable
  à la manette (stick/d-pad, A/Cross saut, X/Square dash, Y/Triangle attaque, Start rejouer), HUD,
  projectiles, sons, puis export_godot_windows(...) en EXE autonome (PCK intégré)."""""
