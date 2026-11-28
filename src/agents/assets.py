"""Agent Assets : textures PBR, images, audio et extraction d'assets PS1 (référence)."""
from __future__ import annotations

from src.agents.base import BaseAgent
from src.agents.tool_loop import run_tool_loop
from src.safety.asset_policy import audit_assets, check_asset_source
from src.tools.audio_tool import download_audio, generate_sound, list_sound_presets
from src.tools.blender_tool import heightmap_to_model, import_free_model, sculpt_model
from src.tools.emulation_capture_tool import capture_snes_emulation_assets
from src.tools.file_ops import read_file, write_file, list_dir
from src.tools.free_assets_tool import download_free_asset, list_free_asset_sources
from src.tools.game_knowledge import GODOT_3D_PLAYBOOK
from src.tools.image_tool import generate_image, generate_image_local, list_image_kinds
from src.tools.ps1_tool import (
    bin_to_iso,
    extract_ps1_file,
    extract_pbp,
    extract_tim_from_binary,
    inspect_pbp,
    list_ps1_files,
    tim_to_png,
    xa_to_wav,
)
from src.tools.snes_tool import extract_snes_sprites, extract_snes_tiles, inspect_snes_rom
from src.tools.texture_tool import generate_image_sd, generate_texture, list_texture_presets
from src.tools.upscale_tool import download_upscale_model, list_upscale_models, upscale_directory, upscale_image


class AssetsAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="assets",
            role="coder",
            system_prompt=(
                "Tu es un directeur artistique technique. Tu produis des assets gratuits et libres pour un jeu Godot : "
                "textures PBR (generate_texture), images (generate_image : HF -> Pollinations sans clé -> local ; "
                "generate_image_local en secours hors réseau), effets sonores (generate_sound), "
                "modèles haute densité (sculpt_model), relief depuis une image (heightmap_to_model), "
                "import de modèles CC0 (download_free_asset puis import_free_model), "
                "et extraction d'assets PS1 à titre de RÉFÉRENCE uniquement "
                "(inspect_pbp, extract_pbp, bin_to_iso, list_ps1_files, extract_ps1_file, tim_to_png, "
                "extract_tim_from_binary, xa_to_wav). "
                "Pour une ROM SNES : capture_snes_emulation_assets (Mesen 2 headless) récupère le VRAI fond "
                "d'arène et détoure les VRAIES captures de personnage, puis upscale_image/upscale_directory "
                "(Real-ESRGAN ncnn-vulkan, GPU local) les agrandit en HD sans aucun effet procédural. "
                "inspect_snes_rom / extract_snes_sprites / extract_snes_tiles restent pour l'analyse des tuiles. "
                "Range les fichiers dans <projet>/textures, <projet>/audio, <projet>/models et <projet>/reference. "
                "Pour un PROTOTYPE LOCAL, tu peux importer les sprites/textures extraits : appelle "
                "check_asset_source(...) puis audit_assets(project_dir) en mode par défaut (non strict) ; "
                "ils écrivent ASSET_NOTICE.md et n'empêchent pas le test visuel ni le chrono. "
                "Pour une DISTRIBUTION, l'utilisateur appellera audit_assets(strict=True) et il faudra "
                "remplacer ces ressources par des assets originaux ou CC0. Trace les licences."
                "\n\n" + GODOT_3D_PLAYBOOK
            ),
            tools=[
                generate_texture, list_texture_presets, generate_image_sd,
                generate_image, generate_image_local, list_image_kinds,
                generate_sound, list_sound_presets, download_audio,
                sculpt_model, heightmap_to_model, import_free_model,
                download_free_asset, list_free_asset_sources,
                inspect_pbp, extract_pbp, bin_to_iso, list_ps1_files, extract_ps1_file,
                tim_to_png, extract_tim_from_binary, xa_to_wav,
                capture_snes_emulation_assets, inspect_snes_rom, extract_snes_sprites, extract_snes_tiles,
                upscale_image, upscale_directory, list_upscale_models, download_upscale_model,
                check_asset_source, audit_assets,
                read_file, write_file, list_dir,
            ],
            effort="xhigh",
        )

    def run(self, state: dict) -> dict:
        return run_tool_loop(
            self, state,
            extra_context="Assets attendus dans <projet>/textures, <projet>/audio et <projet>/models (voir agent blender).",
        )
