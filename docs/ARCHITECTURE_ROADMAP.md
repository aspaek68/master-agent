# Feuille de route architecture — se rapprocher de Claude Fable 5.2

Statut au 28/11/2026. Ce document compare notre architecture à celle de Fable 5.2
(annonce officielle : <https://www.anthropic.com/claude-fable-and-mythos-5-2>,
orchestration multi-agent : <https://platform.claude.com/docs/en/managed-agents/multiagent-orchestration>,
retour d'expérience 1000 agents : <https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/>)
et liste des améliorations concrètes, sans changer de modèle LLM.

## P0 — IMPLÉMENTÉ

Le P0 complet est en place dans le code :

1. **Plan typé et validé, plus d'override en dur** (`src/orchestrator/graph.py`, `src/agents/planner.py`)
   - Avant : `plan()` appelait le LLM puis **écrasait** le résultat avec les 2 tâches « assets → godot » dès que la requête contenait « 2.5HD » / « Hyper Dimension » (`graph.py:69-106`).
   - Après : `PlannerAgent.run()` produit un plan JSON, `normalize_plan()` valide les `id`, `agent`, `depends_on` et `expected_artifacts`, et `graph.plan()` ne touche plus au contenu. Un `fallback_plan()` déterministe prend le relais si le LLM échoue.
   - `route_next()` respecte désormais `depends_on`, garde un `_task_status`/`_attempts` et tente au plus 2 fois une tâche en échec.

2. **Budget temps / tokens / révisions** (`config/settings.py`, `graph.py`, `src/project/runner.py`, `src/ui/app.py`)
   - Nouveaux réglages : `budget_max_wall_time=1800`, `budget_max_tokens=200000`, `budget_max_revisions=2`.
   - Nœud `budget_guard` avant chaque exécution : sortie propre avec `BUDGET_EXHAUSTED` et `budget_reason`.
   - `revisions` est découplé de `iterations` : l'ancienne boucle `should_revise` était morte car `iterations` valait déjà 2 après un plan de 2 tâches.
   - L'UI expose les trois budgets et le runner projet s'arrête sur épuisement.

3. **Validation visuelle obligatoire** (`src/tools/visual_validation_tool.py`, `src/agents/vision.py`, `graph.py`)
   - `capture_game_window` lance l'EXE, capture la fenêtre avec `PrintWindow` (PowerShell généré à la volée), tue le processus.
   - `deterministic_render_check` refuse une capture noire/vide ou trop éloignée des références HD (`textures/*.png`).
   - `VisionAgent.validate()` demande un verdict JSON `match/score/reasons` avec la capture et jusqu'à 3 références. Si le fournisseur gratuit répond 429, le jugement est court-circuité (2 retry) et un avertissement `warnings` est ajouté au rapport : le contrôle déterministe reste seul décisionnaire, sans bloquer le run plusieurs minutes.
   - Le nœud `validate` s'exécute avant la synthèse dès qu'un EXE est détecté. L'EXE est identifié en priorité par les `expected_artifacts` réellement produits par la tâche (pas par une regex dans un log). En cas d'échec et si le budget de révisions le permet, il ajoute une tâche de réparation `godot` au plan et relance la boucle.
   - `route_after_validate` interdit la boucle `validate → validate` observée lors du premier run complet : après une validation terminale (`ok`/`failed`/`skipped`) le graphe passe directement à la synthèse, et une réparation planifiée repasse par `execute`.

4. **Correctifs associés**
   - Suppression du doublon de `run_master_hitl`.
   - `load_memory` ne détruit plus l'historique de conversation chargé par `run_master`.
   - `run_master_stream` conserve le réducteur `results` au lieu d'écraser la liste.
   - Upload d'image : passage de `image_path` dans l'état au lieu du marqueur texte `[IMAGE: ...]` jamais lu par l'agent vision.
   - `config` `thread_id` passe désormais à `invoke`/`stream`.

5. **Tests** (`tests/test_p0_architecture.py`) : 13 contrats sans LLM ni réseau couvrent le plan dynamique, le repli, les dépendances, le budget, les révisions, la détection d'artifacts, le rejet d'image noire et la planification d'une réparation visuelle.

## P1 — IMPLÉMENTÉ

1. **Checkpoints + reprise réelle** (`src/orchestrator/checkpoint.py`, `graph.py`, `src/project/runner.py`, `src/project/state.py`)
   - `SqliteSaver` dans `data/checkpoints.sqlite` pour `run_master`, `run_master_stream` et `run_master_hitl` (plus de `MemorySaver` volatile).
   - `resume=True` reprend au dernier nœud avec le plan, les artifacts et le budget réinitialisé ; le runner projet persiste `thread_id`, `node`, `checkpoint_id` et artifacts dans `.master/projects/<slug>.json`.
2. **Graphe de preuves partagé** (`src/memory/structured.py`, `graph.py`)
   - Table `claims` (`agent`, `claim`, `evidence_path`, `verified_by`, `status`), accès sérialisé par verrou pour les helpers concurrents.
   - Chaque tâche enregistre une preuve liée à ses `expected_artifacts` ; la validation visuelle la passe en `verified` (ou `challenged`) et `load_memory` réinjecte les preuves vérifiées dans le contexte.
3. **Lead / helpers dynamiques** (`graph.py`, `config/settings.py`)
   - Nœud `lead` : tâches indépendantes exécutées en parallèle borné (`max_parallel_helpers=2`), contexte isolé par helper, résultats/artifacts/claims fusionnés sans écraser l'historique.
   - Garde anti-boucle conservée : dépendances cycliques passent par un helper de secours, puis validation.
4. **Observabilité** (`src/observability/events.py`, `src/ui/app.py`)
   - Journal JSONL `data/events.jsonl` : `run_start`, `node_start/done`, `lead_batch`, `helper_start/done`, `tool_call`, `checkpoint_resumed`, `run_end`.
   - UI Streamlit en 3 onglets : Run, Timeline, Validation / Preuves ; bouton « Reprendre le checkpoint » et réglage du nombre de helpers.
5. **Boucle tool-calling commune** (`src/agents/tool_loop.py`, `src/agents/*.py`)
   - Une seule boucle remplace les six implémentations ; limite lue depuis `settings.max_agent_iterations`, outils inconnus neutralisés, synthèse forcée si la boucle finit sur un `ToolMessage`.

Tests P1 (`tests/test_p1_architecture.py`) : 8 contrats sans LLM ni réseau. Suite totale : **40 tests passés**.

## Écart restant avec Fable (après P4)

| Axe | Fable 5.2 | Master Agent après P4 |
|---|---|---|
| Orchestration | Lead auto-organise 1000+ sous-agents, rôles dynamiques | Tableau noir SQL, self-claim atomique, arbre de sous-tâches, 6 helpers locaux en parallèle |
| Long-horizon | Sessions de plusieurs heures/jours, checkpoints persistants | Checkpoints SQLite + reprise par `thread_id` ; budget 30 min et 2 révisions par défaut (reprise auto et rappels de temps à faire) |
| Mémoire partagée | Graphe de preuves, contexte 1M, preserved thinking | SQLite + VectorStore + RAG + `claims` + `announce/notes/subtasks/landed` |
| Validation | Tests, revue, vérification formelle, verifiers dédiés | Reviewer LLM + validation visuelle obligatoire + verifiers audio/code/scène + 61 tests unitaires |
| Observabilité | Traçage de chaque décision | Journal JSONL de chaque nœud/outil + timeline Streamlit + audit hors-ligne |
| Sécurité | Classifiers LLM, audits sandbox-escape, noyau verrouillé | Classifier local déterministe, monitor hors-ligne, Docker par helper sans réseau, HITL, `strict=True` ; classifier LLM et noyau verrouillé à faire |

## P2 — IMPLÉMENTÉ

1. **Routeur local-first + circuit-breaker** (`src/llm/router.py`, `src/llm/health.py`)
   - `settings.llm_provider_order` (Ollama/Jan/LM Studio d'abord), `llm_local_first`, health cache TTL 120 s partagé avec `--doctor`, circuit-breaker par provider (3 échecs → cooldown 60 s). Plus de sonde réseau à chaque `get_llm`.
   - `invoke_with_retry` garde le backoff 429 et enregistre succès/échecs dans le circuit-breaker.
2. **Sandbox Docker obligatoire** (`src/safety/sandbox.py`, `src/tools/code_exec.py`)
   - `docker_required=True` : plus de repli silencieux sur le subprocess local pour `run_python` ; `SandboxUnavailable` explicite si Docker manque. image/mémoire/CPU configurables.
3. **Registre d'outils + HITL** (`src/safety/tool_registry.py`, `src/agents/base.py`, `src/agents/tool_loop.py`, `graph.py`)
   - Chaque outil est journalisé (`tool_audit`) avec son niveau de risque ; wrapper transparent qui conserve `name`, `description` et `args_schema`. `run_master_hitl` installe un approbateur global pour les outils `high` (`run_shell`, `write_file`, `run_python`, …) et le restaure après le run. Heretic reste donc soumis à un opt-in explicite.
4. **Vérificateurs dédiés** (`src/safety/verifiers.py`, `src/tools/visual_validation_tool.py`, `graph.py`)
   - Audio (WAV décodables), code (GDScript cohérent), scène (`res://` résolubles). Le rapport `visual_validation` contient `verifiers` ; un échec alimente les `warnings` et la tâche de réparation. Artifact absent = `skipped`, pas d'échec.

Tests P2 (`tests/test_p2_security.py`) : 8 contrats sans LLM, réseau ni Docker. Suite totale : **48 tests passés**.

## P3 — IMPLÉMENTÉ (auto-organisation)

1. **Tableau noir partagé** (`src/memory/structured.py`)
   - Cinq tables inspirées du harness Fable 5.2 : `announce` (ordres), `assign` (rôles), `notes` (brouillon ouvert), `subtasks` (arbre de tâches avec `parent_id`, `depth`, `claimed_by`, `attempts`), `landed` (travaux acceptés).
   - `seed_board()` est idempotent ; `sync_plan_subtasks()` ajoute les tâches de réparation sans réinitialiser le thread ; `board_context()` est injecté dans `load_memory` puis dans chaque agent.
2. **Self-claim et réparation** (`src/orchestrator/graph.py`)
   - `claim_subtask()` est atomique (UPDATE conditionné, `rowcount`) ; un échec remet la tâche `open` (au plus `board_max_attempts=3`), un blocage du monitor la marque `failed` et retire le helper : pas de retry infini.
   - `lead_batch()` revendique jusqu'à `max_board_helpers` sous-tâches et les exécute en parallèle ; le plan d'origine est marqué terminé via `source_task_id`. Repli P1 avec `board_enabled=false`.
3. **Outils généraux** (`src/tools/shared_db_tool.py`, `src/agents/base.py`)
   - `sql_shared` : SELECT unique, tables autorisées, timeout 5 s, 200 lignes, 256 KiB. `board_note` et `board_subtask` permettent à un helper de publier et de découper son travail sans attendre le lead.

Tests P3 (`tests/test_p3_p4_autonomy.py`) : contrats sans LLM ni Docker — seed idempotent, revendication atomique, profondeur plafonnée, 3 helpers auto-revendiqués, SQL borné.

## P4 — IMPLÉMENTÉ (isolation et surveillance)

1. **Conteneur par helper** (`src/safety/sandbox.py`, `src/tools/isolated_shell_tool.py`)
   - `ensure_agent_sandbox()` crée un conteneur nommé, `--network none`, UID 65534, `--read-only`, `--cap-drop ALL`, `no-new-privileges`, quotas mémoire/CPU. L'identité est un token dérivé du thread + helper, affiché dans la réponse et le journal. `destroy_agent_sandboxes()` nettoie en fin de run.
2. **Classifier temps réel** (`src/safety/monitor.py`, `src/safety/tool_registry.py`, `src/agents/tool_loop.py`)
   - Chaque appel d'outil est classé avant exécution : sortie de sandbox, `sudo`, montages, réseau, contournement du HITL, tampering du journal/checkpoints, SQL destructif. `ToolBlocked` n'est jamais transformé en texte de synthèse.
   - Effet : helper bloqué retiré (`monitor_block_on=helper`), équipe arrêtée (`team`), tâche marquée `failed`, événement `monitor_block`.
3. **Monitor hors-ligne** : `monitor.audit_run(thread_id)` agrège blocs, refus HITL et erreurs de nœud depuis `data/events.jsonl`.

Tests P4 (`tests/test_p3_p4_autonomy.py`) : classifier, `ToolBlocked` tracé, identité dans l'audit, helper bloqué retiré, conteneur créé sans réseau puis détruit (Docker simulé), audit hors-ligne. Suite totale : **61 tests passés**.

## Ce que je ne promets pas

- Égaler Fable en raisonnement brut : aucun modèle open-weight gratuit ne le fait en 2026 (meilleur open ~70/100 contre 93,2).
- 1000 agents sur la machine : objectif réaliste ≈ une dizaine d'agents bien coordonnés, avec reprise et validation.
- Remplacer la ROM fournie par des assets générés : l'utilisateur a demandé les vrais sprites de la ROM.

## Vérification P0 + P1 + P2 + P3 + P4

```bash
python -m pytest -q
python scripts/run_full_game_test.py
```

La seconde commande relance les agents dans `%TEMP%\dbz_2_5d_smoke\` (livrable du bureau épargné) et doit afficher `visual_validation.status = "ok"` dans le rapport. `--live` régénère volontairement le bureau ; comme la capture Mesen choisit la plus grande frame de combat, l'EXE n'est pas bit-à-bit reproductible.
