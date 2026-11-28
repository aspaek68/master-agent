"""Contrats du P0 : plan dynamique, budget, validation visuelle (sans LLM ni réseau)."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agents.planner import fallback_plan, normalize_plan
from src.orchestrator import graph
from src.tools.visual_validation_tool import deterministic_render_check


def test_planner_fallback_has_typed_tasks():
    plan = fallback_plan("Recrée Dragon Ball Z - Hyper Dimension en prototype 2.5HD")
    assert [t["id"] for t in plan] == [1, 2]
    assert [t["agent"] for t in plan] == ["assets", "godot"]
    assert plan[1]["depends_on"] == [1]
    assert "capture_snes_emulation_assets" in plan[0]["task"]
    assert "build_snes_25d_game" in plan[1]["task"]
    assert plan[1]["expected_artifacts"]


def test_normalize_plan_repairs_llm_output():
    out = normalize_plan(
        [{"id": "x", "agent": "inconnu", "task": "test", "depends_on": [99],
          "expected_artifacts": ["C:/tmp/a.png"]}],
        "requête",
    )
    assert out[0]["id"] == 1
    assert out[0]["agent"] == "writer"
    assert out[0]["depends_on"] == []
    assert out[0]["expected_artifacts"] == ["C:/tmp/a.png"]


def test_graph_plan_keeps_llm_plan_without_hardcoded_override(monkeypatch):
    class FakePlanner:
        def run(self, state):
            return {
                "plan": [{"id": 1, "task": "tâche dynamique", "agent": "writer",
                          "depends_on": [], "expected_artifacts": []}],
                "plan_source": "llm",
            }

    monkeypatch.setattr(graph, "planner", FakePlanner())
    out = graph.plan({"query": "Recrée Dragon Ball Z - Hyper Dimension en 2.5HD", "results": []})
    assert out["plan_source"] == "llm"
    assert out["plan"][0]["task"] == "tâche dynamique"
    assert len(out["plan"]) == 1


def test_route_next_respects_dependencies():
    plan = [
        {"id": 1, "task": "a", "agent": "writer", "depends_on": []},
        {"id": 2, "task": "b", "agent": "writer", "depends_on": [1]},
    ]
    assert graph.route_next({"plan": plan, "_executed": []}) == "execute"
    assert graph.route_next({"plan": plan, "_executed": [1]}) == "execute"
    assert graph.route_next({"plan": plan, "_executed": [1, 2]}) == "validate"


def test_route_after_validate_never_loops():
    assert graph.route_after_validate({"visual_validation": {"status": "ok"}}) == "synthesize"
    assert graph.route_after_validate({"visual_validation": {"status": "failed"}}) == "synthesize"
    assert graph.route_after_validate({"visual_validation": {"status": "skipped"}}) == "synthesize"
    assert graph.route_after_validate({"visual_validation": {"status": "repair_scheduled"}}) == "execute"
    assert graph.route_after_validate({
        "visual_validation": {"status": "repair_scheduled"}, "budget_exceeded": True,
    }) == "synthesize"
    assert graph.route_after_budget({
        "plan": [], "_executed": [], "visual_validation": {"status": "ok"},
    }) == "synthesize"


def test_execute_task_records_declared_artifacts(tmp_path, monkeypatch):
    exe = tmp_path / "game.exe"
    exe.write_bytes(b"stub")
    fake_agent = type("FakeAgent", (), {"run": lambda self, state: {"results": ["ok"]}})()
    monkeypatch.setattr(graph, "AGENTS", {"godot": fake_agent, "writer": fake_agent})
    out = graph.execute_task({
        "query": "q",
        "plan": [{"id": 1, "task": "build", "agent": "godot",
                  "depends_on": [], "expected_artifacts": [str(exe)]}],
        "results": [], "tokens_used": 0,
    })
    assert out["artifacts"] == [str(exe)]
    found_exe, _ = graph._find_artifact_paths({"artifacts": out["artifacts"], "results": []})
    assert found_exe == str(exe)


def test_budget_guard_detects_time_and_tokens():
    now = time.time()
    out = graph.budget_guard({
        "started_at": now - 100, "max_wall_time": 10,
        "tokens_used": 5, "max_tokens": 1000,
    })
    assert out["budget_exceeded"] and "temps" in out["budget_reason"]
    out = graph.budget_guard({
        "started_at": now, "max_wall_time": 100,
        "tokens_used": 2000, "max_tokens": 1000,
    })
    assert out["budget_exceeded"] and "tokens" in out["budget_reason"]
    out = graph.budget_guard({
        "started_at": now, "max_wall_time": 100,
        "tokens_used": 5, "max_tokens": 1000,
    })
    assert not out["budget_exceeded"]


def test_revisions_are_decoupled_from_task_iterations():
    state = {"verdict": "revise", "revisions": 0, "max_revisions": 2, "iterations": 50}
    assert graph.should_revise(state) == "revise"
    state["revisions"] = 2
    assert graph.should_revise(state) == "end"
    state["budget_exceeded"] = True
    state["revisions"] = 0
    assert graph.should_revise(state) == "end"


def test_find_artifact_paths_from_agent_results(tmp_path):
    project = tmp_path / "DBZ_HyperDimension_2_5D"
    project.mkdir()
    exe = project / "DBZ_HyperDimension_2_5D.exe"
    exe.write_bytes(b"stub")
    found_exe, found_project = graph._find_artifact_paths({
        "query": "construis le jeu",
        "results": [f"[godot] ✅ EXE exporté: {exe} projet {project}"],
    })
    assert found_exe == str(exe)
    assert found_project == str(project)


def test_deterministic_render_check_rejects_blank_and_accepts_real_render(tmp_path):
    blank = tmp_path / "blank.png"
    Image.fromarray(np.zeros((720, 1280, 3), dtype=np.uint8)).save(blank)
    assert not deterministic_render_check(blank)["passed"]

    gradient = np.linspace(20, 235, 1280 * 720, dtype=np.uint8).reshape(720, 1280)
    shot = np.dstack([gradient, (gradient * 0.7).astype(np.uint8), (gradient * 0.4).astype(np.uint8)])
    reference = tmp_path / "arena_hd.png"
    Image.fromarray(shot[::4, ::4]).save(reference)
    screenshot = tmp_path / "game_window.png"
    Image.fromarray(shot).save(screenshot)
    result = deterministic_render_check(screenshot, [reference])
    assert result["passed"]
    assert result["histogram_similarity"] >= 0.10


def test_validate_rejects_stale_exe(tmp_path, monkeypatch):
    exe = tmp_path / "old.exe"
    exe.write_bytes(b"stub")
    import os
    os.utime(exe, (0, 0))
    monkeypatch.setattr(graph, "_find_artifact_paths", lambda state: (str(exe), str(tmp_path)))
    out = graph.validate({"started_at": time.time(), "query": "q", "results": [], "plan": []})
    assert out["visual_validation"]["status"] == "skipped_stale"
    assert out["verdict"] == "revise"


def test_validate_skips_when_already_validated():
    assert graph.validate({
        "visual_validation": {"status": "ok"}, "query": "q", "results": [], "plan": [],
    }) == {}


def test_validate_schedules_repair_when_vision_fails(tmp_path, monkeypatch):
    exe = tmp_path / "game.exe"
    exe.write_bytes(b"stub")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(graph, "_find_artifact_paths", lambda state: (str(exe), str(project)))
    monkeypatch.setattr(graph, "validate_game_render", lambda **kwargs: {
        "passed": False,
        "screenshot": str(project / "validation" / "game_window.png"),
        "capture": "",
        "checks": {"passed": False},
        "vision": {"match": False, "reasons": "ce n'est pas le bon jeu"},
    })
    out = graph.validate({
        "query": "reproduis le jeu",
        "results": [],
        "plan": [{"id": 1, "task": "build", "agent": "godot", "depends_on": []}],
        "revisions": 0,
        "max_revisions": 2,
        "tokens_used": 0,
    })
    assert out["visual_validation"]["status"] == "repair_scheduled"
    assert out["plan"][-1]["agent"] == "godot"
    assert "build_snes_25d_game" in out["plan"][-1]["task"]
    assert out["revisions"] == 1
