"""Orchestrateur LangGraph : reproduit l'orchestration de sous-agents de Fable 5.2.

P0 : plan typé et validé (plus d'override en dur), budget temps/tokens/révisions,
validation visuelle obligatoire avant de considérer un EXE comme livré.

P1 : checkpoints SQLite + reprise réelle, graphe de preuves partagé, lead/helpers
bornés, journal d'événements JSONL.

P3 : tableau noir SQL partagé (announce/assign/notes/subtasks/landed), self-claim
et sous-tâches dynamiques — les helpers ne dépendent plus du lead.

P4 : identité par helper, sandbox Docker dédié, classifier des appels d'outils et
monitor hors-ligne.

P5 : long-horizon — rappels de temps au lead, reprise après budget et sous-tâches
reprises quand un helper reste inactif.
"""
from __future__ import annotations

import operator
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.graph import END, StateGraph

from config.settings import settings
from src.agents.analyst import AnalystAgent
from src.agents.assets import AssetsAgent
from src.agents.blender import BlenderAgent
from src.agents.coder import CoderAgent
from src.agents.godot import GodotAgent
from src.agents.modifier import ModifierAgent
from src.agents.planner import PlannerAgent, normalize_plan
from src.agents.researcher import ResearcherAgent
from src.agents.reviewer import ReviewerAgent
from src.agents.vision import VisionAgent
from src.agents.writer import WriterAgent
from src.memory.structured import StructuredMemory
from src.observability.events import emit
from src.orchestrator.checkpoint import get_checkpointer
from src.orchestrator.reminders import apply_time_reminders
from src.safety import monitor
from src.safety.context import execution_context
from src.safety.sandbox import destroy_agent_sandboxes
from src.safety.tool_registry import set_approver
from src.tools.visual_validation_tool import validate_game_render
from src.tools.zip_ingest import ingest_zip, resolve_zip_input


class MasterState(TypedDict, total=False):
    query: str
    image_path: str
    zip_path: str            # P7 : ZIP collé/importé, ingéré sans contrôle licence
    zip_manifest: dict
    zip_input: str           # entrée exacte ayant produit le manifest (détecte un nouveau ZIP)
    memory: str
    plan: list[dict]
    plan_source: str
    plan_error: str
    current_task: str
    current_agent: str
    results: Annotated[list, operator.add]
    _executed: list
    _attempts: dict
    _task_status: dict
    final_answer: str
    review: str
    verdict: str
    score: int
    iterations: int          # tâches exécutées
    revisions: int           # boucles de révision (découplé de iterations)
    started_at: float
    max_wall_time: float
    max_tokens: int
    max_revisions: int
    tokens_used: int
    budget_exceeded: bool
    budget_reason: str
    visual_validation: dict
    artifacts: list[str]
    thread_id: str
    resume: bool
    claim_ids: list[int]
    blocked_agents: list[str]
    team_stopped: bool
    reminders_sent: list[int]   # P5 : index des rappels déjà publiés
    last_reminder_at: float


AGENTS = {
    "researcher": ResearcherAgent(),
    "coder": CoderAgent(),
    "godot": GodotAgent(),
    "blender": BlenderAgent(),
    "assets": AssetsAgent(),
    "analyst": AnalystAgent(),
    "vision": VisionAgent(),
    "modifier": ModifierAgent(),
    "writer": WriterAgent(),
    "reviewer": ReviewerAgent(),
}
planner = PlannerAgent()
memory = StructuredMemory()


def _hierarchical_memory():
    """Fabrique injectable (les tests remplacent cette fonction)."""
    from src.memory.hierarchy import HierarchicalMemory

    return HierarchicalMemory()


def _initial_state(
    query: str,
    memory_ctx: str = "",
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    max_revisions: int | None = None,
    image_path: str = "",
    thread_id: str = "default",
    resume: bool = False,
    zip_path: str = "",
) -> MasterState:
    return {
        "query": query,
        "image_path": image_path,
        "zip_path": zip_path,
        "zip_input": "",
        "thread_id": thread_id,
        "resume": resume,
        "memory": memory_ctx,
        "results": [],
        "started_at": time.time(),
        "max_wall_time": float(max_wall_time if max_wall_time is not None else settings.budget_max_wall_time),
        "max_tokens": int(max_tokens if max_tokens is not None else settings.budget_max_tokens),
        "max_revisions": int(max_revisions if max_revisions is not None else settings.budget_max_revisions),
        "tokens_used": 0,
        "revisions": 0,
        "budget_exceeded": False,
        "budget_reason": "",
        "_executed": [],
        "_attempts": {},
        "_task_status": {},
        "artifacts": [],
        "claim_ids": [],
        "blocked_agents": [],
        "team_stopped": False,
        "reminders_sent": [],
        "last_reminder_at": 0.0,
        "visual_validation": {},
    }


def _stringify(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)) or value is None:
        return "" if value is None else str(value)
    if isinstance(value, dict):
        return " ".join(_stringify(v) for k, v in value.items() if k != "messages")
    if isinstance(value, (list, tuple, set)):
        return " ".join(_stringify(v) for v in value)
    return str(value)


def _estimate_tokens(update: dict) -> int:
    """Estimation grossière (4 chars/token), utilisée seulement comme garde-fou local."""
    total = 0
    for key, value in (update or {}).items():
        if key in ("messages", "tokens_used", "started_at"):
            continue
        total += len(_stringify(value)) // 4 + 1
    return total


def _add_usage(state: MasterState, update: dict) -> dict:
    return {"tokens_used": int(state.get("tokens_used", 0)) + _estimate_tokens(update)}


def ingest_zip_input(state: MasterState) -> MasterState:
    """P7 : ingère le ZIP collé par l'utilisateur avant toute planification.

    Idempotent pour la même entrée : le manifest est persisté dans le checkpoint,
    donc une reprise n'extrait pas deux fois la même archive. En revanche, un
    nouveau ZIP collé sur le même thread est bien ré-ingéré. Aucune vérification
    de licence : l'ingestion est autorisée pour tester, seule la distribution
    reste stricte. Ne jamais faire échouer le graphe pour un ZIP invalide.
    """
    if not getattr(settings, "zip_ingest_enabled", True):
        return {}
    raw = str(state.get("zip_path", "") or "").strip()
    if not raw:
        return {}
    if state.get("zip_manifest") and state.get("zip_input") == raw:
        return {}
    try:
        manifest = ingest_zip(resolve_zip_input(raw))
    except Exception as exc:
        manifest = {"ok": False, "error": str(exc)[:500], "license_checked": False}
    emit("zip_input", thread_id=state.get("thread_id", "default"),
         ok=bool(manifest.get("ok")), files=int(manifest.get("entries") or 0),
         license_checked=False)
    return {"zip_manifest": manifest, "zip_input": raw}


def load_memory(state: MasterState) -> MasterState:
    txt = str(state.get("memory", "")).strip()
    facts = memory.search_facts()
    fact_txt = "\n".join(f"- {f['key']}: {f['value']}" for f in facts[:20])
    if fact_txt:
        txt = (txt + "\n" + fact_txt).strip()
    # Ajouter les recettes/outils mémorisés pertinents (inspiré d'ocagent)
    try:
        from src.memory.tool_memory import ToolMemory

        tm = ToolMemory()
        ctx = tm.context_for(state.get("query", ""), k=3)
        if ctx:
            txt = (txt + "\n" + ctx).strip()
    except Exception:
        pass
    # P1 : les preuves vérifiées par les agents précédents sont partagées.
    try:
        claims = memory.claims_context(state.get("thread_id", "default"))
        if claims:
            txt = (txt + "\n" + claims).strip()
    except Exception:
        pass
    # P3 : le tableau noir est injecté dans le contexte de tous les agents.
    try:
        board = memory.board_context(state.get("thread_id", "default"))
        if board:
            txt = (txt + "\n" + board).strip()
    except Exception:
        pass
    # P6 : mémoire hiérarchique — snapshots archivés + faits pertinents +
    # événements chauds, dans un budget borné. Ne jamais faire échouer le graphe.
    try:
        if getattr(settings, "hierarchical_memory", True):
            tiered = _hierarchical_memory().context(
                state.get("thread_id", "default"), state.get("query", "")
            )
            if tiered:
                txt = (txt + "\n" + tiered).strip()
    except Exception:
        pass
    # P7 : le ZIP ingéré est décrit aux agents (chemin, fichiers, avertissements).
    # Aucune décision licence ici : le manifest dit seulement "non distribuable".
    try:
        manifest = state.get("zip_manifest") or {}
        if manifest:
            if manifest.get("ok"):
                lines = [
                    f"- dossier: {manifest.get('dest', '')}",
                    f"- fichiers ({manifest.get('entries', 0)}): "
                    + ", ".join(str(f) for f in (manifest.get("files") or [])[:20]),
                ]
                lines += [f"- ⚠️ {w}" for w in (manifest.get("warnings") or [])]
                if manifest.get("notice"):
                    lines.append(f"- avis local: {manifest['notice']}")
                block = "ZIP COLLÉ (P7, licence non vérifiée à l'ingestion) :\n" + "\n".join(lines)
            else:
                block = "ZIP COLLÉ (P7) : ingestion échouée — " + str(manifest.get("error", ""))[:300]
            txt = (txt + "\n" + block).strip()
    except Exception:
        pass
    emit("memory_loaded", thread_id=state.get("thread_id", "default"), size=len(txt))
    return {"memory": txt}


def route_after_load(state: MasterState) -> str:
    """Reprise : si le checkpoint contient déjà un plan, on saute la replanification."""
    if state.get("resume") and state.get("plan"):
        emit("resume", thread_id=state.get("thread_id", "default"), tasks=len(state["plan"]))
        return "budget_guard"
    return "plan"


def plan(state: MasterState) -> MasterState:
    out = planner.run(state)
    # Le LLM propose, normalize_plan valide : aucun override en dur ici.
    plan_list = normalize_plan(out.get("plan"), state.get("query", ""))
    try:
        memory.log_task(state["query"], plan_list, "", "running")
    except Exception:
        pass
    if getattr(settings, "board_enabled", True) and state.get("thread_id"):
        try:
            memory.seed_board(state["thread_id"], plan_list)
        except Exception:
            pass
    update = {
        "plan": plan_list,
        "plan_source": out.get("plan_source", "llm"),
        "plan_error": out.get("plan_error", ""),
        "iterations": 0,
        "revisions": 0,
    }
    update.update(_add_usage(state, out))
    emit("plan", thread_id=state.get("thread_id", "default"), source=update["plan_source"],
         tasks=len(plan_list), error=update["plan_error"][:200])
    return update


def route_next(state: MasterState) -> str:
    """Prochain nœud : exécuter une tâche prête, ou valider si le plan est fini."""
    if _ready_tasks(state) or _fallback_task(state):
        return "execute"
    return "validate"


def _board_active(state: MasterState) -> bool:
    """Vrai quand le tableau noir pilote l'exécution pour ce run."""
    return bool(
        getattr(settings, "board_enabled", True)
        and state.get("thread_id")
        and state.get("plan")
    )


def route_after_budget(state: MasterState) -> str:
    if state.get("team_stopped"):
        return "synthesize"
    if state.get("budget_exceeded"):
        return "synthesize"
    # P3 : le tableau noir est la source de vérité : les helpers puisent dedans,
    # et on n'y retombe pas sur un plan P1 déjà échoué.
    if _board_active(state):
        try:
            memory.sync_plan_subtasks(state["thread_id"], state.get("plan", []) or [])
            open_count = len(memory.open_subtasks(state["thread_id"], n=2))
        except Exception:
            open_count = 0
        if open_count >= 2:
            return "lead"
        if open_count == 1:
            return "execute"
        status = str((state.get("visual_validation") or {}).get("status", ""))
        return "validate" if status not in ("ok", "failed", "skipped", "skipped_stale") else "synthesize"
    ready = _ready_tasks(state)
    if len(ready) >= 2:
        return "lead"
    decision = route_next(state)
    # Une validation déjà terminée ne doit jamais boucler : on passe à la synthèse.
    if decision == "validate" and state.get("visual_validation", {}).get("status") not in (None, "repair_scheduled"):
        return "synthesize"
    return decision


def route_after_validate(state: MasterState) -> str:
    """Après validation : exécuter la réparation planifiée, ou synthétiser."""
    status = state.get("visual_validation", {}).get("status")
    if state.get("budget_exceeded"):
        return "synthesize"
    if status == "repair_scheduled":
        return "execute"
    return "synthesize"


ROUTES = {"execute": "execute", "lead": "lead", "validate": "validate", "synthesize": "synthesize"}
VALIDATE_ROUTES = {"execute": "execute", "synthesize": "synthesize"}


def _ready_tasks(state: MasterState) -> list[dict]:
    """Tâches exécutables : dépendances satisfaites, hors tâches épuisées."""
    executed = set(state.get("_executed", []))
    attempts = state.get("_attempts", {})
    status = state.get("_task_status", {})
    ready = []
    for task in state.get("plan", []) or []:
        tid = task.get("id")
        if tid in executed or (status.get(tid) == "error" and attempts.get(tid, 0) >= 2):
            continue
        if all(d in executed for d in (task.get("depends_on") or [])):
            ready.append(task)
    return ready


def _fallback_task(state: MasterState) -> dict | None:
    """Dernier recours si les dépendances forment un cycle : tenter une tâche non épuisée."""
    executed = set(state.get("_executed", []))
    attempts = state.get("_attempts", {})
    status = state.get("_task_status", {})
    for task in state.get("plan", []) or []:
        tid = task.get("id")
        if tid in executed:
            continue
        if status.get(tid) == "error" and attempts.get(tid, 0) >= 2:
            continue
        return task
    return None


def _claim_board_tasks(state: MasterState, n: int) -> list[dict]:
    """Revendique jusqu'à n sous-tâches ouvertes (self-claim, sans lead)."""
    thread_id = str(state.get("thread_id") or "")
    if not getattr(settings, "board_enabled", True) or not thread_id:
        return []
    try:
        # P5 : "il n'y a pas à attendre" — une revendication trop ancienne est
        # rendue à la communauté avant que le lead ne distribue le travail.
        released = memory.reap_idle_subtasks(thread_id)
        if released:
            emit("idle_reassigned", thread_id=thread_id, released=released)
            memory.post_announcement(
                thread_id, "lead",
                f"{released} sous-tâche(s) reprise(s) : un helper inactif ne bloque pas l'équipe.",
            )
        memory.sync_plan_subtasks(thread_id, state.get("plan", []) or [])
        rows = memory.open_subtasks(thread_id, n=max(1, int(n) * 3))
    except Exception:
        return []
    claimed: list[dict] = []
    attempts = dict(state.get("_attempts", {}))
    cap = max(1, int(getattr(settings, "board_max_attempts", 3)))
    for row in rows:
        sid = int(row["id"])
        tried = int(attempts.get(f"sub-{sid}", attempts.get(sid, 0)) or 0)
        if tried >= cap:
            memory.fail_subtask(sid, f"tentatives épuisées ({tried}/{cap})")
            emit("subtask_exhausted", thread_id=thread_id, subtask_id=sid, attempts=tried)
            continue
        worker = f"h{sid}"
        try:
            won = memory.claim_subtask(sid, worker)
        except Exception:
            won = False
        if not won:
            continue
        agent_name = str(row.get("agent") or "writer")
        if agent_name not in AGENTS:
            agent_name = "writer"
        memory.assign_helper(thread_id, worker, f"sub-{sid}", "helper")
        claimed.append({
            "id": f"sub-{sid}",
            "task": str(row.get("detail") or row.get("title") or ""),
            "agent": agent_name,
            "depends_on": [],
            "expected_artifacts": list(row.get("expected_artifacts") or []),
            "_subtask_id": sid,
            "_worker": worker,
            "_source_task_id": row.get("source_task_id"),
        })
        if len(claimed) >= max(1, int(n)):
            break
    return claimed


def _run_bounded(fn, seconds: float, label: str):
    """Exécute un helper dans un thread daemon et le borne dans le temps.

    Python ne peut pas tuer un thread : en cas de dépassement on rend la main
    au graphe avec une erreur contrôlée, et l'appel LLM en cours finira par
    expirer tout seul grâce aux timeouts du routeur (P8).
    """
    box: dict = {}

    def target():
        try:
            box["out"] = fn()
        except BaseException as exc:  # réémis tel quel dans le thread appelant
            box["exc"] = exc

    th = threading.Thread(target=target, name=f"helper-{label}", daemon=True)
    th.start()
    th.join(max(0.1, seconds))
    if th.is_alive():
        emit("helper_timeout", thread_id=label, reason="watchdog", seconds=round(seconds, 1))
        raise TimeoutError(f"helper {label} a dépassé {seconds:.0f}s")
    if "exc" in box:
        raise box["exc"]
    return box.get("out", {})


def _execute_one(state: MasterState, target: dict) -> MasterState:
    """Exécute une tâche avec un contexte isolé et enregistre sa preuve."""
    tid = target.get("id")
    attempts = dict(state.get("_attempts", {}))
    task_status = dict(state.get("_task_status", {}))
    attempts[tid] = attempts.get(tid, 0) + 1
    agent_name = target.get("agent", "writer")
    if agent_name not in AGENTS:
        agent_name = "writer"
    agent = AGENTS[agent_name]
    worker = str(target.get("_worker") or agent_name)
    sub_state = dict(state)
    sub_state["current_task"] = target.get("task", "")
    sub_state["current_agent"] = agent_name
    thread_id = str(state.get("thread_id") or "default")
    emit("helper_start", thread_id=thread_id, task_id=tid, agent=agent_name, worker=worker)
    t0 = time.time()
    failed = False
    blocked = False
    block_reason = ""
    # P8 : borne le helper sur le temps restant du run, pas seulement sur sa
    # propre limite. Un appel LLM bloqué ne doit plus figer le graphe.
    max_helper = max(1.0, float(getattr(settings, "helper_max_seconds", 180) or 180))
    remaining = float(state.get("max_wall_time", settings.budget_max_wall_time)) - (
        time.time() - float(state.get("started_at") or t0)
    )
    budget = min(max_helper, max(10.0, remaining - 20.0)) if remaining > 30 else max_helper
    # P4 : l'identité est taguée hors du sandbox, comme dans le harness Fable.
    with execution_context(agent=agent_name, thread_id=thread_id, worker=worker):
        try:
            out = _run_bounded(lambda: agent.run(sub_state), budget, worker)
        except monitor.ToolBlocked as exc:
            blocked = True
            block_reason = str(exc)
            out = {"results": [f"[{agent_name}] BLOQUÉ par le monitor: {exc}"]}
        except Exception as exc:
            failed = True
            out = {"results": [f"[{agent_name}] ERREUR: {exc}"]}
    if blocked:
        task_status[tid] = "blocked"
    elif failed:
        task_status[tid] = "error"
    else:
        task_status[tid] = "ok"
    source = target.get("_source_task_id")
    if source is not None:
        task_status[int(source)] = task_status[tid]
    # Les artifacts attendus par la tâche sont la source de vérité : pas besoin
    # de deviner un chemin d'EXE dans un texte de log.
    artifacts = list(state.get("artifacts", []))
    new_artifacts = []
    for path in target.get("expected_artifacts", []) or []:
        try:
            if Path(path).exists() and path not in artifacts:
                artifacts.append(path)
                new_artifacts.append(path)
        except (OSError, TypeError):
            continue
    summary = str((out.get("results") or [""])[0])[:1000]
    claim_ids = list(state.get("claim_ids", []))
    try:
        claim_task_id = int(source) if source is not None else (
            int(tid) if str(tid).isdigit() else 0
        )
        claim_ids.append(memory.add_claim(
            thread_id, claim_task_id, agent_name, summary, ", ".join(new_artifacts),
            status="verified" if new_artifacts else "unverified",
        ))
    except Exception:
        pass
    # P3 : le résultat retourne au tableau noir, et la sous-tâche est libérée
    # pour un autre helper en cas d'échec (un blocage retire le helper).
    sid = target.get("_subtask_id")
    if sid is not None:
        try:
            if blocked:
                memory.fail_subtask(int(sid), block_reason)
            else:
                status = memory.complete_subtask(
                    int(sid), worker, summary=summary,
                    artifact=new_artifacts[0] if new_artifacts else "",
                    ok=not failed,
                )
                if status == "done":
                    memory.post_note(thread_id, worker, f"[#{sid}] {summary[:500]}")
        except Exception:
            pass
    executed = list(state.get("_executed", []))
    if not failed and not blocked:
        done_id = int(source) if source is not None else tid
        if done_id not in executed:
            executed.append(done_id)
    update = {
        "_attempts": attempts,
        "_task_status": task_status,
        "iterations": 1,
        "current_agent": agent_name,
        "current_task": target.get("task", ""),
        "artifacts": artifacts,
        "claim_ids": claim_ids,
        "_executed": executed,
    }
    if blocked:
        update["blocked_agents"] = list(state.get("blocked_agents", [])) + [worker]
    if "results" in out:
        update["results"] = out["results"]
    if "final_answer" in out:
        update["final_answer"] = out["final_answer"]
    update.update(_add_usage(state, out))
    emit("helper_done", thread_id=thread_id, task_id=tid, agent=agent_name, worker=worker,
         ok=not failed and not blocked, blocked=blocked, artifacts=len(new_artifacts),
         seconds=round(time.time() - t0, 2))
    return update


def execute_task(state: MasterState) -> MasterState:
    claimed = _claim_board_tasks(state, 1)
    if claimed:
        return _execute_one(state, claimed[0])
    if _board_active(state):
        return {}
    target = _ready_tasks(state)[:1]
    target = target[0] if target else _fallback_task(state)
    if target is None:
        return {}
    return _execute_one(state, target)


def _run_helpers(state: MasterState, ready: list[dict], source: str) -> MasterState:
    """Exécute les helpers en parallèle borné et fusionne leurs mises à jour."""
    with ThreadPoolExecutor(max_workers=len(ready)) as pool:
        updates = list(pool.map(lambda t: _execute_one(state, t), ready))
    base_tokens = int(state.get("tokens_used", 0))
    merged_executed = list(state.get("_executed", []))
    merged_attempts = dict(state.get("_attempts", {}))
    merged_status = dict(state.get("_task_status", {}))
    merged_artifacts = list(state.get("artifacts", []))
    merged_claims = list(state.get("claim_ids", []))
    blocked = list(state.get("blocked_agents", []))
    results: list = []
    tokens_delta = 0
    for upd in updates:
        for tid in upd.get("_executed", []):
            if tid not in merged_executed:
                merged_executed.append(tid)
        merged_attempts.update(upd.get("_attempts", {}))
        merged_status.update(upd.get("_task_status", {}))
        for path in upd.get("artifacts", []):
            if path not in merged_artifacts:
                merged_artifacts.append(path)
        merged_claims += upd.get("claim_ids", [])
        blocked += list(upd.get("blocked_agents", []))
        results += list(upd.get("results", []))
        tokens_delta += int(upd.get("tokens_used", base_tokens)) - base_tokens
    merged: dict = {
        "_executed": merged_executed,
        "_attempts": merged_attempts,
        "_task_status": merged_status,
        "artifacts": merged_artifacts,
        "claim_ids": merged_claims,
        "results": results,
        "iterations": int(state.get("iterations", 0)) + len(updates),
        "tokens_used": base_tokens + tokens_delta,
        "current_agent": "lead",
        "current_task": f"{len(ready)} helpers {source}",
        "blocked_agents": blocked,
        "reminders_sent": list(state.get("reminders_sent", [])),
        "last_reminder_at": float(state.get("last_reminder_at", 0) or 0),
    }
    if blocked and str(getattr(settings, "monitor_block_on", "helper")) == "team":
        merged["team_stopped"] = True
        emit("team_stop", thread_id=state.get("thread_id", "default"), blocked=blocked)
    for upd in updates:
        if upd.get("final_answer") and not merged.get("final_answer"):
            merged["final_answer"] = upd["final_answer"]
    return merged


def lead_batch(state: MasterState) -> MasterState:
    """Lead : les helpers revendiquent eux-mêmes, ou ancien mode P1 en repli."""
    thread_id = state.get("thread_id", "default")
    if getattr(settings, "board_enabled", True) and thread_id:
        limit = max(2, int(getattr(settings, "max_board_helpers", 2)))
        claimed = _claim_board_tasks(state, limit)
        if claimed:
            if len(claimed) < 2:
                return _execute_one(state, claimed[0])
            emit("lead_self_organized", thread_id=thread_id,
                 tasks=[t["id"] for t in claimed], workers=len(claimed))
            return _run_helpers(state, claimed, "auto-revendiqués")
        if _board_active(state):
            return execute_task(state)
    limit = max(2, int(settings.max_parallel_helpers))
    ready = _ready_tasks(state)[:limit]
    if len(ready) < 2:
        return execute_task(state)
    emit("lead_batch", thread_id=thread_id,
         tasks=[t.get("id") for t in ready], workers=len(ready))
    return _run_helpers(state, ready, "indépendants")


def budget_guard(state: MasterState) -> MasterState:
    started = float(state.get("started_at") or time.time())
    elapsed = time.time() - started
    max_wall = float(state.get("max_wall_time", settings.budget_max_wall_time))
    tokens = int(state.get("tokens_used", 0))
    max_tokens = int(state.get("max_tokens", settings.budget_max_tokens))
    reason = ""
    if elapsed >= max_wall:
        reason = f"temps écoulé {elapsed:.1f}s >= {max_wall:.1f}s"
    elif tokens >= max_tokens:
        reason = f"tokens estimés {tokens} >= {max_tokens}"
    # P5 : le lead reçoit des rappels de temps avant l'épuisement (Fable : 19).
    reminder_update = apply_time_reminders(state, memory)
    if reason:
        out = {
            "budget_exceeded": True,
            "budget_reason": reason,
            "verdict": "budget",
            "final_answer": f"BUDGET_EXHAUSTED: {reason}",
        }
        out.update(reminder_update)
        return out
    out = {"budget_exceeded": False, "budget_reason": ""}
    out.update(reminder_update)
    return out


def _find_artifact_paths(state: MasterState) -> tuple[str, str]:
    # Priorité aux chemins déclarés et réellement produits par les tâches.
    declared = [str(p).strip("'\"") for p in (state.get("artifacts") or [])]
    exe = next((p for p in declared if p.lower().endswith(".exe") and Path(p).exists()), "")
    project = next(
        (p for p in declared if p != exe and Path(p).is_dir()),
        "",
    )
    blob = " ".join([str(state.get("query", ""))] + [str(r) for r in state.get("results", [])])
    m = re.search(r"([A-Za-z]:\\(?:[^\\\n]+\\)*[^\\\n]+\.exe)", blob, re.IGNORECASE) if not exe else None
    if m:
        exe = m.group(1).strip("'\"")
    if not project:
        m = re.search(r"project_dir[=:]\s*['\"]?([A-Za-z]:\\(?:[^'\"\s,)]+))", blob, re.IGNORECASE)
        project = m.group(1).strip("'\"") if m else ""
    if not exe:
        m = re.search(r"(?:exe_path|EXE exporté)\s*[:=]?\s*['\"]?([A-Za-z]:\\(?:[^'\"\s,)]+))", blob, re.IGNORECASE)
        exe = m.group(1).strip("'\"") if m else ""
    if not project and exe:
        # Le projet porte généralement le même nom que l'EXE, sans l'extension,
        # mais peut aussi être cité séparément dans les logs de l'agent.
        candidates = [re.sub(r"\.exe$", "", exe, flags=re.IGNORECASE)]
        candidates += re.findall(r"[A-Za-z]:\\(?:[^'\"\s,)]+)", blob)
        for cand in sorted({c.rstrip("\\") for c in candidates}, key=len, reverse=True):
            if cand.lower() == exe.lower():
                continue
            try:
                if cand.lower() in exe.lower() and Path(cand).is_dir():
                    project = cand
                    break
            except OSError:
                continue
    return exe, project


def validate(state: MasterState) -> MasterState:
    """Validation visuelle obligatoire dès qu'un EXE a été produit."""
    previous = state.get("visual_validation") or {}
    if previous.get("status") in ("ok", "failed", "skipped", "skipped_stale"):
        return {}  # déjà validé : évite toute boucle sur ce nœud
    exe, project = _find_artifact_paths(state)
    if not exe or not Path(exe).exists():
        return {"visual_validation": {
            "status": "skipped",
            "reason": f"aucun EXE détecté (candidat={exe or 'aucun'}, artifacts={len(state.get('artifacts') or [])})",
        }}
    started = float(state.get("started_at") or 0)
    if started and Path(exe).stat().st_mtime < started - 5:
        return {
            "visual_validation": {"status": "skipped_stale", "reason": "EXE antérieur au run"},
            "verdict": "revise",
        }
    project_path = Path(project) if project else Path(exe).parent
    shot = project_path / "validation" / "game_window.png"
    result = validate_game_render(
        exe_path=exe,
        output_path=str(shot),
        reference_dir=str(project_path / "textures"),
        query=str(state.get("query", "")),
        wait_seconds=7,
    )
    reasons = str(result.get("vision", {}).get("reasons", ""))[:800]
    verifier_warnings = result.get("warnings", []) or []
    if verifier_warnings:
        reasons = (reasons + " | " + " ; ".join(str(w) for w in verifier_warnings))[:800]
    # Le juge visuel transforme les preuves d'artifacts en preuves vérifiées
    # (elles sont ensuite réinjectées dans le contexte des agents suivants).
    try:
        memory.verify_claims(
            state.get("thread_id", "default"), "visual_validation",
            "verified" if result["passed"] else "challenged",
        )
    except Exception:
        pass
    update = {"visual_validation": {"status": "ok" if result["passed"] else "failed", **result}}
    if not result["passed"]:
        max_rev = int(state.get("max_revisions", settings.budget_max_revisions))
        revisions = int(state.get("revisions", 0))
        if revisions < max_rev:
            plan_list = list(state.get("plan", []))
            new_id = max([t.get("id", 0) for t in plan_list] or [0]) + 1
            repair = {
                "id": new_id,
                "task": (
                    "Corriger le rendu visuel signalé par la validation : " + reasons + ". "
                    "Vérifier que build_snes_25d_game utilise les vrais sprites SNES de "
                    f"{project_path} et réexporter {exe}."
                ),
                "agent": "godot",
                "depends_on": [],
                "expected_artifacts": [exe],
            }
            update["plan"] = plan_list + [repair]
            update["revisions"] = revisions + 1
            update["visual_validation"]["status"] = "repair_scheduled"
        else:
            update["verdict"] = "revise"
            update["review"] = "Validation visuelle échouée: " + reasons
    update.update(_add_usage(state, update))
    return update


def _safe_writer(state: MasterState, reason: str) -> dict:
    """Rédaction tolérante : une erreur LLM (ITPM, quota, réseau) ne casse pas le run."""
    try:
        return AGENTS["writer"].run(state)
    except Exception as exc:
        emit("writer_fallback", thread_id=state.get("thread_id", "default"),
             reason=reason, error=str(exc)[:300])
        ctx = "\n\n".join(str(r) for r in (state.get("results") or []))[-4000:]
        final = ("_(synthèse locale : le rédacteur LLM est indisponible — "
                 + str(exc)[:160] + ")_\n\n" + ctx).strip()
        return {"final_answer": final, "results": [f"[writer] {final}"]}


def synthesize(state: MasterState) -> MasterState:
    if not state.get("final_answer"):
        out = _safe_writer(state, "synthesize")
        final = out.get("final_answer", "")
        vv = state.get("visual_validation", {})
        if vv.get("status") == "failed":
            final += "\n\n⚠️ Validation visuelle échouée : voir visual_validation."
        elif vv.get("warnings"):
            final += "\n\n⚠️ Validation visuelle déterministe réussie, mais juge vision indisponible : " + \
                "; ".join(str(w) for w in vv["warnings"])[:300] + "."
        update = {"final_answer": final, "results": out.get("results", [])}
        update.update(_add_usage(state, out))
        return update
    return {}


def review(state: MasterState) -> MasterState:
    out = AGENTS["reviewer"].run(state)
    update = {
        "review": out.get("review", ""),
        "verdict": out.get("verdict", "ok"),
        "score": int(out.get("score", 5)),
    }
    if state.get("budget_exceeded"):
        update["verdict"] = "end"
    update.update(_add_usage(state, out))
    return update


def should_revise(state: MasterState) -> str:
    if state.get("budget_exceeded"):
        return "end"
    if state.get("verdict") == "revise" and int(state.get("revisions", 0)) < int(state.get("max_revisions", 2)):
        return "revise"
    return "end"


def revise(state: MasterState) -> MasterState:
    sug = state.get("review", "")
    task = state["query"] + f"\n\n[REVISION DEMANDÉE]\n{sug}"
    st = dict(state)
    st["current_task"] = task
    out = _safe_writer(st, "revise")
    update = {
        "final_answer": out.get("final_answer", state.get("final_answer", "")),
        "revisions": int(state.get("revisions", 0)) + 1,
    }
    update.update(_add_usage(state, out))
    return update


def _traced(name: str, fn):
    """Trace chaque nœud dans le journal JSONL, sans changer son résultat."""

    def wrapped(state):
        emit("node_start", node=name, thread_id=state.get("thread_id", "default"))
        try:
            out = fn(state)
            emit("node_done", node=name, thread_id=state.get("thread_id", "default"),
                 keys=sorted(out.keys()) if isinstance(out, dict) else [])
            return out
        except Exception as exc:
            emit("node_error", node=name, thread_id=state.get("thread_id", "default"),
                 error=str(exc)[:300])
            raise

    return wrapped


def build_graph(interrupt_before: list[str] | None = None, checkpointer=None):
    g = StateGraph(MasterState)
    nodes = {
        "ingest_zip": ingest_zip_input,
        "load_memory": load_memory,
        "plan": plan,
        "budget_guard": budget_guard,
        "execute": execute_task,
        "lead": lead_batch,
        "validate": validate,
        "synthesize": synthesize,
        "review": review,
        "revise": revise,
    }
    for name, fn in nodes.items():
        g.add_node(name, _traced(name, fn))

    g.set_entry_point("ingest_zip")
    g.add_edge("ingest_zip", "load_memory")
    g.add_conditional_edges(
        "load_memory", route_after_load, {"plan": "plan", "budget_guard": "budget_guard"}
    )
    g.add_edge("plan", "budget_guard")
    g.add_conditional_edges("budget_guard", route_after_budget, ROUTES)
    g.add_edge("execute", "budget_guard")
    g.add_edge("lead", "budget_guard")
    g.add_conditional_edges("validate", route_after_validate, VALIDATE_ROUTES)
    g.add_edge("synthesize", "review")
    g.add_conditional_edges("review", should_revise, {"revise": "revise", "end": END})
    g.add_edge("revise", "budget_guard")
    kwargs = {}
    if interrupt_before:
        kwargs["interrupt_before"] = interrupt_before
    if checkpointer is not None:
        kwargs["checkpointer"] = checkpointer
    return g.compile(**kwargs)


def _conversation_context(thread_id: str) -> tuple[str, object]:
    try:
        mem = StructuredMemory()
        history = mem.get_conversation(thread_id, n=10)
        ctx = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history)
        return ctx, mem
    except Exception:
        return "", None


def _save_conversation(mem, thread_id: str, query: str, answer: str) -> None:
    try:
        if mem is None:
            mem = StructuredMemory()
        mem.add_message(thread_id, "user", query)
        mem.add_message(thread_id, "assistant", str(answer)[:2000])
    except Exception:
        pass


def _cleanup_sandboxes(thread_id: str) -> None:
    """Détruit les conteneurs P4 du thread ; sans effet s'il n'y en a pas."""
    if not getattr(settings, "agent_sandbox_enabled", True):
        return
    try:
        removed = destroy_agent_sandboxes(thread_id)
        if removed:
            emit("sandboxes_destroyed", thread_id=thread_id, count=removed)
    except Exception:
        pass


def _run_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def _pending_checkpoint(app, config: dict) -> bool:
    """Vrai si le checkpoint a encore des nœuds à exécuter (P1 reprise)."""
    try:
        return bool(getattr(app.get_state(config), "next", None))
    except Exception:
        return False


def graph_checkpoint_info(thread_id: str) -> dict:
    """État public du checkpoint pour le runner projet / l'UI."""
    try:
        app = build_graph(checkpointer=get_checkpointer())
        snapshot = app.get_state(_run_config(thread_id))
        config = getattr(snapshot, "config", {}) or {}
        return {
            "pending": bool(getattr(snapshot, "next", None)),
            "node": ", ".join(getattr(snapshot, "next", ()) or ()) or "terminal",
            "checkpoint_id": str(config.get("configurable", {}).get("checkpoint_id", "")),
        }
    except Exception:
        return {"pending": False, "node": "inconnu", "checkpoint_id": ""}


def _resume_overrides(max_wall_time, max_tokens, max_revisions, zip_path: str = "") -> dict:
    """Reprend un run sans consommer le budget de la session précédente."""
    # Chaque passe d'une session long-horizon a son propre cycle de rappels.
    out = {"resume": True, "started_at": time.time(), "budget_exceeded": False,
           "reminders_sent": [], "last_reminder_at": 0.0}
    # Un ZIP collé lors de la reprise est ingéré au prochain passage du nœud P7.
    if zip_path:
        out["zip_path"] = zip_path
        out["zip_manifest"] = {}
        out["zip_input"] = ""
    if max_wall_time is not None:
        out["max_wall_time"] = float(max_wall_time)
    if max_tokens is not None:
        out["max_tokens"] = int(max_tokens)
    if max_revisions is not None:
        out["max_revisions"] = int(max_revisions)
    return out


def run_master(
    query: str,
    enable_tracing: bool = False,
    thread_id: str = "default",
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    max_revisions: int | None = None,
    image_path: str = "",
    resume: bool = False,
    zip_path: str = "",
) -> dict:
    if enable_tracing:
        try:
            from src.observability.tracing import setup_tracing

            setup_tracing()
        except Exception:
            pass
    emit("run_start", thread_id=thread_id, resume=bool(resume), query=str(query)[:200])
    ctx, mem = _conversation_context(thread_id)
    app = build_graph(checkpointer=get_checkpointer())
    config = _run_config(thread_id)
    if resume and _pending_checkpoint(app, config):
        try:
            app.update_state(config, _resume_overrides(max_wall_time, max_tokens, max_revisions,
                                                               zip_path=zip_path))
        except Exception:
            pass
        emit("checkpoint_resumed", thread_id=thread_id)
        state = app.invoke(None, config=config)
    else:
        state = app.invoke(
            _initial_state(query, ctx, max_wall_time, max_tokens, max_revisions, image_path,
                           thread_id=thread_id, resume=resume, zip_path=zip_path),
            config=config,
        )
    emit("run_end", thread_id=thread_id, final=str(state.get("final_answer", ""))[:200])
    _cleanup_sandboxes(thread_id)
    _save_conversation(mem, thread_id, query, state.get("final_answer", ""))
    return state


def run_master_hitl(
    query,
    approve_fn=None,
    thread_id='default',
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    max_revisions: int | None = None,
    image_path: str = "",
    resume: bool = False,
    tool_approver=None,
    zip_path: str = "",
):
    """HITL sur checkpointer SQLite : approbation des outils risqués + du nœud `review`."""
    emit("run_start", thread_id=thread_id, resume=bool(resume), hitl=True, query=str(query)[:200])
    if tool_approver is None:
        def tool_approver(name, args):
            if approve_fn is None:
                return True
            return bool(approve_fn({"phase": "tool", "tool": name, "args": dict(args or {}),
                                    "query": str(query)[:200]}))

    set_approver(tool_approver)
    try:
        return _run_master_hitl_body(
            query=query, approve_fn=approve_fn, thread_id=thread_id,
            max_wall_time=max_wall_time, max_tokens=max_tokens, max_revisions=max_revisions,
            image_path=image_path, resume=resume, zip_path=zip_path,
        )
    finally:
        set_approver(None)


def _run_master_hitl_body(query, approve_fn, thread_id, max_wall_time, max_tokens,
                          max_revisions, image_path, resume, zip_path=""):
    app = build_graph(interrupt_before=['review'], checkpointer=get_checkpointer())
    config = _run_config(thread_id)
    ctx, mem = _conversation_context(thread_id)
    if resume and _pending_checkpoint(app, config):
        try:
            app.update_state(config, _resume_overrides(max_wall_time, max_tokens, max_revisions,
                                                               zip_path=zip_path))
        except Exception:
            pass
        emit("checkpoint_resumed", thread_id=thread_id, hitl=True)
        state = app.invoke(None, config=config)
    else:
        state = app.invoke(
            _initial_state(query, ctx, max_wall_time, max_tokens, max_revisions, image_path,
                           thread_id=thread_id, resume=resume, zip_path=zip_path),
            config=config,
        )
    if approve_fn is None:
        approve_fn = lambda s: True
    if approve_fn(state):
        state = app.invoke(None, config=config)
    else:
        state['verdict'] = 'rejected'
    emit("run_end", thread_id=thread_id, hitl=True, verdict=state.get("verdict", ""))
    _cleanup_sandboxes(thread_id)
    _save_conversation(mem, thread_id, query, state.get('final_answer', ''))
    return state


def run_master_stream(
    query: str,
    thread_id: str = "default",
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    max_revisions: int | None = None,
    image_path: str = "",
    resume: bool = False,
    zip_path: str = "",
):
    """Version streaming : yield (node, update) à chaque étape."""
    emit("run_start", thread_id=thread_id, resume=bool(resume), stream=True, query=str(query)[:200])
    ctx, mem = _conversation_context(thread_id)
    app = build_graph(checkpointer=get_checkpointer())
    config = _run_config(thread_id)
    if resume and _pending_checkpoint(app, config):
        try:
            app.update_state(config, _resume_overrides(max_wall_time, max_tokens, max_revisions,
                                                               zip_path=zip_path))
        except Exception:
            pass
        emit("checkpoint_resumed", thread_id=thread_id, stream=True)
        source = None
    else:
        source = _initial_state(query, ctx, max_wall_time, max_tokens, max_revisions, image_path,
                                thread_id=thread_id, resume=resume, zip_path=zip_path)
    final_state = dict(source or {})
    for event in app.stream(source, stream_mode="updates", config=config):
        for node, update in event.items():
            if isinstance(update, dict):
                if "results" in update:
                    final_state.setdefault("results", []).extend(update["results"])
                final_state.update({k: v for k, v in update.items() if k != "results"})
            yield (node, update)
    try:
        snapshot = app.get_state(config)
        if isinstance(snapshot.values, dict):
            final_state.update(snapshot.values)
    except Exception:
        pass
    emit("run_end", thread_id=thread_id, stream=True,
         final=str(final_state.get("final_answer", ""))[:200])
    _save_conversation(mem, thread_id, query, final_state.get("final_answer", ""))
    _cleanup_sandboxes(thread_id)
    yield ("done", final_state)
