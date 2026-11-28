"""Agent Modificateur : utilise Heretic pour modifier des modèles LLM."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry
from src.tools.heretic import run_heretic, list_heretic_presets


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
        task = state.get("current_task", state["query"])
        llm = get_llm("brain", "high").bind_tools(self.tools)
        msgs = [SystemMessage(content=self.system_prompt), HumanMessage(content=task)]
        for _ in range(5):
            resp = invoke_with_retry(llm, msgs)
            msgs.append(resp)
            if not getattr(resp, "tool_calls", None):
                break
            for tc in resp.tool_calls:
                tool = {t.name: t for t in self.tools}[tc["name"]]
                result = tool.invoke(tc["args"])
                msgs.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
        final = msgs[-1].content if hasattr(msgs[-1], "content") else str(msgs[-1])
        return {"results": [f"[modifier] {final}"], "messages": [AIMessage(content=final)]}