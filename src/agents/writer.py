"""Agent Rédacteur : synthèse et production de contenu."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from config.settings import settings
from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry


class WriterAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="writer",
            role="brain",
            system_prompt=(
                "Tu es un rédacteur expert. Synthétise les résultats des autres agents en un livrable "
                "clair, structuré et bien rédigé (markdown). Adapte le ton au besoin (technique, vulgarisé, etc.)."
            ),
            effort="high",
        )

    def run(self, state: dict) -> dict:
        task = state.get("current_task", state["query"])
        results = state.get("results", [])
        ctx = "\n\n".join(results)
        # Croissance bornée : à chaque révision les résultats s'accumulent. Sans
        # ce plafond, le prompt dépasse le quota ITPM de Groq (413).
        cap = max(2048, int(getattr(settings, "writer_context_chars", 12000)))
        if len(ctx) > cap:
            ctx = "…[résultats antérieurs tronqués]…\n\n" + ctx[-cap:]
        manifest = state.get("zip_manifest") or {}
        facts = ""
        if manifest.get("ok") and manifest.get("files"):
            files = ", ".join(str(f) for f in manifest["files"][:20])
            facts = (f"\nFAITS VÉRIFIÉS (ZIP ingéré par outil) : fichiers = {files}. "
                     "Cite ces noms exactement (basename uniquement, pas le chemin temporaire "
                     "d'extraction), n'en invente aucun.\n")
        llm = get_llm("brain", "high")
        msgs = [
            SystemMessage(content=self.system_prompt),
            HumanMessage(content=f"Tâche: {task}\n{facts}\nRésultats disponibles:\n{ctx}\n\nProduis le livrable final."),
        ]
        resp = invoke_with_retry(llm, msgs)
        final = resp.content if hasattr(resp, "content") else str(resp)
        return {"final_answer": final, "results": [f"[writer] {final}"], "messages": [AIMessage(content=final)]}