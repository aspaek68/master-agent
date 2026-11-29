"""Exécution d'un projet en cycles, avec reprise réelle au checkpoint (P1)."""
from __future__ import annotations

from datetime import datetime, timezone

from src.orchestrator.checkpoint import has_checkpoint
from src.orchestrator.graph import graph_checkpoint_info, run_master
from src.project.state import Cycle, ProjectState, load_state, save_state, state_path


MAX_NO_PROGRESS = 2


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_project(
    objective: str,
    working_dir: str = ".",
    max_cycles: int = 20,
    resume: bool = False,
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
    zip_path: str = "",
) -> ProjectState:
    state = load_state(working_dir, objective) if resume else None
    if state is None:
        state = ProjectState(
            objective=objective, max_cycles=max_cycles, created_at=_now(),
            thread_id=state_path(working_dir, objective).stem,
        )
    else:
        if state.status == "terminé":
            print("Projet déjà marqué terminé.")
            print(state.final_summary or "(aucune synthèse)")
            return state
        state.status = "en cours"
        state.stop_reason = ""
        state.max_cycles = max(1, max_cycles)
    state.thread_id = state.thread_id or state_path(working_dir, objective).stem
    thread_id = state.thread_id

    # Une reprise ne relance pas un cycle entier si le graphe a encore du travail :
    # elle reprend au dernier nœud avec les artifacts et le plan déjà persistés.
    pending = resume and has_checkpoint(thread_id) and graph_checkpoint_info(thread_id)["pending"]

    while state.cycle < state.max_cycles:
        state.cycle += 1
        print(f"\n===== CYCLE {state.cycle}/{state.max_cycles} =====")
        cycle = Cycle(
            number=state.cycle,
            title="reprise checkpoint" if pending else "",
            started_at=_now(),
        )
        state.cycles.append(cycle)

        try:
            if pending:
                result = run_master(
                    objective, resume=True, thread_id=thread_id,
                    max_wall_time=max_wall_time, max_tokens=max_tokens, zip_path=zip_path,
                )
            else:
                result = run_master(
                    f"[PROJET cycle {state.cycle}] {objective}", thread_id=thread_id,
                    max_wall_time=max_wall_time, max_tokens=max_tokens, zip_path=zip_path,
                )
            summary = result.get("final_answer", "")
            cycle.tasks = [str(t.get("task", ""))[:300] for t in result.get("plan", []) or []]
            cycle.summaries.append(summary)
            cycle.artifacts = list(result.get("artifacts", []) or [])
            cycle.succeeded += 1
            pending = False
            info = graph_checkpoint_info(thread_id)
            cycle.node = info["node"]
            cycle.checkpoint_id = info["checkpoint_id"]
            state.last_node = info["node"]
            state.checkpoint_id = info["checkpoint_id"]
            state.artifacts = cycle.artifacts
            if result.get("budget_exceeded"):
                state.status = "arrêté"
                state.stop_reason = "budget: " + str(result.get("budget_reason", ""))
                save_state(working_dir, state)
                print(f"\n⏹ Arrêt budget : {state.stop_reason}")
                return state
            if "terminé" in summary.lower() or "done" in summary.lower() or "completed" in summary.lower():
                state.status = "terminé"
                state.final_summary = summary
                state.stop_reason = "objectif atteint"
                save_state(working_dir, state)
                print("\n✅ Projet terminé.")
                return state
            prev = state.cycles[-2].summaries if len(state.cycles) > 1 else []
            if prev and summary.strip() == (prev[-1] if prev else "").strip():
                state.no_progress += 1
            else:
                state.no_progress = 0
        except Exception as exc:
            cycle.failed += 1
            cycle.summaries.append(f"Erreur: {exc}")
            print(f"Erreur cycle {state.cycle}: {exc}")

        cycle.ended_at = _now()
        save_state(working_dir, state)

        if state.no_progress >= MAX_NO_PROGRESS:
            state.status = "arrêté"
            state.stop_reason = "aucun progrès détecté"
            save_state(working_dir, state)
            print("\n⚠️ Arrêt : aucun progrès détecté.")
            return state

    state.status = "arrêté"
    state.stop_reason = "max_cycles atteint"
    save_state(working_dir, state)
    print(f"\n⚠️ Arrêt : {state.max_cycles} cycles atteints.")
    return state
