# 🧠 Master Agent — "Claude Fable 5.2" Open Source

Plateforme multi-agents open source visant à reproduire les capacités de Claude Fable 5.2
(reasoning profond, orchestration de sous-agents, mémoire longue, vision, coding continu)
avec des outils 100 % gratuits : Ollama, LangGraph, Groq, SQLite, Godot, Blender.

## Stack
- LLM local : Ollama (DeepSeek-R1, Qwen 3.8, Gemma 4 vision)
- LLM cloud gratuit : Groq, OpenRouter, Hugging Face, Requesty
- Orchestration : LangGraph
- Mémoire : SQLite + VectorStore (numpy/sentence-transformers) + RAG
- UI : Streamlit (streaming, upload d'images)
- Sandbox code : Docker ou subprocess isolé
- Jeux : Godot 4.7.2, Blender 5.3, arcade, pyglet, moderngl, tcod, PyOpenGL
- Assets : textures PBR procédurales, audio procédural, images (HF → Pollinations sans clé → local)
- 3D : Blender headless (`.glb`), sculpture par displacement, heightmap → relief, import CC0
- PS1 : PSXPackager (PBP → BIN/CUE) + pycdlib (ISO → fichiers) + décodeurs TIM/XA
- SNES : extracteur de tuiles 4 bpp + palettes, upscaling **neuronal local** Real-ESRGAN (GPU Vulkan)
- Prototype 2.5D : `build_snes_25d_game` assemble sprites HD, scène Godot, HUD, manette universelle et EXE Windows
- Légal : prototype local autorisé (`ASSET_NOTICE.md`) ; blocage seulement avant diffusion (`strict=True`)

## Installation
```bash
pip install -r requirements.txt
ollama pull qwen3.8:27b
ollama pull gemma4:26b
ollama pull nomic-embed-text
streamlit run src/ui/app.py
```

Outils externes (déjà installés sur cette machine, chemins configurables dans `.env`) :
- `tools/godot.exe` — Godot 4.7.2
- `tools/psxpackager/psxpackager.exe` — extraction PBP (v1.7.0, MIT)
- `C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`

## Agents
`researcher`, `coder`, `godot`, `blender`, `assets`, `analyst`, `vision`, `modifier` (Heretic), `writer`, `reviewer`.
Le planificateur choisit les agents et l'orchestrateur les enchaîne dans `src/orchestrator/graph.py`.

## Pipeline de création de jeu 3D
Voir [`docs/GAME_ASSETS.md`](docs/GAME_ASSETS.md). En résumé :
1. `assets` : textures PBR, images, sons, modèles libres CC0, sprites SNES upscalés (+ références isolées)
   puis `godot` : scènes 2.5D/3D, manette, vérification headless et export `.exe` autonome
2. `blender` : modèles `.glb`, sculpture haute densité, reliefs
3. `godot` : scènes, GDScript, vérification `--headless --quit`, audit légal

## Test complet (ROM SNES → EXE jouable)

```bash
python scripts/run_full_game_test.py
```

Le script lance le multi-agent, chronomètre chaque agent, puis dépose
`DBZ_HyperDimension_2_5D.exe` sur le bureau. Les temps détaillés sont dans
`%TEMP%\opencode\dbz_timings.json`.

## Cas d'usage
- Codeur de jeux continu (2D/3D, génération + tests + itération)
- Recreation d'un jeu classique avec des graphismes modernes (assets originaux)
- Recherche approfondie, analyse de données, génération de contenu
- Modification de modèles LLM avec Heretic (opt-in explicite)

## Licence
MIT — tout est open source. Les outils externes intégrés conservent leur propre licence.
Prototype local : les assets extraits sont autorisés (avis `ASSET_NOTICE.md`). Avant diffusion :
`ASSET_POLICY_STRICT=true` ou `audit_assets(strict=True)` et assets originaux/CC0.
