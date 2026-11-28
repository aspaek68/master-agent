"""Rappels de temps automatiques pour le lead (P5, inspiré de Fable 5.2).

Le harness Fable envoyait 19 rappels au lead pour l'empêcher d'arrêter trop tôt.
Ici, le rappel est déterministe, local, journalisé et publié sur le tableau noir :
aucun token, aucun réseau, aucune décision cachée dans un LLM.
"""
from __future__ import annotations

import time

from config.settings import settings
from src.observability.events import emit


def reminder_thresholds(state: dict, now: float | None = None) -> list[tuple[int, float]]:
    """Rappels dus : (index, instant du rappel), sans doublon ni dépassement."""
    now = float(time.time() if now is None else now)
    if not getattr(settings, "time_reminders_enabled", True):
        return []
    count = min(64, max(0, int(getattr(settings, "time_reminder_count", 0))))
    if count == 0:
        return []
    started_raw = state.get("started_at")
    wall_raw = state.get("max_wall_time")
    started = float(started_raw) if started_raw is not None else now
    max_wall = max(1.0, float(wall_raw) if wall_raw is not None
                   else settings.budget_max_wall_time)
    elapsed = max(0.0, now - started)
    if elapsed >= max_wall:
        return []  # budget épuisé : le rappel n'empêche pas l'arrêt
    sent = {int(i) for i in (state.get("reminders_sent") or [])}
    due: list[tuple[int, float]] = []
    for index in range(1, count + 1):
        threshold = max_wall * index / (count + 1)
        if index not in sent and elapsed >= threshold:
            due.append((index, threshold))
    return due


def apply_time_reminders(state: dict, mem=None, now: float | None = None) -> dict:
    """Publie les rappels dus dans le journal et le tableau noir.

    Retourne un update LangGraph (aucune écriture directe dans l'état). Un
    checkpoint rejoué ne renvoie pas deux fois le même rappel : les index déjà
    envoyés sont persistés dans `reminders_sent`.
    """
    now = float(time.time() if now is None else now)
    due = reminder_thresholds(state, now=now)
    if not due:
        return {}
    count = min(64, max(1, int(getattr(settings, "time_reminder_count", 1))))
    started_raw = state.get("started_at")
    wall_raw = state.get("max_wall_time")
    started = float(started_raw) if started_raw is not None else now
    max_wall = max(1.0, float(wall_raw) if wall_raw is not None
                   else settings.budget_max_wall_time)
    thread_id = str(state.get("thread_id") or "default")
    sent = [int(i) for i in (state.get("reminders_sent") or [])]
    messages: list[str] = []
    for index, threshold in due:
        remaining = max(0.0, max_wall - (now - started))
        pct = int(100 * (now - started) / max_wall)
        text = (
            f"[RAPPEL {index}/{count}] Il reste ~{remaining / 60:.1f} min "
            f"({pct}% du budget). Continue : lis le tableau noir, revendique la "
            "prochaine sous-tâche libre, ou découpe celle qui est trop grosse."
        )
        emit("time_reminder", thread_id=thread_id, index=index,
             remaining_s=round(remaining, 1), pct=pct)
        sent.append(index)
        messages.append(text)
        if mem is not None:
            try:
                mem.post_announcement(thread_id, "lead", text)
            except Exception:
                pass
    return {
        "reminders_sent": sorted(set(sent)),
        "last_reminder_at": now,
        "results": [f"[lead] {len(messages)} rappel(s) de temps publié(s)"],
    }
