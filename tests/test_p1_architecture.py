"""Contrats du P1 : checkpoints, preuves, lead/helpers, events, boucle commune."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from src.agents import tool_loop
from src.memory.structured import StructuredMemory
from src.observability import events
from src.orchestrator import checkpoint, graph


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Aucun test P1 n'écrit dans data/ du dépôt ni ne parle à un LLM."""
    monkeypatch.setattr(settings, "root_dir", tmp_path)
    checkpoint._SAVERS.clear()


class FakeTool:
    def __init__(self, name):
        self.name = name

    def invoke(self, args):
        return f"résultat {self.name}"


class FakeLLM:
    def bind_tools(self, tools):
        return self


class FakeAgent:
    def __init__(self, name="writer", tools=None):
        self.name = name
        self.role = "brain"
        self.effort = "high"
        self.system_prompt = "agent de test"
        self.tools = tools or [FakeTool("fake")]

    def run(self, state):
        return {"results": [f"[{self.name}] ok"]}


def test_checkpoint_paths_and_singleton(tmp_path):
    assert checkpoint.checkpoints_path() == tmp_path / "data" / "checkpoints.sqlite"
    saver = checkpoint.get_checkpointer()
    assert checkpoint.get_checkpointer() is saver
    assert not checkpoint.has_checkpoint("thread-absent")


def test_claims_roundtrip_and_context(tmp_path):
    mem = StructuredMemory(db_path=str(tmp_path / "memory.db"))
    cid = mem.add_claim(
        "thread-1", 1, "assets", "sprites HD extraits",
        evidence_path=str(tmp_path / "arena_hd.png"),
    )
    assert mem.get_claims("thread-1", status="unverified")[0]["id"] == cid
    assert "PREUVES VÉRIFIÉES" not in mem.claims_context("thread-1")
    assert mem.verify_claims("thread-1", "visual_validation") == 1
    ctx = mem.claims_context("thread-1")
    assert "PREUVES VÉRIFIÉES" in ctx
    assert "arena_hd.png" in ctx
    assert "visual_validation" in ctx


def test_lead_batch_runs_independent_tasks_and_records_claims(tmp_path, monkeypatch):
    exe1 = tmp_path / "a.exe"
    exe2 = tmp_path / "b.exe"
    exe1.write_bytes(b"stub")
    exe2.write_bytes(b"stub")
    monkeypatch.setattr(graph, "AGENTS", {"writer": FakeAgent()})
    mem = StructuredMemory(db_path=str(tmp_path / "memory.db"))
    monkeypatch.setattr(graph, "memory", mem)
    monkeypatch.setattr(graph.settings, "max_parallel_helpers", 2)
    state = {
        "query": "q", "thread_id": "lead-test", "results": [], "tokens_used": 0,
        "plan": [
            {"id": 1, "task": "tâche A", "agent": "writer", "depends_on": [],
             "expected_artifacts": [str(exe1)]},
            {"id": 2, "task": "tâche B", "agent": "writer", "depends_on": [],
             "expected_artifacts": [str(exe2)]},
        ],
        "_executed": [], "_attempts": {}, "_task_status": {},
        "artifacts": [], "claim_ids": [],
    }
    out = graph.lead_batch(state)
    assert out["_executed"] == [1, 2]
    assert out["iterations"] == 2
    assert sorted(out["artifacts"]) == sorted([str(exe1), str(exe2)])
    assert len(out["claim_ids"]) == 2
    assert len(mem.get_claims("lead-test", status="verified")) == 2


def test_execute_task_keeps_history_and_breaks_dependency_cycles(tmp_path, monkeypatch):
    monkeypatch.setattr(graph, "AGENTS", {"writer": FakeAgent()})
    monkeypatch.setattr(graph, "memory", StructuredMemory(db_path=str(tmp_path / "memory.db")))
    cyclic = [
        {"id": 1, "task": "a", "agent": "writer", "depends_on": [2]},
        {"id": 2, "task": "b", "agent": "writer", "depends_on": [1]},
    ]
    state = {"plan": cyclic, "_executed": [], "_attempts": {}, "_task_status": {},
             "claim_ids": [], "results": [], "tokens_used": 0}
    assert graph._ready_tasks(state) == []
    assert graph.route_next(state) == "execute"
    out = graph.execute_task(state)
    assert out["_executed"] == [1]
    assert graph.route_next({**state, **out}) == "execute"


def test_events_jsonl_tail(tmp_path, monkeypatch):
    monkeypatch.setattr(events.settings, "root_dir", tmp_path)
    events.emit("probe", thread_id="t", value=7)
    last = events.tail_events(10)[-1]
    assert last["event"] == "probe"
    assert last["thread_id"] == "t"
    assert last["value"] == 7


def test_run_master_passes_persistent_checkpointer_and_thread_id(monkeypatch):
    sentinel = object()
    captured = {}

    class FakeApp:
        def invoke(self, state, config=None):
            captured["state"] = state
            captured["config"] = config
            return {"final_answer": "ok", "query": "q"}

    monkeypatch.setattr(graph, "get_checkpointer", lambda: sentinel)
    monkeypatch.setattr(graph, "build_graph", lambda **kwargs: (captured.update(kwargs), FakeApp())[1])
    monkeypatch.setattr(graph, "_conversation_context", lambda thread_id: ("", None))
    monkeypatch.setattr(graph, "_save_conversation", lambda *args: None)

    state = graph.run_master("q", thread_id="p1")
    assert state["final_answer"] == "ok"
    assert captured["checkpointer"] is sentinel
    assert captured["config"] == {"configurable": {"thread_id": "p1"}}
    assert captured["state"]["thread_id"] == "p1"


def test_run_master_resumes_pending_checkpoint(monkeypatch):
    captured = {}

    class FakeApp:
        def get_state(self, config):
            captured["get_state"] = config
            return SimpleNamespace(next=("execute",), values={}, config={})

        def update_state(self, config, values):
            captured["update"] = values

        def invoke(self, state, config=None):
            captured["invoke"] = state
            return {"final_answer": "reprise", "query": "q"}

    monkeypatch.setattr(graph, "get_checkpointer", lambda: object())
    monkeypatch.setattr(graph, "build_graph", lambda **kwargs: FakeApp())
    monkeypatch.setattr(graph, "_conversation_context", lambda thread_id: ("", None))
    monkeypatch.setattr(graph, "_save_conversation", lambda *args: None)

    state = graph.run_master("q", thread_id="resume-1", resume=True)
    assert state["final_answer"] == "reprise"
    assert captured["invoke"] is None
    assert captured["update"]["resume"] is True
    assert "started_at" in captured["update"]


def test_tool_loop_forces_synthesis_and_reads_settings(monkeypatch):
    monkeypatch.setattr(tool_loop.settings, "max_agent_iterations", 2)
    monkeypatch.setattr(tool_loop, "get_llm", lambda role, effort: FakeLLM())
    monkeypatch.setattr(tool_loop, "emit", lambda *args, **kwargs: None)
    calls = []

    def fake_invoke(llm, messages):
        calls.append(messages)
        if messages and isinstance(messages[-1], HumanMessage) and "Résume" in messages[-1].content:
            return AIMessage(content="SYNTHÈSE FINALE")
        return AIMessage(content="", tool_calls=[{
            "name": "fake", "args": {}, "id": "call-1",
        }])

    monkeypatch.setattr(tool_loop, "invoke_with_retry", fake_invoke)
    out = tool_loop.run_tool_loop(FakeAgent(), {"query": "q", "current_task": "q"})
    assert "SYNTHÈSE FINALE" in out["results"][0]
    assert len(calls) == 3  # 2 itérations + 1 synthèse forcée
