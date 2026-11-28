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

## 2. Textures PBR — agent `assets`

`generate_texture` crée 4 PNG (albedo, normal, roughness, metallic) avec numpy/PIL,
sans réseau : `metal`, `rock`, `concrete`, `camo`, `sand`, `grass`, `brick`, `water`,
`sky`, `cloud`, `rust`, `snow`.

```python
from src.tools.texture_tool import generate_texture
generate_texture.invoke({"material": "metal", "output_dir": "monjeu/textures", "name": "jet_body"})
```

`generate_image_sd` permet d'obtenir des images photorealistes via l'API gratuite de
Hugging Face ; elle nécessite `HUGGINGFACE_API_KEY` dans `.env` et retourne un message
explicite si la clé ou le quota manque. Les quotas HF sont limités : les textures
procédurales restent le mode par défaut.

## 3. Audio — agent `assets`

`generate_sound` synthétise des WAV : `jet_engine`, `explosion`, `laser`, `gunfire`,
`wind`, `rain`, `beep`, `footstep`, `music_loop`, `thunder`. `download_audio` permet
d'ajouter un son libre (vérifier la licence, limite 20 Mo).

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

⚠️ **Légal** : l'extraction sert à analyser la structure d'un jeu (gameplay, niveaux,
palettes) pour créer une œuvre originale. N'incorporez pas d'assets extraits d'un titre
commercial dans un jeu distribué.

## 5. Assemblage — agent `godot`

L'agent Godot reçoit la même aide mémoire de rendu (PBR, éclairage, WorldEnvironment,
glow/SSAO, terrain procédural, physique de vol, IA, HUD, audio spatialisé). Il écrit
les scènes et scripts puis valide avec :

```python
run_godot.invoke({"project_dir": "monjeu"})
```

## Limites restantes

- Les modèles générés sont **stylisés/procéduraux** : pas de modélisation artistique AAA.
- Le PBR procédural donne des matériaux propres, pas des scans photogrammétriques.
- Stable Diffusion dépend d'un token HF et de quotas gratuits.
- Les formats d'assets PS1 propriétaires (TIM, modèles, séquences XA) nécessitent encore
  un convertisseur spécialisé pour être réutilisés tels quels ; l'inspiration reste possible
  via les fichiers extraits.
