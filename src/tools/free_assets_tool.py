"""Téléchargement d'assets libres avecTRACE de licence (évite les assets propriétaires)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests
from langchain_core.tools import tool

FREE_SOURCES = {
    "Kenney": "https://kenney.nl/assets — CC0, modèles/UI/sons/sprites",
    "Poly Pizza": "https://poly.pizza — modèles CC0 (API avec clé, téléchargement web libre)",
    "Quaternius": "https://quaternius.com — modèles CC0",
    "OpenGameArt (CC0)": "https://opengameart.org/art-search-advanced?license[]=4",
    "ambientCG": "https://ambientcg.com — textures PBR CC0",
    "Freesound (CC0)": "https://freesound.org/search/?f=license%3A%22Creative+Commons+0%22",
    "Mixkit": "https://mixkit.co/free-sound-effects/ — sons gratuits (licence à vérifier)",
}


@tool
def list_free_asset_sources() -> str:
    """Liste des sources d'assets 3D/textures/audio gratuits ou CC0."""
    return "\n".join(f"- {k}: {v}" for k, v in FREE_SOURCES.items())


def _safe_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in name)[:120] or "asset"


@tool
def download_free_asset(
    url: str,
    output_dir: str,
    filename: str = "",
    license_name: str = "CC0 (à vérifier sur la page source)",
    max_mb: int = 200,
) -> str:
    """Télécharge un asset libre et enregistre son origine/licence dans le projet.

    Args:
        url: lien direct vers le fichier (.zip, .glb, .png, .wav...)
        output_dir: dossier de destination (ex: monjeu/models)
        filename: nom de fichier forcé (optionnel)
        license_name: licence déclarée par la source
        max_mb: taille maximale (défaut 200 Mo)
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "URL invalide (http/https requis)."
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    name = _safe_name(filename or Path(unquote(parsed.path)).name or "asset")
    target = out / name
    digest = hashlib.sha256()
    size = 0
    try:
        with requests.get(url, stream=True, timeout=120, headers={"User-Agent": "MasterAgent/1.0"}) as r:
            if r.status_code != 200:
                return f"HTTP {r.status_code}"
            ctype = r.headers.get("Content-Type", "")
            if any(bad in ctype for bad in ("text/html", "text/plain")):
                return f"Réponse non binaire ({ctype}). Utilisez un lien direct, pas une page web."
            with target.open("wb") as f:
                for chunk in r.iter_content(131072):
                    size += len(chunk)
                    if size > int(max_mb) * 1024 * 1024:
                        target.unlink(missing_ok=True)
                        return f"Fichier trop volumineux (> {max_mb} Mo)"
                    digest.update(chunk)
                    f.write(chunk)
    except Exception as e:
        return f"Erreur téléchargement: {e}"

    entry = {
        "url": url,
        "file": str(target),
        "license": license_name,
        "size": size,
        "sha256": digest.hexdigest(),
        "date": datetime.now(timezone.utc).isoformat(),
    }
    with (out / "asset_manifest.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    with (out / "LICENSES.md").open("a", encoding="utf-8") as f:
        f.write(f"- **{name}** — {license_name} — source: {url} — sha256: `{entry['sha256']}`\n")
    return f"Asset téléchargé: {target} ({size} octets). Licence enregistrée dans {out / 'LICENSES.md'}"
