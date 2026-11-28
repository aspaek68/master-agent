"""Journal d'événements JSONL, indépendant du LLM et du réseau (P1 observabilité).

Chaque décision du graphe est tracée : début/fin de nœud, agent exécuté, outil,
validation, budget. Le journal reste lisible même si LangSmith/Phoenix est absent.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from config.settings import settings

_LOCK = threading.Lock()


def events_path() -> Path:
    p = settings.data_dir / "events.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def emit(event: str, **payload) -> None:
    """Écrit un événement. Ne doit jamais faire échouer le graphe."""
    try:
        record = {"ts": round(time.time(), 3), "event": event, **payload}
        line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
        with _LOCK, events_path().open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def tail_events(n: int = 100) -> list[dict]:
    """Lit les n derniers événements (du plus ancien au plus récent)."""
    try:
        path = events_path()
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        out = []
        for line in lines[-max(1, int(n)):]:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
        return out
    except Exception:
        return []
