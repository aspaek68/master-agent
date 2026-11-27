"""Lanceur du Master Agent avec auto-update."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# Détecter le vrai dossier projet (même si lancé via PyInstaller)
if getattr(sys, "frozen", False):
    # Exécutable PyInstaller : le projet est à côté de l'exe
    PROJECT_DIR = Path(sys.executable).resolve().parent
    # Si l'exe est sur le bureau, chercher le projet dans le dossier connu
    known = Path(r"C:\Users\guillaume\Documents\Projet par défaut\master-agent")
    if (known / "main.py").exists():
        PROJECT_DIR = known
else:
    PROJECT_DIR = Path(__file__).resolve().parent
VERSION_FILE = PROJECT_DIR / "VERSION"


def run(cmd, **kw):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=str(PROJECT_DIR), **kw)


def auto_update():
    """Vérifie et applique les mises à jour via git."""
    git_dir = PROJECT_DIR / ".git"
    if not git_dir.exists():
        print("[update] Pas de dépôt git — skip.")
        return False
    # Vérifier si un remote existe
    r = run("git remote -v")
    if not r.stdout.strip():
        print("[update] Pas de remote configuré — skip.")
        return False
    print("[update] Vérification des mises à jour...")
    run("git fetch --quiet")
    r = run("git status -uno --porcelain=v2 --branch")
    if "behind" in r.stdout:
        print("[update] Mise à jour disponible — pull...")
        r2 = run("git pull --ff-only")
        if r2.returncode == 0:
            print("[update] Mise à jour appliquée.")
            return True
        else:
            print(f"[update] Échec du pull : {r2.stderr[:200]}")
    else:
        print("[update] À jour.")
    return False


def ensure_deps():
    """Vérifie que les dépendances sont installées."""
    req = PROJECT_DIR / "requirements.txt"
    if not req.exists():
        return
    print("[deps] Vérification des dépendances...")
    r = run(f'"{sys.executable}" -m pip install -r requirements.txt -q --disable-pip-version-check')
    if r.returncode != 0:
        print(f"[deps] Avertissement : {r.stderr[:300]}")
    else:
        print("[deps] OK.")


def main():
    print("=" * 50)
    print("  Master Agent — Lanceur avec auto-update")
    print("=" * 50)

    updated = auto_update()
    ensure_deps()

    # Lancer l'UI par défaut, ou le mode CLI si --cli
    if "--cli" in sys.argv:
        subprocess.run([sys.executable, "main.py", "-i"], cwd=str(PROJECT_DIR))
    else:
        subprocess.run([sys.executable, "-m", "streamlit", "run", "src/ui/app.py"], cwd=str(PROJECT_DIR))

    if updated:
        print("\n[info] Une mise à jour a été appliquée. Relancez si nécessaire.")


if __name__ == "__main__":
    main()