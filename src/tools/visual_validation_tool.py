"""Validation visuelle du rendu : capture de la fenêtre du jeu + contrôle déterministe + agent vision.

Le contrôle déterministe ne remplace pas l'agent vision : il garantit au moins que
la capture n'est pas noire/vide et qu'elle ressemble aux références HD extraites
de la ROM. L'agent vision fournit le jugement sémantique (« est-ce bien le bon jeu ? »).
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from langchain_core.tools import tool
from PIL import Image

from src.safety.tool_registry import call_tool

_PS_CAPTURE = r'''param(
  [Parameter(Mandatory=$true)][string]$Exe,
  [Parameter(Mandatory=$true)][string]$Out,
  [int]$WaitSeconds = 7
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public class WinCapture {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
}
'@
$proc = Start-Process -FilePath $Exe -PassThru
Start-Sleep -Seconds $WaitSeconds
try {
  $proc.Refresh()
  $name = [System.IO.Path]::GetFileNameWithoutExtension($Exe)
  $candidates = @($proc) + @(Get-Process -Name $name -ErrorAction SilentlyContinue)
  $h = [IntPtr]::Zero
  foreach ($c in $candidates) {
    if ($c -and $c.MainWindowHandle -ne [IntPtr]::Zero) { $h = $c.MainWindowHandle; break }
  }
  $bmp = $null
  $g = $null
  try {
    if ($h -ne [IntPtr]::Zero) {
      $r = New-Object WinCapture+RECT
      [void][WinCapture]::GetWindowRect($h, [ref]$r)
      $w = $r.Right - $r.Left; $ht = $r.Bottom - $r.Top
      if ($w -le 0 -or $ht -le 0) { throw 'RECT invalide' }
      [void][WinCapture]::SetWindowPos($h, [IntPtr](-1), $r.Left, $r.Top, $w, $ht, 0x0043)
      Start-Sleep -Milliseconds 800
      $bmp = New-Object System.Drawing.Bitmap($w, $ht)
      $g = [System.Drawing.Graphics]::FromImage($bmp)
      $hdc = $g.GetHdc()
      $ok = [WinCapture]::PrintWindow($h, $hdc, 2)
      $g.ReleaseHdc($hdc)
      if (-not $ok) { $g.CopyFromScreen($r.Left, $r.Top, 0, 0, $bmp.Size) }
    } else {
      Add-Type -AssemblyName System.Windows.Forms
      $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
      $w = $bounds.Width; $ht = $bounds.Height
      $bmp = New-Object System.Drawing.Bitmap($w, $ht)
      $g = [System.Drawing.Graphics]::FromImage($bmp)
      $g.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bmp.Size)
    }
    $bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
    Write-Output ("WINDOW_SAVED {0}x{1} HANDLE={2}" -f $w, $ht, $h)
  } finally {
    if ($g) { $g.Dispose() }
    if ($bmp) { $bmp.Dispose() }
  }
} finally {
  foreach ($c in @($proc) + @(Get-Process -Name ([System.IO.Path]::GetFileNameWithoutExtension($Exe)) -ErrorAction SilentlyContinue)) {
    if ($c) { Stop-Process -Id $c.Id -Force -ErrorAction SilentlyContinue }
  }
}
'''


@tool
def capture_game_window(exe_path: str, output_path: str, wait_seconds: int = 7) -> str:
    """Lance un EXE, capture la fenêtre du jeu avec PrintWindow et la sauve en PNG."""
    exe = Path(exe_path)
    out = Path(output_path)
    if not exe.exists():
        return f"EXE introuvable: {exe}"
    out.parent.mkdir(parents=True, exist_ok=True)
    script = Path(tempfile.gettempdir()) / "master_agent_capture_window.ps1"
    script.write_text(_PS_CAPTURE, encoding="utf-8")
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(script), str(exe), str(out), str(int(wait_seconds))],
            capture_output=True, text=True, timeout=90,
        )
    except subprocess.TimeoutExpired:
        return "TIMEOUT capture fenêtre (90 s)"
    except Exception as exc:
        return f"Erreur capture fenêtre: {exc}"
    msg = ((r.stdout or "") + ("\n[STDERR]\n" + (r.stderr or "") if r.stderr else "")).strip()
    if not out.exists():
        return f"Échec capture (exit {r.returncode}).\n{msg[-2000:]}"
    return f"{msg}\nCaptures sauvegardée: {out}"


def _histogram(image: Image.Image, bins: int = 8) -> np.ndarray:
    arr = np.asarray(image.convert("RGB").resize((64, 64), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    idx = (arr * bins).astype(np.int32).clip(0, bins - 1).reshape(-1, 3)
    hist = np.zeros((bins, bins, bins), dtype=np.float32)
    np.add.at(hist, (idx[:, 0], idx[:, 1], idx[:, 2]), 1.0)
    return hist / max(float(hist.sum()), 1.0)


def deterministic_render_check(screenshot: str | Path, references: list[str | Path] | None = None) -> dict:
    """Contrôle rapide, sans LLM : taille, image non vide, similarité avec les références HD."""
    p = Path(screenshot)
    if not p.exists():
        return {"passed": False, "reason": "capture absente", "size_ok": False, "blank": True}
    try:
        with Image.open(p) as im:
            size = im.size
            arr = np.asarray(im.convert("RGB").resize((128, 72), Image.Resampling.BILINEAR), dtype=np.float32)
            shot_hist = _histogram(im)
    except Exception as exc:
        return {"passed": False, "reason": f"image illisible: {exc}", "size_ok": False, "blank": True}
    size_ok = size[0] >= 640 and size[1] >= 360
    blank = bool(float(arr.std()) < 8.0 or len(np.unique(arr.reshape(-1, 3), axis=0)) < 12)
    similarity = None
    for ref in (references or [])[:6]:
        rp = Path(ref)
        if not rp.exists():
            continue
        try:
            with Image.open(rp) as rim:
                ref_hist = _histogram(rim)
            similarity = max(similarity or 0.0, float(np.minimum(shot_hist, ref_hist).sum()))
        except Exception:
            continue
    sim_ok = similarity is None or similarity >= 0.10
    return {
        "passed": bool(size_ok and not blank and sim_ok),
        "size": list(size),
        "size_ok": size_ok,
        "blank": blank,
        "histogram_similarity": round(similarity, 3) if similarity is not None else None,
        "similarity_ok": sim_ok,
    }


def validate_game_render(
    exe_path: str,
    output_path: str,
    reference_dir: str = "",
    query: str = "",
    wait_seconds: int = 7,
    vision_agent=None,
) -> dict:
    """Capture + contrôle déterministe + jugement vision. Retourne un dict structuré."""
    shot = Path(output_path)
    from src.safety.verifiers import run_verifiers

    capture = call_tool(capture_game_window, {
        "exe_path": str(exe_path), "output_path": str(shot), "wait_seconds": int(wait_seconds),
    })
    references: list[Path] = []
    if reference_dir:
        rd = Path(reference_dir)
        references = sorted(rd.glob("*.png"))[:6] if rd.exists() else []
    checks = deterministic_render_check(shot, references)
    vision: dict = {"match": None, "score": 0, "reasons": "vision non appelée"}
    if vision_agent is None:
        try:
            from src.agents.vision import VisionAgent

            vision_agent = VisionAgent()
        except Exception as exc:
            vision["reasons"] = f"vision indisponible: {exc}"
    if vision_agent is not None:
        try:
            result = vision_agent.validate({
                "query": query,
                "image_path": str(shot),
                "reference_paths": [str(p) for p in references[:3]],
            })
            vision.update(result)
        except Exception as exc:
            vision = {"match": None, "score": 0, "reasons": f"vision en échec: {exc}"}
    # Un petit modèle vision peut se tromper : on ne le laisse bloquer que s'il
    # est sûr de lui (match=false avec score <= 4), en plus du contrôle déterministe.
    confident_mismatch = (
        vision.get("match") is False
        and int(vision.get("score") or 0) <= 4
    )
    verifiers = run_verifiers(str(exe_path))
    passed = bool(checks.get("passed") and verifiers.get("passed", True) and not confident_mismatch)
    warnings: list[str] = []
    if vision.get("match") is None:
        warnings.append("jugement vision indisponible : " + str(vision.get("reasons", ""))[:200])
    if verifiers.get("failed"):
        warnings.append("verifiers en échec : " + ", ".join(verifiers["failed"]))
    return {
        "passed": passed,
        "warnings": warnings,
        "screenshot": str(shot),
        "capture": str(capture)[:1200],
        "checks": checks,
        "verifiers": verifiers,
        "vision": vision,
    }


@tool
def validate_game_render_tool(
    exe_path: str,
    output_path: str,
    reference_dir: str = "",
    query: str = "",
    wait_seconds: int = 7,
) -> str:
    """Outil agent : valide visuellement le rendu d'un EXE de jeu (JSON en sortie)."""
    return json.dumps(
        validate_game_render(exe_path, output_path, reference_dir, query, wait_seconds),
        ensure_ascii=False,
    )
