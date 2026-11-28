"""Contrats P7 : ZIP collé dans l'agent, sans contrôle licence à l'ingestion.

Les seules vérifications sont techniques (zip-slip, zip-bomb, liens, quotas).
La distribution reste bloquée par `audit_assets(strict=True)`. Aucun LLM, réseau
ou Docker dans ces tests.
"""
from __future__ import annotations

import base64
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from src.observability import events
from src.orchestrator import graph
from src.safety.asset_policy import audit_assets
from src.tools import zip_ingest


class EmptyBoard:
    def search_facts(self):
        return []

    def claims_context(self, thread_id):
        return ""

    def board_context(self, thread_id):
        return ""


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "root_dir", tmp_path)
    monkeypatch.setattr(settings, "zip_ingest_dir", str(tmp_path / "zips"))
    monkeypatch.setattr(settings, "zip_ingest_enabled", True)
    monkeypatch.setattr(settings, "hierarchical_memory", False)
    yield


def make_zip(path: Path, files: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


# ---- Ingestion libre ----

def test_ingestion_accepts_plain_zip_without_license_check(tmp_path):
    src = make_zip(tmp_path / "in.zip", {"hello.txt": b"bonjour"})
    out = tmp_path / "out"
    result = zip_ingest.ingest_zip(str(src), dest=str(out))
    assert result["ok"] is True
    assert result["license_checked"] is False
    assert (out / "hello.txt").read_text(encoding="utf-8") == "bonjour"
    assert result["warnings"] == []


def test_rom_inside_zip_is_flagged_but_not_blocked(tmp_path):
    src = make_zip(tmp_path / "dbz.zip", {"rom/Dragon Ball Z.sfc": b"\x00" * 64})
    result = zip_ingest.ingest_zip(str(src), dest=str(tmp_path / "out"))
    assert result["ok"] is True
    assert result["license_checked"] is False
    assert result["sensitive"]
    assert any("NE PAS DISTRIBUER" in w for w in result["warnings"])
    assert Path(result["notice"]).is_file()


def test_traversal_member_is_skipped(tmp_path):
    src = make_zip(tmp_path / "evil.zip", {"../dehors.txt": b"x"})
    out = tmp_path / "out"
    result = zip_ingest.ingest_zip(str(src), dest=str(out))
    assert result["ok"] is True
    assert result["files"] == []
    assert any("traversée" in s for s in result["skipped"])
    assert not (tmp_path / "dehors.txt").exists()


def test_windows_absolute_member_is_skipped(tmp_path):
    src = make_zip(tmp_path / "win.zip", {"C:/evil.txt": b"x"})
    result = zip_ingest.ingest_zip(str(src), dest=str(tmp_path / "out"))
    assert result["ok"] is True
    assert any("absolu" in s for s in result["skipped"])


def test_zip_bomb_ratio_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "zip_max_ratio", 3)
    src = make_zip(tmp_path / "bomb.zip", {"gros.txt": b"A" * 5000})
    result = zip_ingest.ingest_zip(str(src), dest=str(tmp_path / "out"))
    assert result["ok"] is True
    assert result["files"] == []
    assert any("ratio" in s for s in result["skipped"])


def test_entry_cap_rejects_large_archives(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "zip_max_entries", 1)
    src = make_zip(tmp_path / "many.zip", {"a.txt": b"a", "b.txt": b"b"})
    result = zip_ingest.ingest_zip(str(src), dest=str(tmp_path / "out"))
    assert result["ok"] is False
    assert "trop d'entrées" in result["error"]


def test_invalid_archive_returns_error_without_raising(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"ceci n'est pas un zip")
    result = zip_ingest.ingest_zip(str(bad), dest=str(tmp_path / "out"))
    assert result["ok"] is False
    assert "invalide" in result["error"]


def test_ingestion_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "zip_ingest_enabled", False)
    src = make_zip(tmp_path / "in.zip", {"a.txt": b"a"})
    result = zip_ingest.ingest_zip(str(src), dest=str(tmp_path / "out"))
    assert result["ok"] is False
    assert "désactivée" in result["error"]


# ---- Collage (chemin ou base64) ----

def test_resolve_accepts_path_and_base64(tmp_path):
    src = make_zip(tmp_path / "in.zip", {"a.txt": b"a"})
    assert zip_ingest.resolve_zip_input(str(src)) == str(src.resolve())
    payload = base64.b64encode(src.read_bytes()).decode("ascii")
    resolved = zip_ingest.resolve_zip_input(payload)
    assert Path(resolved).is_file()
    assert Path(resolved).read_bytes().startswith(b"PK")


def test_resolve_rejects_garbage(tmp_path):
    with pytest.raises(ValueError):
        zip_ingest.resolve_zip_input(str(tmp_path / "inexistant.zip"))
    with pytest.raises(ValueError):
        zip_ingest.resolve_zip_input("pas un zip")


def test_ingest_bytes_accepts_uploaded_zip(tmp_path):
    src = make_zip(tmp_path / "in.zip", {"upload.txt": b"ok"})
    result = zip_ingest.ingest_bytes(src.read_bytes(), filename="upload.zip",
                                     dest=str(tmp_path / "out"))
    assert result["ok"] is True
    assert (tmp_path / "out" / "upload.txt").read_text(encoding="utf-8") == "ok"


# ---- Intégration au graphe ----

def test_graph_node_ingests_once_and_is_idempotent(tmp_path, monkeypatch):
    src = make_zip(tmp_path / "in.zip", {"scene.txt": b"scene"})
    monkeypatch.setattr(settings, "zip_ingest_dir", str(tmp_path / "zips"))
    state = {"thread_id": "p7", "zip_path": str(src)}
    first = graph.ingest_zip_input(state)
    assert first["zip_manifest"]["ok"] is True
    assert graph.ingest_zip_input({**state, **first}) == {}
    assert any(e.get("event") == "zip_input" for e in events.tail_events(20))


def test_graph_node_reingests_when_a_new_zip_is_pasted(tmp_path, monkeypatch):
    """Un nouveau ZIP sur le même thread ne doit pas réutiliser l'ancien manifest."""
    monkeypatch.setattr(settings, "zip_ingest_dir", str(tmp_path / "zips"))
    first_zip = make_zip(tmp_path / "old.zip", {"old.txt": b"ancien"})
    second_zip = make_zip(tmp_path / "new.zip", {"Dragon Ball Z.sfc": b"\x00" * 64})
    state = {"thread_id": "p7", "zip_path": str(first_zip)}
    first = graph.ingest_zip_input(state)
    second = graph.ingest_zip_input({**state, **first, "zip_path": str(second_zip)})
    assert second["zip_manifest"]["ok"] is True
    assert second["zip_input"] == str(second_zip)
    assert second["zip_manifest"]["source"] == str(second_zip.resolve())
    assert "Dragon Ball Z.sfc" in second["zip_manifest"]["files"]
    assert graph.ingest_zip_input({**state, **second, "zip_path": str(second_zip)}) == {}


def test_load_memory_describes_ingested_zip(monkeypatch):
    monkeypatch.setattr(graph, "memory", EmptyBoard())
    out = graph.load_memory({
        "thread_id": "p7",
        "query": "q",
        "zip_manifest": {
            "ok": True, "dest": "C:/temp/zip", "entries": 2,
            "files": ["a.png", "b.wav"],
            "warnings": ["NE PAS DISTRIBUER"], "notice": "C:/temp/zip/ZIP_NOTICE.md",
        },
    })
    assert "ZIP COLLÉ" in out["memory"]
    assert "C:/temp/zip" in out["memory"]
    assert "NE PAS DISTRIBUER" in out["memory"]


def test_initial_state_carries_zip_path():
    state = graph._initial_state("q", zip_path="C:/temp/in.zip")
    assert state["zip_path"] == "C:/temp/in.zip"
    assert "zip_manifest" not in state


# ---- La distribution reste stricte ----

def test_strict_distribution_still_blocks_extracted_assets(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "asset_policy_strict", False)
    project = tmp_path / "project"
    project.mkdir()
    (project / "rom.bin").write_bytes(b"\x00" * 32)
    report = audit_assets.invoke({"project_dir": str(project), "strict": True})
    assert "AUDIT STRICTE" in report
    assert "livraison bloquée" in report
