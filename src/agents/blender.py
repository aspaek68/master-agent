"""Agent Blender : génère des modèles 3D (.glb) pour les projets Godot."""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.agents.tool_loop import run_tool_loop
from src.tools.blender_tool import (
    create_3d_model,
    heightmap_to_model,
    import_free_model,
    list_blender_kinds,
    run_blender_script,
    sculpt_model,
)
from src.tools.file_ops import list_dir, read_file, write_file
from src.tools.game_knowledge import GODOT_3D_PLAYBOOK


class BlenderAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="blender",
            role="coder",
            system_prompt=(
                "Tu es un artiste 3D technique qui génère des modèles avec Blender en mode headless. "
                "Utilise create_3d_model pour produire des .glb importables dans Godot, "
                "sculpt_model pour augmenter le détail, heightmap_to_model pour convertir une image en relief, "
                "import_free_model pour normaliser un modèle CC0 téléchargé, "
                "list_blender_kinds pour choisir un type, run_blender_script pour un script bpy sur mesure. "
                "Génère des formes propres, des matériaux PBR (métallique/roughness cohérents) et des noms ASCII. "
                "Explique brièvement chaque modèle créé en français."
                "\n\n" + GODOT_3D_PLAYBOOK
            ),
            tools=[
                create_3d_model, sculpt_model, heightmap_to_model, import_free_model,
                list_blender_kinds, run_blender_script, read_file, write_file, list_dir,
            ],
            effort="xhigh",
        )

    def run(self, state: dict) -> dict:
        return run_tool_loop(self, state, extra_context="Modèles attendus dans <projet>/models/ au format .glb.")
