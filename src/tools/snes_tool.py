"""Extraction de graphismes SNES (SFC/SMC) en PNG, 100 % local.

Décode les tuiles 4 bpp et les palettes CGRAM (BGR555) pour produire des
spritesheets exploitables par l'upscaler neuronal puis par Godot.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import cv2
import numpy as np
from langchain_core.tools import tool
from PIL import Image

from config.settings import settings


def _u16(data: bytes, off: int) -> int:
    return data[off] | (data[off + 1] << 8)


def _load_rom(rom_path: str) -> tuple[bytes, str]:
    p = Path(rom_path)
    if not p.exists():
        raise FileNotFoundError(p)
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".smc", ".sfc", ".bin", ".rom", ".fig"))]
            if not names:
                raise ValueError("Aucune ROM SNES (.smc/.sfc/.bin) dans le ZIP")
            data = z.read(names[0])
            label = f"{p.name} -> {names[0]}"
    else:
        data = p.read_bytes()
        label = p.name
    # Les dumps no-intro sont headerless. Un éventuel header SMC est explicite
    # (parametre has_smc_header) pour ne jamais decaler les offsets de tuiles.
    return data, label


def _bgr555(c: int) -> tuple[int, int, int]:
    return ((c & 31) << 3, ((c >> 5) & 31) << 3, ((c >> 10) & 31) << 3)


def _palette_rgb(data: bytes, off: int) -> list[tuple[int, int, int]]:
    return [_bgr555(_u16(data, off + 2 * i)) for i in range(16)]


def _palette_score(data: bytes, off: int) -> int:
    if off + 32 > len(data):
        return 0
    colors = [_u16(data, off + 2 * i) for i in range(16)]
    distinct = len(set(colors))
    if distinct < 4:
        return 0
    usable = sum(1 for c in colors if c not in (0, 0x7FFF))
    if usable < 4:
        return 0
    rgb = np.asarray([_bgr555(c) for c in colors], dtype=np.float32)
    spread = float(rgb.std())
    if spread < 12:
        return 0
    return int(distinct * 10 + min(80, spread))


def _find_palettes(data: bytes, limit: int = 64) -> list[tuple[int, int]]:
    """Cherche des palettes 16 couleurs. Score = diversité + étalement."""
    candidates: list[tuple[int, int]] = []
    n = len(data) - 32
    for off in range(0, n, 2):
        first = _u16(data, off)
        if first not in (0, 0x7FFF, 0x001F, 0x03E0, 0x7C00):
            continue
        score = _palette_score(data, off)
        if score:
            candidates.append((score, off))
    candidates.sort(reverse=True)
    picked: list[tuple[int, int]] = []
    for score, off in candidates:
        if all(abs(off - o) > 64 for _, o in picked):
            picked.append((score, off))
            if len(picked) >= limit:
                break
    return picked


def _tile_indices(tile: bytes) -> list[int]:
    out = []
    for y in range(8):
        a, b = tile[2 * y], tile[2 * y + 1]
        c, d = tile[16 + 2 * y], tile[16 + 2 * y + 1]
        for x in range(8):
            bit = 7 - x
            out.append(((a >> bit) & 1) | (((b >> bit) & 1) << 1)
                       | (((c >> bit) & 1) << 2) | (((d >> bit) & 1) << 3))
    return out


def _tile_score(idx: list[int]) -> int:
    """Distingue les vraies tuiles (pixels voisins corrélés) du bruit binaire."""
    nz = sum(1 for i in idx if i)
    distinct = len(set(idx))
    if nz < 8 or nz > 56 or distinct < 2 or distinct > 12:
        return 0
    same_x = sum(idx[y * 8 + x] == idx[y * 8 + x + 1] for y in range(8) for x in range(7)) / 56
    same_y = sum(idx[y * 8 + x] == idx[(y + 1) * 8 + x] for y in range(7) for x in range(8)) / 56
    if same_x < 0.28 or same_y < 0.20:
        return 0
    return int((same_x + same_y) * 50 + distinct * 2)


def _find_tile_runs(
    data: bytes,
    palette_off: int,
    min_run: int = 4,
    max_scan: int = 0,
) -> list[tuple[int, int, int]]:
    """Trouve des suites de tuiles 4 bpp plausibles. Retourne (offset, nombre, score)."""
    pal = _palette_rgb(data, palette_off)
    end = min(len(data) - 32, max_scan or len(data))
    runs: list[tuple[int, int, int]] = []
    start, total, count = -1, 0, 0
    for off in range(0, end, 32):
        tile = data[off:off + 32]
        # Filtre rapide : au moins deux octets non nuls dans les plans bas.
        # (les sprites 4 bpp n'utilisent pas toujours les 4 plans)
        if sum(1 for b in tile[0:16] if b) < 2:
            score = 0
        else:
            score = _tile_score(_tile_indices(tile))
        if score:
            if start < 0:
                start = off
                total, count = 0, 0
            total += score
            count += 1
        elif start >= 0:
            if count >= min_run:
                runs.append((start, count, total))
            start, total, count = -1, 0, 0
    if start >= 0 and count >= min_run:
        runs.append((start, count, total))
    runs.sort(key=lambda r: r[2], reverse=True)
    return runs


def _palette_fit(data: bytes, offset: int, palette_off: int, tiles: int = 8) -> int:
    """Mesure combien d'index distincts une palette donne sur les tuiles ciblées."""
    used: set[int] = set()
    for i in range(min(tiles, max(1, (len(data) - offset) // 32))):
        used.update(_tile_indices(data[offset + i * 32:offset + i * 32 + 32]))
    used.discard(0)
    return len(used) * 10 + _palette_score(data, palette_off)


def _render_tiles(data: bytes, offset: int, count: int, palette_off: int, tiles_per_row: int = 16) -> Image.Image:
    pal = _palette_rgb(data, palette_off)
    rows = max(1, (count + tiles_per_row - 1) // tiles_per_row)
    im = Image.new("RGBA", (tiles_per_row * 8, rows * 8), (0, 0, 0, 0))
    px = im.load()
    for i in range(count):
        off = offset + i * 32
        if off + 32 > len(data):
            break
        idx = _tile_indices(data[off:off + 32])
        tx, ty = (i % tiles_per_row) * 8, (i // tiles_per_row) * 8
        for p, color_index in enumerate(idx):
            x, y = tx + (p % 8), ty + (p // 8)
            if color_index == 0:
                px[x, y] = (0, 0, 0, 0)
            else:
                r, g, b = pal[color_index]
                px[x, y] = (r, g, b, 255)
    return im


def _parse_hex(value: object) -> int:
    if isinstance(value, int):
        return int(value)
    return int(str(value).strip(), 0)


@tool
def inspect_snes_rom(rom_path: str) -> str:
    """Inspecte une ROM SNES (ZIP/SFC/SMC) : titre, mode mémoire, palettes et zones de tuiles détectées."""
    data, label = _load_rom(rom_path)
    title = ""
    mode = "inconnu"
    for base, candidate in ((0x7FC0, "LoROM"), (0xFFC0, "HiROM")):
        raw = data[base:base + 21]
        txt = re.sub(r"[^\x20-\x7e]", "", raw.decode("ascii", "replace")).strip()
        if len(txt) >= 4:
            title, mode = txt, candidate
            break
    pals = _find_palettes(data, limit=24)
    lines = [f"ROM: {label}", f"Taille: {len(data)} octets ({len(data)//1024} Kio)",
             f"Titre: {title or '(non détecté)'}", f"Mode: {mode}",
             f"Palettes 16 couleurs candidates: {len(pals)}"]
    for score, off in pals[:10]:
        runs = _find_tile_runs(data, off, min_run=8, max_scan=1_500_000)
        if runs:
            best = runs[0]
            lines.append(f"  palette @{off:#x} (score {score}) -> tuiles @{best[0]:#x} x{best[1]}")
    if len(lines) == 5:
        lines.append("  Aucune zone de tuiles Automatique trouvée : utilisez extract_snes_tiles avec un offset explicite.")
    return "\n".join(lines)


@tool
def extract_snes_tiles(
    rom_path: str,
    output_path: str,
    offset: str,
    count: int = 128,
    palette_offset: str = "",
    tiles_per_row: int = 16,
) -> str:
    """Extrait N tuiles 4 bpp depuis un offset hexadécimal de la ROM en PNG RGBA.

    Args:
        offset: offset ROM en hex (ex: '0x20000')
        palette_offset: offset d'une palette 16 couleurs (ex: '0x30000'). Vide = auto.
    """
    data, _ = _load_rom(rom_path)
    off = _parse_hex(offset)
    if not (0 <= off < len(data)):
        return f"Offset hors ROM: {offset:#x}"
    count = max(1, min(4096, int(count)))
    if palette_offset:
        poff = _parse_hex(palette_offset)
    else:
        best = _find_palettes(data, limit=48)
        if not best:
            return "Aucune palette détectée. Fournissez palette_offset."
        # Palette qui colore le mieux les tuiles ciblées (index distincts utilisés).
        scored = [(_palette_fit(data, off, po), po) for _, po in best[:16]]
        scored.sort(reverse=True)
        poff = scored[0][1]
    im = _render_tiles(data, off, count, poff, max(1, int(tiles_per_row)))
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out)
    return (f"Tuiles SNES extraites: {out} ({im.size[0]}x{im.size[1]}, "
            f"{count} tuiles depuis {off:#x}, palette {poff:#x}). "
            "Étape suivante: upscale_image(...) pour un rendu HD neuronal.")


@tool
def extract_snes_sprites(
    rom_path: str,
    output_dir: str,
    limit: int = 8,
    min_run: int = 8,
    tiles_per_row: int = 16,
) -> str:
    """Détecte automatiquement les banques de sprites et exporte des spritesheets PNG."""
    data, _ = _load_rom(rom_path)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    pals = _find_palettes(data, limit=32)
    if not pals:
        return "Aucune palette 16 couleurs détectée."
    best_pal, best_runs, best_score = None, [], -1
    for score, poff in pals[:10]:
        runs = _find_tile_runs(data, poff, min_run=max(6, int(min_run)), max_scan=2_000_000)
        # On privilégie la palette qui donne le plus de tuiles exploitables et bien colorées.
        rank = sum(run[2] for run in runs[:10]) + sum(_palette_fit(data, run[0], poff) for run in runs[:10])
        if rank > best_score:
            best_pal, best_runs, best_score = poff, runs, rank
    if not best_runs:
        return "Aucune banque de tuiles détectée. Utilisez extract_snes_tiles avec un offset."
    made = []
    for start, count, score in best_runs[:int(limit)]:
        # Chaque banque de tuiles peut utiliser une palette différente : on choisit
        # celle qui colore le mieux ses propres tuiles (index 1..15 les plus variés).
        local_pal = max(
            (_palette_fit(data, start, poff, tiles=min(count, 16)), poff) for _, poff in pals[:16]
        )[1]
        name = f"snes_{start:06x}.png"
        p = out / name
        im = _render_tiles(data, start, count, local_pal, int(tiles_per_row))
        im.save(p)
        made.append(f"{name} ({im.size[0]}x{im.size[1]}, @{start:#x}, {count} tuiles, pal {local_pal:#x})")
    swatch = Image.new("RGBA", (16 * 16, 16))
    sp = swatch.load()
    for i, rgb in enumerate(_palette_rgb(data, best_pal)):
        sp[i * 16, 0] = (*rgb, 255)
    swatch.save(out / "palette.png")
    return (f"{len(made)} spritesheets exportées ({out}), palette @{best_pal:#x} :\n"
            + "\n".join(made) + "\nPalette: palette.png")
