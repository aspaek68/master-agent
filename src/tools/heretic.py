"""Outil Heretic : modification de modèles LLM (abliteration, anti-slop, etc.)."""
from __future__ import annotations

import subprocess
from pathlib import Path

from langchain_core.tools import tool

from config.settings import settings

HERETIC_PRESETS = {
    "default": "Suppression des refus (action par défaut)",
    "terse": "Réponses plus courtes",
    "noslop": "Moins de remplissage (slop)",
    "nosyco": "Moins de flagornerie (sycophancy)",
    "nohumor": "Moins d'humour",
    "emotions": "Alignement émotionnel modifié",
}


@tool
def run_heretic(model: str, preset: str = "default", output_dir: str = None) -> str:
    """Modifie un modèle LLM avec Heretic (abliteration, anti-slop, etc.).

    Args:
        model: Nom du modèle (ex: "qwen3.8:27b" ou chemin HuggingFace)
        preset: Preset Heretic (default, terse, noslop, nosyco, nohumor, emotions)
        output_dir: Dossier de sortie (défaut: ./heretic_output)
    """
    if output_dir is None:
        output_dir = str(Path(settings.root_dir) / "heretic_output")
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    # Trouver le config preset
    heretic_dir = Path.home() / ".config" / "ocagent" / "heretic" / "presets"
    config_file = None
    if heretic_dir.exists():
        for f in heretic_dir.glob(f"config.{preset}.toml"):
            config_file = str(f)
            break

    cmd = ["heretic", "--model", model, "--save-directory", output_dir]
    if config_file:
        cmd += ["--config", config_file]

    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        if r.returncode != 0:
            out += f"\n[EXIT CODE {r.returncode}]"
        return out[:8000] or "(aucune sortie)"
    except subprocess.TimeoutExpired:
        return "TIMEOUT (1h)"
    except FileNotFoundError:
        return "Heretic non installé. Installez avec: uv tool install heretic-llm"
    except Exception as e:
        return f"Erreur: {e}"


@tool
def list_heretic_presets() -> str:
    """Liste les presets Heretic disponibles."""
    lines = ["Presets Heretic disponibles :"]
    for k, v in HERETIC_PRESETS.items():
        lines.append(f"  - {k}: {v}")
    return "\n".join(lines)