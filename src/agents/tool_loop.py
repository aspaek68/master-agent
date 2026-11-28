"""Boucle d'outils partagée par les agents spécialisés (assets, Blender...)."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.llm.router import get_llm


def run_tool_loop(agent, state: dict, max_iterations: int = 15, extra_context: str = "") -> dict:
    task = state.get("current_task", state["query"])
    context = state.get("results", [])
    ctx_str = "\n".join(str(c)[:1200] for c in context[-4:]) if context else "(vide)"
    llm = get_llm(agent.role, agent.effort).bind_tools(agent.tools)
    msgs = [
        SystemMessage(content=agent.system_prompt),
        SystemMessage(content=f"CONTEXTE DES AUTRES AGENTS:\n{ctx_str}\n\n{extra_context}"),
        HumanMessage(content=task),
    ]
    tool_map = {t.name: t for t in agent.tools}
    for _ in range(max_iterations):
        resp = llm.invoke(msgs)
        msgs.append(resp)
        if not getattr(resp, "tool_calls", None):
            break
        for tc in resp.tool_calls:
            tool = tool_map.get(tc["name"])
            if tool is None:
                result = f"Outil inconnu: {tc['name']}"
            else:
                try:
                    result = tool.invoke(tc["args"])
                except Exception as e:
                    result = f"Erreur outil {tc['name']}: {e}"
            msgs.append(ToolMessage(content=str(result)[:12000], tool_call_id=tc["id"]))
    final = msgs[-1].content if hasattr(msgs[-1], "content") else str(msgs[-1])
    return {"results": [f"[{agent.name}] {final}"], "messages": [AIMessage(content=final)]}
