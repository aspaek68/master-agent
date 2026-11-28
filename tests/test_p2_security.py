"""Contrats P2 : routeur local-first, circuit-breaker, sandbox, registre, verifiers."""
from __future__ import annotations

import sys
import time
import wave
from pathlib import Path

import pytest
from langchain_core.tools import tool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from src.llm import health, router
from src.orchestrator import graph
from src.safety import sandbox, tool_registry, verifiers
from src.tools import visual_validation_tool as vv


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "root_dir", tmp_path)
    health._HEALTH.clear()
    health._MODELS.clear()
    health.reset_breakers()
    tool_registry.set_approver(None)
    yield
    tool_registry.set_approver(None)


def test_health_cache_avoids_repeated_probes():
    calls = []
    health._HEALTH.clear()
    for _ in range(3):
        assert health.cached_health("ollama", "http://local/api/tags", lambda: calls.append(1) or True)
    assert len(calls) == 1


def test_circuit_breaker_opens_and_recovers(monkeypatch):
    monkeypatch.setattr(settings, "circuit_breaker_threshold", 2)
    monkeypatch.setattr(settings, "circuit_breaker_cooldown", 1)
    assert not health.is_open("groq")
    health.record_failure("groq")
    health.record_failure("groq")
    assert health.is_open("groq")
    time.sleep(1.05)
    assert not health.is_open("groq")
    health.record_success("groq")
    assert health.breaker_state() == {}


def test_router_is_local_first_and_skips_open_provider(monkeypatch):
    monkeypatch.setattr(settings, "llm_local_first", True)
    health.record_failure("groq")
    health.record_failure("groq")
    seen = []
    monkeypatch.setattr(router, "_provider_available", lambda name, effort, role: name != "groq")
    monkeypatch.setattr(router, "_build_provider", lambda name, role, effort, model, ctx, temp: seen.append(name) or object())
    router.get_llm("brain", "high")
    assert seen[0] in ("ollama", "jan", "lmstudio")
    assert "groq" not in seen

    seen.clear()
    monkeypatch.setattr(router, "_provider_available", lambda name, effort, role: name == "ollama")
    router.get_llm("brain", "high")
    assert seen == ["ollama"]  # filet de sécurité local


def test_sandbox_requires_docker_by_default(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(sandbox.subprocess, "run", missing)
    monkeypatch.setattr(settings, "docker_required", True)
    with pytest.raises(sandbox.SandboxUnavailable):
        sandbox.run_in_docker("print(1)")
    monkeypatch.setattr(settings, "docker_required", False)
    assert "fallback" in sandbox.run_in_docker("print(1)").lower()


def test_tool_registry_preserves_schema_and_enforces_hitl(tmp_path):
    @tool
    def run_shell(command: str) -> str:
        """Shell de test."""
        return "executed:" + command

    base = run_shell
    wrapped = tool_registry.wrap_tool(base)
    assert wrapped.name == "run_shell"
    assert wrapped.description == base.description
    assert wrapped.args_schema is base.args_schema
    assert tool_registry.risk_of("run_shell") == "high"

    tool_registry.set_approver(lambda name, args: name != "run_shell")
    with pytest.raises(PermissionError):
        wrapped.invoke({"command": "echo hi"})
    tool_registry.set_approver(lambda name, args: True)
    assert wrapped.invoke({"command": "echo hi"}) == "executed:echo hi"


def test_verifiers_detect_broken_artifacts(tmp_path):
    audio = tmp_path / "audio"
    audio.mkdir()
    with wave.open(str(audio / "ok.wav"), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(8000)
        f.writeframes(b"\x00\x00" * 100)
    (tmp_path / "project.godot").write_text("[application]", encoding="utf-8")
    (tmp_path / "main.gd").write_text("func _ready():\n\tprint('ok')\n", encoding="utf-8")
    (tmp_path / "main.tscn").write_text('[ext_resource path="res://missing.gd"]\n', encoding="utf-8")
    out = verifiers.run_verifiers(str(tmp_path / "game.exe"))
    assert out["checks"]["audio"]["ok"]
    assert out["checks"]["code"]["ok"]
    assert not out["checks"]["scene"]["ok"]
    assert "scene" in out["failed"]


def test_validate_game_render_exposes_verifiers(tmp_path, monkeypatch):
    shot = tmp_path / "shot.png"
    monkeypatch.setattr(vv, "call_tool", lambda tool, args: "capture ok")
    monkeypatch.setattr(vv, "deterministic_render_check", lambda p, refs: {"passed": True})
    monkeypatch.setattr(verifiers, "run_verifiers", lambda exe: {
        "passed": False, "failed": ["code"], "checks": {}, "project_dir": str(tmp_path),
    })

    class FakeVision:
        def validate(self, state):
            return {"match": None, "score": 0, "reasons": "vision indisponible"}

    result = vv.validate_game_render(str(tmp_path / "game.exe"), str(shot), vision_agent=FakeVision())
    assert result["passed"] is False
    assert "verifiers" in result
    assert any("verifiers" in w for w in result["warnings"])


def test_hitl_installs_and_restores_tool_approver(monkeypatch):
    monkeypatch.setattr(graph, "_run_master_hitl_body", lambda **kwargs: {"final_answer": "ok"})
    seen = []
    state = graph.run_master_hitl("q", tool_approver=lambda name, args: seen.append(name) or True)
    assert state["final_answer"] == "ok"
    assert tool_registry._APPROVER is None  # restauré après le run
    tool_registry.set_approver(lambda name, args: seen.append(name) or True)
    class DummyTool:
        name = "run_shell"

        def invoke(self, args):
            return "ok"

    assert tool_registry.call_tool(DummyTool(), {"command": "x"}) == "ok"
    assert seen[-1] == "run_shell"
