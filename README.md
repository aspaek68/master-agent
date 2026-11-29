# 🧠 Master Agent — inspiré de Claude Fable 5.2

> Ce projet n'est **pas** Claude Fable 5.2 et ne reproduit pas ses modèles propriétaires. C'est un prototype local, 100 % libre/gratuit, inspiré de son architecture multi-agent.

Plateforme multi-agents open source visant à se rapprocher des capacités de Claude Fable 5.2
(reasoning profond, orchestration de sous-agents, mémoire longue, vision, coding continu)
avec des outils 100 % gratuits : Ollama, LangGraph, Groq, SQLite, Godot, Blender.

⚠️ Écart actuel (28/11/2026) après le **P3/P4/P5/P6/P7** : plan typé, budget, validation visuelle + verifiers, checkpoints SQLite avec reprise réelle, graphe de preuves, **tableau noir SQL partagé avec self-claim et arbre de sous-tâches dynamique**, timeline JSONL, routeur LLM local-first avec circuit-breaker, registre d'outils + HITL, sandbox Docker obligatoire, **conteneur dédié par helper, classifier des appels d'outils et monitor hors-ligne**, **sessions long-horizon avec rappels de temps, reprise automatique et réorientation des helpers inactifs**, **mémoire hiérarchique avec compaction déterministe du journal** et **entrée ZIP collée sans contrôle licence à l'ingestion (distribution toujours stricte)**. Reste un écart avec Fable 5.2 (1000+ agents, classifier LLM, contexte 1M réel, noyau verrouillé). Comparaison et feuille de route : [`docs/ARCHITECTURE_ROADMAP.md`](docs/ARCHITECTURE_ROADMAP.md).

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

## Orchestration P1
- **Checkpoints SQLite** : `data/checkpoints.sqlite`, `thread_id` stable, `resume=True` reprend au dernier nœud (`run_master`, `run_master_stream`, HITL).
- **Graphe de preuves** : table `claims` dans SQLite ; les artifacts produits deviennent des preuves vérifiées par la validation visuelle puis sont réinjectés dans le contexte des agents.
- **Lead / helpers** : les tâches indépendantes du plan sont exécutées en parallèle borné (`max_parallel_helpers`, 2 par défaut), chaque helper avec un contexte isolé.
- **Observabilité** : `data/events.jsonl` (`node_start`, `tool_call`, `helper_done`, `validation`, `run_end`…) et onglet Timeline dans l'UI.
- **Boucle tool-calling commune** : `settings.max_agent_iterations`, outils inconnus neutralisés, synthèse forcée à la sortie.

## Sécurité P2
- **Routeur local-first** : Ollama/Jan/LM Studio d'abord, health cache (TTL 120 s) et circuit-breaker par provider ; `llm_local_first=False` restaure l'ancien ordre.
- **Sandbox Docker obligatoire** pour `run_python` (`docker_required=True`, plus de fallback local silencieux).
- **Registre d'outils** : niveau de risque + audit JSONL + HITL sur les outils `high` en `run_master_hitl` (`tool_approver` surchargeable). Heretic reste opt-in.
- **Verifiers** : audio/code/scène agrégés dans `visual_validation.verifiers` ; un artifact manquant est `skipped`, pas une erreur.

## Orchestration P3 — auto-organisation
- **Tableau noir SQL** (`src/memory/structured.py`) : tables `announce`, `assign`, `notes`, `subtasks`, `landed`, inspirées du harness Fable 5.2. Le lead publie ses ordres une fois ; les helpers lisent, annoncent, revendiquent et déposent leur travail.
- **Self-claim atomique** : `claim_subtask` utilise une seule transaction `UPDATE … WHERE status='open' AND claimed_by=''` ; un échec remet la tâche en attente, un blocage la retire. Plusieurs helpers travaillent sur des tâches distinctes sans dépendre du lead.
- **Arbre de sous-tâches** : `board_subtask(parent_id=…)` permet à n'importe quel helper de découper une tâche trop grosse (profondeur plafonnée, `board_max_depth`). `sql_shared` donne une lecture SQL bornée aux agents.
- **Retour au plan** : une sous-tâche accomplie marque la tâche d'origine comme exécutée ; le mode P1 reste disponible avec `board_enabled=false`.

## Sécurité P4 — isolation et surveillance
- **Un conteneur par helper** : `run_isolated_shell` crée un Docker dédié, `--network none`, UID 65534, `--read-only`, capabilities supprimées, identité taguée. `docker_required=true` interdit tout repli local silencieux ; les conteneurs sont détruits en fin de run.
- **Classifier temps réel** : chaque appel d'outil est vérifié avant exécution (`src/safety/monitor.py`) : tentative `sudo`, `--privileged`, montage racine, contournement du HITL, tampering du journal/checkpoints, réseau, SQL destructif. Un blocage lève `ToolBlocked`, retire le helper (`monitor_block_on=helper`) ou arrête l'équipe (`team`).
- **Monitor hors-ligne** : `monitor.audit_run(thread_id)` relit `data/events.jsonl` et résume blocs, refus HITL et erreurs de nœud.

## Orchestration P5 — long-horizon
- **Rappels de temps au lead** : avant la fin du budget, des ordres datés sont publiés sur `announce` et journalisés (`time_reminder`), comme les 19 rappels du harness Fable. `TIME_REMINDER_COUNT=0` les désactive ; les rappels déjà envoyés sont persistés dans le checkpoint.
- **Reprise automatique par passe** : `python scripts/long_run.py --resume --hours 24 --pass-minutes 30` relance le même `thread_id` après chaque arrêt budgétaire, jusqu'à complétion, absence de progrès ou date limite. Le superviseur n'invente pas de progrès : il s'arrête sur `aucun progrès détecté`.
- **Helpers inactifs réorientés** : une sous-tâche revendiquée depuis `HELPER_IDLE_TIMEOUT` secondes sans résultat redevient `open` et l'annonce est publiée (`idle_reassigned`). Personne n'attend un helper disparu.
- Le superviseur reste opt-in (`LONG_RUN_AUTO_RESUME=false`) et n'utilise aucun service cloud supplémentaire.

## Mémoire P6 — hiérarchique et compactée
- **Trois niveaux** : `working` (événements récents), `settled` (faits, preuves, tableau noir SQLite), `archived` (snapshots de décisions/erreurs dans `memory_snapshots`).
- **Compaction déterministe** : `HierarchicalMemory.compact(thread_id)` archive les événements sortis de la fenêtre (`MEMORY_WORKING_EVENTS`), par lots de `MEMORY_SNAPSHOT_EVENTS`, avec un curseur `to_ts` qui rend l'opération idempotente. `MEMORY_JOURNAL_CAP` borne la lecture du journal.
- **Contexte borné et pertinent** : `context(thread_id, query)` reconstruit un contexte à partir des archives, des faits pertinents (score lexical local, aucun embedding cloud) et des événements chauds, plafonné à `MEMORY_CONTEXT_CHARS`. Il est injecté automatiquement dans `load_memory`.
- **Contrôle** : `HIERARCHICAL_MEMORY=false` désactive l'injection ; `MEMORY_COMPACT_ON_LOAD=false` laisse la compaction manuelle. Onglet « Mémoire » de l'UI : stats, snapshots, bouton « Compacter maintenant ».
- Ce n'est **pas** un contexte 1M : la mémoire est compactée et bornée, elle n'augmente pas la fenêtre du modèle.

## ZIP collé (P7) — tester sans contrôle licence
- Dans l'UI : joindre un `.zip` ou **coller son chemin / son base64** dans la barre latérale. Le graphe l'extrait dans `%TEMP%/dbz_zip_ingest` avant de planifier, et décrit le contenu aux agents (`ZIP COLLÉ`). L'ingestion est idempotente pour la même archive ; coller un autre ZIP sur le même thread le ré-ingère.
- Les agents peuvent aussi appeler `ingest_zip_tool` si tu colles le ZIP directement dans la demande.
- **Aucune vérification de licence à l'ingestion** : une ROM ou un asset commercial peut être testé localement. Un `ZIP_NOTICE.md` est écrit et le manifest indique `license_checked: false`. **Ne pas distribuer** : `audit_assets(strict=True)` bloque toujours la livraison.
- Les seuls refus sont techniques : chemins `..`/absolus, liens symboliques, archives chiffrées, trop d'entrées, fichiers trop gros, ratio de compression suspect. Réglages `ZIP_*` dans `.env.example`.
- `ZIP_INGEST_ENABLED=false` désactive complètement l'entrée.

```bash
python scripts/long_run.py "reproduire le prototype" --zip "C:\\Users\\guillaume\\Desktop\\archive.zip"
```

Reprendre un run ou un projet :

```python
from src.orchestrator.graph import run_master
run_master("reprends le jeu", thread_id="dbz_2_5d_test", resume=True)

from src.project.runner import run_project
run_project(objective="reproduire le jeu", resume=True)

# Session long-horizon (plusieurs passes, même thread_id)
from src.project.supervisor import supervise_project
supervise_project("reproduire le jeu", resume=True, max_hours=24, pass_minutes=30)
```

```bash
python scripts/long_run.py --list --working-dir .
python scripts/long_run.py "reproduire le jeu" --resume --hours 24 --pass-minutes 30
```

## P9 — portable / offline-first / autonomie

### Phase portable
`python scripts/build_portable.py --zip` produit `dist/MasterAgentPortable/` (ou le dossier choisi) :
- `runtime/` : Python 3.15 embarqué + dépendances (aucun Python système, aucun pip) ;
- `app/` : code, config, scripts, docs et `.env` **sans clé** ;
- `tools/` : Godot, Mesen, Real-ESRGAN, PSXPackager ;
- **3 lanceurs** : `UI.cmd` (Streamlit), `CLI.cmd` (CLI interactive), `Doctor.cmd` (diagnostic / provisioning).

Test réel sans Python système :
```bash
python scripts/test_portable_launchers.py
```
Le script vide `PATH` de tout Python et exécute les trois `.cmd` : doctor JSON, CLI `--help`, UI `--check` (health HTTP). Refuse d'écraser un dossier qui n'est pas un bundle portables (`MANIFEST_NAME`).

### Phase offline-first
- `OFFLINE_ONLY=true` par défaut : **aucun provider cloud, aucune clé requise**, même si des clés sont présentes dans `.env`. `OFFLINE_ONLY=false` est un opt-in explicite (`OFFLINE_ONLY`, settings `offline_only`).
- `python main.py --doctor` (ou `Doctor.cmd --json`) vérifie Python, modules, Ollama + modèles, outils et clés (valeurs jamais affichées).
- `python main.py --provision` (ou `Doctor.cmd --provision`) crée un `.env` sans clé et tire uniquement les modèles Ollama libres manquants.

```bash
python main.py --doctor
python main.py --doctor --json
python main.py --provision
```

### Phase autonomie
- **Planificateur dynamique** (`src/orchestrator/dynamic_planner.py`) : réparation visuelle et artifacts manquants ajoutés au plan à partir des preuves, sans appel LLM.
- **Validation visuelle** : déterministe et décisionnaire ; le juge vision reste optionnel.
- **Assets légaux** : chaque ZIP ingéré écrit `assets_manifest.json` (source, SHA-256, licence `unknown`, `local_only=true`) ; `asset_policy.strict=True` bloque toujours la distribution.
- **UI native** : `python main.py --native` (Tkinter, stdlib) — requête, ZIP, budgets, log de streaming, sans navigateur.

## Installation (mode libre, zéro clé)
```bash
pip install -r requirements.txt
python main.py --provision          # installe les modèles Ollama libres
python main.py --doctor             # vérifie l'installation
python main.py --ui                 # ou --native
```
`OFFLINE_ONLY=false` seulement si tu veux autoriser Groq/OpenRouter/etc. avec tes clés.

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

## Recette 2.5HD depuis une ROM (chemin rapide)

Le planificateur force un plan de **2 tâches** pour ce cas : le jeu, les personnages,
les maps et le gameplay existent déjà dans la ROM ; il faut seulement les restituer en HD.

1. `assets` : `capture_snes_emulation_assets` (Mesen 2 headless, vraies captures d'écran
   et détourage) puis `upscale_image`/`upscale_directory` (Real-ESRGAN local, x4).
2. `godot` : `build_snes_25d_game` (scène, HUD, projectiles, sons, manette, export EXE).

Ces deux tâches ont un chemin d'exécution déterministe dans le graphe : aucun appel LLM
n'est nécessaire pour les outils, ce qui évite les erreurs Groq 400/429 et garantit
que EXE et chronos proviennent bien du multi-agent, pas d'un fallback manuel.

Prompt conseillé : « Recrée <jeu> en prototype 2.5HD jouable à la manette. ROM source :
<chemin>. Le jeu existe déjà dans la ROM : restitue les vrais écrans en HD. »

## Test complet (ROM SNES → EXE jouable)

```bash
python scripts/run_full_game_test.py
```

Le script lance le multi-agent, chronomètre chaque agent et exporte dans
`%TEMP%\dbz_2_5d_smoke\` : **le prototype livré sur le bureau n'est jamais
écrasé**. La capture Mesen sélectionne la plus grande frame de combat, donc un
run n'est pas bit-à-bit reproductible. Pour régénérer volontairement le livrable,
passer `--live` (opt-in explicite). Les temps détaillés sont dans
`%TEMP%\opencode\dbz_timings.json`.

## Cas d'usage
- Codeur de jeux continu (2D/3D, génération + tests + itération)
- Recreation d'un jeu classique avec des graphismes modernes (assets originaux)
- Recherche approfondie, analyse de données, génération de contenu
- Modification de modèles LLM avec Heretic (opt-in explicite)

## Licence
MIT — voir [`LICENSE`](LICENSE) pour le code source. Les outils externes intégrés conservent leur propre licence ; les assets de jeux commerciaux ne sont pas couverts et `audit_assets(strict=True)` bloque leur distribution.
Prototype local : les assets extraits sont autorisés (avis `ASSET_NOTICE.md`). Avant diffusion :
`ASSET_POLICY_STRICT=true` ou `audit_assets(strict=True)` et assets originaux/CC0.
