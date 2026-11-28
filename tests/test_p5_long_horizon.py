"""Contrats P5 : long-horizon sans LLM, réseau, Docker ni boucle infinie.

Rappels de temps au lead, reprise après budget, et sous-tâches reprises quand
un helper reste inactif. Tout est déterministe et local.
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from scripts import long_run as long_run_cli
from src.memory.structured import StructuredMemory
from src.observability import events
from src.orchestrator import graph, reminders
from src.project import supervisor
from src.project.state import ProjectState, save_state


class FakeAgent:
    def run(self, state):
        return {"results": ["[writer] travail déposé"]}


def _plan(n=1):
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
        "reminders_sent": [],
    }
    out.update(extra)
    return out


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "root_dir", tmp_path)
    monkeypatch.setattr(settings, "board_enabled", True)
    monkeypatch.setattr(settings, "time_reminders_enabled", True)
    monkeypatch.setattr(settings, "time_reminder_count", 2)
    monkeypatch.setattr(settings, "helper_idle_timeout", 900)
    monkeypatch.setattr(settings, "long_run_auto_resume", False)
    yield


# ---- P5 : rappels de temps au lead ----

def test_reminder_thresholds_are_monotonic_and_deduplicated():
    state = {"started_at": 0.0, "max_wall_time": 100.0, "reminders_sent": []}
    first = reminders.reminder_thresholds(state, now=40.0)
    assert len(first) == 1 and first[0][0] == 1
    assert first[0][1] == pytest.approx(100 / 3)
    later = reminders.reminder_thresholds(
        {**state, "reminders_sent": [1]}, now=70.0
    )
    assert len(later) == 1 and later[0][0] == 2
    assert reminders.reminder_thresholds(
        {**state, "reminders_sent": [1, 2]}, now=70.0
    ) == []
    assert reminders.reminder_thresholds(state, now=100.0) == []


def test_time_reminders_can_be_disabled(monkeypatch):
    monkeypatch.setattr(settings, "time_reminders_enabled", False)
    state = {"started_at": 0.0, "max_wall_time": 100.0, "reminders_sent": []}
    assert reminders.reminder_thresholds(state, now=90.0) == []


def test_budget_guard_publishes_reminder_to_board_and_journal(tmp_path, monkeypatch):
    # Pas de patch global de time.time() : on utilise l'horloge réelle avec un
    # état daté de 40 s, ce qui déclenche le premier seuil sur 100 s.
    now = time.time()
    mem = StructuredMemory(db_path=str(tmp_path / "reminders.db"))
    monkeypatch.setattr(graph, "memory", mem)
    state = _state("rem-1", [], started_at=now - 40, max_wall_time=100)

    out = graph.budget_guard(state)

    assert out["budget_exceeded"] is False
    assert out["reminders_sent"] == [1]
    assert "RAPPEL 1/2" in mem.announcements("rem-1")[0]["text"]
    assert any(e.get("event") == "time_reminder" for e in events.tail_events(20))
    again = graph.budget_guard({**state, **out})
    assert "reminders_sent" not in again  # aucun doublon


def test_resume_resets_the_reminder_cycle():
    out = graph._resume_overrides(None, None, None)
    assert out["reminders_sent"] == []
    assert out["last_reminder_at"] == 0.0


# ---- P5 : helpers inactifs ----

def test_idle_claims_are_released_only_after_timeout(tmp_path):
    mem = StructuredMemory(db_path=str(tmp_path / "idle.db"))
    sid = mem.add_subtask("idle-1", "à rendre")
    assert mem.claim_subtask(sid, "h1") is True
    assert mem.reap_idle_subtasks("idle-1", timeout_s=60) == 0
    mem._execute(
        "UPDATE subtasks SET claimed_at=datetime('now','-1 hour') WHERE id=?", (sid,)
    )
    assert mem.reap_idle_subtasks("idle-1", timeout_s=60) == 1
    assert mem.open_subtasks("idle-1", n=5)[0]["id"] == sid


def test_lead_reassigns_an_idle_subtask(tmp_path, monkeypatch):
    mem = StructuredMemory(db_path=str(tmp_path / "reassign.db"))
    plan = _plan(1)
    mem.seed_board("idle-2", plan)
    sid = mem.open_subtasks("idle-2", n=5)[0]["id"]
    assert mem.claim_subtask(sid, "h1") is True
    mem._execute(
        "UPDATE subtasks SET claimed_at=datetime('now','-1 hour') WHERE id=?", (sid,)
    )
    monkeypatch.setattr(graph, "memory", mem)
    monkeypatch.setattr(graph, "AGENTS", {"writer": FakeAgent()})
    monkeypatch.setattr(settings, "helper_idle_timeout", 60)

    out = graph.lead_batch(_state("idle-2", plan))

    assert out["_executed"] == [1]
    assert any(e.get("event") == "idle_reassigned" for e in events.tail_events(20))
    assert any("reprise" in a["text"] for a in mem.announcements("idle-2"))
    assert mem.open_subtasks("idle-2", n=5) == []


# ---- P5 : session long-horizon ----

def _budget_state(cycle=1):
    return ProjectState(
        objective="objectif", status="arrêté", stop_reason="budget: temps écoulé",
        cycle=cycle, thread_id="objectif", no_progress=0,
    )


def _clock(*values):
    """Horloge injectable : garde la dernière valeur au lieu d'épuiser l'itérateur."""
    it = iter(values)
    last = values[0]

    def clock():
        nonlocal last
        try:
            last = next(it)
        except StopIteration:
            pass
        return last

    return clock


def test_supervisor_retries_budget_then_stops_on_completion(tmp_path, monkeypatch):
    states = [_budget_state(1), ProjectState(
        objective="objectif", status="terminé", cycle=2, thread_id="objectif",
        final_summary="ok",
    )]
    calls = []

    def fake_run(objective, working_dir, max_cycles, resume, max_wall_time):
        state = states[len(calls)]
        calls.append((max_cycles, resume, max_wall_time))
        save_state(working_dir, state)
        return state

    monkeypatch.setattr(supervisor, "run_project", fake_run)
    result = supervisor.supervise_project(
        "objectif", working_dir=str(tmp_path), max_hours=1, pass_minutes=5,
        cooldown_seconds=0, now=_clock(0.0, 10.0, 20.0, 30.0, 40.0), sleep=lambda _: None,
    )

    assert result.passes == 2
    assert result.status == "terminé" and result.reason == "objectif atteint"
    assert calls == [(1, True, 300.0), (2, True, 300.0)]


def test_supervisor_does_not_retry_a_stalled_project(tmp_path, monkeypatch):
    state = ProjectState(
        objective="objectif", status="arrêté", stop_reason="aucun progrès détecté",
        no_progress=2, cycle=1, thread_id="objectif",
    )

    def fake_run(*args, **kwargs):
        save_state(kwargs["working_dir"], state)
        return state

    monkeypatch.setattr(supervisor, "run_project", fake_run)
    result = supervisor.supervise_project(
        "objectif", working_dir=str(tmp_path), max_hours=1, cooldown_seconds=0,
        now=_clock(0.0, 10.0, 20.0, 30.0), sleep=lambda _: None,
    )
    assert result.passes == 1
    assert result.reason == "aucun progrès détecté"


def test_supervisor_stops_when_session_deadline_is_reached(tmp_path, monkeypatch):
    def fake_run(*args, **kwargs):
        state = _budget_state()
        save_state(kwargs["working_dir"], state)
        return state

    monkeypatch.setattr(supervisor, "run_project", fake_run)
    result = supervisor.supervise_project(
        "objectif", working_dir=str(tmp_path), max_hours=1, cooldown_seconds=0,
        now=_clock(0.0, 10.0, 3600.0, 7200.0), sleep=lambda _: None,
    )
    assert result.passes == 1
    assert result.reason == "délai de la session atteint"


def test_list_projects_and_cli_list(tmp_path, monkeypatch):
    save_state(str(tmp_path), ProjectState(
        objective="Projet long", status="arrêté", stop_reason="budget: temps",
        cycle=3, thread_id="long",
    ))
    assert supervisor.list_projects(str(tmp_path))[0].objective == "Projet long"
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert long_run_cli.main(["--list", "--working-dir", str(tmp_path)]) == 0
    assert "Projet long" in out.getvalue()
