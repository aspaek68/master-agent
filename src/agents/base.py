"""Classe de base pour tous les agents du Master."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool

from config.settings import settings
from src.llm.router import get_llm, invoke_with_retry
from src.safety.tool_registry import wrap_tools
from src.tools.isolated_shell_tool import run_isolated_shell
from src.tools.shared_db_tool import board_note, board_subtask, sql_shared
from src.tools.zip_ingest import ingest_zip_tool


class BaseAgent(ABC):
    def __init__(self, name: str, role: str, system_prompt: str, tools: list[BaseTool] | None = None, effort: str = "high"):
        self.name = name
        self.role = role
        extra: list = []
        if getattr(settings, "zip_ingest_enabled", True):
            extra.append(ingest_zip_tool)
            system_prompt += (
                "\n\nZIP COLLÉ (P7) : si l'utilisateur fournit un .zip (chemin ou base64), "
                "appelle ingest_zip_tool pour l'extraire localement. Aucune vérification "
                "licence à l'ingestion : les assets extraits restent NON DISTRIBUABLES "
                "(avis ZIP_NOTICE.md, audit_assets(strict=True) avant livraison)."
            )
        if name != "planner" and getattr(settings, "board_enabled", True):
            extra += [sql_shared, board_note, board_subtask]
            system_prompt += (
                "\n\nCOORDINATION (P3) : utilise sql_shared pour lire le tableau noir partagé, "
                "board_note pour publier tes découvertes et board_subtask pour découper une "
                "tâche trop grosse. D'autres helpers revendiqueront ces sous-tâches : "
                "n'attends pas le lead."
            )
        if name != "planner" and getattr(settings, "agent_sandbox_enabled", True):
            extra.append(run_isolated_shell)
            system_prompt += (
                "\n\nISOLEMENT (P4) : tout shell doit passer par run_isolated_shell "
                "(conteneur dédié, sans réseau)."
            )
        self.system_prompt = system_prompt
        self._raw_tools = list(tools or []) + extra
        self.tools = wrap_tools(self._raw_tools)
        self.effort = effort
        self.llm = get_llm(role=role, effort=effort)
        if self.tools:
            self.llm = self.llm.bind_tools(self.tools)

    @abstractmethod
    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        """Exécute l'agent et retourne une mise à jour d'état."""
        ...

    def think(self, messages: list) -> AIMessage:
        return invoke_with_retry(self.llm, messages)

    def build_messages(self, user_input: str, context: str = "") -> list:
        msgs = [SystemMessage(content=self.system_prompt)]
        if context:
            msgs.append(SystemMessage(content=f"CONTEXTE:\n{context}"))
        msgs.append(HumanMessage(content=user_input))
        return msgs