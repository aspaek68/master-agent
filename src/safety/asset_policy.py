"""Garde-fou légal : empêche l'import d'assets extraits de jeux commerciaux dans le jeu."""
from __future__ import annotations

import re
from pathlib import Path

from langchain_core.tools import tool

FORBIDDEN_EXT = {".pbp", ".iso", ".bin", ".cue", ".xa", ".dat", ".stp", ".sth"}
FORBIDDEN_DIRS = {"reference", "roms", "extracted", "psx_extract"}
SCAN_EXT = {".gd", ".tscn", ".tres", ".godot", ".json"}
PATTERN = re.compile(r"(reference/|res://reference|\.(pbp|iso|bin|cue|xa|dat|stp|sth)\b)", re.I)


def _parts(path: Path) -> set[str]:
    return {p.lower() for p in path.parts}


@tool
def check_asset_source(source_path: str, project_dir: str) -> str:
    """Vérifie qu'un asset peut être copié dans le jeu (bloque les extraits commerciaux)."""
    src = Path(source_path).resolve()
    root = Path(project_dir).resolve()
    if src.suffix.lower() in FORBIDDEN_EXT:
        return f"BLOQUÉ: '{src.name}' est une image/ressource de jeu commercial. Analyse uniquement, ne pas importer."
    if _parts(src) & FORBIDDEN_DIRS:
        return f"BLOQUÉ: '{src}' provient d'un dossier de référence/extraction. Créez un asset original à la place."
    try:
        src.relative_to(root)
    except ValueError:
        return f"ATTENTION: '{src}' est hors du projet. Vérifiez la licence avant import."
    return f"OK: '{src}' peut être utilisé (vérifiez tout de même sa licence)."


@tool
def audit_assets(project_dir: str) -> str:
    """Scanne le projet Godot et signale toute référence à des assets extraits/interdits."""
    root = Path(project_dir)
    if not root.exists():
        return f"Projet introuvable: {root}"
    warnings: list[str] = []
    scanned = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SCAN_EXT:
            continue
        if _parts(path) & FORBIDDEN_DIRS:
            continue
        scanned += 1
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            continue
        for i, line in enumerate(lines, 1):
            if PATTERN.search(line):
                warnings.append(f"{path.relative_to(root)}:{i}: {line.strip()[:140]}")
    forbidden_files = [
        p.relative_to(root) for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in FORBIDDEN_EXT and not (_parts(p) & FORBIDDEN_DIRS)
    ]
    for f in forbidden_files[:30]:
        warnings.append(f"FICHIER INTERDIT: {f}")
    if warnings:
        return ("⚠️ AUDIT LÉGAL — corrigez avant livraison :\n" + "\n".join(warnings[:50])
                + "\nRègle : seules des assets originaux ou CC0 peuvent être distribués.")
    return f"✅ Audit légal OK : {scanned} fichiers scannés, aucune référence à un asset extrait."
