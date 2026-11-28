"""Outil pour lancer Godot 4 (headless) et vérifier des projets."""
from __future__ import annotations

import subprocess
from pathlib import Path

from langchain_core.tools import tool

import os

GODOT_EXE = Path(os.getenv("GODOT_PATH", str(Path(__file__).resolve().parents[3] / "tools" / "godot.exe")))


@tool
def run_godot(project_dir: str, scene: str = "main.tscn") -> str:
    """Lance Godot 4 en mode headless pour vérifier un projet (compilation, erreurs)."""
    if not GODOT_EXE.exists():
        return f"Godot non trouvé à {GODOT_EXE}. Installez Godot 4 dans tools/godot.exe"
    try:
        r = subprocess.run(
            [str(GODOT_EXE), "--headless", "--quit", "--path", project_dir],
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        if r.returncode != 0:
            out += f"\n[EXIT CODE {r.returncode}]"
        return out[:8000] or "(aucune sortie — projet valide)"
    except subprocess.TimeoutExpired:
        return "TIMEOUT (2 min)"
    except Exception as e:
        return f"Erreur: {e}"


@tool
def create_godot_project(project_dir: str, name: str = "MonJeu") -> str:
    """Crée la structure de base d'un projet Godot 4."""
    p = Path(project_dir)
    p.mkdir(parents=True, exist_ok=True)
    # project.godot
    (p / "project.godot").write_text(
        f'[application]\nconfig/name="{name}"\nrun/main_scene="res://main.tscn"\n',
        encoding="utf-8",
    )
    return f"Projet Godot '{name}' créé dans {p}"