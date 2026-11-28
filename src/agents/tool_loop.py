"""Boucle d'outils partagée par les agents spécialisés (assets, Blender...)."""
from __future__ import annotations

import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.llm.router import get_llm, invoke_with_retry


def _sanitize(text: str, agent) -> str:
    """Retire de la demande les noms d'outils que cet agent n'a pas (Groq 400 sinon)."""
    allowed = {t.name for t in agent.tools}
    for name in sorted(allowed | {
        "build_snes_25d_game", "export_godot_windows", "extract_snes_sprites",
        "inspect_snes_rom", "upscale_image", "upscale_directory",
    }, key=len, reverse=True):
        if name not in allowed:
            text = re.sub(r"\b" + re.escape(name) + r"\b", "l'outil approprié", text)
    return text


def run_tool_loop(agent, state: dict, max_iterations: int = 15, extra_context: str = "") -> dict:
    task = _sanitize(state.get("current_task", state["query"]), agent)
    query = _sanitize(state.get("query", ""), agent)
    context = state.get("results", [])
    ctx_str = _sanitize("\n".join(str(c)[:1200] for c in context[-4:]) if context else "(vide)", agent)
    llm = get_llm(agent.role, agent.effort).bind_tools(agent.tools)
    msgs = [
        SystemMessage(content=(
            agent.system_prompt
            + "\n\nRÈGLE D'EXÉCUTION : tu dois APPELER les outils fournis pour faire le travail. "
            "Ne te contente jamais d'expliquer la procédure ni de donner un exemple de code : "
            "exécute l'outil réel avec les chemins exacts de la demande."
        )),
        SystemMessage(content=(
            f"DEMANDE ORIGINALE DE L'UTILISATEUR (chemins et objectifs exacts):\n{query}\n\n"
            f"CONTEXTE DES AUTRES AGENTS:\n{ctx_str}\n\n{extra_context}"
        )),
        HumanMessage(content=task),
    ]
    tool_map = {t.name: t for t in agent.tools}
    for _ in range(max_iterations):
        resp = invoke_with_retry(llm, msgs)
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
