"""Registre d'outils P2 : niveaux de risque, audit, timeout et HITL optionnel.

Le wrapper est transparent pour LangChain : `.name`, `.description` et
`.args_schema` sont conservés, donc `bind_tools`, `_sanitize` et `tool_map`
continuent de fonctionner exactement comme avant.
"""
from __future__ import annotations

import threading
from collections.abc import Callable

from langchain_core.tools import StructuredTool

from config.settings import settings
from src.observability.events import emit
from src.safety import monitor
from src.safety.context import current_context

# Niveaux : low = lecture, medium = écriture/outils locaux, high = code/shell/process.
TOOL_RISKS: dict[str, str] = {
    "read_file": "low",
    "list_dir": "low",
    "describe_csv": "low",
    "list_heretic_presets": "low",
    "list_blender_kinds": "low",
    "inspect_snes_rom": "low",
    "list_ps1_files": "low",
    "sql_shared": "low",
    "ingest_zip_tool": "low",  # extraction locale bornée ; licence non vérifiée à l'ingestion
    "web_search": "low",
    "fetch_url": "low",
    "analyze_csv": "medium",
    "board_note": "medium",
    "board_subtask": "medium",
    "write_file": "high",
    "run_python": "high",
    "run_shell": "high",
    "run_isolated_shell": "high",
    "run_blender_script": "high",
    "run_heretic": "high",
    "run_godot": "high",
    "export_godot_windows": "high",
    "build_snes_25d_game": "high",
    "capture_snes_emulation_assets": "high",
    "capture_game_window": "high",
    "extract_pbp": "high",
    "upscale_image": "medium",
    "upscale_directory": "medium",
}
DEFAULT_RISK = "medium"

_APPROVER: Callable[[str, dict], bool] | None = None
_APPROVER_LOCK = threading.RLock()


def set_approver(fn: Callable[[str, dict], bool] | None) -> None:
    """Installe (ou retire) la fonction d'approbation HITL globale."""
    global _APPROVER
    with _APPROVER_LOCK:
        _APPROVER = fn


def risk_of(name: str) -> str:
    return TOOL_RISKS.get(name, DEFAULT_RISK)


def _approve(name: str, args: dict) -> bool:
    with _APPROVER_LOCK:
        fn = _APPROVER
    if fn is None:
        return True  # pas de HITL : l'audit JSONL reste actif
    emit("tool_hitl_request", tool=name, risk=risk_of(name))
    ok = bool(fn(name, dict(args or {})))
    emit("tool_hitl_decision", tool=name, approved=ok)
    return ok


def call_tool(tool, args: dict):
    """Invoke un outil après audit + HITL éventuel (sans changer son nom)."""
    name = getattr(tool, "name", str(tool))
    risk = risk_of(name)
    emit("tool_audit", tool=name, risk=risk, agent=current_context().get("agent", "system"))
    ctx = current_context()
    blocked, reason = monitor.classify(name, args or {}, ctx)
    if blocked:
        monitor.report_block(name, reason, ctx)
        raise monitor.ToolBlocked(f"Outil '{name}' bloqué par le monitor: {reason}")
    if not getattr(settings, "tool_registry_enabled", True):
        return tool.invoke(args)
    if risk in (getattr(settings, "hitl_risk_levels", None) or ["high"]) and not _approve(name, args):
        raise PermissionError(f"Outil '{name}' refusé par l'approbateur HITL")
    return tool.invoke(args)


def wrap_tool(tool):
    """Retourne un StructuredTool transparent qui route `invoke` par `call_tool`."""
    if getattr(tool, "_master_agent_wrapped", False):
        return tool

    def invoke(**kwargs):
        return call_tool(tool, kwargs)

    wrapped = StructuredTool(
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema,
        func=invoke,
    )
    wrapped._master_agent_wrapped = True
    wrapped._master_agent_original = tool
    return wrapped


def wrap_tools(tools):
    return [wrap_tool(t) for t in (tools or [])]
