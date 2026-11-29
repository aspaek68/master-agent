"""Point d'entrée CLI du Master Agent (offline-first, zéro clé requise)."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _ui_health_check(port: int, timeout: float = 40.0) -> int:
    """Lance réellement Streamlit, attend /_stcore/health, puis l'arrête."""
    env = dict(os.environ)
    env.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    cmd = [sys.executable, "-m", "streamlit", "run", "src/ui/app.py",
           "--server.port", str(port), "--server.headless", "true"]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://localhost:{port}/_stcore/health"
    deadline = time.monotonic() + timeout
    ok = False
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(url, timeout=2) as r:
                    if r.status == 200 and b"ok" in r.read().lower():
                        ok = True
                        break
            except Exception:
                time.sleep(0.5)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    print(f"[ui-check] {url} -> {'ok' if ok else 'échec'}")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Master Agent — open source, offline-first")
    parser.add_argument("query", nargs="?", help="Requête à traiter")
    parser.add_argument("--interactive", "-i", action="store_true", help="Mode interactif continu")
    parser.add_argument("--hitl", action="store_true", help="Mode human-in-the-loop (approbation avant review)")
    parser.add_argument("--project", action="store_true", help="Mode projet : cycles jusqu'à complétion")
    parser.add_argument("--max-cycles", type=int, default=20, help="Nombre max de cycles (projet)")
    parser.add_argument("--resume", action="store_true", help="Reprendre un projet interrompu")
    parser.add_argument("--ui", action="store_true", help="Lancer l'UI Streamlit")
    parser.add_argument("--native", action="store_true", help="Lancer l'UI native (Tkinter, sans navigateur)")
    parser.add_argument("--check", action="store_true", help="Tester le lanceur UI puis quitter")
    parser.add_argument("--port", type=int, default=8504, help="Port du check Streamlit")
    parser.add_argument("--doctor", action="store_true", help="Diagnostic complet (outils, modèles, modules)")
    parser.add_argument("--provision", action="store_true", help="Installer les modèles Ollama libres manquants")
    parser.add_argument("--json", action="store_true", help="Sortie JSON pour --doctor / --provision")
    args = parser.parse_args()

    if args.doctor:
        from src.doctor import format_doctor, run_doctor, to_json

        report = run_doctor()
        print(to_json(report) if args.json else format_doctor(report))
        return 0 if report["ok"] else 1

    if args.provision:
        from src.doctor import format_provision, provision, to_json

        report = provision(only=[args.query] if args.query else None)
        print(to_json(report) if args.json else format_provision(report))
        return 0 if report["ok"] else 1

    if args.native:
        from src.ui.native_app import main as native_main

        if args.check:
            print("[native-check] Tkinter et UI native importables.")
            return 0
        return int(native_main() or 0)

    if args.ui:
        if args.check:
            return _ui_health_check(args.port)
        env = dict(os.environ)
        env.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
        return subprocess.run([sys.executable, "-m", "streamlit", "run", "src/ui/app.py"],
                              cwd=str(ROOT), check=False, env=env).returncode

    if args.interactive:
        from src.orchestrator.graph import run_master, run_master_hitl

        print("🧠 Master Agent — mode continu. Tapez 'quit' pour sortir.\n")
        while True:
            try:
                q = input(">>> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nAu revoir.")
                break
            if not q or q.lower() in ("quit", "exit", "q"):
                break
            if args.hitl:
                state = run_master_hitl(q, approve_fn=lambda s: True)
            else:
                state = run_master(q)
            print("\n===== RÉPONSE FINALE =====")
            print(state.get("final_answer", ""))
            print("\n===== REVIEW =====")
            print(str(state.get("review", ""))[:500])
            print()
        return 0

    if args.hitl and args.query:
        from src.orchestrator.graph import run_master_hitl

        state = run_master_hitl(args.query)
        print(state.get("final_answer", ""))
        return 0

    if args.project and args.query:
        from src.project.runner import run_project

        state = run_project(args.query, max_cycles=args.max_cycles, resume=args.resume)
        print(state.final_summary or state.stop_reason)
        return 0

    if args.query:
        from src.orchestrator.graph import run_master

        state = run_master(args.query)
        print(state.get("final_answer", ""))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
