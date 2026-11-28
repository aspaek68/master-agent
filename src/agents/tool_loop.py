"""Boucle d'outils partagée par les agents spécialisés (assets, Blender...)."""
from __future__ import annotations

import re
from pathlib import Path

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
    # Chemin de reproduction 2.5HD : exécution déterministe des outils, sans
    # dépendre du choix de la LLM (Groq 400/429 et appels d'outils non fiables).
    if "capture_snes_emulation_assets" in task and agent.name == "assets":
        from src.tools.emulation_capture_tool import capture_snes_emulation_assets
        from src.tools.godot_tool import _upscale_rgba
        from src.tools.upscale_tool import upscale_image
        m = re.search(r"output_dir='([^']+)'", task)
        out = Path(m.group(1)) if m else Path(r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D\reference\emulation")
        msg = capture_snes_emulation_assets.invoke({
            "rom_path": r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip",
            "output_dir": str(out),
        })
        for name in ("arena.png", "fighter.png", "fighter2.png"):
            src = out / name
            if not src.exists():
                continue
            dst = out.parent.parent / "textures" / (name[:-4] + "_hd.png")
            if name == "arena.png":
                msg += "\n" + str(upscale_image.invoke({
                    "input_path": str(src), "output_path": str(dst),
                    "scale": 4, "model": "realesrgan-x4plus-anime",
                }))
            else:
                # Les personnages ont un alpha détouré : le conserver après l'upscaling.
                msg += "\n" + str(_upscale_rgba(src, dst, 4, "realesrgan-x4plus-anime"))
        return {"results": [f"[{agent.name}] {msg}"], "messages": [AIMessage(content=msg)]}
    if "build_snes_25d_game" in task and agent.name == "godot":
        from src.tools.godot_tool import build_snes_25d_game
        msg = build_snes_25d_game.invoke({
            "rom_path": r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip",
            "project_dir": r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D",
            "exe_path": r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D.exe",
            "scale": 4,
        })
        return {"results": [f"[{agent.name}] {msg}"], "messages": [AIMessage(content=msg)]}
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
