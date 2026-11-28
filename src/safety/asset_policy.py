"""Politique d'assets : prototype LOCAL autorisé, distribution stricte.

Par défaut (`strict=False`), les assets extraits de ROM peuvent être utilisés
dans un prototype jouable sur ton PC, avec un avertissement écrit dans le projet.
Avant diffusion, l'agent appelle `audit_assets(strict=True)` et doit remplacer
ces assets par des créations originales ou CC0.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.tools import tool

from config.settings import settings

FORBIDDEN_EXT = {".pbp", ".iso", ".bin", ".cue", ".xa", ".dat", ".stp", ".sth"}
FORBIDDEN_DIRS = {"reference", "roms", "extracted", "psx_extract", ".godot"}
SCAN_EXT = {".gd", ".tscn", ".tres", ".godot", ".json"}
PATTERN = re.compile(r"(reference/|res://reference|\.(pbp|iso|bin|cue|xa|dat|stp|sth)\b)", re.I)
NOTICE = "ASSET_NOTICE.md"


def _parts(path: Path) -> set[str]:
    return {p.lower() for p in path.parts}


def _is_strict(strict: bool) -> bool:
    return bool(strict or settings.asset_policy_strict)


def _write_notice(root: Path, lines: list[str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    p = root / NOTICE
    header = (
        "# ⚠️ Assets de référence — prototype local uniquement\n\n"
        f"Généré le {datetime.now(timezone.utc).isoformat()}.\n\n"
        "Ce projet utilise des ressources extraites d'un jeu commercial pour un test "
        "visuel privé. **Ne pas distribuer, vendre ou publier** ce jeu tant que ces "
        "ressources n'ont pas été remplacées par des assets originaux ou CC0.\n\n"
    )
    body = "\n".join(f"- {line}" for line in lines[:50]) or "- (aucune référence listée)"
    p.write_text(header + body + "\n", encoding="utf-8")
    return p


@tool
def check_asset_source(source_path: str, project_dir: str, strict: bool = False) -> str:
    """Vérifie un asset. strict=False = prototype local autorisé avec avis ; strict=True = blocage.

    Args:
        source_path: chemin du fichier à importer
        project_dir: racine du projet Godot
        strict: True uniquement avant distribution (bloque tout asset extrait)
    """
    src = Path(source_path).resolve()
    root = Path(project_dir).resolve()
    extracted = (src.suffix.lower() in FORBIDDEN_EXT) or bool(_parts(src) & FORBIDDEN_DIRS)
    if _is_strict(strict) and extracted:
        return (f"BLOQUÉ (mode distribution): '{src.name}' provient d'une ROM/image commerciale. "
                "Remplacez-le par un asset original ou CC0.")
    if extracted:
        notice = _write_notice(root, [f"{src} — usage prototype local, non distribuable"])
        return (f"OK (PROTOTYPE LOCAL): '{src}' est autorisé pour tester le rendu sur ce PC. "
                f"NON DISTRIBUABLE. Avis écrit dans {notice}. "
                "Avant livraison : audit_assets(strict=True) puis remplacement par un asset original/CC0.")
    try:
        src.relative_to(root)
    except ValueError:
        return f"ATTENTION: '{src}' est hors du projet. Vérifiez la licence avant import."
    return f"OK: '{src}' peut être utilisé (vérifiez tout de même sa licence)."


@tool
def audit_assets(project_dir: str, strict: bool = False) -> str:
    """Scanne le projet. strict=False = avis + prototype jouable ; strict=True = blocage avant livraison.

    Args:
        project_dir: racine du projet Godot
        strict: True pour la distribution (bloque), False pour le prototype local (avertit)
    """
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

    if not warnings:
        return f"✅ Audit OK : {scanned} fichiers scannés, aucune référence à un asset extrait."
    if _is_strict(strict):
        return ("⛔ AUDIT STRICTE — livraison bloquée, retirez ces références :\n"
                + "\n".join(warnings[:50])
                + "\nRemplacez par des assets originaux ou CC0 avant publication.")
    notice = _write_notice(root, warnings)
    return (f"⚠️ PROTOTYPE LOCAL AUTORISÉ : {len(warnings)} référence(s) à des assets extraits "
            f"({scanned} fichiers scannés). Le jeu est jouable sur ce PC pour ton test visuel et chrono.\n"
            + "\n".join(warnings[:20])
            + f"\nAvis enregistré dans {notice}. NE PAS DISTRIBUER. "
            "Avant publication : audit_assets(strict=True) + assets originaux/CC0.")
