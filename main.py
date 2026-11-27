"""Point d'entrée CLI du Master Agent."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.orchestrator.graph import run_master


def main():
    parser = argparse.ArgumentParser(description="Master Agent — open source Fable-like")
    parser.add_argument("query", nargs="?", help="Requête à traiter")
    parser.add_argument("--interactive", "-i", action="store_true", help="Mode interactif continu")
    parser.add_argument("--hitl", action="store_true", help="Mode human-in-the-loop (approbation avant review)")
    parser.add_argument("--project", action="store_true", help="Mode projet : cycles jusqu'à complétion")
    parser.add_argument("--max-cycles", type=int, default=20, help="Nombre max de cycles (projet)")
    parser.add_argument("--resume", action="store_true", help="Reprendre un projet interrompu")
    parser.add_argument("--ui", action="store_true", help="Lancer l'UI Streamlit")
    parser.add_argument("--doctor", action="store_true", help="Afficher les serveurs LLM locaux disponibles")
    args = parser.parse_args()

    if args.ui:
        import subprocess

        subprocess.run(["streamlit", "run", "src/ui/app.py"], check=False)
        return

    if args.interactive:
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
                from src.orchestrator.graph import run_master_hitl

                state = run_master_hitl(q, approve_fn=lambda s: True)
            else:
                state = run_master(q)
            print("\n===== RÉPONSE FINALE =====")
            print(state.get("final_answer", ""))
            print("\n===== REVIEW =====")
            print(state.get("review", "")[:500])
            print()
        return

    if args.hitl and args.query:
        from src.orchestrator.graph import run_master_hitl

        state = run_master_hitl(args.query)
        print(state.get("final_answer", ""))
        return

    if args.project and args.query:
        from src.project.runner import run_project

        state = run_project(args.query, max_cycles=args.max_cycles if hasattr(args, "max_cycles") else 20, resume=args.resume)
        print("\n===== PROJET TERMINÉ =====")
        print(state.final_summary or state.stop_reason)
        return

    if args.query:
        state = run_master(args.query)
        print(state.get("final_answer", ""))
        return

    if args.doctor:
        from src.llm.router import probe_local_servers

        servers = probe_local_servers()
        print("=== Serveurs LLM locaux ===")
        if not servers:
            print("Aucun serveur détecté.")
            print("Lancez Ollama, Jan (port 1337) ou LM Studio (port 1234).")
        for name, models in servers.items():
            print(f"\n{name.upper()} ({len(models)} modèles) :")
            for m in models[:10]:
                print(f"  - {m}")
        print()
        return

    parser.print_help()


if __name__ == "__main__":
    main()