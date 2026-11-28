"""Génération d'effets sonores et de boucles musicales 100 % locaux (numpy + wave)."""
from __future__ import annotations

import wave
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import requests
from langchain_core.tools import tool

SOUND_PRESETS = {
    "jet_engine": "Boucle de réacteur (bourdon + harmoniques)",
    "explosion": "Explosion avec décroissance",
    "laser": "Tir laser / energy weapon",
    "gunfire": "Rafale de mitraillette",
    "wind": "Vent (bruit filtré)",
    "rain": "Pluie avec gouttes",
    "beep": "Bip d'interface",
    "footstep": "Pas sur sol dur",
    "music_loop": "Boucle musicale simple (4 accords)",
    "thunder": "Tonnerre / grondement",
}


def _save_wav(path: Path, data: np.ndarray, sr: int) -> None:
    data = np.nan_to_num(data)
    peak = float(np.max(np.abs(data))) or 1.0
    pcm = (np.clip(data / (peak * 1.05), -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def _fade(data: np.ndarray, sr: int, ms: int = 20) -> np.ndarray:
    n = min(len(data) // 4, int(sr * ms / 1000))
    if n <= 0:
        return data
    ramp = np.linspace(0, 1, n)
    data = data.copy()
    data[:n] *= ramp
    data[-n:] *= ramp[::-1]
    return data


@tool
def list_sound_presets() -> str:
    """Liste les effets sonores générables localement."""
    return "\n".join(f"- {k}: {v}" for k, v in SOUND_PRESETS.items())


@tool
def generate_sound(
    kind: str,
    output_dir: str,
    name: str = "sound",
    duration: float = 2.0,
    sample_rate: int = 22050,
    seed: int = 0,
) -> str:
    """Génère un fichier WAV (effet ou boucle) sans téléchargement ni API.

    Args:
        kind: jet_engine, explosion, laser, gunfire, wind, rain, beep, footstep, music_loop, thunder
        output_dir: dossier de sortie (ex: monjeu/audio)
        name: nom du fichier (sans extension)
        duration: durée en secondes
        sample_rate: fréquence d'échantillonnage
        seed: graine aléatoire
    """
    if kind not in SOUND_PRESETS:
        return f"Son inconnu '{kind}'. Presets: {', '.join(SOUND_PRESETS)}"
    sr = max(8000, min(48000, int(sample_rate)))
    duration = max(0.1, min(30.0, float(duration)))
    n = int(sr * duration)
    t = np.arange(n, dtype=np.float32) / sr
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n).astype(np.float32)

    if kind == "jet_engine":
        rpm = 55 + 12 * np.sin(2 * np.pi * 0.35 * t)
        phase = 2 * np.pi * np.cumsum(rpm) / sr
        data = np.sin(phase) * 0.5 + np.sin(phase * 2) * 0.25 + np.sin(phase * 3) * 0.12
        data += noise * 0.12
        data = _fade(data, sr, 30)
    elif kind == "explosion":
        env = np.exp(-t * 4.0 / duration)
        sweep = 2 * np.pi * np.cumsum(140 * np.exp(-t * 2) + 35) / sr
        data = noise * env * 0.85 + np.sin(sweep) * env * 0.5
    elif kind == "laser":
        sweep = 2 * np.pi * np.cumsum(1400 * np.exp(-t * 5) + 90) / sr
        env = np.exp(-t * 2.5 / duration)
        data = (np.sin(sweep) + 0.3 * np.sin(sweep * 2)) * env
    elif kind == "gunfire":
        data = np.zeros(n, dtype=np.float32)
        step = max(1, int(sr * 0.12))
        for i in range(0, n, step):
            seg = min(int(sr * 0.09), n - i)
            env = np.exp(-np.arange(seg, dtype=np.float32) / (sr * 0.012))
            data[i:i + seg] += noise[i:i + seg] * env
    elif kind == "wind":
        smooth = np.convolve(noise, np.ones(200) / 200, mode="same").astype(np.float32)
        mod = 0.5 + 0.5 * np.sin(2 * np.pi * 0.2 * t)
        data = smooth * mod
        data = _fade(data, sr, 40)
    elif kind == "rain":
        base = np.convolve(noise, np.ones(12) / 12, mode="same").astype(np.float32) * 0.35
        drops = np.zeros(n, dtype=np.float32)
        for _ in range(int(duration * 90)):
            i = rng.integers(0, max(1, n - int(sr * 0.01)))
            seg = min(int(sr * 0.008), n - i)
            drops[i:i + seg] += noise[i:i + seg] * np.exp(-np.arange(seg) / (sr * 0.002))
        data = base + drops * 0.4
        data = _fade(data, sr, 20)
    elif kind == "beep":
        env = np.minimum(1, t * 80) * np.exp(-t * 1.5 / duration)
        data = np.sin(2 * np.pi * 880 * t) * env
    elif kind == "footstep":
        seg_env = np.exp(-t * 18)
        low = np.convolve(noise, np.ones(60) / 60, mode="same")
        data = (noise * 0.3 + low) * seg_env
    elif kind == "music_loop":
        chords = [(220, 277, 330), (196, 247, 294), (175, 220, 262), (196, 247, 294)]
        beat = duration / 4
        data = np.zeros(n, dtype=np.float32)
        for ci, chord in enumerate(chords):
            i0, i1 = int(ci * beat * sr), min(n, int((ci + 1) * beat * sr))
            if i1 <= i0:
                continue
            tt = np.arange(i1 - i0, dtype=np.float32) / sr
            env = np.minimum(1, tt * 30) * np.exp(-tt * 1.6)
            tone = sum(np.sin(2 * np.pi * f * tt) for f in chord) / len(chord)
            data[i0:i1] += tone * env * 0.7
        data = _fade(data, sr, 10)
    elif kind == "thunder":
        smooth = np.convolve(noise, np.ones(500) / 500, mode="same").astype(np.float32)
        env = np.exp(-t * 2.2 / duration) * np.minimum(1, t * 12)
        data = (smooth + np.sin(2 * np.pi * 42 * t) * 0.3) * env
    else:
        return f"Son inconnu '{kind}'"

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{name}.wav"
    _save_wav(p, data, sr)
    return f"Son '{kind}' généré: {p} ({duration:.2f}s, {sr} Hz, {p.stat().st_size} octets)"


@tool
def download_audio(url: str, output_path: str, max_mb: int = 20) -> str:
    """Télécharge un son libre (freesound, Wikimedia...) dans le projet. Limite: 20 Mo."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "URL invalide (http/https requis)."
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        with requests.get(url, stream=True, timeout=60, headers={"User-Agent": "MasterAgent/1.0"}) as r:
            if r.status_code != 200:
                return f"HTTP {r.status_code}"
            ctype = r.headers.get("Content-Type", "")
            if not (ctype.startswith("audio/") or ctype.startswith("application/octet-stream")):
                return f"Type de contenu non audio: {ctype}"
            limit = int(max_mb) * 1024 * 1024
            size = 0
            with p.open("wb") as f:
                for chunk in r.iter_content(65536):
                    size += len(chunk)
                    if size > limit:
                        p.unlink(missing_ok=True)
                        return f"Fichier trop volumineux (> {max_mb} Mo)"
                    f.write(chunk)
    except Exception as e:
        return f"Erreur téléchargement: {e}"
    return f"Audio téléchargé: {p} ({size} octets). Vérifiez la licence avant utilisation."
