"""Capture de vrais écrans SNES via Mesen 2 headless (100 % local).

Produit une arène réelle et deux fighters détourés depuis les captures
d'écran de l'émulateur — aucun rendu procédural, aucun token, aucun cloud.
"""
from __future__ import annotations

import os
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

MESEN_LUA = r'''
local OUT = "__OUT__"
local function wbin(name, data)
  local f = io.open(OUT .. "/" .. name, "wb")
  if not f then return false end
  f:write(data); f:close(); return true
end
local frame = 0
local want = { [1380] = "portrait", [2820] = "stage" }
local all = { "a", "b", "x", "y", "l", "r", "up", "down", "left", "right", "start", "select" }
local function on(f, from, to) return f >= from and f <= to and (f - from) % 12 < 4 end
emu.addEventCallback(function()
  frame = frame + 1
  local b = {}
  for _, k in ipairs(all) do b[k] = false end
  if on(frame, 10, 120) then b.start = true end
  if on(frame, 140, 300) then b.a = true end
  if on(frame, 320, 400) then b.right = true end
  if on(frame, 420, 540) then b.start = true end
  if on(frame, 560, 760) then b.a = true end
  if on(frame, 780, 900) then b.left = true end
  if on(frame, 920, 1100) then b.a = true end
  if on(frame, 1420, 1700) then b.a = true end
  if on(frame, 1720, 1900) then b.start = true end
  if on(frame, 1920, 2300) then b.a = true end
  if on(frame, 2320, 2500) then b.start = true end
  if on(frame, 2520, 2900) then b.right = true end
  emu.setInput(0, b)
end, emu.eventType.inputPolled)
emu.addEventCallback(function()
  local name = want[frame]
  if name then wbin(name .. ".png", emu.takeScreenshot()) end
  if frame >= 2910 then
    local f = io.open(OUT .. "/done.txt", "w")
    if f then f:write("frames=" .. frame .. "\n"); f:close() end
    emu.stop(0)
  end
end, emu.eventType.endFrame)
'''


def _load_rom_bytes(rom_path: str) -> tuple[bytes, str]:
    p = Path(rom_path)
    if not p.exists():
        raise FileNotFoundError(p)
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".smc", ".sfc", ".bin", ".rom", ".fig"))]
            if not names:
                raise ValueError("Aucune ROM SNES (.smc/.sfc/.bin) dans le ZIP")
            return z.read(names[0]), f"{p.name} -> {names[0]}"
    return p.read_bytes(), p.name


def _alpha_fighter(portrait: Path, dest: Path) -> tuple[int, int]:
    """Détoure le personnage principal d'une capture à fond noir."""
    img = Image.open(portrait).convert("RGB")
    gray = np.asarray(img.convert("L"), dtype=np.uint8)
    mask = (gray > 26).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    best, area = -1, 0
    for i in range(1, n):
        if int(stats[i, cv2.CC_STAT_AREA]) > area:
            best, area = i, int(stats[i, cv2.CC_STAT_AREA])
    if best < 0 or area < 400:
        img.save(dest)
        return img.size
    x = int(stats[best, cv2.CC_STAT_LEFT])
    y = int(stats[best, cv2.CC_STAT_TOP])
    w = int(stats[best, cv2.CC_STAT_WIDTH])
    h = int(stats[best, cv2.CC_STAT_HEIGHT])
    # Le texte à droite du portrait reste connecté par le halo : on garde
    # uniquement la silhouette du personnage (largeur max 112 px sur 256).
    w = min(w, 112)
    pad = 4
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(img.width, x + w + pad), min(img.height, y + h + pad)
    crop = np.asarray(img.crop((x0, y0, x1, y1)), dtype=np.uint8)
    lc = labels[y0:y1, x0:x1]
    gc = gray[y0:y1, x0:x1]
    alpha = np.clip((gc.astype(np.float32) - 10.0) * 255.0 / 38.0, 0, 255).astype(np.uint8)
    alpha[lc != best] = 0
    Image.fromarray(np.dstack((crop, alpha)), "RGBA").save(dest)
    return (x1 - x0, y1 - y0)


@tool
def capture_snes_emulation_assets(rom_path: str, output_dir: str, mesen_exe: str = "") -> str:
    """Capture de vrais écrans SNES via Mesen 2 headless et extrait arène + 2 fighters PNG.

    Navigue automatiquement jusqu'à un écran de personnage puis jusqu'à une scène
    de combat, récupère les captures d'écran réelles de l'émulateur, détoure le
    personnage (fond noir) et produit `arena.png`, `fighter.png`, `fighter2.png`.
    100 % local, aucun token, aucun rendu procédural.
    """
    exe = Path(mesen_exe) if mesen_exe else Path(
        os.getenv("MESEN_EXE", str(settings.root_dir / "tools" / "mesen2" / "Mesen.exe"))
    )
    if not exe.exists():
        return f"Mesen 2 introuvable: {exe} (définir MESEN_EXE ou mesen_exe)"
    try:
        data, label = _load_rom_bytes(rom_path)
    except Exception as e:
        return f"ROM illisible: {e}"
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    # Mesen's Lua io.open échoue sur les chemins contenant des espaces : on
    # utilise le dossier temporaire système (sans espace) pour les captures.
    tmp = Path(tempfile.mkdtemp(prefix="mesen_assets_", dir=tempfile.gettempdir()))
    try:
        rom = tmp / "game.sfc"
        rom.write_bytes(data)
        lua = tmp / "capture.lua"
        lua.write_text(MESEN_LUA.replace("__OUT__", tmp.as_posix().replace("\\", "/")), encoding="utf-8")
        cmd = [
            str(exe), "--testrunner", "--timeout=180",
            "--snes.port1.type=SnesController",
            "--debug.scriptWindow.allowIoOsAccess=true",
            "--doNotSaveSettings", str(lua), str(rom),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=str(exe.parent))
        portrait, stage = tmp / "portrait.png", tmp / "stage.png"
        if not portrait.exists() or not stage.exists():
            tail = ((r.stdout or "") + (r.stderr or ""))[-1200:]
            return (f"Échec capture Mesen (exit {r.returncode}). "
                    f"portrait={portrait.exists()}, stage={stage.exists()}.\n{tail}")

        arena = Image.open(stage).convert("RGB")
        arena = arena.crop((0, 12, arena.width, arena.height - 12))
        arena.save(out / "arena.png")
        fsize = _alpha_fighter(portrait, out / "fighter.png")

        with Image.open(out / "fighter.png") as im:
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8).copy()
        flip = rgba[:, ::-1, :].copy()
        flip[:, :, 0], flip[:, :, 2] = flip[:, :, 2].copy(), flip[:, :, 0].copy()
        flip[:, :, 1] = np.clip(flip[:, :, 1].astype(np.int16) + 10, 0, 255).astype(np.uint8)
        Image.fromarray(flip, "RGBA").save(out / "fighter2.png")
        return (f"Assets d'émulation extraits ({label}) vers {out}\n"
                f"arena.png {arena.size[0]}x{arena.size[1]}\n"
                f"fighter.png {fsize[0]}x{fsize[1]} (alpha)\n"
                f"fighter2.png {flip.shape[1]}x{flip.shape[0]} (alpha, teinté)\n"
                f"Mesen exit={r.returncode}")
    except Exception as e:
        return f"Erreur capture emulation: {type(e).__name__}: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
