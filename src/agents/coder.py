"""Agent Codeur : écrit, teste et itère du code (mode 'game coder' continu)."""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.agents.tool_loop import run_tool_loop
from src.tools.code_exec import run_python
from src.tools.file_ops import list_dir, read_file, run_shell, write_file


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
        context = state.get("results", [])
        return run_tool_loop(
            self, state, max_iterations=12,
            extra_context="CONTEXTE PRÉCÉDENT:\n" + ("\n".join(str(c) for c in context[-5:]) if context else "(vide)"),
        )
