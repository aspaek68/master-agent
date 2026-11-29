"""Entrée ZIP libre (P7) : coller/import un .zip dans l'agent sans contrôle licence.

Le but est de pouvoir tester vite : l'ingestion n'appelle jamais `asset_policy`
en mode strict. Une archive peut contenir des ROM ou des assets commerciaux,
elle est extraite dans un dossier temporaire et simplement **signalée** comme
non distribuable. Le blocage reste la porte de sortie `audit_assets(strict=True)`
au moment de livrer.

Les seules vérifications faites ici sont techniques (anti traversée de chemin,
anti zip-bomb, liens symboliques ignorés) : elles protègent la machine, pas la
licence.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import stat
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

from langchain_core.tools import tool

from config.settings import settings
from src.observability.events import emit
from src.safety.asset_ledger import write_ledger

# Extensions qui rendent le contenu non distribuable. Avertissement seulement.
SENSITIVE_SUFFIXES = {
    ".smc", ".sfc", ".swc", ".fig", ".bin", ".iso", ".cue", ".chd",
    ".pbp", ".zip", ".7z", ".rar", ".rom", ".nes", ".gb", ".gba",
}
_DRIVE = re.compile(r"^[A-Za-z]:")
_B64_MAGIC = "UEsDB"  # "PK\x03\x04" en base64
_NOTICE = "ZIP_NOTICE.md"


def _setting(name: str, default):
    return getattr(settings, name, default)


def ingest_root() -> Path:
    """Dossier d'extraction : configurable, sinon %TEMP%/dbz_zip_ingest."""
    configured = str(_setting("zip_ingest_dir", "") or "").strip()
    root = Path(configured) if configured else Path(tempfile.gettempdir()) / "dbz_zip_ingest"
    root.mkdir(parents=True, exist_ok=True)
    return root


def safe_member(name: str) -> str:
    """Nom de membre sûr, ou lève ValueError (zip-slip, absolu, lecteur Windows)."""
    if not name or "\x00" in name:
        raise ValueError("nom de membre vide ou invalide")
    normalized = str(name).replace("\\", "/")
    if normalized.startswith("/") or _DRIVE.match(normalized):
        raise ValueError(f"chemin absolu refusé: {name}")
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        raise ValueError(f"traversée de dossier refusée: {name}")
    clean = "/".join(p for p in parts if p not in ("", "."))
    if not clean:
        raise ValueError(f"membre sans nom exploitable: {name}")
    return clean


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return bool(mode and stat.S_ISLNK(mode))


def _is_encrypted(info: zipfile.ZipInfo) -> bool:
    return bool(info.flag_bits & 0x1)


def _sensitive(files: list[str]) -> list[str]:
    return [
        f for f in files
        if PurePosixPath(f).suffix.lower() in SENSITIVE_SUFFIXES
    ]


def _write_notice(dest: Path, sensitive: list[str]) -> Path:
    p = dest / _NOTICE
    lines = "\n".join(f"- {f}" for f in sensitive[:50]) or "- (archive signalée)"
    p.write_text(
        "# ⚠️ ZIP importé — prototype local uniquement\n\n"
        "Cette archive a été acceptée pour un test local **sans vérification de licence** "
        "à l'ingestion (P7). Elle peut contenir des ressources commerciales.\n\n"
        "**Ne pas distribuer, vendre ou publier** tant que ces ressources n'ont pas été "
        "remplacées par des assets originaux ou CC0.\n\n"
        "Avant livraison : `audit_assets(strict=True)` puis remplacement des assets.\n\n"
        f"{lines}\n",
        encoding="utf-8",
    )
    return p


def ingest_zip(source: str, dest: str = "") -> dict:
    """Extrait une archive de façon sûre. Ne vérifie jamais la licence.

    Args:
        source: chemin d'un fichier .zip (déjà résolu par `resolve_zip_input`).
        dest: dossier de sortie ; vide = dossier temporaire horodaté.

    Returns:
        Manifest JSON : fichiers extraits, avertissements, compteurs. N raising
        pas d'erreur métier : un problème est renvoyé dans `ok=False`.
    """
    if not _setting("zip_ingest_enabled", True):
        return {"ok": False, "error": "ingestion ZIP désactivée (ZIP_INGEST_ENABLED=false)",
                "license_checked": False}
    src = Path(source).expanduser().resolve()
    if not src.is_file():
        return {"ok": False, "error": f"ZIP introuvable: {src}", "license_checked": False}
    if not zipfile.is_zipfile(src):
        return {"ok": False, "error": f"archive ZIP invalide: {src.name}", "license_checked": False}

    out = Path(dest).expanduser().resolve() if dest else (
        ingest_root() / f"{src.stem}_{int(time.time() * 1000)}"
    )
    out.mkdir(parents=True, exist_ok=True)

    max_entries = int(_setting("zip_max_entries", 500))
    max_file = int(_setting("zip_max_file_bytes", 64 * 1024 * 1024))
    max_total = int(_setting("zip_max_total_bytes", 512 * 1024 * 1024))
    max_ratio = int(_setting("zip_max_ratio", 500))

    files: list[str] = []
    skipped: list[str] = []
    warnings: list[str] = []
    total = 0
    try:
        with zipfile.ZipFile(src) as zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                return {
                    "ok": False,
                    "error": f"trop d'entrées ({len(infos)} > {max_entries})",
                    "license_checked": False,
                    "dest": str(out),
                }
            for info in infos:
                if info.is_dir():
                    continue
                try:
                    rel = safe_member(info.filename)
                except ValueError as exc:
                    skipped.append(f"{info.filename}: {exc}")
                    continue
                if _is_symlink(info):
                    skipped.append(f"{rel}: lien symbolique ignoré")
                    continue
                if _is_encrypted(info):
                    skipped.append(f"{rel}: archive chiffrée ignorée")
                    continue
                if info.file_size > max_file:
                    skipped.append(f"{rel}: fichier trop gros ({info.file_size} > {max_file})")
                    continue
                total += info.file_size
                if total > max_total:
                    skipped.append(f"{rel}: taille totale dépassée ({total} > {max_total})")
                    total -= info.file_size
                    continue
                if info.compress_size > 0 and info.file_size > info.compress_size * max_ratio:
                    skipped.append(f"{rel}: ratio de compression suspect (anti zip-bomb)")
                    continue

                target = out / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as reader, target.open("wb") as writer:
                    remaining = max_file
                    while True:
                        block = reader.read(1024 * 1024)
                        if not block:
                            break
                        remaining -= len(block)
                        if remaining < 0:
                            raise ValueError(f"{rel}: taille réelle supérieure au maximum autorisé")
                        writer.write(block)
                files.append(rel)
    except Exception as exc:
        return {
            "ok": False,
            "error": f"extraction interrompue: {exc}",
            "license_checked": False,
            "dest": str(out),
            "files": files,
            "skipped": skipped,
        }

    sensitive = _sensitive(files)
    if sensitive:
        warn = (f"{len(sensitive)} fichier(s) potentiellement commercial"
                f"{'s' if len(sensitive) > 1 else ''} dans l'archive — prototype local uniquement, "
                "NE PAS DISTRIBUER (aucune vérification licence à l'ingestion).")
        warnings.append(warn)
        notice = str(_write_notice(out, sensitive))
    else:
        notice = ""
    if skipped:
        warnings.append(f"{len(skipped)} entrée(s) ignorée(s) pour raison technique.")

    # P9 : traçage de provenance. Aucun jugement de licence ici : l'asset est
    # enregistré comme « prototype local » et le strict reste la porte de sortie.
    ledger_path = ""
    try:
        ledger_path = str(write_ledger(out, str(src), files, license_name="unknown", local_only=True))
    except OSError:
        pass

    emit("zip_ingested", thread_id="", source=src.name, files=len(files),
         bytes=total, warnings=len(warnings), license_checked=False)
    return {
        "ok": True,
        "source": str(src),
        "dest": str(out),
        "entries": len(files),
        "files": files[:100],
        "bytes": total,
        "warnings": warnings,
        "skipped": skipped[:50],
        "sensitive": sensitive[:50],
        "notice": notice,
        "ledger": ledger_path,
        "license_checked": False,
    }


def ingest_bytes(data: bytes, filename: str = "pasted.zip", dest: str = "") -> dict:
    """Écrit des octets reçus (upload Streamlit ou base64) puis ingère le ZIP."""
    root = ingest_root()
    safe_name = Path(filename or "pasted.zip").name
    path = root / f"{int(time.time() * 1000)}_{safe_name}"
    path.write_bytes(data)
    return ingest_zip(str(path), dest=dest)


def resolve_zip_input(value: str) -> str:
    """Accepte un chemin de ZIP ou un ZIP collé en base64 ; retourne un chemin.

    Le contrôle licence n'intervient jamais ici : on regarde seulement la magic
    bytes ZIP pour décider s'il faut décoder en base64.
    """
    text = str(value or "").strip()
    if not text:
        raise ValueError("ZIP vide")
    path = Path(text).expanduser()
    if path.is_file():
        return str(path.resolve())
    payload = text.split(",", 1)[-1] if text.startswith("data:") else text
    payload = re.sub(r"\s+", "", payload)
    if payload.startswith(_B64_MAGIC):
        try:
            data = base64.b64decode(payload + "=" * (-len(payload) % 4), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"base64 ZIP invalide: {exc}") from exc
        if not data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            raise ValueError("le base64 collé n'est pas un ZIP")
        root = ingest_root()
        pasted = root / f"pasted_{int(time.time() * 1000)}.zip"
        pasted.write_bytes(data)
        return str(pasted)
    raise ValueError(f"chemin ZIP introuvable et base64 invalide: {text[:80]}")


@tool
def ingest_zip_tool(zip_path: str, dest: str = "") -> str:
    """Importe un ZIP collé par l'utilisateur dans un dossier temporaire local.

    Aucune vérification de licence à l'ingestion : un avertissement est écrit
    si l'archive contient des ROM/assets commerciaux. Ne PAS distribuer sans
    `audit_assets(strict=True)` et remplacement des assets.

    Args:
        zip_path: chemin du .zip ou contenu base64 collé par l'utilisateur
        dest: dossier d'extraction (optionnel, sinon temporaire horodaté)
    """
    try:
        manifest = ingest_zip(resolve_zip_input(zip_path), dest=dest)
    except Exception as exc:
        manifest = {"ok": False, "error": str(exc), "license_checked": False}
    return json.dumps(manifest, ensure_ascii=False, default=str)
