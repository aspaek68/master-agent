"""Boucle continue de création de jeux (mode 'vrai codeur')."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agents.coder import CoderAgent

coder = CoderAgent()

GAMES_DIR = Path(__file__).resolve().parents[1] / "games"
GAMES_DIR.mkdir(exist_ok=True)

print("🎮 Mode codeur de jeux continu. Exemples :")
print("  - 'snake en pygame'")
print("  - 'pong avec IA'")
print("  - 'plateformer 2D avec pygame'")
print("Tapez 'quit' pour sortir.\n")

while True:
    try:
        idea = input("Jeu à créer >>> ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nAu revoir.")
        break
    if not idea or idea.lower() in ("quit", "exit", "q"):
        break
    task = (
        f"Crée un jeu complet et jouable en Python basé sur : {idea}. "
        f"Sauvegarde dans {GAMES_DIR}/. "
        f"Écris le code principal, un README, et teste la syntaxe (python -m py_compile). "
        f"Itère jusqu'à ce que le code soit valide et documenté. "
        f"Utilise pygame si graphique, sinon un jeu en terminal."
    )
    out = coder.run({"query": task, "results": [], "current_task": task})
    print("\n" + out.get("results", [""])[-1][:2000])
    print("\n--- Fichiers dans games/ ---")
    for f in sorted(GAMES_DIR.iterdir()):
        print(" ", f.name)
    print()