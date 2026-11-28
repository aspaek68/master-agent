"""Extraction d'assets PS1 : PBP -> BIN/CUE -> ISO -> fichiers (pycdlib)."""
from __future__ import annotations

import fnmatch
import os
import re
import struct
import subprocess
import wave
from pathlib import Path

import numpy as np
import pycdlib
from PIL import Image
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


# --- Formats PS1 propriétaires : TIM (images) et XA (audio) ------------------------

def _u16(data: bytes, off: int) -> int:
    return int.from_bytes(data[off:off + 2], "little")


def _u32(data: bytes, off: int) -> int:
    return int.from_bytes(data[off:off + 4], "little")


def _tim_geometry(data: bytes, off: int) -> tuple[int, int, bool]:
    """Retourne (taille totale, code de profondeur, présence CLUT) sans faire confiance aux longueurs."""
    if off + 8 > len(data) or data[off] != 0x10:
        raise ValueError("pas un TIM")
    flag = _u32(data, off + 4)
    depth, has_clut = flag & 0x03, bool(flag & 0x20)
    p = off + 8
    if has_clut:
        if p + 12 > len(data):
            raise ValueError("CLUT tronquée")
        cw, ch = _u16(data, p + 8), _u16(data, p + 10)
        if not (0 < cw <= 256 and 0 < ch <= 256):
            raise ValueError("dimensions CLUT invalides")
        p += 12 + cw * ch * 2
    if p + 12 > len(data):
        raise ValueError("bloc pixels tronqué")
    tw, th = _u16(data, p + 8), _u16(data, p + 10)
    bits = (4, 8, 16, 24)[depth]
    w = tw * 4 if depth == 0 else tw * 2 if depth == 1 else tw
    if not (0 < w <= 4096 and 0 < th <= 4096):
        raise ValueError("dimensions image invalides")
    return p + 12 + (w * th * bits) // 8 - off, depth, has_clut


def _tim_total(data: bytes, off: int) -> int:
    return _tim_geometry(data, off)[0]


def _tim_blobs(data: bytes) -> list[bytes]:
    out = []
    for m in re.finditer(rb"\x10\x00[\x00-\x03]\x00", data):
        off = m.start()
        try:
            total = _tim_total(data, off)
        except Exception:
            continue
        if 16 <= total <= len(data) - off:
            out.append(data[off:off + total])
    return out


def _decode_tim(data: bytes) -> Image.Image:
    flag = _u32(data, 4)
    depth = flag & 0x03
    off = 8
    clut: list[tuple[int, int, int]] = []
    if flag & 0x20:
        cw, ch = _u16(data, off + 8), _u16(data, off + 10)
        ncolors = cw * ch
        cdata = data[off + 12:off + 12 + ncolors * 2]
        for i in range(0, len(cdata) - 1, 2):
            v = _u16(cdata, i)
            clut.append(((v & 31) << 3, ((v >> 5) & 31) << 3, ((v >> 10) & 31) << 3))
        off += 12 + ncolors * 2
    tw, th = _u16(data, off + 8), _u16(data, off + 10)
    bpp_calc = (4, 8, 16, 24)[depth]
    w_px = tw * 4 if depth == 0 else tw * 2 if depth == 1 else tw
    pix = data[off + 12:off + 12 + (w_px * th * bpp_calc) // 8]
    bpp = (4, 8, 16, 24)[depth]
    w = tw * 4 if bpp == 4 else tw * 2 if bpp == 8 else tw
    h = th
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = im.load()
    for y in range(h):
        for x in range(w):
            i = y * w + x
            if bpp == 4:
                byte = pix[i // 2]
                idx = (byte >> (4 * (x & 1))) & 0xF
                col = clut[idx] if idx < len(clut) else (0, 0, 0)
                px[x, y] = (*col, 0 if idx == 0 else 255)
            elif bpp == 8:
                idx = pix[i]
                col = clut[idx] if idx < len(clut) else (0, 0, 0)
                px[x, y] = (*col, 0 if idx == 0 else 255)
            elif bpp == 16:
                v = _u16(pix, i * 2)
                px[x, y] = ((v & 31) << 3, ((v >> 5) & 31) << 3, ((v >> 10) & 31) << 3, 255)
            else:
                o = i * 3
                if o + 2 < len(pix):
                    px[x, y] = (pix[o + 2], pix[o + 1], pix[o], 255)
    return im


@tool
def tim_to_png(tim_path: str, output_path: str, frame: int = 0) -> str:
    """Convertit une image TIM PS1 en PNG (4/8 bits CLUT, 16/24 bits directs)."""
    p = Path(tim_path)
    if not p.exists():
        return f"Fichier introuvable: {p}"
    blobs = _tim_blobs(p.read_bytes())
    if not blobs:
        return "Aucune image TIM valide détectée."
    idx = max(0, min(int(frame), len(blobs) - 1))
    try:
        im = _decode_tim(blobs[idx])
    except Exception as e:
        return f"Décodage TIM échoué: {e}"
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst)
    return f"TIM #{idx} converti: {dst} ({im.size[0]}x{im.size[1]}, {len(blobs)} images TIM trouvées)"


@tool
def extract_tim_from_binary(binary_path: str, output_dir: str, limit: int = 30) -> str:
    """Trouve et convertit toutes les images TIM d'un fichier binaire PS1 (ex: ACE2.DAT)."""
    src = Path(binary_path)
    if not src.exists():
        return f"Fichier introuvable: {src}"
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    made: list[str] = []
    seen: set[bytes] = set()
    count = 0
    chunk_size, overlap = 8 * 1024 * 1024, 64 * 1024
    with src.open("rb") as f:
        tail = b""
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            data = tail + chunk
            for blob in _tim_blobs(data):
                if blob in seen:
                    continue
                seen.add(blob)
                count += 1
                if count > int(limit):
                    break
                try:
                    im = _decode_tim(blob)
                except Exception:
                    continue
                p = out / f"tim_{len(made):03d}.png"
                im.save(p)
                made.append(f"{p.name} {im.size[0]}x{im.size[1]}")
            if count > int(limit):
                break
            tail = data[-overlap:]
    return f"{count} TIM détectés, {len(made)} convertis: " + (", ".join(made) or "aucun")


_K0 = (0, 60, 115, 98)
_K1 = (0, 0, -52, -55)


def _decode_xa_group(g: bytes, hist: list[tuple[int, int]], stereo: bool, bits: int) -> list[int]:
    if bits == 8:
        params = [g[i] for i in range(4)]
        order = ([0, 2, 1, 3] if stereo else [0, 1, 2, 3])
        samples = [[0] * 28 for _ in range(4)]
        for u in order:
            ch = u & 1 if stereo else 0
            shift, filt = params[u] & 0xF, (params[u] >> 4) & 3
            h1, h2 = hist[ch]
            for s in range(28):
                raw = g[16 + s * 4 + u]
                n = raw - 256 if raw >= 128 else raw
                val = (n << 8) >> shift
                val += (_K0[filt] * h1 + _K1[filt] * h2 + 32) >> 6
                h2, h1 = h1, val
                samples[u][s] = max(-32768, min(32767, val))
            hist[ch] = (h1, h2)
        if stereo:
            return [v for pair in range(2) for s in range(28) for v in (samples[pair * 2][s], samples[pair * 2 + 1][s])]
        return [v for u in range(4) for v in samples[u]]

    params = [g[i] if i < 4 else g[8 + i - 4] for i in range(8)]
    nibs = [[((g[16 + s * 4 + (u >> 1)] >> (4 * (u & 1))) & 0xF) for s in range(28)] for u in range(8)]
    order = ([0, 2, 4, 6, 1, 3, 5, 7] if stereo else list(range(8)))
    samples = [[0] * 28 for _ in range(8)]
    for u in order:
        ch = u & 1 if stereo else 0
        shift, filt = params[u] & 0xF, (params[u] >> 4) & 3
        h1, h2 = hist[ch]
        for s in range(28):
            n = nibs[u][s]
            if n >= 8:
                n -= 16
            val = (n << 12) >> shift
            val += (_K0[filt] * h1 + _K1[filt] * h2 + 32) >> 6
            h2, h1 = h1, val
            samples[u][s] = max(-32768, min(32767, val))
        hist[ch] = (h1, h2)
    if stereo:
        return [v for pair in range(4) for s in range(28) for v in (samples[pair * 2][s], samples[pair * 2 + 1][s])]
    return [v for u in range(8) for v in samples[u]]


@tool
def xa_to_wav(
    xa_path: str,
    output_path: str,
    channel: int = 0,
    max_seconds: int = 600,
) -> str:
    """Décode un flux CD-XA ADPCM PS1 en WAV (secteuré 2336 octets ou brut)."""
    src = Path(xa_path)
    if not src.exists():
        return f"Fichier introuvable: {src}"
    data = src.read_bytes()
    sectored = (
        len(data) >= 2336 and len(data) % 2336 == 0
        and data[0:4] == data[4:8] and (data[2] & 0x04)
    )
    if sectored:
        coding = data[3]
        stereo = bool(coding & 0x01)
        rate = 18900 if (coding & 0x04) else 37800
        bits = 8 if (coding & 0x30) else 4
        groups = []
        for off in range(0, len(data), 2336):
            if data[off + 1] != int(channel):
                continue
            for g in range(18):
                go = off + 8 + g * 128
                if go + 128 <= len(data):
                    groups.append(data[go:go + 128])
    else:
        if len(data) % 128 != 0:
            return "Flux XA non reconnu (ni secteuré 2336 ni blocs 128)."
        stereo, rate, bits, channel = False, 37800, 4, 0
        groups = [data[i:i + 128] for i in range(0, len(data), 128)]

    limit = int(rate * max_seconds) // (224 if not stereo else 448)
    groups = groups[:max(1, limit)]
    hist = [(0, 0), (0, 0)]
    pcm: list[int] = []
    for g in groups:
        pcm.extend(_decode_xa_group(g, hist, stereo, bits))
    pcm = pcm[:int(rate * max_seconds) * (2 if stereo else 1)]
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    arr = np.clip(np.asarray(pcm, dtype=np.int32), -32768, 32767).astype("<i2")
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(2 if stereo else 1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(arr.tobytes())
    return (f"XA décodé: {dst} ({len(pcm)} échantillons, {rate} Hz, "
            f"{'stéréo' if stereo else 'mono'}, {bits} bits, canal {channel})")

