"""Exemple : agent codeur de jeux en continu."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.orchestrator.graph import run_master

PROMPT = (
    "Crée un jeu de Pong jouable en Python avec pygame. "
    "Inclure : 2 raquettes (clavier), balle avec rebonds, score, écran de fin. "
    "Écris le fichier games/pong.py, teste-le avec python -c (syntax check), "
    "et produis un README courts. Itère jusqu'à ce que le code soit valide."
)

if __name__ == "__main__":
    state = run_master(PROMPT)
    print("\n===== FINAL =====\n")
    print(state.get("final_answer", ""))