"""Agent Chercheur : recherche web + scraping + synthèse."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry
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
        task = state.get("current_task", state["query"])
        llm = get_llm("brain", "high")
        llm = llm.bind_tools(self.tools)
        msgs = [SystemMessage(content=self.system_prompt), HumanMessage(content=task)]
        # Boucle tool-calling simple
        for _ in range(5):
            resp = invoke_with_retry(llm, msgs)
            msgs.append(resp)
            if not getattr(resp, "tool_calls", None):
                break
            for tc in resp.tool_calls:
                tool = {t.name: t for t in self.tools}[tc["name"]]
                result = tool.invoke(tc["args"])
                from langchain_core.messages import ToolMessage

                msgs.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
        final = msgs[-1].content if hasattr(msgs[-1], "content") else str(msgs[-1])
        return {"results": [f"[researcher] {final}"], "messages": [AIMessage(content=final)]}