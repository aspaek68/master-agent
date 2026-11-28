"""Session long-horizon : relance un projet après chaque épuisement de budget.

Exemples :
    python scripts/long_run.py --list --working-dir .
    python scripts/long_run.py "Recrée le prototype 2.5D" --resume --hours 24
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.settings import settings
from src.project.supervisor import list_projects, supervise_project


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Superviseur long-horizon P5")
    parser.add_argument("objective", nargs="?", help="objectif du projet (ou extrait de l'état sauvegardé)")
    parser.add_argument("--working-dir", default=".", help="dossier contenant .master/projects/")
    parser.add_argument("--hours", type=float, default=None, help="plafond de la session")
    parser.add_argument("--pass-minutes", type=float, default=None, help="budget de chaque passe")
    parser.add_argument("--cooldown", type=float, default=5.0, help="pause entre deux passes")
    parser.add_argument("--max-passes", type=int, default=200)
    parser.add_argument("--resume", action="store_true", help="reprend l'état sauvegardé")
    parser.add_argument("--fresh", action="store_true", help="force un nouveau projet")
    parser.add_argument("--list", action="store_true", help="liste les projets sauvegardés")
    parser.add_argument("--zip", default="", help="ZIP à coller (chemin ou base64), sans contrôle licence à l'ingestion")
    args = parser.parse_args(argv)

    if args.list:
        rows = []
        for state in list_projects(args.working_dir):
            rows.append({
                "objective": state.objective,
                "thread_id": state.thread_id,
                "status": state.status,
                "cycle": state.cycle,
                "stop_reason": state.stop_reason,
            })
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    if not args.objective:
        parser.error("fournir un objectif ou --list")
    resume = not args.fresh and (args.resume or bool(getattr(settings, "long_run_auto_resume", False)))
    result = supervise_project(
        args.objective,
        working_dir=args.working_dir,
        max_hours=args.hours,
        pass_minutes=args.pass_minutes,
        max_passes=args.max_passes,
        cooldown_seconds=args.cooldown,
        resume=resume,
        zip_path=args.zip,
    )
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
