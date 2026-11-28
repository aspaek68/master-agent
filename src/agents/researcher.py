"""Agent Chercheur : recherche web + scraping + synthèse."""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.agents.tool_loop import run_tool_loop
from src.tools.search import web_search
from src.tools.web import fetch_url


class ResearcherAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="researcher",
            role="brain",
            system_prompt=(
                "Tu es un chercheur expert. Utilise l'outil web_search pour trouver des informations, "
                "puis fetch_url pour lire les pages pertinentes. Synthétise les résultats avec citations. "
                "Sois factuel et mentionne les sources."
            ),
            tools=[web_search, fetch_url],
            effort="high",
        )

    def run(self, state: dict) -> dict:
        return run_tool_loop(
            self, state, max_iterations=5,
            extra_context="Synthétise avec citations ; ne recopie pas uniquement les pages.",
        )
