"""Agent Codeur : écrit, teste et itère du code (mode 'game coder' continu)."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry
from src.tools.code_exec import run_python
from src.tools.file_ops import read_file, write_file, list_dir, run_shell


class CoderAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="coder",
            role="coder",
            system_prompt=(
                "Tu es un développeur senior expert en jeux vidéo et en Python. "
                "Bibliothèques de jeu disponibles : arcade, pyglet, moderngl, tcod, PyOpenGL, pygame (si installé). "
                "Moteur 3D disponible : Godot 4 (tools/godot.exe). "
                "Assets disponibles via les agents blender (modèles .glb) et assets (textures PBR, audio, références PS1). "
                "Tu écris du code propre, testé, et tu itères : écris → exécute → corrige les erreurs. "
                "Utilise run_python pour tester, write_file pour sauvegarder, read_file pour inspecter. "
                "Ne t'arrête pas tant que le code ne passe pas les tests. "
                "Explique brièvement ce que tu fais à chaque étape."
            ),
            tools=[run_python, read_file, write_file, list_dir, run_shell],
            effort="xhigh",
        )

    def run(self, state: dict) -> dict:
        task = state.get("current_task", state["query"])
        context = state.get("results", [])
        ctx_str = "\n".join(context[-5:]) if context else ""
        llm = get_llm("coder", "xhigh").bind_tools(self.tools)
        msgs = [
            SystemMessage(content=self.system_prompt),
            SystemMessage(content=f"CONTEXTE PRÉCÉDENT:\n{ctx_str}"),
            HumanMessage(content=task),
        ]
        for _ in range(12):  # boucle d'itération (comme Fable long-horizon)
            resp = invoke_with_retry(llm, msgs)
            msgs.append(resp)
            if not getattr(resp, "tool_calls", None):
                break
            for tc in resp.tool_calls:
                tool = {t.name: t for t in self.tools}[tc["name"]]
                result = tool.invoke(tc["args"])
                msgs.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
        final = msgs[-1].content if hasattr(msgs[-1], "content") else str(msgs[-1])
        return {"results": [f"[coder] {final}"], "messages": [AIMessage(content=final)]}