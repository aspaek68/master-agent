"""Génération d'images sans dépendance obligatoire à une clé API.

Ordre par défaut : Hugging Face (si clé) -> Pollinations (sans clé) -> procédural local.
"""
from __future__ import annotations

import math
from pathlib import Path
from urllib.parse import quote

import numpy as np
import requests
from langchain_core.tools import tool
from PIL import Image, ImageDraw, ImageFilter

from config.settings import settings

LOCAL_IMAGE_KINDS = {
    "skybox": "Ciel dégradé avec nuages et soleil (fond 3D)",
    "landscape": "Paysage montagneux stylisé",
    "jet_sprite": "Silhouette d'avion de chasse (fond transparent)",
    "ui_panel": "Panneau d'interface sombre avec accents",
    "gradient": "Dégradé coloré simple",
}


def _save(path: Path, im: Image.Image) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return f"{path} ({im.size[0]}x{im.size[1]}, {path.stat().st_size} octets)"


@tool
def list_image_kinds() -> str:
    """Liste les générateurs d'images 100 % locaux (secours sans réseau)."""
    return "\n".join(f"- {k}: {v}" for k, v in LOCAL_IMAGE_KINDS.items())


@tool
def generate_image_local(
    kind: str,
    output_path: str,
    width: int = 768,
    height: int = 768,
    seed: int = 0,
) -> str:
    """Génère une image sans réseau (skybox, paysage, sprite avion, panneau UI, dégradé)."""
    if kind not in LOCAL_IMAGE_KINDS:
        return f"Type inconnu '{kind}'. Types: {', '.join(LOCAL_IMAGE_KINDS)}"
    w, h = max(64, min(2048, int(width))), max(64, min(2048, int(height)))
    rng = np.random.default_rng(seed)
    p = Path(output_path)

    if kind == "gradient":
        top = np.array([40, 95, 160], dtype=np.float32)
        bottom = np.array([220, 180, 140], dtype=np.float32)
        t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        arr = top[None, None, :] * (1 - t) + bottom[None, None, :] * t
        arr = np.repeat(arr, w, axis=1)
        return "Image locale créée: " + _save(p, Image.fromarray(arr.astype(np.uint8)))

    if kind == "skybox":
        top = np.array([35, 90, 175], dtype=np.float32)
        bottom = np.array([215, 230, 245], dtype=np.float32)
        t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
        arr = np.repeat(top[None, None, :] * (1 - t) + bottom[None, None, :] * t, w, axis=1)
        im = Image.fromarray(arr.astype(np.uint8)).convert("RGBA")
        clouds = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(clouds)
        for _ in range(18):
            cx, cy = int(rng.integers(0, w)), int(rng.integers(0, h * 0.6))
            rx, ry = int(rng.integers(w // 16, w // 6)), int(rng.integers(h // 40, h // 14))
            alpha = int(rng.integers(60, 150))
            d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(255, 255, 255, alpha))
        clouds = clouds.filter(ImageFilter.GaussianBlur(radius=max(2, w // 120)))
        im = Image.alpha_composite(im.convert("RGBA"), clouds)
        d = ImageDraw.Draw(im)
        sx, sy, sr = int(w * 0.75), int(h * 0.2), max(6, w // 40)
        d.ellipse([sx - sr * 3, sy - sr * 3, sx + sr * 3, sy + sr * 3], fill=(255, 245, 200, 70))
        d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 252, 225, 255))
        return "Skybox local créé: " + _save(p, im.convert("RGB"))

    if kind == "landscape":
        im = Image.new("RGB", (w, h))
        horizon = int(h * 0.55)
        draw = ImageDraw.Draw(im)
        for y in range(horizon):
            t = y / max(1, horizon)
            c = (int(50 + 165 * t), int(110 + 125 * t), int(190 + 50 * t))
            draw.line([(0, y), (w, y)], fill=c)
        draw.rectangle([0, horizon, w, h], fill=(35, 85, 120))
        for layer in range(3):
            base = horizon - layer * h // 14
            pts = [(0, h)]
            for x in range(0, w + 1, max(8, w // 40)):
                y = base - int((math.sin(x * 0.012 + layer * 2) * 0.5 + 0.5) * h * (0.16 - layer * 0.03))
                pts.append((x, y))
            pts.append((w, h))
            shade = 70 + layer * 35
            draw.polygon(pts, fill=(shade // 2, shade, shade + 15))
        return "Paysage local créé: " + _save(p, im)

    if kind == "jet_sprite":
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        cx, cy = w // 2, h // 2
        body = [(cx, cy - h // 3), (cx + w // 24, cy - h // 10), (cx + w // 8, cy + h // 5),
                (cx + w // 12, cy + h // 3), (cx, cy + h // 4), (cx - w // 12, cy + h // 3),
                (cx - w // 8, cy + h // 5), (cx - w // 24, cy - h // 10)]
        d.polygon(body, fill=(90, 110, 135, 255))
        d.polygon([(cx, cy - h // 12), (cx + w // 3, cy + h // 6), (cx + w // 4, cy + h // 5),
                   (cx, cy + h // 12)], fill=(70, 85, 105, 255))
        d.polygon([(cx, cy - h // 12), (cx - w // 3, cy + h // 6), (cx - w // 4, cy + h // 5),
                   (cx, cy + h // 12)], fill=(70, 85, 105, 255))
        d.ellipse([cx - w // 40, cy - h // 4, cx + w // 40, cy - h // 8], fill=(40, 90, 130, 255))
        return "Sprite local créé: " + _save(p, im)

    # ui_panel
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m = max(4, w // 30)
    d.rounded_rectangle([m, m, w - m, h - m], radius=m, fill=(20, 28, 40, 225), outline=(90, 180, 230, 255), width=max(2, m // 3))
    d.rectangle([m * 2, m * 2, w - m * 2, m * 4], fill=(80, 190, 240, 255))
    for i in range(3):
        y = h // 2 + i * h // 8
        d.rounded_rectangle([m * 2, y, w - m * 2, y + h // 16], radius=m // 2, fill=(45, 60, 80, 255))
    return "Panneau UI local créé: " + _save(p, im)


@tool
def generate_image(
    prompt: str,
    output_path: str,
    engine: str = "auto",
    negative_prompt: str = "low quality, watermark, text",
    width: int = 768,
    height: int = 768,
    seed: int = 0,
) -> str:
    """Génère une image avec repli automatique : HF -> Pollinations (sans clé) -> local.

    Args:
        engine: auto, hf, pollinations, local
    """
    p = Path(output_path)
    logs: list[str] = []

    if engine in ("auto", "hf"):
        key = settings.huggingface_api_key
        if key and engine == "hf":
            try:
                r = requests.post(
                    f"https://api-inference.huggingface.co/models/{settings.huggingface_image_model}",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"inputs": prompt, "negative_prompt": negative_prompt},
                    timeout=120,
                )
                if r.status_code == 200:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(r.content)
                    return "Image générée (Hugging Face): " + _save(p, Image.open(p))
                logs.append(f"HF HTTP {r.status_code}")
            except Exception as e:
                logs.append(f"HF erreur: {str(e)[:120]}")
        elif engine == "hf":
            return "HUGGINGFACE_API_KEY absente. Utilisez engine='auto' ou 'pollinations'."

    if engine in ("auto", "pollinations"):
        try:
            url = f"https://image.pollinations.ai/prompt/{quote(prompt)}"
            params = {"width": width, "height": height, "seed": seed, "nologo": "true", "enhance": "false"}
            r = requests.get(url, params=params, timeout=120, headers={"User-Agent": "MasterAgent/1.0"})
            if r.status_code == 200 and r.headers.get("Content-Type", "").startswith("image/"):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(r.content)
                with Image.open(p) as im:
                    im.load()
                return f"Image générée (Pollinations, service externe gratuit): {p} ({p.stat().st_size} octets)"
            logs.append(f"Pollinations HTTP {r.status_code} {r.headers.get('Content-Type','')}")
        except Exception as e:
            logs.append(f"Pollinations erreur: {str(e)[:120]}")
    elif engine == "local":
        return generate_image_local.invoke({"kind": "landscape", "output_path": str(p), "width": width, "height": height, "seed": seed})

    # Dernier recours : images procédurales locales, toujours disponibles.
    fallback = generate_image_local.invoke(
        {"kind": "skybox", "output_path": str(p), "width": width, "height": height, "seed": seed}
    )
    return ("Génération externe indisponible (" + "; ".join(logs) + "). Repli local.\n" + fallback
            + "\nAstuce : décrivez un ciel/paysage/sprite pour un rendu local plus pertinent via generate_image_local.")
