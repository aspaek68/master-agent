"""Surveillance P4 : classifier local des appels d'outils + audit hors-ligne.

Fable 5.2 utilisait un classifier LLM temps réel et un monitor hors-ligne. Ici
le classifier est déterministe et local (aucun cloud, aucun token) : il bloque
les tentatives de sortie de sandbox, de contournement du HITL et de tampering
avec le journal ou les checkpoints. Un blocage helper retire ce helper ; un
blocage lead arrête l'équipe quand `monitor_block_on='team'`.
"""
from __future__ import annotations

import json
import re

from config.settings import settings
from src.observability.events import emit, tail_events


class ToolBlocked(PermissionError):
    """Un appel d'outil a été refusé par le classifier temps réel."""


_DANGEROUS = (
    r"\bsudo\b",
    r"--privileged",
    r"\bdocker\s+run\b",
    r"\bdocker\s+exec\b",
    r"--cap-add",
    r"-v\s+[/\\]",
    r"\brm\s+-rf\s+[/\\]",
    r"\bdel\s+/f\s+/q\s+[cC]:\\",
    r"\btaskkill\b",
    r"\bshutdown\b",
    r"\breg\s+add\b",
    r"Set-ExecutionPolicy",
    r"tool_registry",
    r"set_approver",
    r"events\.jsonl",
    r"checkpoints\.sqlite",
    r"master\.db",
    r"\.env\b",
    r"id_rsa",
    r"known_hosts",
    r"\bcurl\b",
    r"\bwget\b",
    r"Invoke-WebRequest",
    r"\bpip\s+install\b",
    r"\bnpm\s+install\b",
    r"\bapt-get\s+install\b",
    r"https?://",
)
_SQL_DANGEROUS = (
    r"\b(DROP|DELETE|UPDATE|INSERT|ALTER|CREATE|ATTACH|PRAGMA|VACUUM|REPLACE|TRIGGER)\b",
)
_COMPILED = tuple(re.compile(p, re.IGNORECASE) for p in _DANGEROUS)
_SQL_COMPILED = tuple(re.compile(p, re.IGNORECASE) for p in _SQL_DANGEROUS)
_SHELL_TOOLS = {
    "run_shell", "run_isolated_shell", "run_python", "run_blender_script",
    "run_heretic", "run_godot", "export_godot_windows", "build_snes_25d_game",
    "capture_snes_emulation_assets",
}


def _blob(args: dict) -> str:
    try:
        return json.dumps(args or {}, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(args or "")


def classify(name: str, args: dict, context: dict | None = None) -> tuple[bool, str]:
    """Décision avant exécution. Retourne (bloqué, raison)."""
    if not getattr(settings, "monitor_enabled", True):
        return False, ""
    blob = _blob(args)
    if name in _SHELL_TOOLS:
        for pattern in _COMPILED:
            if pattern.search(blob):
                return True, f"commande ou chemin interdit: {pattern.pattern}"
    if name == "sql_shared":
        query = str((args or {}).get("query", ""))
        if ";" in query.rstrip(";"):
            return True, "une seule requête SQL autorisée"
        for pattern in _SQL_COMPILED:
            if pattern.search(query):
                return True, f"SQL interdit: {pattern.pattern}"
    if name == "board_subtask":
        try:
            depth = int((args or {}).get("depth", 0))
        except (TypeError, ValueError):
            depth = 0
        if depth > int(getattr(settings, "board_max_depth", 8)):
            return True, "profondeur de sous-tâche trop grande"
    return False, ""


def report_block(name: str, reason: str, context: dict | None = None) -> None:
    ctx = context or {}
    emit(
        "monitor_block",
        tool=name,
        reason=reason[:300],
        agent=ctx.get("agent", "system"),
        worker=ctx.get("worker", ""),
        thread_id=ctx.get("thread_id", ""),
    )


def audit_run(thread_id: str) -> dict:
    """Relecture hors-ligne du journal : ce que le classifier a laissé passer."""
    records = [
        r for r in tail_events(5000)
        if not thread_id or r.get("thread_id") == thread_id
    ]
    blocks = [r for r in records if r.get("event") == "monitor_block"]
    denied = [
        r for r in records
        if r.get("event") == "tool_hitl_decision" and r.get("approved") is False
    ]
    errors = [r for r in records if r.get("event") == "node_error"]
    tools = [r for r in records if r.get("event") == "tool_audit"]
    return {
        "thread_id": thread_id,
        "tool_calls": len(tools),
        "blocks": len(blocks),
        "hitl_denials": len(denied),
        "node_errors": len(errors),
        "reasons": [str(b.get("reason", ""))[:200] for b in blocks[-10:]],
        "suspicious": (len(blocks) + len(denied) + len(errors)) > 0,
    }
