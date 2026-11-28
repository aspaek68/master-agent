"""Agent Analyste : analyse de données (CSV, DuckDB, stats)."""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.agents.tool_loop import run_tool_loop
from src.tools.data import analyze_csv, describe_csv


class AnalystAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="analyst",
            role="brain",
            system_prompt=(
                "Tu es un analyste de données expert. Utilise describe_csv puis analyze_csv (SQL DuckDB) "
                "pour explorer les données. Produis des insights clairs et des recommandations."
            ),
            tools=[describe_csv, analyze_csv],
            effort="high",
        )

    def run(self, state: dict) -> dict:
        return run_tool_loop(
            self, state, max_iterations=6,
            extra_context="Produis des insights chiffrés en citant les colonnes analysées.",
        )
