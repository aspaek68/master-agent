"""Agent Modificateur : utilise Heretic pour modifier des modèles LLM."""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.agents.tool_loop import run_tool_loop
from src.tools.heretic import list_heretic_presets, run_heretic


class ModifierAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="modifier",
            role="brain",
            system_prompt=(
                "Tu es un expert en modification de modèles LLM avec Heretic. "
                "Tu peux supprimer la censure, réduire le slop, le sycophancy, etc. "
                "Utilise list_heretic_presets pour voir les options, puis run_heretic pour modifier un modèle. "
                "Explique ce que fait chaque preset et les implications éthiques."
            ),
            tools=[run_heretic, list_heretic_presets],
            effort="high",
        )

    def run(self, state: dict) -> dict:
        return run_tool_loop(
            self, state, max_iterations=5,
            extra_context="Heretic reste optionnel : n'appelle run_heretic que si l'utilisateur l'a explicitement demandé.",
        )
