"""Sandbox Docker pour exécution de code non fiable (P2 : obligatoire par défaut)."""
from __future__ import annotations

import subprocess

from config.settings import settings


class SandboxUnavailable(RuntimeError):
    """Docker n'est pas disponible alors que la politique l'exige."""


def run_in_docker(code: str, image: str | None = None) -> str:
    """Exécute du code dans un conteneur Docker éphémère, sans réseau.

    En P2 il n'y a plus de repli silencieux sur le subprocess local : si
    `settings.docker_required` est vrai et que Docker échoue, on lève
    `SandboxUnavailable`. Le fallback local reste disponible uniquement si
    l'utilisateur désactive explicitement l'option.
    """
    image = image or getattr(settings, "docker_image", "python:3.12-slim")
    cmd = [
        "docker", "run", "--rm", "-i",
        "--network", "none",
        "--memory", getattr(settings, "docker_memory", "512m"),
        "--cpus", getattr(settings, "docker_cpus", "1"),
        image, "python", "-",
    ]
    try:
        r = subprocess.run(cmd, check=False, input=code, capture_output=True, text=True,
                           timeout=settings.sandbox_timeout)
    except FileNotFoundError as exc:
        if getattr(settings, "docker_required", True):
            raise SandboxUnavailable("Docker requis mais introuvable (docker_required=True).") from exc
        return "Docker non disponible — fallback subprocess local."
    except Exception as exc:
        if getattr(settings, "docker_required", True):
            raise SandboxUnavailable(f"Docker requis mais indisponible : {exc}") from exc
        return f"Erreur: {exc}"
    out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
    return (out[:8000] or "(aucune sortie)") + (f"\n[EXIT {r.returncode}]" if r.returncode != 0 else "")
