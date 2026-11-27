"""Sandbox Docker pour exécution de code non fiable (optionnel)."""
from __future__ import annotations

import subprocess
from config.settings import settings


def run_in_docker(code: str, image: str = "python:3.12-slim") -> str:
    """Exécute du code dans un conteneur Docker éphémère, sans réseau."""
    cmd = [
        "docker", "run", "--rm", "-i",
        "--network", "none",
        "--memory", "512m",
        "--cpus", "1",
        image, "python", "-",
    ]
    try:
        r = subprocess.run(cmd, input=code, capture_output=True, text=True, timeout=settings.sandbox_timeout)
        out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        return (out[:8000] or "(aucune sortie)") + (f"\n[EXIT {r.returncode}]" if r.returncode != 0 else "")
    except FileNotFoundError:
        return "Docker non disponible — fallback subprocess local."
    except Exception as e:
        return f"Erreur: {e}"