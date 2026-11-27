"""Classe de base pour tous les agents du Master."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool

from src.llm.router import get_llm


class BaseAgent(ABC):
    def __init__(self, name: str, role: str, system_prompt: str, tools: list[BaseTool] | None = None, effort: str = "high"):
        self.name = name
        self.role = role
        self.system_prompt = system_prompt
        self.tools = tools or []
        self.effort = effort
        self.llm = get_llm(role=role, effort=effort)
        if self.tools:
            self.llm = self.llm.bind_tools(self.tools)

    @abstractmethod
    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        """Exécute l'agent et retourne une mise à jour d'état."""
        ...

    def think(self, messages: list) -> AIMessage:
        return self.llm.invoke(messages)

    def build_messages(self, user_input: str, context: str = "") -> list:
        msgs = [SystemMessage(content=self.system_prompt)]
        if context:
            msgs.append(SystemMessage(content=f"CONTEXTE:\n{context}"))
        msgs.append(HumanMessage(content=user_input))
        return msgs