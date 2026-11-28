"""Contexte d'exécution par agent (P4).

Le contexte est local au thread : chaque helper sait qui il est et dans quel
thread il travaille, sans passer ces informations dans le prompt. Le gateway
Fable taguait l'identité hors du sandbox ; ici c'est le graphe qui la tague.
"""
from __future__ import annotations

from contextlib import contextmanager
from threading import local

_STATE = local()

_DEFAULTS = {
    "agent": "system",
    "thread_id": "",
    "worker": "",
    "role": "",
}


def current_context() -> dict:
    """Copie du contexte courant (jamais mutable par les appelants)."""
    return dict(getattr(_STATE, "data", None) or _DEFAULTS)


@contextmanager
def execution_context(agent: str = "system", thread_id: str = "", worker: str = "", role: str = ""):
    """Installe le contexte d'un helper pendant l'appel de `agent.run`."""
    previous = getattr(_STATE, "data", None)
    _STATE.data = {
        "agent": str(agent or "system"),
        "thread_id": str(thread_id or ""),
        "worker": str(worker or ""),
        "role": str(role or ""),
    }
    try:
        yield _STATE.data
    finally:
        if previous is None:
            if hasattr(_STATE, "data"):
                del _STATE.data
        else:
            _STATE.data = previous
