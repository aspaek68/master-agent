"""Orchestrateur LangGraph : reproduit l'orchestration de sous-agents de Fable 5.2.

P0 : plan typé et validé (plus d'override en dur), budget temps/tokens/révisions,
validation visuelle obligatoire avant de considérer un EXE comme livré.
"""
from __future__ import annotations

import operator
import re
import time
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
from src.tools.visual_validation_tool import validate_game_render


class MasterState(TypedDict, total=False):
    query: str
    image_path: str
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


def _initial_state(
    query: str,
    memory_ctx: str = "",
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    max_revisions: int | None = None,
    image_path: str = "",
) -> MasterState:
    return {
        "query": query,
        "image_path": image_path,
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
    return {"memory": txt}


def plan(state: MasterState) -> MasterState:
    out = planner.run(state)
    # Le LLM propose, normalize_plan valide : aucun override en dur ici.
    plan_list = normalize_plan(out.get("plan"), state.get("query", ""))
    try:
        memory.log_task(state["query"], plan_list, "", "running")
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
    return update


def route_next(state: MasterState) -> str:
    plan_list = state.get("plan", [])
    executed = set(state.get("_executed", []))
    attempts = state.get("_attempts", {})
    status = state.get("_task_status", {})
    first_unexecuted = None
    for task in plan_list:
        tid = task.get("id")
        if tid in executed or status.get(tid) == "error" and attempts.get(tid, 0) >= 2:
            continue
        if first_unexecuted is None:
            first_unexecuted = tid
        deps = task.get("depends_on", []) or []
        if all(d in executed for d in deps):
            return "execute"
    # Dépendance circulaire ou tâche en échec : on tente quand même une fois.
    if first_unexecuted is not None:
        return "execute"
    return "validate"


def route_after_budget(state: MasterState) -> str:
    if state.get("budget_exceeded"):
        return "synthesize"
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


ROUTES = {"execute": "execute", "validate": "validate", "synthesize": "synthesize"}
VALIDATE_ROUTES = {"execute": "execute", "synthesize": "synthesize"}


def execute_task(state: MasterState) -> MasterState:
    plan_list = state.get("plan", [])
    executed = list(state.get("_executed", []))
    attempts = dict(state.get("_attempts", {}))
    task_status = dict(state.get("_task_status", {}))
    target = None
    for task in plan_list:
        tid = task.get("id")
        if tid in executed or (task_status.get(tid) == "error" and attempts.get(tid, 0) >= 2):
            continue
        target = task
        break
    if target is None:
        return {}
    tid = target.get("id")
    attempts[tid] = attempts.get(tid, 0) + 1
    agent_name = target.get("agent", "writer")
    agent = AGENTS.get(agent_name, AGENTS["writer"])
    sub_state = dict(state)
    sub_state["current_task"] = target.get("task", "")
    sub_state["current_agent"] = agent_name
    failed = False
    try:
        out = agent.run(sub_state)
    except Exception as exc:
        failed = True
        out = {"results": [f"[{agent_name}] ERREUR: {exc}"]}
    if failed:
        task_status[tid] = "error"
    else:
        task_status[tid] = "ok"
        if tid not in executed:
            executed.append(tid)
    # Les artifacts attendus par la tâche sont la source de vérité : pas besoin
    # de deviner un chemin d'EXE dans un texte de log.
    artifacts = list(state.get("artifacts", []))
    for path in target.get("expected_artifacts", []) or []:
        try:
            if Path(path).exists() and path not in artifacts:
                artifacts.append(path)
        except (OSError, TypeError):
            continue
    update = {
        "_executed": executed,
        "_attempts": attempts,
        "_task_status": task_status,
        "iterations": state.get("iterations", 0) + 1,
        "current_agent": agent_name,
        "current_task": target.get("task", ""),
        "artifacts": artifacts,
    }
    if "results" in out:
        update["results"] = out["results"]
    if "final_answer" in out:
        update["final_answer"] = out["final_answer"]
    update.update(_add_usage(state, out))
    return update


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
    if reason:
        return {
            "budget_exceeded": True,
            "budget_reason": reason,
            "verdict": "budget",
            "final_answer": f"BUDGET_EXHAUSTED: {reason}",
        }
    return {"budget_exceeded": False, "budget_reason": ""}


def _find_artifact_paths(state: MasterState) -> tuple[str, str]:
    # Priorité aux chemins déclarés et réellement produits par les tâches.
    declared = [str(p).strip("'\"") for p in (state.get("artifacts") or [])]
    exe = next((p for p in declared if p.lower().endswith(".exe") and Path(p).exists()), "")
    project = next(
        (p for p in declared if p != exe and Path(p).is_dir()),
        "",
    )
    blob = " ".join([str(state.get("query", ""))] + [str(r) for r in state.get("results", [])])
    m = re.search(r"([A-Za-z]:\\(?:[^\\\n]+\\)*[^\\\n]+\.exe)", blob, re.I) if not exe else None
    if m:
        exe = m.group(1).strip("'\"")
    if not project:
        m = re.search(r"project_dir[=:]\s*['\"]?([A-Za-z]:\\(?:[^'\"\s,)]+))", blob, re.I)
        project = m.group(1).strip("'\"") if m else ""
    if not exe:
        m = re.search(r"(?:exe_path|EXE exporté)\s*[:=]?\s*['\"]?([A-Za-z]:\\(?:[^'\"\s,)]+))", blob, re.I)
        exe = m.group(1).strip("'\"") if m else ""
    if not project and exe:
        # Le projet porte généralement le même nom que l'EXE, sans l'extension,
        # mais peut aussi être cité séparément dans les logs de l'agent.
        candidates = [re.sub(r"\.exe$", "", exe, flags=re.I)]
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


def synthesize(state: MasterState) -> MasterState:
    if not state.get("final_answer"):
        out = AGENTS["writer"].run(state)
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
    out = AGENTS["writer"].run(st)
    update = {
        "final_answer": out.get("final_answer", state.get("final_answer", "")),
        "revisions": int(state.get("revisions", 0)) + 1,
    }
    update.update(_add_usage(state, out))
    return update


def build_graph(interrupt_before: list[str] | None = None, checkpointer=None):
    g = StateGraph(MasterState)
    g.add_node("load_memory", load_memory)
    g.add_node("plan", plan)
    g.add_node("budget_guard", budget_guard)
    g.add_node("execute", execute_task)
    g.add_node("validate", validate)
    g.add_node("synthesize", synthesize)
    g.add_node("review", review)
    g.add_node("revise", revise)

    g.set_entry_point("load_memory")
    g.add_edge("load_memory", "plan")
    g.add_edge("plan", "budget_guard")
    g.add_conditional_edges("budget_guard", route_after_budget, ROUTES)
    g.add_edge("execute", "budget_guard")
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


def run_master(
    query: str,
    enable_tracing: bool = False,
    thread_id: str = "default",
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    max_revisions: int | None = None,
    image_path: str = "",
) -> dict:
    if enable_tracing:
        try:
            from src.observability.tracing import setup_tracing

            setup_tracing()
        except Exception:
            pass
    ctx, mem = _conversation_context(thread_id)
    app = build_graph()
    state = app.invoke(
        _initial_state(query, ctx, max_wall_time, max_tokens, max_revisions, image_path),
        config={"configurable": {"thread_id": thread_id}},
    )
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
):
    from langgraph.checkpoint.memory import MemorySaver

    cp = MemorySaver()
    app = build_graph(interrupt_before=['review'], checkpointer=cp)
    config = {'configurable': {'thread_id': thread_id}}
    ctx, mem = _conversation_context(thread_id)
    state = app.invoke(
        _initial_state(query, ctx, max_wall_time, max_tokens, max_revisions, image_path),
        config=config,
    )
    if approve_fn is None:
        approve_fn = lambda s: True
    if approve_fn(state):
        state = app.invoke(None, config=config)
    else:
        state['verdict'] = 'rejected'
    _save_conversation(mem, thread_id, query, state.get('final_answer', ''))
    return state


def run_master_stream(
    query: str,
    thread_id: str = "default",
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    max_revisions: int | None = None,
    image_path: str = "",
):
    """Version streaming : yield (node, update) à chaque étape."""
    ctx, mem = _conversation_context(thread_id)
    app = build_graph()
    final_state = _initial_state(query, ctx, max_wall_time, max_tokens, max_revisions, image_path)
    for event in app.stream(final_state, stream_mode="updates",
                            config={"configurable": {"thread_id": thread_id}}):
        for node, update in event.items():
            if isinstance(update, dict):
                if "results" in update:
                    final_state.setdefault("results", []).extend(update["results"])
                final_state.update({k: v for k, v in update.items() if k != "results"})
            yield (node, update)
    _save_conversation(mem, thread_id, query, final_state.get("final_answer", ""))
    yield ("done", final_state)
