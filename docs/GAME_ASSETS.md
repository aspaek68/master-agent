# Pipeline d'assets pour jeux 3D modernes

Le Master Agent peut maintenant produire lui-même les trois familles d'assets qui manquaient
pour recréer un jeu classique (ex. Ace Combat 2) avec un rendu actuel.

## 1. Modèles 3D — agent `blender`

Blender 5.3 est installé et piloté en mode headless. L'outil `create_3d_model` génère
un `.blend` éditable et un `.glb` importable directement dans Godot 4.

Types disponibles : `jet`, `plane`, `missile`, `car`, `tank`, `building`, `tree`,
`rock`, `crate`, `terrain`, `cube`, `sphere`, `cylinder`, `cone`.

```python
from src.tools.blender_tool import create_3d_model
create_3d_model.invoke({"kind": "jet", "output_dir": "monjeu/models", "name": "player_jet"})
```

Pour un modèle sur mesure, `run_blender_script` exécute un script `bpy` (sans réseau ni
commandes système).

Détail supérieur / modèles libres :
- `sculpt_model(kind, subdiv=2, strength=0.3)` : subdivision + displacement procedurale.
- `heightmap_to_model(image_path, subdiv=48)` : convertit une image de profondeur en relief 3D.
- `import_free_model(model_path)` : normalise un `.obj`/`.fbx`/`.glb` CC0 en `.glb` Godot.

## 2. Textures PBR — agent `assets`

`generate_texture` crée 4 PNG (albedo, normal, roughness, metallic) avec numpy/PIL,
sans réseau : `metal`, `rock`, `concrete`, `camo`, `sand`, `grass`, `brick`, `water`,
`sky`, `cloud`, `rust`, `snow`.

```python
from src.tools.texture_tool import generate_texture
generate_texture.invoke({"material": "metal", "output_dir": "monjeu/textures", "name": "jet_body"})
```

**Plus aucune dépendance obligatoire à une clé API** : `generate_image(prompt, output_path)`
essaie successivement Hugging Face (si `HUGGINGFACE_API_KEY` est présent), Pollinations
(service image gratuit sans clé, validé en réel), puis `generate_image_local` (hors réseau :
`skybox`, `landscape`, `jet_sprite`, `ui_panel`, `gradient`). `generate_image_sd` reste
disponible pour un contrôle explicite du modèle HF.

## 3. Audio — agent `assets`

`generate_sound` synthétise des WAV : `jet_engine`, `explosion`, `laser`, `gunfire`,
`wind`, `rain`, `beep`, `footstep`, `music_loop`, `thunder`. `download_audio` permet
d'ajouter un son libre (vérifier la licence, limite 20 Mo).

Pour des modèles/textures tiers, `list_free_asset_sources` liste Kenney, Quaternius,
Poly Pizza, ambientCG, OpenGameArt (CC0) et Freesound (CC0). `download_free_asset(url, ...)`
télécharge le fichier et écrit automatiquement `LICENSES.md` + `asset_manifest.jsonl` avec
la source et le hash SHA-256.

## 4. Référence PS1 — agent `assets` (analyse uniquement)

Le fichier `Ace Combat 2.PBP` est une image PBP compressée. Le pipeline :

```python
inspect_pbp.invoke({"pbp_path": r"E:\RetroBat\roms\psx\Ace Combat 2.PBP"})
extract_pbp.invoke({"pbp_path": ..., "output_dir": "monjeu/reference"})       # -> .bin + .cue
bin_to_iso.invoke({"bin_path": "monjeu/reference/Ace Combat 2.bin", "output_path": "monjeu/reference/game.iso"})
list_ps1_files.invoke({"iso_path": "monjeu/reference/game.iso", "pattern": "*"})
extract_ps1_file.invoke({"iso_path": ..., "internal_path": "/ACE2.DAT;1", "output_path": "monjeu/reference/ACE2.DAT"})
```

PSXPackager est installé dans `tools/psxpackager/` (v1.7.0, compatible .NET 8).
`pycdlib` lit l'ISO après conversion des secteurs 2352 en secteurs 2048.

Formats propriétaires désormais décodables (toujours en référence) :
- `tim_to_png` / `extract_tim_from_binary` : images TIM 4/8 bits (CLUT) et 16/24 bits,
  analyse en flux par blocs de 8 Mo (testé sur `ACE2.DAT`, 98 Mo).
- `xa_to_wav` : audio CD-XA ADPCM 4/8 bits, mono/stéréo, 37728/18900 Hz.

⚠️ **Légal — deux modes** :
- **Prototype local** (par défaut) : `check_asset_source` et `audit_assets(project_dir)`
  **autorisent** l'usage des extraits pour tester le rendu et chronométrer le multi-agent.
  Ils écrivent simplement `ASSET_NOTICE.md` dans le projet pour rappeler que ce prototype
  n'est pas distribuable. Les agents `assets` et `godot` appellent cet audit automatiquement.
- **Distribution** : `audit_assets(project_dir, strict=True)` (ou `ASSET_POLICY_STRICT=true`)
  bloque toute référence à `reference/` ou à une image disque. Il faut alors remplacer
  les ressources par des assets originaux ou CC0.

## 5. ROM SNES → sprites HD — agent `assets` (analyse, 100 % local)

Contrairement aux textures procédurales, l'upscaling est ici **neuronal** et tourne sur le PC
(GPU Vulkan, GTX 970 testé). Le binaire Real-ESRGAN ncnn-vulkan et ses modèles (~41 Mo) sont
téléchargés une seule fois dans `tools/realesrgan/`, puis utilisés hors ligne.

```python
inspect_snes_rom.invoke({"rom_path": r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip"})
extract_snes_sprites.invoke({"rom_path": ..., "output_dir": "monjeu/reference/snes", "limit": 8})
upscale_image.invoke({"input_path": "monjeu/reference/snes/snes_00e000.png",
                      "output_path": "monjeu/textures/goku_hd.png", "scale": 4,
                      "model": "realesrgan-x4plus-anime"})
```

`capture_snes_emulation_assets` pilote Mesen 2 en mode `testrunner` headless,
navigue jusqu'à une vraie partie puis capture **31 frames de combat** :

```python
from src.tools.emulation_capture_tool import capture_snes_emulation_assets
capture_snes_emulation_assets.invoke({
    "rom_path": r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip",
    "output_dir": "monjeu/reference/emulation",
})
# -> arena.png (fond reconstruit), fighter.png, fighter2.png (vrais combattants)
```

Le fond est reconstruit par **médiane temporelle** des frames (combattants éliminés),
et les sprites sont détourés par **différence entre frames** (composantes connectées),
avec un alpha doux. Un repli sur le portrait réel de la cinématique est prévu si la
partie n'est pas atteinte. Les images sont ensuite agrandies ×4 avec
`realesrgan-x4plus-anime`, l'alpha étant restauré après l'upscaling RGB
(`_upscale_rgba`). Aucun sprite n'est dessiné ni généré procéduralement. L'ancien
extracteur de tuiles 4 bpp / palettes BGR555 reste disponible pour l'analyse
(`extract_snes_sprites`) mais n'alimente plus le rendu.

`upscale_directory` traite tout un lot en un seul appel GPU. `model` accepte
`realesrgan-x4plus` (général) ou `realesrgan-x4plus-anime` (sprites/dessins animés).

Ces assets HD alimentent un **prototype local jouable** : c'est le cas d'usage pour
mesurer le rendu 2.5D et le temps de fabrication par le multi-agent. Seule la publication
passe en `strict=True`.

## 6. Assemblage et EXE — agent `godot`

L'agent Godot reçoit la même aide mémoire de rendu (PBR, éclairage, WorldEnvironment,
glow/SSAO, terrain procédural, physique de vol, IA, HUD, audio spatialisé). Il écrit
les scènes et scripts puis valide avec :

```python
run_godot.invoke({"project_dir": "monjeu"})
```

Pour une reproduction 2.5D complète depuis une ROM SNES, l'outil intégré fait tout :

```python
build_snes_25d_game.invoke({
    "rom_path": r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip",
    "project_dir": r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D",
    "exe_path": r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D.exe",
    "title": "DRAGON BALL Z - HYPER DIMENSION 2.5D",
    "sprite_limit": 8, "scale": 4,
})
export_godot_windows.invoke({"project_dir": "...", "exe_path": "..."})  # si projet déjà prêt
```

La scène générée inclut : **vrai fond d'arène capturé depuis l'émulateur**, deux
combattants détourés depuis les captures SNES et upscalés, projectiles, particules,
HUD (barres de vie + chrono), sons WAV générés localement, et caméra fixe qui garde
le cadrage d'origine.

**Manette universelle** (Xbox / DualSense / Switch Pro / générique, device `-1` = toutes) :
stick gauche **et** D-pad pour bouger, `A`/`Cross` = saut, `X`/`Square` = dash,
`Y`/`Triangle` = attaque, `Start`/`Options` = rejouer. Le HUD affiche le nom de la manette
détectée via `Input.get_connected_joypads()`. Le clavier reste en secours (flèches, Z, X, C, R).

L'export `export_godot_windows` écrit un `export_presets.cfg` x86_64 avec
`binary_format/embed_pck=true` : un **seul `.exe`** d'environ 109 Mo, sans `.pck` à côté.

## Limites résiduelles (honnêtes)

- `sculpt_model`/`heightmap_to_model` ajoutent du détail géométrique, mais ne remplacent
  **pas un artiste 3D** : pas de sculpt manuel ni de retopologie AAA automatique.
- `generate_image` dégrade gracieusement vers le local, mais Pollinations est un service
  externe : hors réseau, seules les images procédurales sont disponibles.
- TIM/XA sont décodables pour analyse ; les modèles 3D PS1 propriétaires restent des
  données brutes (pas de convertisseur de géométrie dédié).
- L'audit légal est une aide, pas un garant juridique : vérifiez la licence d'un tiers.
