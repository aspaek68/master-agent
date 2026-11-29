# Feuille de route architecture — se rapprocher de Claude Fable 5.2

Statut au 29/11/2026 (P9 : bundle portable, offline-first, autonomie). Ce document compare notre architecture à celle de Fable 5.2
(annonce officielle : <https://www.anthropic.com/claude-fable-and-mythos-5-2>,
orchestration multi-agent : <https://platform.claude.com/docs/en/managed-agents/multiagent-orchestration>,
retour d'expérience 1000 agents : <https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/>)
et liste des améliorations concrètes, sans changer de modèle LLM.

## P9 — IMPLÉMENTÉ (portable, offline-first, autonomie)

1. **Bundle portable** (`scripts/build_portable.py`) : Python embarqué, `app/`, `tools/`, `.env` sans clé et 3 lanceurs (UI, CLI, Doctor). `scripts/test_portable_launchers.py` exécute les 3 avec un `PATH` sans Python système et valide doctor JSON, CLI `--help`, UI health.
2. **Offline-first** (`config/settings.py`, `src/llm/router.py`, `src/doctor.py`) : `OFFLINE_ONLY=true` ignorera tous les providers cloud même si des clés existent ; `--doctor` et `--provision` remplacent l'ancien `--doctor` limité aux serveurs LLM.
3. **Autonomie** (`src/orchestrator/dynamic_planner.py`, `src/ui/native_app.py`, `src/safety/asset_ledger.py`) : replanning déterministe à partir des preuves, UI native Tkinter sans navigateur, registre de provenance des assets (`assets_manifest.json`, SHA-256, non distribuable par défaut).

Limites conservées : pas de classifier LLM temps réel, pas de noyau verrouillé, pas de contexte 1M, pas de 1000 agents locaux.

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

## Écart restant avec Fable (après P7)

| Axe | Fable 5.2 | Master Agent après P7 |
|---|---|---|
| Orchestration | Lead auto-organise 1000+ sous-agents, rôles dynamiques | Tableau noir SQL, self-claim atomique, arbre de sous-tâches, 6 helpers locaux en parallèle |
| Long-horizon | Sessions de plusieurs heures/jours, checkpoints persistants | Checkpoints SQLite + reprise par `thread_id` ; superviseur par passes (P5), rappels de temps au lead, helpers inactifs réorientés ; plafond 24 h par défaut |
| Mémoire partagée | Graphe de preuves, contexte 1M, preserved thinking | SQLite + VectorStore + RAG + `claims` + `announce/notes/subtasks/landed`; hiérarchie working/settled/archived avec compaction déterministe (P6), contexte borné (pas de 1M réel) |
| Validation | Tests, revue, vérification formelle, verifiers dédiés | Reviewer LLM + validation visuelle obligatoire + verifiers audio/code/scène + 101 tests unitaires (dont 15 contrats P7) |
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

## P5 — IMPLÉMENTÉ (long-horizon)

1. **Rappels de temps au lead** (`src/orchestrator/reminders.py`, `src/orchestrator/graph.py`)
   - Le harness Fable envoyait 19 rappels au lead pour l'empêcher d'abandonner trop tôt. Ici, `budget_guard` calcule des seuils déterministes (`TIME_REMINDER_COUNT`, 12 par défaut), publie un ordre `[RAPPEL i/n]` dans `announce`, ajoute un `time_reminder` au journal et conserve les index dans `reminders_sent` : un checkpoint rejoué ne double pas le rappel. `TIME_REMINDER_COUNT=0` désactive la fonction.
   - `_resume_overrides` repart avec un cycle de rappels neuf à chaque passe, exactement comme une session Fable reprise avec un budget supplémentaire.
2. **Helpers inactifs réorientés** (`src/memory/structured.py`, `graph.py`)
   - Nouvelle colonne `claimed_at` (migration douce des bases P3/P4) et `reap_idle_subtasks()` : une sous-tâche revendiquée depuis `HELPER_IDLE_TIMEOUT` (15 min par défaut) sans résultat redevient `open`. `_claim_board_tasks()` libère avant de distribuer, publie `idle_reassigned` et annonce « il n'y a pas à attendre » — le comportement observé chez Fable quand le lead dit « no reason to idle ».
3. **Session supervisée** (`src/project/supervisor.py`, `scripts/long_run.py`)
   - `supervise_project()` enchaîne les passes sur le même `thread_id` avec un budget neuf, en incrémentant le plafond de cycles pour qu'une passe = un cycle. Arrêt sur `terminé`, `aucun progrès détecté`, raison non budgétaire, nombre de passes ou `LONG_RUN_MAX_HOURS`.
   - `python scripts/long_run.py --list` liste `.master/projects/*.json` ; `--resume --hours 24 --pass-minutes 30` lance la session. `LONG_RUN_AUTO_RESUME=false` par défaut : la reprise automatique reste opt-in.
   - UI : onglet « Long-horizon » (rappels, reprises, helpers réorientés) et réglages des rappels / du délai d'inactivité.

Tests P5 (`tests/test_p5_long_horizon.py`) : seuils dédupliqués, désactivation, publication sur le tableau noir et dans le journal, remise à zéro sur reprise, revendication inactive libérée, lead qui réassigne, superviseur qui relance un arrêt budgétaire puis s'arrête sur complétion / absence de progrès / date limite, CLI `--list`. La suite reste sans LLM, réseau ni Docker.

## P6 — IMPLÉMENTÉ (mémoire hiérarchique)

1. **Trois niveaux** (`src/memory/hierarchy.py`)
   - **Working** : les `MEMORY_WORKING_EVENTS` (40) derniers événements du thread, lus depuis `data/events.jsonl`.
   - **Settled** : faits structurés, `claims` et tableau noir P3, déjà persistés en SQLite (aucun changement de schéma pour eux).
   - **Archived** : nouvelle table `memory_snapshots` — lots de `MEMORY_SNAPSHOT_EVENTS` (150) événements sortis de la fenêtre, avec compteurs par type et faits marquants (`plan`, `validate`, `review`, `monitor_block`, `run_end`, …).
2. **Compaction idempotente et bornée** : `compact()` utilise le `to_ts` du dernier snapshot comme curseur ; un checkpoint rejoué ou une reprise ne crée pas de doublon. Les événements internes `memory_compacted` sont exclus du journal lu, pour ne pas déplacer la fenêtre à chaque passe. `MEMORY_JOURNAL_CAP` (20 000 lignes) borne la lecture.
3. **Contexte reconstruit** : `context(thread_id, query)` assemble archives → faits pertinents (score lexical déterministe, aucun embedding cloud) → événements chauds, dans un plafond de `MEMORY_CONTEXT_CHARS` (6 000). `load_memory()` l'injette dans le contexte des agents via une fabrique injectable `_hierarchical_memory()` ; toute erreur est absorbée pour ne jamais faire échouer le graphe.
4. **Contrôles** : `HIERARCHICAL_MEMORY=false` désactive compaction et injection ; `MEMORY_COMPACT_ON_LOAD=false` garde la compaction manuelle. UI : onglet « Mémoire » (stats des trois niveaux, snapshots, bouton « Compacter maintenant », aperçu du contexte).

Tests P6 (`tests/test_p6_hierarchical_memory.py`) : fenêtre active, idempotence, lots, désactivation, faits marquants, persistance entre instances, journalisation, budget de caractères, pertinence lexicale, stats, intégration à `load_memory` et tolérance aux pannes. Suite totale : **86 tests passés**.

## P7 — IMPLÉMENTÉ (ZIP collé, sans contrôle licence à l'ingestion)

1. **Entrée libre** (`src/tools/zip_ingest.py`) : l'UI accepte un `.zip` par upload **ou collé** dans un champ (chemin local ou base64), et les agents disposent de l'outil `ingest_zip_tool`. Le CLI `long_run.py --zip ...` fait la même chose. Le graphe possède un nœud `ingest_zip` avant `load_memory` : le manifest est journalisé (`zip_input`) et décrit aux agents. L'idempotence est liée à l'entrée exacte (`zip_input`) : une reprise ne ré-extrait pas le même ZIP, mais un nouveau ZIP collé sur le même thread est bien ingéré.
2. **Aucune vérification de licence à l'ingestion** : c'était le bloquant pour tester rapidement. Un ZIP contenant des ROM/assets commerciaux est accepté, avec `license_checked: false`, un avertissement et un `ZIP_NOTICE.md` **non distribuable**. La stricteté reste exactement là où elle doit être : `audit_assets(strict=True)` bloque toujours la livraison.
3. **Garde-fous techniques uniquement** : refus des chemins absolus et de `..` (zip-slip), liens symboliques et archives chiffrées ignorés, plafonds entrées/fichier/total, ratio de compression suspect rejeté (zip-bomb). Ces limits sont configurables (`ZIP_MAX_*`), sans lien avec la licence.
4. **Contrôles** : `ZIP_INGEST_ENABLED=false` désactive l'entrée ; `ZIP_INGEST_DIR` choisit le dossier d'extraction (sinon `%TEMP%/dbz_zip_ingest`). Passage de `zip_path` dans `run_master`, `run_master_hitl`, `run_master_stream`, `run_project` et `supervise_project`.

Tests P7 (`tests/test_p7_zip_ingest.py`) : ingestion libre, signalement ROM non bloquant, zip-slip, chemin Windows absolu, zip-bomb, plafond d'entrées, archive invalide, désactivation, résolution chemin/base64, upload d'octets, idempotence du nœud, injection dans `load_memory`, `zip_path` dans l'état initial, et blocage strict à la distribution. Suite totale : **101 tests passés**.

## Ce que je ne promets pas

- Égaler Fable en raisonnement brut : aucun modèle open-weight gratuit ne le fait en 2026 (meilleur open ~70/100 contre 93,2).
- 1000 agents sur la machine : objectif réaliste ≈ une dizaine d'agents bien coordonnés, avec reprise et validation.
- Remplacer la ROM fournie par des assets générés : l'utilisateur a demandé les vrais sprites de la ROM.
- Un contexte 1M réel : P6 compresse et borne le contexte (6 000 caractères par défaut), il n'augmente pas la fenêtre du modèle. Le « preserved thinking » de Fable reste hors de portée sans modèle dédié.
- Un classifier LLM temps réel et un noyau verrouillé : le classifier P4 reste déterministe et local.
- Une distribution propre d'un ZIP importé : P7 sert à **tester localement**. Il signale les assets non distribuables mais ne les remplace pas ; `audit_assets(strict=True)` reste obligatoire avant livraison.

## Vérification P0 + P1 + P2 + P3 + P4 + P5 + P6 + P7

```bash
python -m pytest -q
python scripts/run_full_game_test.py
python scripts/long_run.py --list --working-dir .
```

La seconde commande relance les agents dans `%TEMP%\dbz_2_5d_smoke\` et doit afficher `visual_validation.status = "ok"` dans le rapport. Pour garantir que le livrable du bureau n'est jamais écrasé, le smoke utilise un `thread_id` unique (tableau noir/checkpoint neufs) et pose `DBZ_SMOKE_PROJECT`/`DBZ_SMOKE_EXE` : `build_snes_25d_game` force alors ces chemins, même si l'agent LLM ignore ceux de la requête. `--live` régénère volontairement le bureau ; comme la capture Mesen choisit la plus grande frame de combat, l'EXE n'est pas bit-à-bit reproductible. La troisième commande vérifie que les projets à reprendre sont bien visibles par le superviseur P5. L'onglet « Mémoire » de l'UI permet de compacter manuellement et d'inspecter les snapshots P6. Pour tester avec une archive sans contrôle licence : coller un chemin `.zip` ou son base64 dans la barre latérale, ou `python scripts/long_run.py "objectif" --zip "C:\\chemin\\archive.zip"`.
