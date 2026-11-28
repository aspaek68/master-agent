"""Supervision long-horizon d'un projet (P5).

Un run normal s'arrête quand son budget est épuisé. Le superviseur relance le
même `thread_id` avec un budget neuf, tant que le projet progresse et que la
session n'a pas dépassé son plafond. C'est l'équivalent local de la reprise du
harness Fable après 18 heures ("12 hours more"), sans cloud et sans modèle
supplémentaire.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from config.settings import settings
from src.observability.events import emit
from src.project.runner import run_project
from src.project.state import ProjectState, load_state, state_dir


@dataclass
class SupervisionResult:
    objective: str
    thread_id: str
    passes: int
    status: str
    reason: str
    final_summary: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _is_resumable(state: ProjectState | None) -> bool:
    """Seuls un arrêt budgétaire ou un run interrompu peuvent être relancés."""
    if state is None:
        return False
    if state.status == "en cours":
        return True
    if state.status != "arrêté":
        return False
    reason = str(state.stop_reason or "").lower()
    return reason.startswith("budget:") or "budget" in reason


def list_projects(working_dir: str = ".") -> list[ProjectState]:
    """Liste les états `.master/projects/*.json` lisibles."""
    out: list[ProjectState] = []
    for path in sorted(_projects_dir(working_dir).glob("*.json")):
        try:
            out.append(ProjectState.from_dict(json.loads(path.read_text(encoding="utf-8"))))
        except Exception:
            continue
    return out


def _projects_dir(working_dir: str = ".") -> Path:
    return state_dir(working_dir)


def supervise_project(
    objective: str,
    working_dir: str = ".",
    max_hours: float | None = None,
    pass_minutes: float | None = None,
    max_passes: int = 200,
    cooldown_seconds: float = 5.0,
    resume: bool = True,
    zip_path: str = "",
    runner=None,
    now=None,
    sleep=None,
) -> SupervisionResult:
    """Exécute des passes successives jusqu'à complétion, budget ou date limite.

    `runner`, `now` et `sleep` sont injectables : les contrats de test restent
    locaux et ne lancent ni LLM ni Docker.
    """
    hours = float(max_hours if max_hours is not None
                  else getattr(settings, "long_run_max_hours", 24.0))
    minutes = float(pass_minutes if pass_minutes is not None
                    else getattr(settings, "long_run_pass_minutes", 30.0))
    # Résolu à l'appel (et non comme argument par défaut) pour rester
    # remplaçable par les tests et par un runner HITL.
    execute = run_project if runner is None else runner
    clock = time.time if now is None else now
    nap = time.sleep if sleep is None else sleep
    deadline = clock() + max(0.0, hours) * 3600.0
    passes = 0
    state: ProjectState | None = None
    reason = "aucune passe"
    stop = ""

    while passes < max(1, int(max_passes)):
        if hours > 0 and clock() >= deadline:
            stop = "délai de la session atteint"
            break
        current = load_state(working_dir, objective) if resume else None
        # Une passe = un cycle du runner, même après plusieurs reprises.
        cycle_cap = max(1, int(getattr(current, "cycle", 0)) + 1)
        kwargs = {
            "objective": objective,
            "working_dir": working_dir,
            "max_cycles": cycle_cap,
            "resume": resume,
            "max_wall_time": minutes * 60.0,
        }
        # Injecté seulement si fourni : les runners de test restent inchangés.
        if zip_path:
            kwargs["zip_path"] = zip_path
        state = execute(**kwargs)
        passes += 1
        reason = str(getattr(state, "stop_reason", "") or "")
        thread_id = str(getattr(state, "thread_id", "") or "")
        emit("long_run_pass", thread_id=thread_id, passes=passes,
             status=getattr(state, "status", ""), reason=reason,
             remaining_s=round(max(0.0, deadline - clock()), 1))
        if getattr(state, "status", "") == "terminé":
            stop = "objectif atteint"
            break
        if not _is_resumable(state):
            stop = reason or "projet non reprenable"
            break
        if int(getattr(state, "no_progress", 0) or 0) > 0:
            stop = "aucun progrès détecté"
            break
        resume = True
        if cooldown_seconds > 0:
            nap(cooldown_seconds)

    if not stop:
        stop = "nombre de passes atteint" if passes >= max(1, int(max_passes)) else reason
    result = SupervisionResult(
        objective=objective,
        thread_id=str(getattr(state, "thread_id", "") or ""),
        passes=passes,
        status=str(getattr(state, "status", "") or "inconnu"),
        reason=stop,
        final_summary=str(getattr(state, "final_summary", "") or ""),
    )
    emit("long_run_end", thread_id=result.thread_id, passes=passes,
         status=result.status, reason=result.reason)
    return result
