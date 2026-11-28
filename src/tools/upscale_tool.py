"""Upscaling neuronal LOCAL via Real-ESRGAN ncnn-vulkan (GPU/Vulkan, aucun token).

Le binaire et ses modèles (~41 Mo) sont téléchargés une seule fois depuis GitHub,
puis utilisés hors ligne. Aucun cloud, aucun Python lourd (pas de basicsr/torch).
"""
from __future__ import annotations

import os
import subprocess
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import requests
from langchain_core.tools import tool
from PIL import Image

from config.settings import settings

EXE_URL = (
    "https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan/releases/download/"
    "v0.2.0/realesrgan-ncnn-vulkan-v0.2.0-windows.zip"
)
MODELS_URL = "https://github.com/genie-design/ESRGAN-ncnn-models/releases/download/v1/realesrgan-x4plus.zip"

TOOLS_DIR = settings.root_dir / "tools" / "realesrgan"
EXE_PATH = Path(os.getenv("REALESRGAN_PATH", str(TOOLS_DIR / "realesrgan-ncnn-vulkan-v0.2.0-windows" / "realesrgan-ncnn-vulkan.exe")))
MODELS_DIR = Path(os.getenv("REALESRGAN_MODELS_DIR", str(TOOLS_DIR / "models")))


def _download_zip(url: str, dest: Path) -> str:
    dest.mkdir(parents=True, exist_ok=True)
    try:
        r = requests.get(url, timeout=300)
        r.raise_for_status()
        with zipfile.ZipFile(__import__("io").BytesIO(r.content)) as z:
            z.extractall(dest)
    except Exception as e:
        return f"Téléchargement échoué ({urlparse(url).netloc}): {e}"
    return ""


@tool
def list_upscale_models() -> str:
    """Liste l'état du moteur d'upscaling local Real-ESRGAN (binaire + modèles)."""
    exe = "présent" if EXE_PATH.exists() else "absent (téléchargement auto)"
    model = MODELS_DIR / "realesrgan-x4plus.bin"
    state = f"présent ({model.stat().st_size} octets)" if model.exists() else "absent (téléchargement auto)"
    return (f"Real-ESRGAN ncnn-vulkan : binaire {exe}, modèle x4plus {state}\n"
            f"Exe: {EXE_PATH}\nModèles: {MODELS_DIR}\n"
            "Usage 100 % local sur GPU Vulkan (GTX 970 compatible).")


@tool
def download_upscale_model() -> str:
    """Télécharge une seule fois le binaire et les modèles Real-ESRGAN pour un usage hors ligne."""
    logs = []
    if not EXE_PATH.exists():
        err = _download_zip(EXE_URL, TOOLS_DIR)
        logs.append(err or f"Binaire installé: {EXE_PATH}")
    model = MODELS_DIR / "realesrgan-x4plus.bin"
    if not model.exists():
        err = _download_zip(MODELS_URL, MODELS_DIR)
        logs.append(err or f"Modèles installés dans {MODELS_DIR}")
    return "\n".join(logs) or "Déjà installé."


def _ensure() -> tuple[bool, str]:
    model = MODELS_DIR / "realesrgan-x4plus.bin"
    if not EXE_PATH.exists() or not model.exists():
        msg = download_upscale_model.invoke({})
        if not EXE_PATH.exists() or not model.exists():
            return False, msg
        return True, msg
    return True, ""


@tool
def upscale_image(
    input_path: str,
    output_path: str,
    scale: int = 4,
    model: str = "realesrgan-x4plus",
) -> str:
    """Agrandis une image/sprite avec un vrai réseau neuronal en LOCAL (GPU Vulkan).

    Args:
        input_path: image source (.png/.jpg/.webp)
        output_path: image agrandie (.png recommandé)
        scale: 2, 3 ou 4
        model: realesrgan-x4plus ( général ) ou realesrgan-x4plus-anime ( sprites anime )
    """
    src, dst = Path(input_path), Path(output_path)
    if not src.exists():
        return f"Image introuvable: {src}"
    ok, msg = _ensure()
    if not ok:
        return msg
    names = {"x4plus": "realesrgan-x4plus", "anime": "realesrgan-x4plus-anime",
             "auto": "realesrgan-x4plus", "edsr": "realesrgan-x4plus"}
    name = names.get(str(model).lower(), str(model))
    if not (MODELS_DIR / f"{name}.bin").exists():
        return f"Modèle inconnu '{model}'. Disponibles: realesrgan-x4plus, realesrgan-x4plus-anime."
    scale = 2 if int(scale) == 2 else 4 if int(scale) == 4 else 3
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(EXE_PATH), "-i", str(src), "-o", str(dst), "-n", name,
           "-s", str(scale), "-m", str(MODELS_DIR), "-f", "png"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, cwd=str(EXE_PATH.parent))
    except subprocess.TimeoutExpired:
        return "TIMEOUT (600s) — essayez une image plus petite."
    except Exception as e:
        return f"Erreur upscaling: {e}"
    if not dst.exists():
        return (f"Échec upscaling (exit {r.returncode}):\n"
                + ((r.stdout or "") + (r.stderr or ""))[-3000:])
    with Image.open(dst) as im:
        size = im.size
    return (f"Image upscalée localement ({name} x{scale}) : {dst} {size[0]}x{size[1]}"
            + (("\n" + msg) if msg else ""))


@tool
def upscale_directory(
    input_dir: str,
    output_dir: str,
    scale: int = 4,
    pattern: str = "*.png",
    limit: int = 100,
    model: str = "realesrgan-x4plus",
) -> str:
    """Upscale en lot les sprites d'un dossier (un appel GPU pour tout le lot)."""
    src, dst = Path(input_dir), Path(output_dir)
    if not src.exists():
        return f"Dossier introuvable: {src}"
    ok, msg = _ensure()
    if not ok:
        return msg
    dst.mkdir(parents=True, exist_ok=True)
    cmd = [str(EXE_PATH), "-i", str(src), "-o", str(dst), "-n", str(model),
           "-s", str(int(scale)), "-m", str(MODELS_DIR), "-f", "png"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=str(EXE_PATH.parent))
    except Exception as e:
        return f"Erreur upscaling lot: {e}"
    made = sorted(dst.glob(pattern))
    return (f"{len(made)} images upscalées dans {dst} (exit {r.returncode})"
            + (("\n" + (r.stderr or ""))[-1500:] if r.returncode else ""))
