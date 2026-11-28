"""Agent Planificateur : décompose une requête en sous-tâches JSON."""
from __future__ import annotations

import json
import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry


class PlannerAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="planner",
            role="brain",
            system_prompt=(
                "Tu es un planificateur expert. Décompose la requête utilisateur en une liste "
                "de sous-tâches atomiques et ordonnées. Réponds UNIQUEMENT en JSON valide : "
                '{"plan": [{"id":1,"task":"...","agent":"researcher|coder|godot|blender|assets|analyst|vision|modifier|writer","depends_on":[]}]}'
                " Inclus TOUJOURS dans chaque tâche les chemins de fichiers/dossiers exacts de la requête "
                "(aucun placeholder), pour que l'agent puisse appeler ses outils directement."
                " Pour un jeu 3D : assets (textures/audio/référence) puis blender (modèles) puis godot (scènes/code)."
            ),
            effort="high",
        )

    def run(self, state: dict) -> dict:
        llm = get_llm("brain", "high")
        msgs = [
            SystemMessage(content=self.system_prompt),
            HumanMessage(content=f"Requête: {state['query']}\n\nContexte mémoire: {state.get('memory','')}"),
        ]
        resp = invoke_with_retry(llm, msgs)
        text = resp.content if hasattr(resp, "content") else str(resp)
        plan = self._parse(text)
        return {"plan": plan, "messages": [AIMessage(content=text)]}

    def _parse(self, text: str) -> list[dict]:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return [{"id": 1, "task": text, "agent": "writer", "depends_on": []}]
        valid = {"researcher", "coder", "godot", "blender", "assets", "analyst", "vision", "modifier", "writer"}
        try:
            data = json.loads(m.group(0))
            plan = data.get("plan", [])
            for t in plan:
                if t.get("agent") not in valid:
                    t["agent"] = "writer"
            return plan or [{"id": 1, "task": text, "agent": "writer", "depends_on": []}]
        except Exception:
            return [{"id": 1, "task": text, "agent": "writer", "depends_on": []}]