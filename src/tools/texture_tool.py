"""Génération de textures PBR procédurales et optionnelle par Stable Diffusion (HF)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import requests
from langchain_core.tools import tool
from PIL import Image

from config.settings import settings

TEXTURE_PRESETS = {
    "metal": "Métal brossé (albedo, normal, roughness, metallic)",
    "rock": "Roche",
    "concrete": "Béton",
    "camo": "Camouflage militaire 4 tons",
    "sand": "Sable / désert",
    "grass": "Herbe",
    "brick": "Briques",
    "water": "Eau / océan",
    "sky": "Ciel avec nuages",
    "cloud": "Nuages",
    "rust": "Métal rouillé",
    "snow": "Neige",
}

_BASE_COLORS = {
    "metal": (150, 165, 180),
    "rock": (118, 108, 98),
    "concrete": (160, 160, 155),
    "camo": (86, 102, 66),
    "sand": (205, 178, 125),
    "grass": (78, 125, 62),
    "brick": (150, 72, 55),
    "water": (35, 95, 150),
    "sky": (105, 165, 225),
    "cloud": (225, 230, 235),
    "rust": (140, 78, 42),
    "snow": (235, 240, 245),
}

_CAMO_COLORS = np.array([[62, 78, 48], [104, 112, 70], [150, 140, 105], [45, 55, 42]], dtype=np.float32)


def _fbm(rng: np.random.Generator, h: int, w: int, octaves: int = 5) -> np.ndarray:
    out = np.zeros((h, w), dtype=np.float32)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        cells = max(2, 2 ** (o + 1))
        grid = rng.random((cells, cells)).astype(np.float32)
        img = Image.fromarray((grid * 255).astype(np.uint8)).resize((w, h), Image.Resampling.BICUBIC)
        out += (np.asarray(img, dtype=np.float32) / 255.0) * amp
        total += amp
        amp *= 0.55
    return out / total


def _to_img(arr: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def _normal_map(height: np.ndarray, strength: float = 3.0) -> np.ndarray:
    gx = np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)
    gy = np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)
    nx, ny, nz = -gx * strength, -gy * strength, np.ones_like(height)
    length = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    return np.stack([(nx / length * 0.5 + 0.5) * 255, (ny / length * 0.5 + 0.5) * 255, (nz / length * 0.5 + 0.5) * 255], axis=-1)


@tool
def list_texture_presets() -> str:
    """Liste les presets de textures PBR générables localement."""
    return "\n".join(f"- {k}: {v}" for k, v in TEXTURE_PRESETS.items())


@tool
def generate_texture(
    material: str,
    output_dir: str,
    name: str = "material",
    size: int = 512,
    seed: int = 0,
) -> str:
    """Génère 4 cartes PBR PNG (albedo, normal, roughness, metallic) sans réseau.

    Args:
        material: metal, rock, concrete, camo, sand, grass, brick, water, sky, cloud, rust, snow
        output_dir: dossier de sortie (ex: monjeu/textures)
        name: préfixe des fichiers
        size: taille en pixels (64..2048)
        seed: graine aléatoire reproductible
    """
    if material not in TEXTURE_PRESETS:
        return f"Matériau inconnu '{material}'. Presets: {', '.join(TEXTURE_PRESETS)}"
    size = max(64, min(2048, int(size)))
    rng = np.random.default_rng(seed)
    h = w = size
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    noise = _fbm(rng, h, w, 5)
    fine = rng.random((h, w)).astype(np.float32)
    base = np.array(_BASE_COLORS[material], dtype=np.float32)

    if material == "camo":
        idx = np.digitize(noise, [0.36, 0.50, 0.64]).astype(int)
        albedo = _CAMO_COLORS[idx]
        albedo += (fine[..., None] - 0.5) * 18
        rough = 0.82 + fine * 0.1
        metal = np.zeros((h, w))
        height = noise
    elif material == "brick":
        bh, bw = max(8, size // 16), max(16, size // 8)
        yy = np.arange(h)[:, None]
        xx = np.arange(w)[None, :]
        row = yy // bh
        mortar = ((yy % bh) < 2) | (((xx + (row % 2) * bw // 2) % bw) < 2)
        albedo = np.broadcast_to(base, (h, w, 3)).copy()
        albedo *= (0.8 + noise * 0.35)[..., None]
        albedo[mortar] = np.array([205, 200, 190])
        rough = 0.85 + fine * 0.1
        metal = np.zeros((h, w))
        height = noise.copy()
        height[mortar] -= 0.25
    elif material == "water":
        waves = np.sin(np.linspace(0, 30, w)[None, :] + noise * 6) * 0.5 + 0.5
        albedo = base * (0.65 + waves[..., None] * 0.45)
        rough = 0.18 + fine * 0.12
        metal = np.full((h, w), 0.1)
        height = waves * 0.7 + noise * 0.3
    elif material == "sky":
        t = np.linspace(0, 1, h)[:, None]
        grad = np.array([95, 170, 235]) * (1 - t) + np.array([225, 235, 245]) * t
        clouds = np.clip((noise - 0.55) * 2.5, 0, 1)
        albedo = grad[..., None] * (1 - clouds[..., None] * 0.75) + 245 * clouds[..., None]
        rough = np.ones((h, w))
        metal = np.zeros((h, w))
        height = clouds
    elif material == "metal":
        brushed = np.sin(np.linspace(0, 120, w)[None, :]) * 0.04 + noise * 0.1
        albedo = base * (0.85 + brushed[..., None])
        rough = 0.22 + fine * 0.18
        metal = np.full((h, w), 0.92)
        height = brushed
    elif material == "rust":
        mask = np.clip((noise - 0.42) * 2.2, 0, 1)
        rust_col = np.array([155, 72, 32])
        albedo = np.array([110, 115, 120]) * (1 - mask[..., None]) + rust_col * mask[..., None]
        albedo *= (0.85 + fine[..., None] * 0.3)
        rough = 0.55 + mask * 0.35
        metal = 0.75 * (1 - mask)
        height = noise
    elif material == "snow":
        albedo = base * (0.92 + noise * 0.12)
        rough = 0.65 + fine * 0.15
        metal = np.zeros((h, w))
        height = noise * 0.6 + fine * 0.4
    else:  # rock, concrete, sand, grass, cloud
        shade = 0.7 + noise * 0.45 + (fine - 0.5) * 0.12
        albedo = base * shade[..., None]
        rough = np.full((h, w), 0.8) + fine * 0.12
        metal = np.zeros((h, w))
        height = noise

    files = {
        "albedo": albedo,
        "normal": _normal_map(height, strength=2.5 + noise.mean() * 2),
        "roughness": np.clip(rough, 0, 1) * 255,
        "metallic": np.clip(metal, 0, 1) * 255,
    }
    paths = []
    for suffix, arr in files.items():
        if arr.ndim == 2:
            arr = np.stack([arr, arr, arr], axis=-1)
        p = out / f"{name}_{suffix}.png"
        _to_img(arr).save(p)
        paths.append(f"{p} ({p.stat().st_size} octets)")
    return f"Textures '{material}' générées :\n" + "\n".join(paths) + "\nImport Godot : res://textures/"


@tool
def generate_image_sd(
    prompt: str,
    output_path: str,
    negative_prompt: str = "low quality, blurry, watermark, text",
    model: str = "",
) -> str:
    """Génère une image photorealiste via Hugging Face Inference (clé HUGGINGFACE_API_KEY).

    Args:
        prompt: description de l'image (texture, sprite, concept art...)
        output_path: chemin du PNG de sortie
        negative_prompt: ce qu'il faut éviter
        model: modèle HF (défaut: stabilityai/stable-diffusion-2-1)
    """
    key = settings.huggingface_api_key
    if not key:
        return (
            "HUGGINGFACE_API_KEY absente. Ajoutez votre token HF gratuit dans .env pour les images SD. "
            "En attendant, utilisez generate_texture (PBR procédural, 100 % local)."
        )
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    model = model or settings.huggingface_image_model
    try:
        r = requests.post(
            f"https://api-inference.huggingface.co/models/{model}",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"inputs": prompt, "negative_prompt": negative_prompt},
            timeout=120,
        )
    except Exception as e:
        return f"Erreur réseau HF: {e}"
    if r.status_code != 200:
        return f"HF HTTP {r.status_code}: {r.text[:500]}"
    try:
        p.write_bytes(r.content)
        with Image.open(p) as im:
            size = im.size
    except Exception as e:
        return f"Réponse HF invalide: {e}"
    return f"Image générée: {p} {size} ({p.stat().st_size} octets)"
