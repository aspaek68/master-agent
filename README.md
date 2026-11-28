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
- Assets : textures PBR procédurales, audio procédural, Stable Diffusion optionnel (HF)
- PS1 : PSXPackager (PBP → BIN/CUE) + pycdlib (ISO → fichiers)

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
1. `assets` : textures PBR + sons (+ références PS1 éventuelles)
2. `blender` : modèles `.glb`
3. `godot` : scènes, GDScript, vérification `--headless --quit`

## Cas d'usage
- Codeur de jeux continu (2D/3D, génération + tests + itération)
- Recreation d'un jeu classique avec des graphismes modernes (assets originaux)
- Recherche approfondie, analyse de données, génération de contenu
- Modification de modèles LLM avec Heretic (opt-in explicite)

## Licence
MIT — tout est open source. Les outils externes intégrés conservent leur propre licence.
N'intégrez pas d'assets extraits de jeux commerciaux dans un jeu distribué.
