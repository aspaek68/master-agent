"""Doctor / provisioning hors-ligne du Master Agent.

Objectif : `python main.py --doctor` dit exactement ce qui manque pour tourner
sans clé API, et `--provision` installe uniquement des outils libres (modèles
Ollama + .env sans clé). Aucune valeur de clé n'est jamais affichée.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from config.settings import settings

ROOT = Path(__file__).resolve().parents[1]
ENV_EXAMPLE = ROOT / ".env.example"
ENV_FILE = ROOT / ".env"

# Modules nécessaires au démarrage réel du CLI / de l'UI Streamlit. Les gros
# paquets optionnels (torch, transformers, playwright) ne sont pas exigés.
REQUIRED_MODULES = (
    "numpy", "PIL", "cv2", "requests", "pydantic", "pydantic_settings",
    "dotenv", "langchain_core", "langchain", "langgraph",
    "langgraph.checkpoint.sqlite", "langchain_ollama", "streamlit",
)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""


def _tool_checks() -> list[Check]:
    candidates = {
        "Godot": [os.getenv("GODOT_PATH", ""), str(ROOT / "tools" / "godot.exe")],
        "Mesen": [str(ROOT / "tools" / "mesen2" / "Mesen.exe")],
        "Real-ESRGAN": [settings.realesrgan_path],
        "PSXPackager": [settings.psxpackager_path],
        "Docker (optionnel)": [shutil.which("docker") or ""],
        "Blender (optionnel)": [settings.blender_path],
    }
    out: list[Check] = []
    for name, paths in candidates.items():
        found = next((p for p in paths if p and Path(p).exists()), "")
        out.append(Check(
            name=name,
            ok=bool(found),
            detail=found or "introuvable",
            fix="" if name.endswith("(optionnel)") else "Placez l'outil dans tools/ ou réglez son chemin dans .env",
        ))
    return out


def _module_checks() -> list[Check]:
    checks: list[Check] = []
    for name in REQUIRED_MODULES:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        checks.append(Check(
            name=f"module {name}", ok=found,
            detail="installé" if found else "manquant",
            fix="pip install -r requirements.txt" if not found else "",
        ))
    return checks


def _ollama_checks() -> tuple[list[Check], list[str]]:
    try:
        from src.llm.router import probe_local_servers

        servers = probe_local_servers()
    except Exception as exc:  # routeur non importable : on le dit sans casser le doctor
        return [Check(name="Ollama", ok=False, detail=f"sonde indisponible: {str(exc)[:120]}",
                      fix="Lancez Ollama puis `doctor` à nouveau")], []
    models = list(servers.get("ollama", []))
    checks = [Check(
        name="Ollama",
        ok=bool(models),
        detail=f"{len(models)} modèle(s) detecté(s)" if models else "serveur absent ou aucun modèle",
        fix="Lancez Ollama puis `ollama pull llama3.2:3b`" if not models else "",
    )]
    available = {m.split(":")[0] for m in models}
    required = list(getattr(settings, "provision_models", []) or [])
    for role_model in (settings.model_brain, settings.model_coder, settings.model_fast, settings.model_embed):
        if role_model and role_model not in required:
            required.append(role_model)
    missing = [m for m in dict.fromkeys(required) if m.split(":")[0] not in available]
    checks.append(Check(
        name="Modèles Ollama",
        ok=not missing and bool(models),
        detail=("manquants: " + ", ".join(missing)) if missing else "modèles requis présents",
        fix="python main.py --provision" if missing and models else ("Lancez Ollama d'abord" if missing else ""),
    ))
    return checks, models


def _key_checks() -> list[Check]:
    names = ("groq_api_key", "deepseek_api_key", "openrouter_api_key",
             "requesty_api_key", "huggingface_api_key")
    present = [n for n in names if getattr(settings, n, "")]
    return [Check(
        name="Clés API",
        ok=True,
        detail=("aucune clé requise — mode hors-ligne" if getattr(settings, "offline_only", True)
                else f"{len(present)} clé(s) configurée(s) (valeurs masquées)"),
    )]


def run_doctor() -> dict:
    """Retourne un rapport sérialisable : checks, modèles, verdict."""
    checks: list[Check] = []
    checks.append(Check(
        name="Python", ok=sys.version_info >= (3, 10),
        detail=f"{sys.version.split()[0]} ({'bundle' if getattr(sys, 'frozen', False) else 'système'})",
    ))
    checks.append(Check(
        name="Mode réseau", ok=bool(getattr(settings, "offline_only", True)),
        detail=("offline-first (cloud désactivé, zéro clé requise)"
                if getattr(settings, "offline_only", True) else "cloud autorisé explicitement"),
        fix="OFFLINE_ONLY=true" if not getattr(settings, "offline_only", True) else "",
    ))
    ollama_checks, models = _ollama_checks()
    checks.extend(ollama_checks)
    checks.extend(_module_checks())
    checks.extend(_tool_checks())
    checks.extend(_key_checks())
    # Les outils optionnels ne font pas échouer le doctor.
    fatal = [c for c in checks if not c.ok and not c.name.endswith("(optionnel)")]
    return {
        "ok": not fatal,
        "checks": [asdict(c) for c in checks],
        "ollama_models": models,
        "summary": f"{len(checks) - len(fatal)}/{len(checks)} contrôles OK",
    }


def format_doctor(report: dict) -> str:
    lines = ["=== Master Agent — doctor ===", report.get("summary", "")]
    for c in report.get("checks", []):
        mark = "OK  " if c.get("ok") else "MANQUE"
        line = f"[{mark}] {c['name']}: {c.get('detail', '')}"
        if c.get("fix") and not c.get("ok"):
            line += f"  -> {c['fix']}"
        lines.append(line)
    lines.append("")
    return "\n".join(lines)


def _ollama_bin() -> str:
    return os.getenv("OLLAMA_BIN") or shutil.which("ollama") or ""


def provision(only: list[str] | None = None, pull_fn=None, timeout: int = 900) -> dict:
    """Provisionne uniquement du libre : .env sans clé + modèles Ollama manquants.

    `pull_fn(model)` est surchargeable pour les tests. Les outils binaires ne sont
    pas téléchargés automatiquement : le doctor indique où les placer (licences
    et sources vérifiées par l'utilisateur).
    """
    actions: list[str] = []
    if not ENV_FILE.exists() and ENV_EXAMPLE.exists():
        text = ENV_EXAMPLE.read_text(encoding="utf-8", errors="replace")
        # On ne copie aucune clé : l'exemple n'en contient pas de réelle.
        ENV_FILE.write_text(text, encoding="utf-8")
        actions.append(f".env créé depuis {ENV_EXAMPLE.name} (aucune clé requise)")
    else:
        actions.append(".env déjà présent (inchangé)")

    _, models = _ollama_checks()
    available = {m.split(":")[0] for m in models}
    wanted = list(only or getattr(settings, "provision_models", []) or [])
    if not _ollama_bin():
        actions.append("ollama introuvable : lancez/installlez Ollama avant de tirer les modèles")
        return {"ok": False, "actions": actions}
    pull = pull_fn or (lambda model: subprocess.run(
        [_ollama_bin(), "pull", model], check=False, timeout=timeout,
        capture_output=True, text=True,
    ))
    for model in dict.fromkeys(wanted):
        if model.split(":")[0] in available:
            actions.append(f"déjà présent: {model}")
            continue
        try:
            result = pull(model)
            rc = getattr(result, "returncode", 0)
            actions.append(f"{'OK' if rc == 0 else 'ÉCHEC'}: ollama pull {model}" +
                           (f" ({str(getattr(result, 'stderr', ''))[:120]})" if rc else ""))
        except Exception as exc:
            actions.append(f"ÉCHEC: ollama pull {model} — {str(exc)[:120]}")
    return {"ok": all(not a.startswith("ÉCHEC") and "introuvable" not in a for a in actions),
            "actions": actions}


def format_provision(report: dict) -> str:
    return "=== Provisioning ===\n" + "\n".join("- " + a for a in report.get("actions", [])) + "\n"


def to_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)
