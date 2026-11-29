"""Mémoire d'outils/recettes apprises (inspiré d'ocagent/ToolMemory.cs)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STOP_WORDS = {
    "est", "sont", "et", "ou", "le", "la", "les", "des", "du", "un", "une",
    "ce", "pour", "avec", "dans", "sur", "comment", "faire", "peut",
}


def _tokens(text: str) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    return {w for w in words if w not in STOP_WORDS and len(w) > 2}


class ToolMemory:
    def __init__(self, path: str = None):
        if path is None:
            path = str(Path.home() / ".master-agent" / "memory.json")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.notes: list[dict[str, Any]] = []
        self._load()

    def _load(self):
        if self.path.exists():
            try:
                self.notes = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                self.notes = []

    def _save(self):
        self.path.write_text(json.dumps(self.notes, ensure_ascii=False, indent=2), encoding="utf-8")

    def add(self, name: str, command: str, description: str = "", tags: list[str] = None, category: str = "outil"):
        tags = tags or []
        note = {
            "id": f"{name}-{len(self.notes)}",
            "name": name,
            "command": command,
            "description": description,
            "tags": tags,
            "category": category,
            "learned_at": datetime.now(timezone.utc).isoformat(),
            "uses": 0,
        }
        self.notes.append(note)
        # Limiter à 400 notes
        if len(self.notes) > 400:
            self.notes = self.notes[-400:]
        self._save()
        return note

    def relevant(self, query: str, k: int = 3) -> list[dict]:
        qtok = _tokens(query)
        scored = []
        for note in self.notes:
            ntok = _tokens(note.get("name", "") + " " + note.get("description", "") + " " + " ".join(note.get("tags", [])))
            score = len(qtok & ntok)
            if score > 0:
                scored.append((score, note))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [n for _, n in scored[:k]]

    def context_for(self, query: str, k: int = 3) -> str:
        rel = self.relevant(query, k)
        if not rel:
            return ""
        lines = ["Recettes/outils mémorisés pertinents :"]
        for n in rel:
            lines.append(f"- {n['name']}: {n['command']} ({n['description']})")
            n["uses"] = n.get("uses", 0) + 1
        self._save()
        return "\n".join(lines)