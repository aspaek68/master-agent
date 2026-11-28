"""Exécution de code Python : sandbox Docker obligatoire (P2), sans fallback silencieux."""
from __future__ import annotations

from langchain_core.tools import tool

from src.safety.sandbox import run_in_docker


@tool
def run_python(code: str) -> str:
    """Exécute du code Python dans un conteneur Docker sans réseau et retourne stdout/stderr."""
    return run_in_docker(code)
