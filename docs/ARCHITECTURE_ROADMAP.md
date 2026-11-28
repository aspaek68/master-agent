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

5. **Tests** (`tests/test_p0_architecture.py`) : 9 contrats sans LLM ni réseau couvrent le plan dynamique, le repli, les dépendances, le budget, les révisions, la détection d'artifacts, le rejet d'image noire et la planification d'une réparation visuelle.

## Écart restant avec Fable (après P0)

| Axe | Fable 5.2 | Master Agent après P0 |
|---|---|---|
| Orchestration | Lead auto-organise 1000+ sous-agents, rôles dynamiques | 10 agents, plan typé, exécution séquentielle, dépendances respectées |
| Long-horizon | Sessions de plusieurs heures/jours, checkpoints persistants | Budget 30 min par défaut, 2 révisions, pas encore de reprise au checkpoint |
| Mémoire partagée | Graphe de preuves, contexte 1M, preserved thinking | SQLite + VectorStore + RAG, pas encore de table `claims` vérifiée |
| Validation | Tests, revue, vérification formelle, verifiers dédiés | Reviewer LLM + **validation visuelle obligatoire** + tests unitaires |
| Observabilité | Traçage de chaque décision | Logs stdout + états structurés (`plan_source`, `visual_validation`, `budget_reason`) ; timeline UI à faire |
| Sécurité | Classifiers, audits sandbox-escape | HITL simple, `strict=True`, subprocess ; registre d'outils et sandbox renforcée à faire |

## P1 — à faire ensuite

1. **Checkpoints + reprise réelle** — `SqliteSaver` avec `config={"configurable":{"thread_id"}}` sur tous les runs ; `resume` reprend au dernier nœud avec les artifacts déjà produits. `src/project/state.py`, `src/project/runner.py`, `graph.py`.
2. **Graphe de preuves partagé** — table `claims` (`agent`, `claim`, `evidence_path`, `verified_by`, `status`) ; un agent n'avance qu'avec une preuve vérifiable. `src/memory/structured.py`, `graph.py`.
3. **Lead / helpers dynamiques** — un agent `lead` découpe l'objectif et lance des helpers avec contexte isolé. `src/agents/base.py`, `graph.py`.
4. **Observabilité** — événements JSONL (`agent_start`, `tool_call`, `validation`, `budget`) et timeline dans Streamlit. `src/observability/tracing.py`, `src/ui/app.py`.
5. **Boucle tool-calling commune** — `settings.max_agent_iterations` n'est jamais lu ; 6 boucles différentes ; synthèse forcée à la sortie au lieu de renvoyer le dernier `ToolMessage`. `src/agents/tool_loop.py`, `src/agents/*.py`.

## P2 — long terme

6. Parallélisme borné (2–3 agents max, limite GPU/CPU local).
7. Registre d'outils avec niveaux de risque, timeout, audit d'invocation, HITL avant `run_shell`/écriture hors workspace.
8. Sandbox Docker obligatoire pour le code généré, sans fallback local silencieux.
9. Routeur LLM local-first configurable avec circuit-breaker et cache de santé (le routeur actuel est cloud-first et sonde le réseau à chaque `get_llm`).

## Ce que je ne promets pas

- Égaler Fable en raisonnement brut : aucun modèle open-weight gratuit ne le fait en 2026 (meilleur open ~70/100 contre 93,2).
- 1000 agents sur la machine : objectif réaliste ≈ une dizaine d'agents bien coordonnés, avec reprise et validation.
- Remplacer la ROM fournie par des assets générés : l'utilisateur a demandé les vrais sprites de la ROM.

## Vérification du P0

```bash
python -m pytest -q tests/test_p0_architecture.py
python scripts/run_full_game_test.py
```

La seconde commande relance les agents, produit l'EXE et doit afficher `visual_validation.status = "ok"` dans le rapport.
