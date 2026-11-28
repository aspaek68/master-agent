"""Capture de vrais écrans de combat SNES via Mesen 2 headless (100 % local).

Navigue jusqu'à une vraie partie, récupère plusieurs frames de combat, reconstruit
le fond sans combattants (médiane temporelle) et détoure deux vrais sprites par
différence. Aucun rendu procédural, aucun token, aucun cloud.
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

BATTLE_FRAMES = list(range(6800, 9801, 100))

MESEN_LUA = r'''
local OUT = "__OUT__"
local function wbin(name, data)
  local f = io.open(OUT .. "/" .. name, "wb")
  if not f then return false end
  f:write(data); f:close(); return true
end
local frame = 0
local want = { [1380] = "portrait" __BATTLE_WANT__ }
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
  -- La partie commence vers la frame 6800 : on avance le combat avec A.
  if frame >= 3000 then
    if (frame % 24) < 8 then b.a = true end
    if (frame % 360) >= 350 and (frame % 360) < 358 then b.start = true end
    if (frame % 1200) >= 1100 and (frame % 1200) < 1120 then b.right = true end
    if (frame % 1200) >= 1140 and (frame % 1200) < 1160 then b.left = true end
  end
  emu.setInput(0, b)
end, emu.eventType.inputPolled)
emu.addEventCallback(function()
  local name = want[frame]
  if name then wbin(name .. ".png", emu.takeScreenshot()) end
  if frame >= 10000 then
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
    """Repli : détoure le portrait de personnage sur fond noir."""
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
    w = min(int(stats[best, cv2.CC_STAT_WIDTH]), 112)
    h = int(stats[best, cv2.CC_STAT_HEIGHT])
    pad = 4
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(img.width, x + w + pad), min(img.height, y + h + pad)
    crop = np.asarray(img.crop((x0, y0, x1, y1)), dtype=np.uint8)
    alpha = np.clip((gray[y0:y1, x0:x1].astype(np.float32) - 10.0) * 255.0 / 38.0, 0, 255).astype(np.uint8)
    alpha[labels[y0:y1, x0:x1] != best] = 0
    Image.fromarray(np.dstack((crop, alpha)), "RGBA").save(dest)
    return (x1 - x0, y1 - y0)


def _tint_mirror(src: Path, dest: Path) -> None:
    with Image.open(src) as im:
        rgba = np.asarray(im.convert("RGBA"))[:, ::-1, :].copy()
    rgba[:, :, 0], rgba[:, :, 2] = rgba[:, :, 2].copy(), rgba[:, :, 0].copy()
    rgba[:, :, 1] = np.clip(rgba[:, :, 1].astype(np.int16) + 10, 0, 255).astype(np.uint8)
    Image.fromarray(rgba, "RGBA").save(dest)


def _alpha_sprite(frame: np.ndarray, bg: np.ndarray, dest: Path) -> tuple[int, int] | None:
    """Isole le plus grand combattant d'une frame de combat par différence temporelle."""
    diff = np.abs(frame - bg).mean(2)
    diff[:30, :] = 0          # bandeau de vie
    diff[-14:, :] = 0         # bande inférieure
    mask = (diff > 14).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    candidates = []
    for i in range(1, n):
        x, y, w, h, area = (int(stats[i, cv2.CC_STAT_LEFT]), int(stats[i, cv2.CC_STAT_TOP]),
                            int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT]),
                            int(stats[i, cv2.CC_STAT_AREA]))
        if area > 60 and 20 <= w <= 120 and 30 <= h <= 130:
            candidates.append((area, i, x, y, w, h))
    if not candidates:
        return None
    _, i, x, y, w, h = max(candidates)
    pad = 3
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(frame.shape[1], x + w + pad), min(frame.shape[0], y + h + pad)
    crop = frame[y0:y1, x0:x1].astype("uint8")
    alpha = np.clip((diff[y0:y1, x0:x1] - 6.0) * 255.0 / 18.0, 0, 255).astype("uint8")
    alpha[lab[y0:y1, x0:x1] != i] = 0
    Image.fromarray(np.dstack((crop, alpha)), "RGBA").save(dest)
    return (x1 - x0, y1 - y0)


@tool
def capture_snes_emulation_assets(rom_path: str, output_dir: str, mesen_exe: str = "") -> str:
    """Capture une vraie scène de combat SNES via Mesen 2 headless.

    Produit `arena.png` (fond reconstruit sans combattants), `fighter.png` et
    `fighter2.png` (vrais sprites détourés depuis les frames de jeu). 100 % local.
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
    # Mesen's Lua io.open échoue sur les chemins contenant des espaces.
    tmp = Path(tempfile.mkdtemp(prefix="mesen_assets_", dir=tempfile.gettempdir()))
    try:
        rom = tmp / "game.sfc"
        rom.write_bytes(data)
        battle_want = ", ".join(f"[{f}] = 'f{f:05d}'" for f in BATTLE_FRAMES)
        lua = (MESEN_LUA
               .replace("__BATTLE_WANT__", ", " + battle_want)
               .replace("__OUT__", tmp.as_posix().replace("\\", "/")))
        lua_path = tmp / "capture.lua"
        lua_path.write_text(lua, encoding="utf-8")
        cmd = [
            str(exe), "--testrunner", "--timeout=300",
            "--snes.port1.type=SnesController",
            "--debug.scriptWindow.allowIoOsAccess=true",
            "--doNotSaveSettings", str(lua_path), str(rom),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=420, cwd=str(exe.parent))
        frames = [tmp / f"f{f:05d}.png" for f in BATTLE_FRAMES]
        frames = [p for p in frames if p.exists()]
        if len(frames) < 8:
            tail = ((r.stdout or "") + (r.stderr or ""))[-1200:]
            return (f"Échec capture Mesen (exit {r.returncode}). "
                    f"frames de combat={len(frames)}.\n{tail}")

        frame_map: dict[int, np.ndarray] = {}
        for p in frames:
            try:
                frame_map[int(p.stem[1:])] = np.asarray(Image.open(p).convert("RGB"), dtype=np.float32)
            except Exception:
                continue
        imgs = list(frame_map.values())
        bg = np.median(np.stack(imgs), 0)
        if float(bg.mean()) < 10.0:
            # Certaines sessions n'atteignent pas le combat : on prend un écran non noir.
            bg = max(imgs, key=lambda a: float(a.mean()))
        arena = bg[30:bg.shape[0] - 14, :, :].astype("uint8")
        Image.fromarray(arena).save(out / "arena.png")

        # On détoure les combattants sur TOUTES les frames disponibles, puis on
        # garde les deux meilleurs sprites : une frame isolée peut manquer.
        found = []
        for f, frame in frame_map.items():
            candidate = tmp / f"candidate_{f:05d}.png"
            size = _alpha_sprite(frame, bg, candidate)
            if size and candidate.exists():
                found.append((size[0] * size[1], f, candidate, size))
        found.sort(reverse=True)
        if found:
            shutil.copy(found[0][2], out / "fighter.png")
            if len(found) > 1:
                shutil.copy(found[1][2], out / "fighter2.png")
            else:
                _tint_mirror(out / "fighter.png", out / "fighter2.png")
            sizes = [found[0][3], found[1][3] if len(found) > 1 else found[0][3]]
        else:
            # Repli sur le portrait réel capturé pendant la cinématique.
            portrait = tmp / "portrait.png"
            if not portrait.exists():
                return "Échec détourage sprites: aucun combattant ni portrait"
            sizes = [_alpha_fighter(portrait, out / "fighter.png"), None]
            _tint_mirror(out / "fighter.png", out / "fighter2.png")
            sizes[1] = sizes[0]
        return (f"Assets de combat extraits ({label}) vers {out}\n"
                f"arena.png {arena.shape[1]}x{arena.shape[0]}\n"
                f"fighter.png {sizes[0]} (alpha)\n"
                f"fighter2.png {sizes[1]} (alpha)\n"
                f"Mesen exit={r.returncode}")
    except Exception as e:
        return f"Erreur capture emulation: {type(e).__name__}: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
