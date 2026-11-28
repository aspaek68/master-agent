# Alternatives gratuites (pour remplacer les options payantes/indisponibles)

## LLM Providers (remplacer DeepSeek payant) — Modèles 2026

| Provider | Gratuit ? | Meilleurs modèles 2026 | Clé requise |
|---|---|---|---|
| **Groq** ✅ | Oui (30 req/min) | Qwen 3.8 27B, GPT-OSS 120B | Oui (déjà configuré) |
| **OpenRouter** | Oui (rate-limited) | Gemma 4 31B, Nemotron 3 Ultra 550B, Qwen 3.6 Plus | Oui (déjà configuré) |
| **Requesty** | Oui (crédits) | Router multi-modèles | Oui (déjà configuré) |
| **Hugging Face Inference** | Oui (rate-limited) | Mistral, Llama, Qwen | Optionnel |
| **Google AI Studio** | Oui (Gemini 2.5 Flash) | Gemini | Oui (à ajouter) |
| **Cerebras** | Oui (free tier) | Llama 3.3 70B, Qwen 3 32B | Oui (à ajouter) |
| **Mistral La Plateforme** | Oui (free tier) | Mistral Small 4, Mistral Medium 3.5 | Oui (à ajouter) |
| **Cohere** | Oui (free tier) | Command A+ | Oui (à ajouter) |
| **Cloudflare Workers AI** | Oui (free tier) | Llama, Mistral, Qwen | Oui (à ajouter) |
| **Ollama local** ✅ | Oui (illimité) | Qwen 3.8 27B, Gemma 4 31B, DeepSeek-R1 14B, Qwen 3.5 9B | Non |
| **Jan** ✅ | Oui (illimité) | Modèles GGUF | Non (port 1337) |
| **LM Studio** ✅ | Oui (illimité) | Gemma 4 E4B, Granite 4 Micro | Non (port 1234) |
| **Jan** ✅ | Oui (illimité) | Modèles GGUF via interface graphique | Non (port 1337) |
| **LM Studio** ✅ | Oui (illimité) | Gemma 4, Granite, etc. | Non (port 1234) |

Pour ajouter un provider : mettre la clé dans `.env` et étendre `src/llm/router.py`.

## Déploiement (remplacer Oracle VPS)

| Plateforme | Gratuit ? | Notes |
|---|---|---|
| **Render** ✅ | Oui (free tier) | `render.yaml` inclus, Docker |
| **Hugging Face Spaces** ✅ | Oui | `README_HF.md` inclus, Docker |
| **Fly.io** | Oui (free tier) | `fly launch` avec le Dockerfile |
| **Railway** | 5 $ crédits | Simple, Docker |
| **Google Colab** | Oui (GPU T4) | Pour l'inférence / fine-tuning |
| **Kaggle Notebooks** | Oui (GPU) | Pour le fine-tuning |
| **GitHub Codespaces** | 60 h/mois | Dev en cloud |

## Fine-tuning (remplacer Unsloth local)

| Option | Gratuit ? | Notes |
|---|---|---|
| **Google Colab** ✅ | Oui (GPU T4) | `notebooks/finetune_colab.py` |
| **Kaggle Notebooks** | Oui (GPU) | Même notebook |
| **Hugging Face AutoTrain** | Oui (free tier) | Interface web, pas de code |
| **RunPod** | ~0.3 $/h | GPU puissant à bas coût |

## Meilleurs modèles locaux par matériel (2026)

| VRAM | Chat | Code | Vision | Embedding |
|---|---|---|---|---|
| 4 GB | `gemma4:e2b` | `qwen2.5-coder:7b` | `qwen3-vl:4b` | `nomic-embed-text` |
| 8 GB | `qwen3.5:4b` | `qwen3.5:9b` | `gemma4:e4b` | `qwen3-embedding:0.6b` |
| 16 GB | `gemma4:12b` | `qwen3.5:9b` | `qwen3-vl:8b` | `qwen3-embedding:4b` |
| 24 GB | `qwen3.8:27b` | `qwen3.8:27b` | `gemma4:26b` | `qwen3-embedding:8b` |
| 32 GB+ | `gemma4:31b` | `qwen3.8:27b` | `gemma4:31b` | `qwen3-embedding:8b` |

**Votre machine (32 GB RAM, GTX 970 4GB VRAM)** : les modèles 14B-27B tournent en CPU offload. Recommandé : `qwen3.8:27b` (meilleur coding) + `gemma4:31b` (meilleur vision).

## Modification de modèles (Heretic)

| Outil | Gratuit ? | Usage |
|---|---|---|
| **Heretic** ✅ | Oui (local) | Abliteration (suppression censure), anti-slop, anti-sycophancy, etc. |
| Presets | default, terse, noslop, nosyco, nohumor, emotions, classifier, piqa | |

Utilisation : `heretic --model <model> --save-directory <output>`

## Bibliothèques de jeu disponibles (Python 3.15)

| Librairie | Type | Usage |
|---|---|---|
| **arcade** 3.3.3 | 2D | Jeux 2D, sprites, physique |
| **pyglet** 2.1.19 | 2D/3D | Fenêtres, OpenGL, audio |
| **moderngl** 5.13.0 | 3D | OpenGL moderne, shaders |
| **tcod** 21.2.5 | Roguelike | ASCII/graphics, pathfinding |
| **PyOpenGL** 3.1.10 | 3D | Bindings OpenGL |
| **Godot 4.7.2** | 3D/2D | Moteur de jeu complet (GDScript) |

## Création d'assets (combler le gap graphique)

| Besoin | Outil intégré | Gratuit ? | Limite |
|---|---|---|---|
| Modèles 3D | **Blender 5.3** (`create_3d_model`, `sculpt_model`, `heightmap_to_model`, `import_free_model`) | Oui | Toujours stylisé, pas d'artiste humain |
| Textures PBR | **numpy + PIL** (`src/tools/texture_tool.py`) | Oui | Procédural, pas de scan photo |
| Images photorealistes | **HF → Pollinations (sans clé) → local** (`src/tools/image_tool.py`) | Oui | Pollinations = service externe |
| Audio / musique | **numpy + wave** (`src/tools/audio_tool.py`) | Oui | Synthèse simple |
| Assets CC0 | `download_free_asset` + `LICENSES.md` (`free_assets_tool.py`) | Oui | Licence à vérifier soi-même |
| Extraction PS1 | **PSXPackager + pycdlib + TIM/XA** (`src/tools/ps1_tool.py`) | Oui | Référence only, audit légal automatique |
| Sprites SNES HD | **Extracteur 4 bpp + Real-ESRGAN ncnn-vulkan** (`snes_tool.py`, `upscale_tool.py`) | Oui | GPU Vulkan requis (GTX 970 OK), prototype local autorisé |
| Prototype 2.5D + EXE | **Godot 4.7.2** (`build_snes_25d_game`, `export_godot_windows`) | Oui | Manette stick/D-pad/boutons, PCK intégré, 100 % local |
| Moteur de jeu | **Godot 4.7.2** (`tools/godot.exe`) | Oui | — |

Voir `docs/GAME_ASSETS.md` pour le pipeline complet.

## Observabilité (remplacer Phoenix si indisponible)

| Outil | Gratuit ? | Notes |
|---|---|---|
| **Langfuse** ✅ | Oui (cloud free tier) | `src/observability/tracing.py` |
| **Phoenix** ✅ | Oui (local) | Installé, `px.launch_app()` |
| **LangSmith** | Oui (free tier) | Intégration LangChain native |
| **Weights & Biases** | Oui (free tier) | Pour les expériences ML |