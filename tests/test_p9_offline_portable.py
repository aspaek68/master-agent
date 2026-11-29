"""Contrats P9 : offline-first, doctor, portabilité, autonomie et assets tracés."""
from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.settings import settings
from src import doctor
from src.llm import router
from src.orchestrator import dynamic_planner
from src.orchestrator import graph
from src.safety import asset_ledger
from src.tools import zip_ingest
from src.ui.native_app import format_event


def test_offline_only_blocks_cloud_even_with_keys(monkeypatch):
    monkeypatch.setattr(settings, "offline_only", True)
    monkeypatch.setattr(settings, "groq_api_key", "fake-key")
    assert router._provider_available("groq", "high", "brain") is False
    assert router._provider_available("ollama", "high", "brain") is True
    monkeypatch.setattr(settings, "offline_only", False)
    assert router._provider_available("groq", "high", "brain") is True


def test_doctor_report_is_serializable_and_hides_keys():
    report = doctor.run_doctor()
    payload = doctor.to_json(report)
    assert set(("ok", "checks", "ollama_models", "summary")) <= set(report)
    assert "fake-key" not in payload
    assert any(c["name"] == "Clés API" for c in report["checks"])
    assert "=== Master Agent" in doctor.format_doctor(report)


def test_provision_uses_injectable_pull_and_never_copies_keys(tmp_path, monkeypatch):
    example = tmp_path / ".env.example"
    example.write_text("OFFLINE_ONLY=true\nGROQ_API_KEY=\n", encoding="utf-8")
    env_file = tmp_path / ".env"
    monkeypatch.setattr(doctor, "ENV_EXAMPLE", example)
    monkeypatch.setattr(doctor, "ENV_FILE", env_file)
    monkeypatch.setattr(doctor, "_ollama_bin", lambda: "ollama")
    monkeypatch.setattr(doctor, "_ollama_checks", lambda: ([], ["llama3.2:3b"]))
    pulled: list[str] = []

    def fake_pull(model):
        pulled.append(model)
        return type("R", (), {"returncode": 0, "stderr": ""})()

    out = doctor.provision(only=["nomic-embed-text", "llama3.2:3b"], pull_fn=fake_pull)
    assert out["ok"] is True
    assert pulled == ["nomic-embed-text"]
    assert env_file.exists() and "GROQ_API_KEY=" in env_file.read_text(encoding="utf-8")


def test_native_format_event_bounded_and_readable():
    line = format_event("validate", {"status": "ok", "_internal": 1,
                                     "final_answer": "réponse\n courte"})
    assert "validate" in line and "final_answer" in line
    assert "_internal" not in line
    assert "\n" not in line


def test_native_check_flag_exits_zero():
    out = subprocess.run([sys.executable, str(ROOT / "main.py"), "--native", "--check"],
                         cwd=str(ROOT), capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-400:]
    assert "native-check" in out.stdout


def test_dynamic_planner_adds_repair_without_llm():
    exe = "C:/fake/game.exe"
    out = dynamic_planner.adapt_plan(
        {"plan": [{"id": 1, "task": "build", "agent": "godot"}], "revisions": 0, "max_revisions": 2},
        reasons="rendu noir", project_path="C:/fake", exe=exe, add_repair=True,
    )
    assert out["visual_validation"]["status"] == "repair_scheduled"
    assert out["revisions"] == 1
    assert out["plan"][-1]["id"] == 2 and out["plan"][-1]["agent"] == "godot"
    assert "build_snes_25d_game" in out["plan"][-1]["task"]


def test_dynamic_planner_stops_at_revision_limit():
    out = dynamic_planner.adapt_plan(
        {"plan": [], "revisions": 2, "max_revisions": 2},
        reasons="rendu noir", add_repair=True,
    )
    assert out["verdict"] == "revise" and "plan" not in out


def test_graph_validate_uses_dynamic_planner(monkeypatch, tmp_path):
    exe = tmp_path / "game.exe"
    exe.write_bytes(b"stub")
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(graph, "_find_artifact_paths", lambda state: (str(exe), str(project)))
    monkeypatch.setattr(graph, "validate_game_render", lambda **kwargs: {
        "passed": False, "vision": {"reasons": "mauvais rendu"}, "warnings": [],
    })
    out = graph.validate({"query": "q", "results": [], "plan": [],
                          "revisions": 0, "max_revisions": 2, "tokens_used": 0})
    assert out["visual_validation"]["status"] == "repair_scheduled"
    assert out["plan"][0]["agent"] == "godot"


def test_asset_ledger_marks_zip_content_local_only(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "zip_ingest_dir", str(tmp_path / "ingest"))
    archive = tmp_path / "sample.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("game.smc", b"fake rom bytes")
    out = zip_ingest.ingest_zip(str(archive))
    assert out["ok"] is True
    assert out["ledger"] and Path(out["ledger"]).is_file()
    assert asset_ledger.is_distributable(out["dest"]) is False
    summary = asset_ledger.ledger_summary(out["dest"])
    assert "PROTOTYPE LOCAL" in summary
    data = json.loads(Path(out["ledger"]).read_text(encoding="utf-8"))
    assert data["entries"][0]["sha256"]
    assert data["local_only"] is True


def test_asset_ledger_distinguishes_safe_license(tmp_path):
    (tmp_path / "art.png").write_bytes(b"png")
    asset_ledger.write_ledger(tmp_path, "creator.png", ["art.png"],
                              license_name="CC0", local_only=False)
    assert asset_ledger.is_distributable(tmp_path) is True


def test_portable_launcher_uses_embedded_runtime_only(tmp_path):
    from scripts.build_portable import _launcher

    path = _launcher(tmp_path, "CLI.cmd", "")
    body = path.read_text(encoding="utf-8")
    assert "%~dp0runtime\\python.exe" in body
    assert "%~dp0app\\main.py" not in body  # cwd = app, on appelle main.py
    assert "main.py" in body
    assert "python " not in body.lower() or "%~dp0runtime" in body


def test_portable_build_never_copies_api_keys(tmp_path):
    from scripts.build_portable import build

    bundle = tmp_path / "bundle"
    build(bundle, with_tools=False)
    manifest = json.loads((bundle / ".portable-manifest.json").read_text(encoding="utf-8"))
    assert manifest["api_keys_copied"] is False
    assert manifest["launchers"] == ["UI.cmd", "CLI.cmd", "Doctor.cmd"]
    assert (bundle / "app" / ".env").exists()
    assert (bundle / "runtime" / "python.exe").exists()
    real_env = (ROOT / ".env").read_text(encoding="utf-8", errors="replace")
    copied = (bundle / "app" / ".env").read_text(encoding="utf-8")
    if "GROQ_API_KEY=" in real_env:
        secret = [l for l in real_env.splitlines() if l.startswith("GROQ_API_KEY=")][0]
        if secret and secret.split("=", 1)[1].strip():
            assert secret not in copied
