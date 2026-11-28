"""Exécution d'un projet en cycles (inspiré d'ocagent/ProjectTools.cs)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from src.orchestrator.graph import run_master
from src.project.state import ProjectState, Cycle, save_state, load_state


MAX_NO_PROGRESS = 2


def run_project(
    objective: str,
    working_dir: str = ".",
    max_cycles: int = 20,
    resume: bool = False,
    max_wall_time: float | None = None,
    max_tokens: int | None = None,
) -> ProjectState:
    state = load_state(working_dir, objective) if resume else None
    if state is None:
        state = ProjectState(objective=objective, max_cycles=max_cycles, created_at=__import__("datetime").datetime.utcnow().isoformat())
    else:
        if state.status == "terminé":
            print("Projet déjà marqué terminé.")
            print(state.final_summary or "(aucune synthèse)")
            return state
        state.status = "en cours"
        state.stop_reason = ""
        state.max_cycles = max(1, max_cycles)

    while state.cycle < state.max_cycles:
        state.cycle += 1
        print(f"\n===== CYCLE {state.cycle}/{state.max_cycles} =====")
        cycle = Cycle(number=state.cycle, started_at=__import__("datetime").datetime.utcnow().isoformat())
        state.cycles.append(cycle)

        # Planifier + exécuter
        try:
            result = run_master(
                f"[PROJET cycle {state.cycle}] {objective}",
                max_wall_time=max_wall_time,
                max_tokens=max_tokens,
            )
            summary = result.get("final_answer", "")
            cycle.summaries.append(summary)
            cycle.succeeded += 1
            if result.get("budget_exceeded"):
                state.status = "arrêté"
                state.stop_reason = "budget: " + str(result.get("budget_reason", ""))
                save_state(working_dir, state)
                print(f"\n⏹ Arrêt budget : {state.stop_reason}")
                return state
            # Détecter si l'objectif est terminé
            if "terminé" in summary.lower() or "done" in summary.lower() or "completed" in summary.lower():
                state.status = "terminé"
                state.final_summary = summary
                state.stop_reason = "objectif atteint"
                save_state(working_dir, state)
                print("\n✅ Projet terminé.")
                return state
            # Détecter l'absence de progrès
            prev = state.cycles[-2].summaries if len(state.cycles) > 1 else []
            if prev and summary.strip() == (prev[-1] if prev else "").strip():
                state.no_progress += 1
            else:
                state.no_progress = 0
        except Exception as e:
            cycle.failed += 1
            cycle.summaries.append(f"Erreur: {e}")
            print(f"Erreur cycle {state.cycle}: {e}")

        cycle.ended_at = __import__("datetime").datetime.utcnow().isoformat()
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