"""Contrats P6 : mémoire hiérarchique locale, sans LLM, réseau ni Docker.

Le journal JSONL est compacté en snapshots idempotents, puis un contexte borné
et pertinent est reconstruit. Tout est déterministe et vérifiable.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from src.memory.hierarchy import HierarchicalMemory, tokens
from src.observability import events
from src.orchestrator import graph


class FakeBoard:
    def search_facts(self):
        return []

    def claims_context(self, thread_id):
        return ""

    def board_context(self, thread_id):
        return ""


class FakeTiered:
    def __init__(self, text="MÉMOIRE DE TEST"):
        self.text = text

    def context(self, thread_id, query=""):
        return self.text


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "root_dir", tmp_path)
    monkeypatch.setattr(settings, "hierarchical_memory", True)
    monkeypatch.setattr(settings, "memory_compact_on_load", True)
    monkeypatch.setattr(settings, "memory_working_events", 2)
    monkeypatch.setattr(settings, "memory_snapshot_events", 10)
    monkeypatch.setattr(settings, "memory_context_chars", 1500)
    monkeypatch.setattr(settings, "memory_journal_cap", 500)
    yield


def _emit_journal(n=5, thread_id="p6", start=100.0):
    for i in range(n):
        events.emit("helper_done", thread_id=thread_id, ts=start + i,
                    task_id=i, ok=True)
    return events.tail_events(n)


def _memory(tmp_path, name="p6.db"):
    return HierarchicalMemory(db_path=str(tmp_path / name))


# ---- Compression ----

def test_compaction_archives_only_events_outside_working_window(tmp_path):
    _emit_journal(5)
    mem = _memory(tmp_path)
    assert mem.compact("p6") == 1
    snap = mem.snapshots("p6")[0]
    assert snap["counts"] == {"helper_done": 3}
    assert int(snap["from_ts"]) == 100
    assert int(snap["to_ts"]) == 102
    assert mem.load_events("p6")[-1]["ts"] == 104.0  # fenêtre intacte
    assert len(mem.load_events("p6")) == 5  # compaction invisible pour la mémoire


def test_compaction_is_idempotent(tmp_path):
    _emit_journal(5)
    mem = _memory(tmp_path)
    assert mem.compact("p6") == 1
    assert mem.compact("p6") == 0
    assert mem.stats("p6")["snapshots"] == 1


def test_compaction_batches_large_journals(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "memory_snapshot_events", 2)
    _emit_journal(7)
    mem = _memory(tmp_path)
    assert mem.compact("p6") == 3  # (7 - 2 working) / 2
    assert mem.stats("p6")["snapshots"] == 3


def test_compaction_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "hierarchical_memory", False)
    _emit_journal(5)
    assert _memory(tmp_path).compact("p6") == 0


def test_highlights_keep_decisions_not_routine_events():
    chunk = [
        {"ts": 1, "event": "helper_done", "ok": True},
        {"ts": 2, "event": "plan", "source": "llm", "tasks": 3},
        {"ts": 3, "event": "node_done", "node": "review"},
        {"ts": 4, "event": "monitor_block", "tool": "run_shell"},
    ]
    highlights = HierarchicalMemory._highlights(chunk)
    assert any("plan" in h for h in highlights)
    assert any("monitor_block" in h for h in highlights)
    assert not any("node_done" in h for h in highlights)


def test_snapshot_survives_a_new_instance(tmp_path):
    _emit_journal(5)
    _memory(tmp_path).compact("p6")
    assert _memory(tmp_path).stats("p6")["snapshots"] == 1


def test_compaction_event_is_journaled(tmp_path):
    _emit_journal(5)
    _memory(tmp_path).compact("p6")
    assert any(e.get("event") == "memory_compacted" for e in events.tail_events(20))


# ---- Reconstruction du contexte ----

def test_context_respects_char_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "memory_context_chars", 600)
    events.emit("helper_done", thread_id="p6", ts=1, result="x" * 4000)
    mem = _memory(tmp_path)
    assert len(mem.context("p6", budget=600)) <= 600


def test_context_ranks_facts_by_query_tokens(tmp_path):
    mem = _memory(tmp_path)
    mem.db.set_fact("rom.source", "Dragon Ball Z Hyper Dimension.zip", "rom")
    mem.db.set_fact("couleur.preference", "bleu", "ui")
    ctx = mem.context("p6", query="rom Dragon Ball Z")
    assert "rom.source" in ctx
    assert "couleur.preference" not in ctx


def test_context_includes_working_events(tmp_path):
    events.emit("validate", thread_id="p6", ts=1, status="ok", similarity=0.7)
    ctx = _memory(tmp_path).context("p6", query="validation")
    assert "ÉVÉNEMENTS RÉCENTS" in ctx
    assert "validate" in ctx


def test_context_and_compaction_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "hierarchical_memory", False)
    _emit_journal(5)
    mem = _memory(tmp_path)
    assert mem.context("p6", query="q") == ""
    assert mem.compact("p6") == 0


def test_stats_report_the_three_tiers(tmp_path):
    _emit_journal(5)
    _memory(tmp_path).compact("p6")
    stats = _memory(tmp_path).stats("p6")
    assert stats["journal_events"] >= 5
    assert stats["working_events"] == 2
    assert stats["snapshots"] == 1


def test_tokens_are_deterministic_and_lowercase():
    assert tokens("Godot 4.7 GODOT") == {"godot"}
    assert tokens("") == set()


# ---- Intégration au graphe ----

def test_load_memory_appends_tiered_context(monkeypatch):
    monkeypatch.setattr(graph, "memory", FakeBoard())
    monkeypatch.setattr(graph, "_hierarchical_memory", lambda: FakeTiered("MÉMOIRE DE TEST"))
    out = graph.load_memory({"thread_id": "p6", "query": "q"})
    assert "MÉMOIRE DE TEST" in out["memory"]


def test_load_memory_tolerates_hierarchy_failure(monkeypatch):
    def broken():
        raise RuntimeError("sqlite indisponible")

    monkeypatch.setattr(graph, "memory", FakeBoard())
    monkeypatch.setattr(graph, "_hierarchical_memory", broken)
    out = graph.load_memory({"thread_id": "p6", "query": "q"})
    assert isinstance(out["memory"], str)
    assert "MÉMOIRE DE TEST" not in out["memory"]
