"""Outils de coordination partagée (P3).

Ce sont les « outils généraux » du harness Fable : un shell SQL en lecture et
deux écritures bornées (note, sous-tâche). Les agents découvrent eux-mêmes les
tables et s'en servent pour revendiquer, découper et déposer leur travail.
Aucun cloud, aucun token, base SQLite locale.
"""
from __future__ import annotations

import json
import re

from langchain_core.tools import tool

from config.settings import settings
from src.memory.structured import StructuredMemory
from src.safety.context import current_context

_MEMORY: StructuredMemory | None = None
_ALLOWED_TABLES = frozenset(StructuredMemory.BOARD_TABLES) | {"claims", "facts"}


def _memory() -> StructuredMemory:
    global _MEMORY
    if _MEMORY is None:
        _MEMORY = StructuredMemory()
    return _MEMORY


@tool
def sql_shared(query: str, params_json: str = "[]") -> str:
    """SELECT borné sur la base de coordination partagée.

    Tables autorisées : announce, assign, notes, subtasks, landed, claims, facts.
    Une seule requête SELECT, sans INSERT/UPDATE/DELETE/PRAGMA, limitée à 200
    lignes et 256 KiB. Les paramètres sont un tableau JSON (binding SQLite).
    Exemple : sql_shared(query="SELECT id,title FROM subtasks WHERE status='open'", params_json="[]")
    """
    q = " ".join(str(query or "").split()).rstrip(";").strip()
    if not re.match(r"(?i)^select\b", q):
        return "REFUSÉ: une seule requête SELECT est autorisée."
    if ";" in q:
        return "REFUSÉ: une seule requête par appel."
    tables = re.findall(r"(?i)\b(?:from|join)\s+([a-z_][a-z0-9_]*)", q)
    if not tables or any(t.lower() not in _ALLOWED_TABLES for t in tables):
        return "REFUSÉ: table non autorisée. Tables: " + ", ".join(sorted(_ALLOWED_TABLES))
    if not re.search(r"(?i)\blimit\s+\d+", q):
        q += f" LIMIT {int(getattr(settings, 'board_max_rows', 200))}"
    try:
        params = json.loads(params_json or "[]")
    except (TypeError, ValueError) as exc:
        return f"REFUSÉ: params_json invalide ({exc})"
    if not isinstance(params, (list, tuple)):
        return "REFUSÉ: params_json doit être une liste."
    return _memory().query_shared(q, tuple(params))


@tool
def board_note(text: str) -> str:
    """Publie une note visible par tous les agents dans le tableau noir partagé."""
    ctx = current_context()
    thread_id = ctx.get("thread_id", "")
    if not thread_id:
        return "REFUSÉ: aucun thread_id dans le contexte d'exécution."
    nid = _memory().post_note(thread_id, ctx.get("worker") or ctx.get("agent", "agent"), text)
    return f"Note #{nid} publiée dans le tableau noir."


@tool
def board_subtask(title: str, detail: str = "", parent_id: int = 0, agent: str = "") -> str:
    """Découpe ton travail en une sous-tâche que n'importe quel helper peut revendiquer.

    `parent_id` permet de construire un arbre ; la profondeur est plafonnée.
    """
    ctx = current_context()
    thread_id = ctx.get("thread_id", "")
    if not thread_id:
        return "REFUSÉ: aucun thread_id dans le contexte d'exécution."
    sid = _memory().add_subtask(
        thread_id,
        title=title,
        detail=detail or title,
        parent_id=int(parent_id or 0),
        agent=agent or ctx.get("worker") or ctx.get("agent", ""),
    )
    if sid is None:
        return "REFUSÉ: parent introuvable ou profondeur maximale atteinte."
    return f"Sous-tâche #{sid} créée (parent={int(parent_id or 0)})."
