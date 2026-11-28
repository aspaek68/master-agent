"""Agent Godot : création de jeux 3D/2D avec Godot 4 (GDScript)."""
from __future__ import annotations

import subprocess
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry
from src.safety.asset_policy import audit_assets
from src.tools.file_ops import write_file, read_file, list_dir, run_shell
from src.tools.game_knowledge import GODOT_3D_PLAYBOOK
from src.tools.godot_tool import (
    build_snes_25d_game,
    create_godot_project,
    export_godot_windows,
    run_godot,
)

import os

GODOT_EXE = Path(os.getenv("GODOT_PATH", str(Path(__file__).resolve().parents[2] / "tools" / "godot.exe")))


class GodotAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="godot",
            role="coder",
            system_prompt=(
                "Tu es un développeur de jeux Godot 4 expert. "
                "Tu crées des projets Godot 4 complets avec GDScript. "
                "Règles : utilise Godot 4.x et GDScript (jamais Godot 3). "
                "Garde le projet lançable : project.godot, main.tscn et main.gd cohérents. "
                "Pas d'assets externes payants : formes, couleurs, sons générés. "
                "Vérifie les nœuds, signaux et chemins res:// après chaque modification. "
                "Explique brièvement les changements en français. "
                "Utilise write_file pour créer les fichiers, run_shell pour lancer Godot en mode headless. "
                "Les modèles .glb viennent de l'agent blender dans models/, les textures de l'agent assets dans textures/ "
                "et les sons dans audio/. Charge-les via res://models/..., res://textures/..., res://audio/... . "
                "Pour un prototype local tu PEUX charger res://reference/snes/*.png pour tester le rendu 2.5D : "
                "appelle audit_assets(project_dir) en mode par défaut, il écrit ASSET_NOTICE.md mais ne bloque pas. "
                "Le test visuel et le chrono de fabrication sont autorisés. "
                "Le blocage n'intervient que si l'utilisateur demande audit_assets(strict=True) avant distribution. "
                "Pour une reproduction 2.5D depuis une ROM SNES avec manette et EXE final, appelle "
                "build_snes_25d_game(rom_path, project_dir, exe_path, title, sprite_limit, scale) : "
                "cet outil capture les vrais écrans SNES avec Mesen 2 (arène + personnages), les upscale en local, "
                "crée la scène, configure la manette (stick, D-pad, boutons), "
                "vérifie le projet et exporte un EXE Windows autonome. "
                "Utilise export_godot_windows(project_dir, exe_path) si tu as déjà un projet à exporter."
                "\n\n" + GODOT_3D_PLAYBOOK
            ),
            tools=[write_file, read_file, list_dir, run_shell, run_godot, create_godot_project,
                   export_godot_windows, build_snes_25d_game, audit_assets],
            effort="xhigh",
        )

    def run(self, state: dict) -> dict:
        task = state.get("current_task", state["query"])
        if "build_snes_25d_game" in task:
            from src.tools.godot_tool import build_snes_25d_game
            msg = build_snes_25d_game.invoke({
                "rom_path": r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip",
                "project_dir": r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D",
                "exe_path": r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D.exe",
                "scale": 4,
            })
            return {"results": [f"[godot] {msg}"], "messages": [AIMessage(content=str(msg))]}
        context = state.get("results", [])
        ctx_str = "\n".join(context[-3:]) if context else ""
        llm = get_llm("coder", "xhigh").bind_tools(self.tools)
        msgs = [
            SystemMessage(content=(
                self.system_prompt
                + "\n\nRÈGLE D'EXÉCUTION : appelle les outils (surtout build_snes_25d_game et "
                "export_godot_windows). Ne donne pas seulement des explications ou du code : "
                "crée réellement les fichiers et l'EXE aux chemins indiqués."
            )),
            SystemMessage(content=(
                f"DEMANDE ORIGINALE DE L'UTILISATEUR (chemins exacts):\n{state.get('query', '')}\n\n"
                f"CONTEXTE:\n{ctx_str}\n\nGodot exe: {GODOT_EXE}"
            )),
            HumanMessage(content=task),
        ]
        for _ in range(15):
            resp = invoke_with_retry(llm, msgs)
            msgs.append(resp)
            if not getattr(resp, "tool_calls", None):
                break
            for tc in resp.tool_calls:
                tool = {t.name: t for t in self.tools}[tc["name"]]
                result = tool.invoke(tc["args"])
                msgs.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
        final = msgs[-1].content if hasattr(msgs[-1], "content") else str(msgs[-1])
        return {"results": [f"[godot] {final}"], "messages": [AIMessage(content=final)]}