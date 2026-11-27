"""Exécution de code Python : Docker (si dispo) sinon subprocess isolé."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from langchain_core.tools import tool

from config.settings import settings
from src.safety.sandbox import run_in_docker


@tool
def run_python(code: str) -> str:
    """Exécute du code Python dans un sandbox (Docker si dispo, sinon subprocess) et retourne stdout/stderr."""
    # Tenter Docker d'abord
    try:
        out = run_in_docker(code)
        if "Docker non disponible" not in out:
            return out
    except Exception:
        pass
    # Fallback subprocess
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "script.py"
        f.write_text(code, encoding="utf-8")
        try:
            r = subprocess.run(
                [sys.executable, str(f)],
                capture_output=True,
                text=True,
                timeout=settings.sandbox_timeout,
                cwd=td,
            )
            out = (r.stdout or "") + ("\n[STDERR]\n" + r.stderr if r.stderr else "")
            if r.returncode != 0:
                out += f"\n[EXIT CODE {r.returncode}]"
            return out[:8000] or "(aucune sortie)"
        except subprocess.TimeoutExpired:
            return f"TIMEOUT après {settings.sandbox_timeout}s"
        except Exception as e:
            return f"Erreur: {e}"