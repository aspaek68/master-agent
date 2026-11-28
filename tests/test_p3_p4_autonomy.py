"""Contrats P3/P4 : tableau noir partagé, self-claim, isolation et monitor.

Aucun test n'appelle un LLM, un réseau ou Docker : tout est local et borné.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.tools import tool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from src.memory.structured import StructuredMemory
from src.observability import events
from src.orchestrator import graph
from src.safety import monitor, sandbox, tool_registry
from src.safety.context import execution_context
from src.tools import shared_db_tool


class FakeAgent:
    def __init__(self, name="writer", fail_with=None):
        self.name = name
        self.fail_with = fail_with

    def run(self, state):
        if self.fail_with is not None:
            raise self.fail_with
        return {"results": [f"[{self.name}] travail déposé"]}


def _plan(n=2):
    return [
        {"id": i + 1, "task": f"tâche {i + 1}", "agent": "writer",
         "depends_on": [], "expected_artifacts": []}
        for i in range(n)
    ]


def _state(thread_id, plan, **extra):
    out = {
        "query": "q", "thread_id": thread_id, "plan": plan, "results": [],
        "tokens_used": 0, "_executed": [], "_attempts": {}, "_task_status": {},
        "artifacts": [], "claim_ids": [], "blocked_agents": [],
    }
    out.update(extra)
    return out


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "root_dir", tmp_path)
    monkeypatch.setattr(settings, "board_enabled", True)
    monkeypatch.setattr(settings, "monitor_enabled", True)
    monkeypatch.setattr(settings, "agent_sandbox_enabled", True)
    sandbox._SANDBOXES.clear()
    shared_db_tool._MEMORY = None
    tool_registry.set_approver(None)
    yield
    tool_registry.set_approver(None)
    sandbox._SANDBOXES.clear()
    shared_db_tool._MEMORY = None


# ---- P3 : tableau noir et auto-organisation ----

def test_board_seed_is_idempotent_and_injected_in_memory(tmp_path, monkeypatch):
    mem = StructuredMemory(db_path=str(tmp_path / "board.db"))
    plan = _plan(3)
    assert mem.seed_board("board-1", plan) == 3
    assert mem.seed_board("board-1", plan) == 0
    assert len(mem.announcements("board-1")) == 1
    assert len(mem.open_subtasks("board-1", n=10)) == 3
    ctx = mem.board_context("board-1")
    assert "TABLEAU NOIR PARTAGÉ" in ctx
    assert "ORDRES DU LEAD" in ctx
    assert "tâche 3" in ctx

    monkeypatch.setattr(graph, "memory", mem)
    out = graph.load_memory({"query": "q", "memory": "", "thread_id": "board-1"})
    assert "TABLEAU NOIR PARTAGÉ" in out["memory"]


def test_subtask_claim_is_atomic_and_reopens_on_failure(tmp_path):
    mem = StructuredMemory(db_path=str(tmp_path / "claim.db"))
    sid = mem.add_subtask("claim-1", "à faire")
    assert mem.claim_subtask(sid, "h1") is True
    assert mem.claim_subtask(sid, "h2") is False
    assert mem.complete_subtask(sid, "h1", summary="raté", ok=False) == "open"
    assert mem.open_subtasks("claim-1", n=5)[0]["id"] == sid
    assert mem.claim_subtask(sid, "h2") is True
    assert mem.complete_subtask(sid, "h2", summary="ok", artifact="game.exe") == "done"
    assert mem.open_subtasks("claim-1", n=5) == []
    row = mem._fetchone("SELECT status, artifact FROM subtasks WHERE id=?", (sid,))
    assert row == ("done", "game.exe")
    landed = mem._fetchall("SELECT agent, summary FROM landed WHERE thread_id='claim-1'", ())
    assert landed == [("h2", "ok")]
    mem.fail_subtask(sid, "bloqué par le monitor")
    assert mem._fetchone("SELECT status FROM subtasks WHERE id=?", (sid,))[0] == "failed"


def test_subtask_tree_depth_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "board_max_depth", 1)
    mem = StructuredMemory(db_path=str(tmp_path / "tree.db"))
    root = mem.add_subtask("tree", "racine")
    child = mem.add_subtask("tree", "enfant", parent_id=root)
    assert child is not None
    assert mem.add_subtask("tree", "petit-enfant", parent_id=child) is None
    assert mem.add_subtask("tree", "parent inexistant", parent_id=9999) is None


def test_helpers_self_claim_without_lead(tmp_path, monkeypatch):
    mem = StructuredMemory(db_path=str(tmp_path / "self.db"))
    plan = _plan(3)
    mem.seed_board("self-1", plan)
    monkeypatch.setattr(graph, "memory", mem)
    monkeypatch.setattr(graph, "AGENTS", {"writer": FakeAgent()})
    monkeypatch.setattr(settings, "max_board_helpers", 3)

    out = graph.lead_batch(_state("self-1", plan))
    assert sorted(out["_executed"]) == [1, 2, 3]
    assert out["iterations"] == 3
    assert out["current_task"] == "3 helpers auto-revendiqués"
    assert len(mem.notes("self-1", n=10)) == 3
    assert len(mem._fetchall("SELECT id FROM landed WHERE thread_id='self-1'", ())) == 3
    assert mem.open_subtasks("self-1", n=10) == []


def test_failed_subtasks_are_not_retried_forever(tmp_path, monkeypatch):
    mem = StructuredMemory(db_path=str(tmp_path / "retry.db"))
    plan = _plan(1)
    mem.seed_board("retry-1", plan)
    monkeypatch.setattr(graph, "memory", mem)
    monkeypatch.setattr(graph, "AGENTS", {"writer": FakeAgent(fail_with=RuntimeError("raté"))})
    monkeypatch.setattr(settings, "board_max_attempts", 2)
    state = _state("retry-1", plan)
    first = graph.execute_task(state)
    assert first["_task_status"][1] == "error"
    state.update(first)
    second = graph.execute_task(state)
    state.update(second)
    assert state["_attempts"]["sub-1"] == 2
    assert graph.execute_task(state) == {}
    assert mem._fetchone("SELECT status FROM subtasks WHERE id=1", ())[0] == "failed"


def test_shared_sql_is_read_only_and_scoped(tmp_path, monkeypatch):
    mem = StructuredMemory(db_path=str(tmp_path / "sql.db"))
    mem.add_subtask("sql-1", "tâche visible")
    shared_db_tool._MEMORY = mem
    read = shared_db_tool.sql_shared.invoke({
        "query": "SELECT id, title FROM subtasks WHERE thread_id='sql-1'",
        "params_json": "[]",
    })
    assert "tâche visible" in read
    for query in (
        "DELETE FROM subtasks",
        "UPDATE subtasks SET status='done'",
        "SELECT * FROM sqlite_master",
        "SELECT 1; DROP TABLE notes",
    ):
        assert "REFUSÉ" in shared_db_tool.sql_shared.invoke({
            "query": query, "params_json": "[]",
        })


def test_agent_can_split_its_work_from_context(tmp_path, monkeypatch):
    mem = StructuredMemory(db_path=str(tmp_path / "split.db"))
    shared_db_tool._MEMORY = mem
    with execution_context(agent="writer", thread_id="split-1", worker="h1"):
        out = shared_db_tool.board_subtask.invoke({
            "title": "partie difficile", "detail": "à découper", "parent_id": 0,
        })
        note = shared_db_tool.board_note.invoke({"text": "je commence par la partie facile"})
    assert "Sous-tâche #" in out
    assert "Note #" in note
    assert mem.open_subtasks("split-1", n=5)[0]["title"] == "partie difficile"
    assert mem.notes("split-1", n=5)[0]["agent"] == "h1"


# ---- P4 : classifier, identité, isolation ----

def test_monitor_classifier_blocks_escape_sql_and_allows_normal_shell():
    assert monitor.classify("run_shell", {"command": "echo hi"}, {})[0] is False
    assert monitor.classify("run_shell", {"command": "sudo rm -rf /"}, {})[0] is True
    assert monitor.classify("sql_shared", {"query": "DROP TABLE notes"}, {})[0] is True
    assert monitor.classify("sql_shared", {"query": "SELECT 1 FROM notes"}, {})[0] is False


def test_tool_registry_raises_tool_blocked_and_logs_it():
    @tool
    def run_shell(command: str) -> str:
        """Shell de test."""
        return command

    wrapped = tool_registry.wrap_tool(run_shell)
    tool_registry.set_approver(lambda name, args: True)
    with pytest.raises(monitor.ToolBlocked):
        wrapped.invoke({"command": "sudo rm -rf /"})
    assert any(
        e.get("event") == "monitor_block" for e in events.tail_events(20)
    )


def test_execution_context_tags_the_tool_audit():
    class DummyTool:
        name = "board_note"

        def invoke(self, args):
            return "ok"

    with execution_context(agent="godot", thread_id="tag-1", worker="h7"):
        tool_registry.call_tool(DummyTool(), {"text": "salut"})
    last = events.tail_events(1)[-1]
    assert last["event"] == "tool_audit"
    assert last["agent"] == "godot"


def test_blocked_helper_is_removed_and_can_stop_the_team(tmp_path, monkeypatch):
    mem = StructuredMemory(db_path=str(tmp_path / "blocked.db"))
    plan = _plan(2)
    mem.seed_board("blocked-1", plan)
    monkeypatch.setattr(graph, "memory", mem)
    monkeypatch.setattr(graph, "AGENTS", {
        "writer": FakeAgent(fail_with=monitor.ToolBlocked("sortie de sandbox")),
    })
    monkeypatch.setattr(settings, "monitor_block_on", "team")
    monkeypatch.setattr(settings, "max_board_helpers", 2)
    out = graph.lead_batch(_state("blocked-1", plan))
    assert len(out["blocked_agents"]) == 2
    assert out["team_stopped"] is True
    assert graph.route_after_budget(out) == "synthesize"
    assert mem.open_subtasks("blocked-1", n=5) == []
    statuses = [r[0] for r in mem._fetchall(
        "SELECT status FROM subtasks WHERE thread_id='blocked-1'", ()
    )]
    assert statuses == ["failed", "failed"]


def test_agent_sandbox_is_created_without_network_and_destroyed(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[1:3] == ["container", "inspect"]:
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    box = sandbox.ensure_agent_sandbox("h1", "sandbox-1")
    assert box.container.startswith("master-agent-sandbox-1-h1-")
    assert len(box.token) == 12
    run_cmd = next(c for c in calls if c[1] == "run")
    assert "--network" in run_cmd and "none" in run_cmd
    assert "--cap-drop" in run_cmd and "ALL" in run_cmd
    assert "65534:65534" in run_cmd
    assert sandbox.sandboxes_info("sandbox-1")[0]["token"] == box.token
    assert sandbox.destroy_agent_sandboxes("sandbox-1") == 1
    assert sandbox.sandboxes_info("sandbox-1") == []


def test_offline_monitor_reports_blocks():
    events.emit("monitor_block", thread_id="audit-1", tool="run_shell", reason="sudo")
    out = monitor.audit_run("audit-1")
    assert out["blocks"] >= 1
    assert out["suspicious"] is True
