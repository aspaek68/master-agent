"""Agent Analyste : analyse de données (CSV, DuckDB, stats)."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry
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
        task = state.get("current_task", state["query"])
        llm = get_llm("brain", "high").bind_tools(self.tools)
        msgs = [SystemMessage(content=self.system_prompt), HumanMessage(content=task)]
        for _ in range(6):
            resp = invoke_with_retry(llm, msgs)
            msgs.append(resp)
            if not getattr(resp, "tool_calls", None):
                break
            for tc in resp.tool_calls:
                tool = {t.name: t for t in self.tools}[tc["name"]]
                result = tool.invoke(tc["args"])
                msgs.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
        final = msgs[-1].content if hasattr(msgs[-1], "content") else str(msgs[-1])
        return {"results": [f"[analyst] {final}"], "messages": [AIMessage(content=final)]}