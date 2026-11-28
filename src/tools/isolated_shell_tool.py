"""Shell isolé par helper (P4) : conteneur dédié, sans réseau, identité taguée."""
from __future__ import annotations

from langchain_core.tools import tool

from src.safety.context import current_context
from src.safety.sandbox import run_in_agent_sandbox


@tool
def run_isolated_shell(command: str) -> str:
    """Exécute `command` dans le sandbox Docker propre à l'agent courant.

    Pas de réseau, utilisateur non privilégié, identité horodatée dans la
    réponse et dans le journal d'audit. Docker est obligatoire : aucun repli
    local silencieux.
    """
    ctx = current_context()
    thread_id = ctx.get("thread_id", "")
    if not thread_id:
        return "REFUSÉ: aucun thread_id dans le contexte d'exécution."
    worker = ctx.get("worker") or ctx.get("agent", "system")
    return run_in_agent_sandbox(worker, thread_id, command)
