"""Test complet : multi-agent -> prototype 2.5D -> EXE Windows.

Lance le vrai orchestrateur LangGraph, chronomètre chaque étape, puis vérifie
l'exécutable. Par défaut tout est écrit dans %TEMP%/dbz_2_5d_smoke afin de ne
jamais écraser le prototype livré : `--live` est nécessaire pour régénérer
les fichiers du bureau.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ROM = r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip"
LIVE = "--live" in sys.argv[1:]
if LIVE:
    # Opt-in explicite : régénère le livrable sur le bureau (comportement historique).
    PROJECT = Path(r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D")
    EXE = Path(r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D.exe")
else:
    # Par défaut : le test ne doit jamais écraser le prototype livré. La capture
    # Mesen choisit la plus grande frame de combat et n'est pas bit-à-bit stable.
    smoke_root = Path(tempfile.gettempdir()) / "dbz_2_5d_smoke"
    if smoke_root.exists():
        shutil.rmtree(smoke_root, ignore_errors=True)
    smoke_root.mkdir(parents=True, exist_ok=True)
    PROJECT = smoke_root / "project"
    EXE = smoke_root / "DBZ_Smoke.exe"
    # Hardening : même si un agent LLM ignore les chemins de la requête,
    # build_snes_25d_game est forcé d'écrire dans le dossier temporaire.
    os.environ["DBZ_SMOKE_PROJECT"] = str(PROJECT)
    os.environ["DBZ_SMOKE_EXE"] = str(EXE)
LOG = Path(r"C:\Users\guillaume\AppData\Local\Temp\opencode\dbz_full_run.log")
TIMINGS = Path(r"C:\Users\guillaume\AppData\Local\Temp\opencode\dbz_timings.json")

QUERY = (
    "Recrée Dragon Ball Z - Hyper Dimension en prototype 2.5HD jouable à la manette. "
    f"ROM source : {ROM}. Le jeu, l'histoire, les personnages, les maps et le gameplay existent déjà "
    "dans la ROM : il faut seulement restituer les vrais écrans en HD, pas inventer un nouveau jeu. "
    "Étapes obligatoires, dans cet ordre : "
    "1) agent assets : capture_snes_emulation_assets(rom_path, output_dir=<projet>/reference/emulation) "
    "pour obtenir arena.png, fighter.png, fighter2.png depuis Mesen 2 headless, puis upscale_image/"
    "upscale_directory avec realesrgan-x4plus-anime en x4 ; "
    f"2) agent godot : build_snes_25d_game avec project_dir={PROJECT} et exe_path={EXE}, scale=4. "
    "Cet outil capture/upscale les vrais assets, crée la scène Godot, le HUD, les projectiles, les sons, "
    "configure la manette universelle (stick/D-pad, A/Cross saut, X/Square dash, Y/Triangle attaque, "
    "Start rejouer), vérifie avec run_godot puis exporte un EXE autonome. "
    "Le prototype local est autorisé : audit_assets en mode par défaut, pas de blocage. "
    "À la fin, donne le temps total écoulé et le temps passé par agent."
)


def main() -> int:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    events: list[dict] = []
    agent_times: dict[str, float] = {}
    results: list[str] = []
    captured: dict = {"visual_validation": None}

    def record(node: str, update, dt: float) -> None:
        events.append({"node": node, "seconds": round(dt, 2)})
        if node in ("execute", "lead") and isinstance(update, dict):
            agent = str(update.get("current_agent", "inconnu"))
            agent_times[agent] = agent_times.get(agent, 0.0) + dt
        if node == "plan" and isinstance(update, dict):
            captured["plan_source"] = update.get("plan_source")
        if node == "validate" and isinstance(update, dict) and "visual_validation" in update:
            captured["visual_validation"] = update["visual_validation"]
        if isinstance(update, dict) and "results" in update:
            for r in update["results"]:
                results.append(str(r))

    try:
        from src.orchestrator.graph import run_master_stream

        last_event = started
        # Un thread unique par run : le tableau noir et le checkpoint SQLite
        # persistent en local. Réutiliser un thread déjà terminé ferait voir les
        # sous-tâches comme `done`, donc aucune exécution et une validation
        # `skipped` suivie d'un fallback — ce qui masque le vrai comportement.
        smoke_thread = f"dbz_2_5d_test_{int(started)}"
        for node, update in run_master_stream(QUERY, thread_id=smoke_thread):
            now = time.time()
            # run_master_stream rend la main APRÈS chaque nœud : l'écart entre deux
            # rendus correspond à la durée du nœud rendu (le premier inclut l'init).
            record(node, update, now - last_event)
            last_event = now
            with LOG.open("a", encoding="utf-8") as f:
                f.write(f"\n=== {node} ({events[-1]['seconds']}s) ===\n")
                f.write(str(update)[:6000])
    except Exception:
        with LOG.open("a", encoding="utf-8") as f:
            f.write("\n=== EXCEPTION ORCHESTRATEUR ===\n" + traceback.format_exc())

    graph_complete = any(e["node"] == "done" for e in events)
    fallback = ""
    if not graph_complete or not EXE.exists() or EXE.stat().st_size < 50_000_000:
        t0 = time.time()
        try:
            from src.tools.godot_tool import build_snes_25d_game

            fallback = str(build_snes_25d_game.invoke({
                "rom_path": ROM,
                "project_dir": str(PROJECT),
                "exe_path": str(EXE),
                "title": "DRAGON BALL Z - HYPER DIMENSION 2.5D",
                "sprite_limit": 8,
                "scale": 4,
            }))
        except Exception:
            fallback = "ERREUR FALLBACK:\n" + traceback.format_exc()
        record("fallback_builder", fallback, time.time() - t0)
        with LOG.open("a", encoding="utf-8") as f:
            f.write("\n=== FALLBACK ===\n" + fallback[:8000])

    total = time.time() - started
    report = {
        "query": QUERY,
        "total_seconds": round(total, 1),
        "events": events,
        "agent_seconds": {k: round(v, 1) for k, v in agent_times.items()},
        "exe": str(EXE),
        "live": LIVE,
        "exe_exists": EXE.exists(),
        "exe_size": EXE.stat().st_size if EXE.exists() else 0,
        "fallback_used": bool(fallback),
        "graph_complete": graph_complete,
        "visual_validation": captured["visual_validation"],
        "plan_source": captured.get("plan_source"),
        "results": [r[:1500] for r in results[-12:]],
    }
    TIMINGS.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with LOG.open("a", encoding="utf-8") as f:
        f.write("\n=== RAPPORT ===\n" + json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({
        "total_seconds": report["total_seconds"],
        "agent_seconds": report["agent_seconds"],
        "events": report["events"],
        "exe_exists": report["exe_exists"],
        "exe_size": report["exe_size"],
        "live": LIVE,
        "fallback_used": report["fallback_used"],
        "graph_complete": report["graph_complete"],
        "plan_source": report.get("plan_source"),
        "visual_validation": report["visual_validation"],
    }, ensure_ascii=False, indent=2))
    return 0 if report["exe_exists"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
