"""Registre de provenance des assets locaux (P9 — assets légaux).

Chaque ZIP ingéré produit `assets_manifest.json` : source, empreinte, licence
inconnue par défaut et statut « prototype local uniquement ». `audit_assets`
peut ainsi distinguer un asset original/CC0 d'un extrait de ROM.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

LEDGER_NAME = "assets_manifest.json"
SAFE_LICENSES = {"cc0", "mit", "original", "public domain", "public-domain"}


def sha256_file(path: Path | str) -> str:
    p = Path(path)
    h = hashlib.sha256()
    try:
        with p.open("rb") as fh:
            for block in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(block)
    except OSError:
        return ""
    return h.hexdigest()


def write_ledger(project_dir: Path | str, source: str, files: list[str],
                 license_name: str = "unknown", local_only: bool = True) -> Path:
    root = Path(project_dir)
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": str(source),
        "source_sha256": sha256_file(source) if Path(source).is_file() else "",
        "license": license_name,
        "local_only": bool(local_only),
        "distributable": (not local_only) and license_name.lower() in SAFE_LICENSES,
        "entries": [
            {
                "path": name,
                "sha256": sha256_file(root / name),
                "license": license_name,
                "local_only": bool(local_only),
            }
            for name in list(dict.fromkeys(files))[:500]
        ],
    }
    dest = root / LEDGER_NAME
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest


def read_ledger(project_dir: Path | str) -> dict:
    path = Path(project_dir) / LEDGER_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def is_distributable(project_dir: Path | str) -> bool:
    ledger = read_ledger(project_dir)
    return bool(ledger) and bool(ledger.get("distributable"))


def ledger_summary(project_dir: Path | str) -> str:
    ledger = read_ledger(project_dir)
    if not ledger:
        return "Aucun registre de provenance (assets non tracés)."
    entries = ledger.get("entries", [])
    state = "distribuable" if ledger.get("distributable") else "PROTOTYPE LOCAL — ne pas distribuer"
    return (f"{len(entries)} asset(s) tracé(s), source={ledger.get('source', 'inconnue')}, "
            f"licence={ledger.get('license', 'inconnue')}, {state}.")
