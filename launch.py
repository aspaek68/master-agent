"""Lanceur du Master Agent avec auto-update et vérification rapide des dépendances.

Important : quand le lanceur est compilé avec PyInstaller, ``sys.executable``
pointe sur MasterAgent.exe et NON sur python.exe. L'ancienne version relançait
donc l'exe avec ``-m pip install``, ce qui créait une récursion infinie
(« blocage sur vérification des dépendances »). On résout toujours un vrai
interpréteur Python avant toute sous-commande.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# Détecter le vrai dossier projet (même si lancé via PyInstaller)
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    known = Path(r"C:\Users\guillaume\Documents\Projet par défaut\master-agent")
    PROJECT_DIR = known if (known / "main.py").exists() else Path(sys.executable).resolve().parent
else:
    PROJECT_DIR = Path(__file__).resolve().parent

VERSION_FILE = PROJECT_DIR / "VERSION"
# Modules réellement importés au démarrage de l'UI / du CLI.
CRITICAL_MODULES = (
    "numpy", "PIL", "cv2", "requests", "pydantic", "pydantic_settings",
    "langchain_core", "langchain", "langgraph", "groq", "streamlit",
)


def say(*parts: object) -> None:
    print(*parts, flush=True)


def _run(cmd: list[str], timeout: int, env: dict | None = None) -> subprocess.CompletedProcess[str]:
    """Commande sans shell, avec timeout et sans invite interactive."""
    e = dict(os.environ)
    e.setdefault("GIT_TERMINAL_PROMPT", "0")
    e.setdefault("PIP_NO_INPUT", "1")
    if env:
        e.update(env)
    try:
        return subprocess.run(cmd, cwd=str(PROJECT_DIR), capture_output=True,
                              text=True, timeout=timeout, env=e, check=False)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, -9, "", "timeout après %ss" % timeout)
    except FileNotFoundError as exc:
        return subprocess.CompletedProcess(cmd, -2, "", str(exc))


def python_exe() -> str | None:
    """Renvoie un vrai python.exe, même depuis l'exe PyInstaller."""
    if not FROZEN:
        return sys.executable
    candidates: list[str] = []
    env_python = os.getenv("MASTER_AGENT_PYTHON")
    if env_python:
        candidates.append(env_python)
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
            if name == "py":
                candidates.append(found)
    candidates += [
        r"C:\Python315\python.exe",
        r"C:\Python313\python.exe",
        r"C:\Python312\python.exe",
        str(Path.home() / "AppData" / "Local" / "Programs" / "Python" / "Python315" / "python.exe"),
    ]
    seen: set[str] = set()
    for exe in candidates:
        if not exe or exe in seen:
            continue
        seen.add(exe)
        p = Path(exe)
        if not p.exists():
            continue
        argv = [exe, "-c", "import sys;raise SystemExit(0 if sys.version_info[:2]>=(3,10) else 1)"]
        if exe.endswith("py.exe"):
            argv = [exe, "-3", "-c", argv[-1]]
        try:
            r = subprocess.run(argv, capture_output=True, timeout=10, check=False)
        except Exception:
            continue
        if r.returncode == 0:
            return exe
    return None


def auto_update() -> bool:
    """Mise à jour git non bloquante (jamais d'invite de credentials)."""
    if not (PROJECT_DIR / ".git").exists():
        say("[update] Pas de dépôt git — ignoré.")
        return False
    r = _run(["git", "remote", "-v"], timeout=10)
    if not r.stdout.strip():
        say("[update] Pas de remote configuré — ignoré.")
        return False
    say("[update] Vérification des mises à jour...")
    r = _run(["git", "fetch", "--quiet"], timeout=25)
    if r.returncode != 0:
        say(f"[update] Fetch ignoré ({r.stderr.strip()[:160] or 'timeout'}).")
        return False
    r = _run(["git", "status", "-uno", "--porcelain=v2", "--branch"], timeout=10)
    if "behind" not in r.stdout:
        say("[update] À jour.")
        return False
    say("[update] Mise à jour disponible — pull...")
    r2 = _run(["git", "pull", "--ff-only"], timeout=60)
    if r2.returncode == 0:
        say("[update] Mise à jour appliquée.")
        return True
    say(f"[update] Pull impossible : {(r2.stderr or r2.stdout).strip()[:200]}")
    return False


def ensure_deps(py: str) -> None:
    """Vérifie les imports en < 2 s ; n'installe que si quelque chose manque."""
    say("[deps] Vérification des dépendances...")
    code = ("import importlib.util,sys;"
            "miss=[m for m in sys.argv[1:] if importlib.util.find_spec(m) is None];"
            "print(' '.join(miss))")
    r = _run([py, "-c", code, *CRITICAL_MODULES], timeout=30)
    if r.returncode != 0:
        say(f"[deps] Vérification impossible : {(r.stderr or r.stdout).strip()[:200]}")
        return
    missing = r.stdout.strip().split()
    if not missing:
        say("[deps] OK.")
        return
    say(f"[deps] Modules manquants : {', '.join(missing)} — installation...")
    req = PROJECT_DIR / "requirements.txt"
    if not req.exists():
        say(f"[deps] {req} introuvable — installation impossible.")
        return
    r = _run([py, "-m", "pip", "install", "-r", str(req), "-q",
              "--disable-pip-version-check", "--no-input"], timeout=300)
    if r.returncode != 0:
        say(f"[deps] Échec pip : {(r.stderr or r.stdout).strip()[:500]}")
    else:
        say("[deps] Installation terminée.")


def main() -> int:
    say("=" * 58)
    say("  Master Agent — lanceur avec auto-update")
    say("=" * 58)
    if not (PROJECT_DIR / "main.py").exists():
        say(f"[erreur] Projet introuvable : {PROJECT_DIR}")
        say("[erreur] Place MasterAgent.exe dans le dossier du projet ou réparez le raccourci.")
        return 2

    py = python_exe()
    if not py:
        say("[erreur] Aucun interpréteur Python 3.10+ trouvé.")
        say("[erreur] Installez Python puis définissez MASTER_AGENT_PYTHON=C:\\...\\python.exe")
        return 3
    say(f"[python] {py}")

    args = sys.argv[1:]
    if "--skip-update" not in args:
        auto_update()
    if "--skip-deps" not in args:
        ensure_deps(py)

    if "--cli" in args:
        cmd = [py, str(PROJECT_DIR / "main.py"), "-i"]
    else:
        # Évite le formulaire d'onboarding Streamlit qui bloque le premier lancement.
        cred = Path.home() / ".streamlit" / "credentials.toml"
        try:
            cred.parent.mkdir(parents=True, exist_ok=True)
            if not cred.exists():
                cred.write_text('[general]\nemail = ""\n', encoding="utf-8")
        except OSError:
            pass
        cmd = [py, "-m", "streamlit", "run", "src/ui/app.py"]
    env = dict(os.environ)
    env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    say(f"[start] {' '.join(cmd)}")
    try:
        rc = subprocess.run(cmd, cwd=str(PROJECT_DIR), check=False, env=env).returncode
    except KeyboardInterrupt:
        rc = 130
    if rc:
        say(f"[erreur] Le programme s'est terminé avec le code {rc}.")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
