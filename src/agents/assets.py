"""Agent Assets : textures PBR, images, audio et extraction d'assets PS1 (référence)."""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.agents.tool_loop import run_tool_loop
from src.tools.audio_tool import download_audio, generate_sound, list_sound_presets
from src.tools.file_ops import read_file, write_file, list_dir
from src.tools.game_knowledge import GODOT_3D_PLAYBOOK
from src.tools.ps1_tool import extract_pbp, extract_ps1_file, inspect_pbp, list_ps1_files, bin_to_iso
from src.tools.texture_tool import generate_image_sd, generate_texture, list_texture_presets


class AssetsAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="assets",
            role="coder",
            system_prompt=(
                "Tu es un directeur artistique technique. Tu produis des assets gratuits et libres pour un jeu Godot : "
                "textures PBR (generate_texture), images optionnelles via Stable Diffusion (generate_image_sd, "
                "nécessite une clé Hugging Face), effets sonores et boucles (generate_sound), "
                "et extraction d'assets d'une image PS1 à titre de RÉFÉRENCE uniquement "
                "(inspect_pbp, extract_pbp, bin_to_iso, list_ps1_files, extract_ps1_file). "
                "Range les fichiers dans <projet>/textures, <projet>/audio, <projet>/reference. "
                "AVERTISSEMENT : n'intègre jamais dans un jeu distribué des assets extraits d'un titre commercial. "
                "Préfère des formes/couleurs procédurales originales et vérifie la licence de tout fichier téléchargé. "
                "Explique brièvement tes choix en français."
                "\n\n" + GODOT_3D_PLAYBOOK
            ),
            tools=[
                generate_texture, list_texture_presets, generate_image_sd,
                generate_sound, list_sound_presets, download_audio,
                inspect_pbp, extract_pbp, bin_to_iso, list_ps1_files, extract_ps1_file,
                read_file, write_file, list_dir,
            ],
            effort="xhigh",
        )

    def run(self, state: dict) -> dict:
        return run_tool_loop(
            self, state,
            extra_context="Assets attendus dans <projet>/textures, <projet>/audio et <projet>/models (voir agent blender).",
        )
