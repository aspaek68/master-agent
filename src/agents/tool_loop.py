"""Boucle tool-calling commune à tous les agents outillés (P1).

Une seule implémentation remplace les six boucles divergentes : limite lue dans
`settings.max_agent_iterations`, outils inconnus neutralisés, et synthèse forcée
si la boucle se termine sur un résultat d'outil.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from config.settings import settings
from src.llm.router import get_llm, invoke_with_retry
from src.observability.events import emit
from src.safety import monitor
from src.safety.tool_registry import call_tool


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


_DBZ_TARGETS = (
    r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip",
    r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D",
    r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D.exe",
    "DRAGON BALL Z — HYPER DIMENSION 2.5D",
)
_SHADOWRUN_TARGETS = (
    r"E:\RetroBat\roms\snes\Shadowrun.zip",
    r"C:\Users\guillaume\Desktop\Shadowrun_HD",
    r"C:\Users\guillaume\Desktop\Shadowrun_HD\Shadowrun_HD.exe",
    "SHADOWRUN — SHADOWLAND HD 2.5D",
)


def _param(name: str, text, default: str) -> str:
    """Lit un paramètre explicite de la tâche, en normalisant les backslashes échappés."""
    m = re.search(rf"{name}\s*=\s*['\"]([^'\"]+)['\"]", str(text))
    return m.group(1).replace("\\\\", "\\") if m else default


def _target_paths(state: dict, task) -> tuple[str, str, str, str]:
    """Choisit la ROM cible depuis la tâche, la requête ou le ZIP ingéré.

    La tâche générée par le planner est souvent un court résumé qui ne contient
    ni le nom du jeu ni les chemins : sans la requête et le manifest, un run
    Shadowrun reconstruisait silencieusement le prototype DBZ.
    """
    manifest = state.get("zip_manifest") or {}
    hint = " ".join(str(x) for x in (
        task, state.get("query", ""), state.get("zip_path", ""),
        " ".join(str(f) for f in (manifest.get("files") or [])),
    )).lower()
    return _SHADOWRUN_TARGETS if "shadowrun" in hint else _DBZ_TARGETS


def _final_text(agent, messages: list, deadline: float | None = None) -> str:
    """Renvoie une vraie synthèse, jamais le contenu brut du dernier ToolMessage.

    Si le budget du helper est épuisé, on restitue le dernier résultat d'outil
    au lieu de lancer une énième génération (qui pouvait bloquer le run).
    """
    if deadline is not None and time.monotonic() >= deadline:
        tool_texts = [str(getattr(m, "content", "")) for m in messages
                      if isinstance(m, ToolMessage) and str(getattr(m, "content", ""))]
        if tool_texts:
            return "[synthèse locale, budget helper épuisé] " + tool_texts[-1][:1200]
        return "[synthèse locale, budget helper épuisé] aucun outil exécuté"
    last = messages[-1] if messages else None
    if last is not None and not isinstance(last, ToolMessage):
        content = getattr(last, "content", "")
        if str(content).strip():
            return str(content)
    summary = messages + [HumanMessage(content=(
        "Les outils ont été exécutés. Résume les résultats obtenus et l'état final "
        "du travail en français, sans appeler d'outil."
    ))]
    response = invoke_with_retry(get_llm(agent.role, agent.effort), summary)
    return str(getattr(response, "content", response) or "")


def run_tool_loop(agent, state: dict, max_iterations: int | None = None, extra_context: str = "") -> dict:
    limit = int(max_iterations if max_iterations is not None else settings.max_agent_iterations)
    task = _sanitize(state.get("current_task", state["query"]), agent)
    emit("agent_start", agent=agent.name, iterations=limit, task=str(task)[:240])
    # Chemin de reproduction 2.5HD : exécution déterministe des
    # outils, sans dépendre du choix de la LLM (Groq 400/429 et appels d'outils non fiables).
    if "capture_snes_emulation_assets" in task and agent.name == "assets":
        from src.tools.emulation_capture_tool import capture_snes_emulation_assets
        from src.tools.godot_tool import _upscale_rgba
        from src.tools.upscale_tool import upscale_image
        m = re.search(r"output_dir='([^']+)'", task)
        paths = _target_paths(state, task)
        out = Path(m.group(1).replace("\\\\", "\\")) if m else Path(paths[1]) / "reference" / "emulation"
        msg = call_tool(capture_snes_emulation_assets, {
            "rom_path": _param("rom_path", task, paths[0]),
            "output_dir": str(out),
        })
        for name in ("arena.png", "fighter.png", "fighter2.png"):
            src = out / name
            if not src.exists():
                continue
            dst = out.parent.parent / "textures" / (name[:-4] + "_hd.png")
            if name == "arena.png":
                msg += "\n" + str(call_tool(upscale_image, {
                    "input_path": str(src), "output_path": str(dst),
                    "scale": 4, "model": "realesrgan-x4plus-anime",
                }))
            else:
                # Les personnages ont un alpha détouré : le conserver après l'upscaling.
                msg += "\n" + str(_upscale_rgba(src, dst, 4, "realesrgan-x4plus-anime"))
        emit("agent_done", agent=agent.name, deterministic=True)
        return {"results": [f"[{agent.name}] {msg}"], "messages": [AIMessage(content=msg)]}
    if "build_snes_25d_game" in task and agent.name == "godot":
        from src.tools.godot_tool import build_snes_25d_game

        paths = _target_paths(state, task)
        msg = call_tool(build_snes_25d_game, {
            "rom_path": _param("rom_path", task, paths[0]),
            "project_dir": _param("project_dir", task, paths[1]),
            "exe_path": _param("exe_path", task, paths[2]),
            "title": _param("title", task, paths[3]),
            "scale": 4,
        })
        emit("agent_done", agent=agent.name, deterministic=True)
        return {"results": [f"[{agent.name}] {msg}"], "messages": [AIMessage(content=msg)]}

    query = _sanitize(state.get("query", ""), agent)
    context = state.get("results", [])
    ctx_str = _sanitize("\n".join(str(c)[:1200] for c in context[-4:]) if context else "(vide)", agent)
    manifest = state.get("zip_manifest") or {}
    if manifest.get("ok") and manifest.get("files"):
        files = ", ".join(str(f) for f in manifest["files"][:20])
        extra_context += (
            f"\nFAITS VÉRIFIÉS (ZIP déjà ingéré par l'outil du graphe) : fichiers = {files}. "
            "Ne ré-extrais pas le ZIP et n'invente pas d'autre nom de fichier."
        )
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
    tool_calls = 0
    deadline = time.monotonic() + max(10.0, float(getattr(settings, "helper_max_seconds", 180) or 180))
    for _ in range(max(1, limit)):
        if time.monotonic() >= deadline:
            emit("helper_timeout", agent=agent.name, reason="tool_loop_budget")
            break
        resp = invoke_with_retry(llm, msgs)
        msgs.append(resp)
        if not getattr(resp, "tool_calls", None):
            break
        for tc in resp.tool_calls:
            tool = tool_map.get(tc["name"])
            ok = tool is not None
            if tool is None:
                result = f"Outil inconnu: {tc['name']}"
            else:
                try:
                    result = call_tool(tool, tc["args"])
                except monitor.ToolBlocked:
                    # Un blocage du classifier ne doit jamais être transformé
                    # en texte pour que l'agent puisse contourner la décision.
                    emit("tool_blocked", agent=agent.name, tool=tc["name"])
                    raise
                except Exception as exc:
                    ok = False
                    result = f"Erreur outil {tc['name']}: {exc}"
            tool_calls += 1
            emit("tool_call", agent=agent.name, tool=tc["name"], ok=ok)
            msgs.append(ToolMessage(content=str(result)[:12000], tool_call_id=tc["id"]))
    final = _final_text(agent, msgs, deadline)
    emit("agent_done", agent=agent.name, deterministic=False, tool_calls=tool_calls)
    return {"results": [f"[{agent.name}] {final}"], "messages": [AIMessage(content=final)]}
