"""Vérificateurs dédiés par type d'artifact (P2).

Complètent la validation visuelle : audio (WAV décodable), code (GDScript
cohérent) et scène (références `res://` résolubles). Un vérificateur qui ne
trouve pas son type d'artifact est marqué `skipped` et n'échoue pas le run.
"""
from __future__ import annotations

import re
import wave
from pathlib import Path


def _result(detail: str, ok: bool = True, skipped: bool = False) -> dict:
    return {"ok": ok, "skipped": skipped, "detail": detail[:300]}


def verify_audio(project_dir: Path) -> dict:
    wavs = sorted(project_dir.rglob("*.wav"))[:12]
    if not wavs:
        return _result("aucun WAV", skipped=True)
    bad = []
    for wav in wavs:
        try:
            with wave.open(str(wav), "rb") as f:
                if f.getnframes() <= 0:
                    bad.append(f"{wav.name}: vide")
        except Exception as exc:
            bad.append(f"{wav.name}: {str(exc)[:80]}")
    return _result(f"{len(wavs)} WAV, {len(bad)} invalides", ok=not bad) if bad else _result(f"{len(wavs)} WAV valides")


def verify_code(project_dir: Path) -> dict:
    project = project_dir / "project.godot"
    if not project.exists():
        return _result("project.godot absent", skipped=True)
    scripts = sorted(project_dir.rglob("*.gd"))[:12]
    if not scripts:
        return _result("aucun GDScript", skipped=True)
    problems = []
    for script in scripts:
        text = script.read_text(encoding="utf-8", errors="replace")
        if "func " not in text:
            problems.append(f"{script.name}: aucune fonction")
        if text.count("{") != text.count("}"):
            problems.append(f"{script.name}: accolades déséquilibrées")
    return _result(
        f"{len(scripts)} scripts, {len(problems)} problèmes" if problems else f"{len(scripts)} scripts OK",
        ok=not problems,
    )


def verify_scene(project_dir: Path) -> dict:
    scenes = sorted(project_dir.rglob("*.tscn"))[:8]
    if not scenes:
        return _result("aucune scène", skipped=True)
    missing = []
    pattern = re.compile(r'res://([^\s"\']+)')
    for scene in scenes:
        for raw_ref in pattern.findall(scene.read_text(encoding="utf-8", errors="replace")):
            ref = raw_ref.rstrip(",;)]")
            if not (project_dir / ref).exists():
                missing.append(f"{scene.name}: res://{ref}")
    return _result(
        f"{len(scenes)} scènes, {len(missing)} références manquantes" if missing else f"{len(scenes)} scènes OK",
        ok=not missing,
    )


def run_verifiers(exe_path: str) -> dict:
    """Déduit le dossier projet depuis l'EXE et agrège les trois vérificateurs."""
    candidate = Path(exe_path).with_suffix("")
    project_dir = candidate if candidate.is_dir() else candidate.parent
    checks = {
        "audio": verify_audio(project_dir),
        "code": verify_code(project_dir),
        "scene": verify_scene(project_dir),
    }
    failed = [name for name, c in checks.items() if not c["skipped"] and not c["ok"]]
    return {
        "project_dir": str(project_dir),
        "checks": checks,
        "passed": not failed,
        "failed": failed,
    }
