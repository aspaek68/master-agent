"""Contrats après nettoyage des avertissements de dépréciation."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.memory.tool_memory import ToolMemory
from src.project.runner import _now
from src.project.state import ProjectState, save_state
from src.tools.search import web_search


def test_timestamps_are_timezone_aware(tmp_path):
    assert _now().endswith("+00:00")
    note = ToolMemory(path=str(tmp_path / "memory.json")).add("outil", "cmd")
    assert note["learned_at"].endswith("+00:00")
    state = ProjectState(objective="test timestamp")
    save_state(str(tmp_path), state)
    assert state.updated_at.endswith("+00:00")


def test_web_search_uses_standalone_ddg_package(monkeypatch):
    import duckduckgo_search

    class FakeDDGS:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def text(self, query, max_results=5):
            assert query == "sujet"
            return [{"title": "Titre", "href": "https://example.test", "body": "Résumé"}]

    monkeypatch.setattr(duckduckgo_search, "DDGS", FakeDDGS)
    out = web_search.invoke({"query": "sujet"})
    assert "Titre" in out and "https://example.test" in out and "Résumé" in out
