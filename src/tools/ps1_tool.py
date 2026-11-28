"""Extraction d'assets PS1 : PBP -> BIN/CUE -> ISO -> fichiers (pycdlib)."""
from __future__ import annotations

import fnmatch
import os
import re
import struct
import subprocess
from pathlib import Path

import pycdlib
from langchain_core.tools import tool

from config.settings import settings

PSXPACKAGER = Path(os.getenv("PSXPACKAGER_PATH", settings.psxpackager_path))


def _find_packager() -> Path:
    if PSXPACKAGER.exists():
        return PSXPACKAGER
    import shutil

    found = shutil.which("psxpackager")
    return Path(found) if found else PSXPACKAGER


@tool
def inspect_pbp(pbp_path: str) -> str:
    """Inspecte un fichier PBP PS1 (magic, version, offsets, type d'image, ID du jeu)."""
    p = Path(pbp_path)
    if not p.exists():
        return f"Fichier introuvable: {p}"
    with p.open("rb") as f:
        head = f.read(40)
        if len(head) < 40 or head[:4] != b"\x00PBP":
            return "Pas un PBP valide (magic attendu: 00 50 42 50)."
        version = struct.unpack_from("<I", head, 4)[0]
        offsets = struct.unpack_from("<8I", head, 8)
        psar, mdat = offsets[6], offsets[7]
        f.seek(mdat)
        magic = f.read(16).decode("ascii", "replace")
        f.seek(0)
        id_head = f.read(8192)
    kind = {
        "PSISOIMG0000": "ISO simple compressée",
        "PSTITLEIMG000000": "Multi-disques",
    }.get(magic[:12], "inconnue")
    ids = sorted(set(re.findall(rb"[A-Z]{4}[_-]?\d{4,5}", id_head)))
    game_ids = [i.decode("ascii", "replace") for i in ids[:5]]
    return (
        f"PBP: {p}\nTaille: {p.stat().st_size} octets\nVersion: {version:#x}\n"
        f"Offsets: {[hex(x) for x in offsets]}\nPSAR: {psar}, MDAT: {mdat}\n"
        f"Magic MDAT: {magic!r} ({kind})\nIDs détectés: {game_ids or 'aucun'}\n"
        f"Extracteur: {_find_packager()} ({'présent' if _find_packager().exists() else 'absent'})"
    )


@tool
def extract_pbp(pbp_path: str, output_dir: str, timeout: int = 1800) -> str:
    """Convertit un PBP PS1 en .bin + .cue avec PSXPackager (outil gratuit)."""
    exe = _find_packager()
    if not exe.exists():
        return "PSXPackager absent. Installez-le dans tools/psxpackager/ ou définissez PSXPACKAGER_PATH."
    src, out = Path(pbp_path), Path(output_dir)
    if not src.exists():
        return f"Fichier introuvable: {src}"
    out.mkdir(parents=True, exist_ok=True)
    cmd = [str(exe), "-i", str(src), "-o", str(out), "-x", "-v", "1"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(out))
    except subprocess.TimeoutExpired:
        return f"TIMEOUT ({timeout}s)"
    except Exception as e:
        return f"Erreur: {e}"
    log = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
    made = [f"{p} ({p.stat().st_size} octets)" for p in sorted(out.glob("*.bin")) + sorted(out.glob("*.cue"))]
    return (log[-4000:] or "(aucune sortie)") + f"\n[EXIT {r.returncode}]\nFichiers: " + (", ".join(made) or "aucun")


@tool
def bin_to_iso(bin_path: str, output_path: str) -> str:
    """Convertit une image BIN PS1 (secteurs 2352) en ISO (secteurs 2048) lisible par pycdlib."""
    src, dst = Path(bin_path), Path(output_path)
    if not src.exists():
        return f"Fichier introuvable: {src}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with src.open("rb") as f, dst.open("wb") as g:
        while True:
            sector = f.read(2352)
            if len(sector) < 2352:
                break
            g.write(sector[24:2072])
            count += 1
    if count == 0:
        dst.unlink(missing_ok=True)
        return "Aucun secteur 2352 détecté (le fichier est peut-être déjà une ISO)."
    return f"ISO créée: {dst} ({count} secteurs, {dst.stat().st_size} octets)"


def _iso_open(path: str):
    iso = pycdlib.PyCdlib()
    iso.open(str(path))
    return iso


def _name(rec) -> str:
    return rec.file_identifier().decode("utf-8", "replace")


@tool
def list_ps1_files(iso_path: str, pattern: str = "*", limit: int = 300) -> str:
    """Liste les fichiers d'une ISO/BIN PS1 (filtrable par motif, ex: *.TIM, *.XA)."""
    p = Path(iso_path)
    if not p.exists():
        return f"Fichier introuvable: {p}"
    try:
        iso = _iso_open(str(p))
    except Exception as e:
        return f"Ouverture ISO échouée: {e}. Essayez bin_to_iso d'abord."
    found: list[str] = []
    depth = 0

    def walk(path: str, d: int) -> None:
        if d > 8 or len(found) >= limit:
            return
        try:
            children = list(iso.list_children(iso_path=path))
        except Exception:
            return
        for rec in children:
            if len(found) >= limit:
                break
            name = _name(rec)
            if name in (".", ".."):
                continue
            full = path.rstrip("/") + "/" + name
            is_dir = rec.isdir if isinstance(rec.isdir, bool) else rec.is_dir()
            if is_dir:
                walk(full, d + 1)
            elif fnmatch.fnmatch(name.lower(), pattern.lower()):
                size = getattr(rec, "data_length", 0)
                found.append(f"{full} ({size} octets)")

    try:
        walk("/", 0)
    finally:
        iso.close()
    return "\n".join(found[:limit]) or f"(aucun fichier pour '{pattern}')"


@tool
def extract_ps1_file(iso_path: str, internal_path: str, output_path: str) -> str:
    """Extrait un fichier d'une ISO PS1 (chemin ressemblant à /ACE2.DAT;1)."""
    p = Path(iso_path)
    if not p.exists():
        return f"Fichier introuvable: {p}"
    dst = Path(output_path)
    ipath = internal_path if internal_path.startswith("/") else "/" + internal_path
    try:
        iso = _iso_open(str(p))
        with iso.open_file_from_iso(iso_path=ipath) as f:
            data = f.read()
    except Exception as e:
        return f"Extraction échouée: {e}"
    finally:
        try:
            iso.close()
        except Exception:
            pass
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return f"Extrait: {ipath} -> {dst} ({len(data)} octets)"
