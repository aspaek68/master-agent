"""Outils de manipulation de fichiers pour l'agent codeur."""
from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool

from config.settings import settings


@tool
def read_file(path: str) -> str:
    """Lit le contenu d'un fichier."""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")[:20000]
    except Exception as e:
        return f"Erreur: {e}"


@tool
def write_file(path: str, content: str) -> str:
    """Écrit du contenu dans un fichier (crée les dossiers parents)."""
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"OK: {p} ({len(content)} chars)"
    except Exception as e:
        return f"Erreur: {e}"


@tool
def list_dir(path: str) -> str:
    """Liste les fichiers/dossiers d'un répertoire."""
    try:
        p = Path(path)
        items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name))
        lines = [f"{'[D]' if x.is_dir() else '[F]'} {x.name}" for x in items[:200]]
        return "\n".join(lines) or "(vide)"
    except Exception as e:
        return f"Erreur: {e}"


@tool
def run_shell(command: str) -> str:
    """Exécute une commande shell (à utiliser avec prudence)."""
    import subprocess

    try:
        r = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=120, cwd=str(settings.root_dir))
        out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        return (out[:8000] or "(aucune sortie)") + (f"\n[EXIT {r.returncode}]" if r.returncode != 0 else "")
    except Exception as e:
        return f"Erreur: {e}"