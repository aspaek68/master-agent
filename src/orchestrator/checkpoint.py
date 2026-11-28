"""Checkpoints SQLite persistants pour le graphe (P1 reprise réelle)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from config.settings import settings

_SAVERS: dict[str, object] = {}


def checkpoints_path() -> Path:
    p = Path(settings.data_dir) / "checkpoints.sqlite"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_checkpointer():
    """Singleton SqliteSaver : la connexion doit rester ouverte pendant le run."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    key = str(checkpoints_path())
    if key not in _SAVERS:
        conn = sqlite3.connect(key, check_same_thread=False)
        _SAVERS[key] = SqliteSaver(conn)
    return _SAVERS[key]


def has_checkpoint(thread_id: str) -> bool:
    try:
        saver = get_checkpointer()
        return saver.get({"configurable": {"thread_id": thread_id}}) is not None
    except Exception:
        return False
