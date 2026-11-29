"""Construit un bundle portable Windows (Python embarqué + outils + 3 lanceurs).

Aucun Python système n'est requis à l'exécution : les trois .cmd utilisent
exclusivement `runtime\\python.exe`. Le bundle ne contient aucune clé API.

    python scripts/build_portable.py
    python scripts/build_portable.py --output D:\\MasterAgentPortable --zip
"""
from __future__ import annotations

import argparse
import importlib.metadata as metadata
import importlib.util
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "dist" / "MasterAgentPortable"
MANIFEST_NAME = ".portable-manifest.json"

APP_FILES = (
    "main.py", "launch.py", "requirements.txt", ".env.example", "pytest.ini",
    "README.md", "LICENSE", "VERSION", "Dockerfile", "docker-compose.yml",
)
APP_DIRS = ("src", "config", "scripts", "docs")

# Distributions racines : on copie leur fermeture de dépendances, pas tout
# site-packages (2,3 Go sur cette machine, dont torch/playwright inutilisés).
ROOT_DISTRIBUTIONS = (
    "langgraph", "langgraph-checkpoint-sqlite", "langchain", "langchain-community",
    "langchain-ollama", "langchain-groq", "langchain-openai", "langchain-text-splitters",
    "groq", "openai", "huggingface-hub", "duckdb", "duckduckgo-search",
    "beautifulsoup4", "pypdf", "pandas", "numpy", "pillow", "pycdlib",
    "requests", "pydantic", "pydantic-settings", "python-dotenv",
    "streamlit", "pyarrow", "altair", "sqlalchemy", "tenacity", "httpx",
)
# Modules importés par le produit mais sans métadonnées de distribution.
EXTRA_MODULES = ("cv2", "langchain_huggingface")
EXCLUDE_PACKAGES = (
    "torch", "torchgen", "transformers", "sentence_transformers", "playwright",
    "scipy", "arcade", "sympy", "bashkit", "phoenix", "arize", "sklearn",
    "mypy", "anthropic", "botocore", "boto3", "notebook",
)
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"}
_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9_.-]+)")


def _copy_tree(src: Path, dst: Path, ignore=None) -> int:
    if not src.exists():
        return 0
    shutil.copytree(src, dst, dirs_exist_ok=True, ignore=ignore)
    return sum(p.stat().st_size for p in dst.rglob("*") if p.is_file())


def _excluded(rel: str) -> bool:
    parts = [p.lower() for p in Path(rel).parts[:2]]
    return any(p in EXCLUDE_PARTS or p.split("-")[0].split(".")[0] in EXCLUDE_PACKAGES
               for p in parts)


def _copy_site_packages(site_src: Path, site_dst: Path) -> int:
    """Copie uniquement les fichiers des distributions réellement nécessaires."""
    site_dst.mkdir(parents=True, exist_ok=True)
    # Une seule traversée de site-packages, puis des recherches en dictionnaire.
    index: dict[str, object] = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name", "")
        if name:
            index.setdefault(name.lower().replace("_", "-"), dist)
    seen: set[str] = set()
    queue = list(ROOT_DISTRIBUTIONS)
    copied = 0

    def copy_file(rel: str) -> None:
        nonlocal copied
        rel = rel.replace("/", os.sep)
        if rel.startswith("..") or _excluded(rel):
            return
        src, dst = site_src / rel, site_dst / rel
        if not src.is_file():
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() or src.stat().st_size != dst.stat().st_size:
            shutil.copy2(src, dst)
            copied += 1

    while queue:
        name = queue.pop()
        key = name.lower().replace("_", "-")
        if key in seen:
            continue
        seen.add(key)
        dist = index.get(key)
        if dist is None:
            continue
        for item in dist.files or ():
            copy_file(str(item))
        for req in dist.requires or ():
            if "extra ==" in req.lower():
                continue
            match = _REQ_NAME.match(req)
            if match:
                queue.append(match.group(1))

    for module in EXTRA_MODULES:
        spec = importlib.util.find_spec(module)
        if not spec or not spec.submodule_search_locations:
            continue
        folder = Path(next(iter(spec.submodule_search_locations)))
        for src in folder.rglob("*"):
            if src.is_file():
                copy_file(str(src.relative_to(site_src)))

    # Fichiers .pth racine (namespace packages), toujours minuscules et petits.
    for src in site_src.glob("*.pth"):
        copy_file(src.name)
    return copied


def _copy_runtime(dest: Path, source_prefix: Path) -> dict:
    runtime = dest / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for pattern in ("python.exe", "pythonw.exe", "python3.dll", "python*.dll",
                    "vcruntime*.dll", "LICENSE.txt"):
        for src in source_prefix.glob(pattern):
            if src.is_file():
                shutil.copy2(src, runtime / src.name)
                copied.append(src.name)
    _copy_tree(source_prefix / "DLLs", runtime / "DLLs")
    # Standard library (sans les paquets tiers).
    _copy_tree(source_prefix / "Lib", runtime / "Lib",
               ignore=lambda p, names: {"site-packages"} if Path(p).name == "Lib" else set())
    site_src = source_prefix / "Lib" / "site-packages"
    count = _copy_site_packages(site_src, runtime / "Lib" / "site-packages")
    copied += [f"DLLs", "Lib", f"site-packages:{count} fichiers"]
    return {"dir": str(runtime), "copied": copied}


def _launcher(dest: Path, name: str, command: str) -> Path:
    body = f"""@echo off
setlocal
set "PORTABLE_ROOT=%~dp0"
set "PYTHONHOME=%~dp0runtime"
set "PYTHONPATH=%~dp0runtime\\Lib;%~dp0runtime\\Lib\\site-packages;%~dp0app"
set "PYTHONDONTWRITEBYTECODE=1"
set "MASTER_AGENT_PYTHON=%~dp0runtime\\python.exe"
set "STREAMLIT_BROWSER_GATHER_USAGE_STATS=false"
cd /d "%~dp0app"
"%~dp0runtime\\python.exe" main.py {command} %*
exit /b %ERRORLEVEL%
"""
    path = dest / name
    path.write_text(body, encoding="utf-8")
    return path


def build(output: Path, with_tools: bool = True, runtime_source: Path | None = None,
          make_zip: bool = False) -> dict:
    output = output.resolve()
    if output.exists() and not (output / MANIFEST_NAME).exists():
        raise SystemExit(f"Refus d'écraser un dossier non-portable: {output}")
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)

    app = output / "app"
    app.mkdir()
    for name in APP_FILES:
        src = ROOT / name
        if src.exists():
            shutil.copy2(src, app / name)
    for name in APP_DIRS:
        src = ROOT / name
        if src.is_dir():
            _copy_tree(src, app / name)
    # Zéro clé : on ne copie jamais le .env réel.
    example = app / ".env.example"
    if example.exists():
        (app / ".env").write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

    prefix = (runtime_source or Path(sys.executable)).resolve().parent
    runtime = _copy_runtime(output, prefix)

    tools_copied = False
    if with_tools:
        _copy_tree(ROOT / "tools", output / "tools")
        tools_copied = (output / "tools").exists() and any((output / "tools").iterdir())

    launchers = [
        str(_launcher(output, "UI.cmd", "--ui")),
        str(_launcher(output, "CLI.cmd", "")),
        str(_launcher(output, "Doctor.cmd", "--doctor")),
    ]
    (output / "README_PORTABLE.md").write_text(
        "# Master Agent — bundle portable\n\n"
        "Windows x64. Aucun Python, aucun pip et aucune clé API requis.\n\n"
        "- `UI.cmd` : interface web locale (Streamlit)\n"
        "- `CLI.cmd` : CLI (ex. `CLI.cmd --interactive`, `CLI.cmd \"une demande\"`)\n"
        "- `Doctor.cmd` : diagnostic + `Doctor.cmd --provision` pour tirer les modèles Ollama libres\n\n"
        "Ollama doit tourner en local (`http://localhost:11434`). Les outils sont dans `tools/`.\n"
        "Les modèles, sources et licences des outils restent la responsabilité de l'utilisateur.\n",
        encoding="utf-8",
    )
    total = sum(p.stat().st_size for p in output.rglob("*") if p.is_file())
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "python": sys.version.split()[0],
        "runtime": runtime,
        "tools": bool(tools_copied),
        "launchers": [Path(p).name for p in launchers],
        "bytes": total,
        "api_keys_copied": False,
    }
    (output / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    zip_path = ""
    if make_zip:
        zip_path = str(shutil.make_archive(str(output), "zip", output.parent, output.name))
    manifest["zip"] = zip_path
    (output / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default=str(DEFAULT_OUTPUT))
    ap.add_argument("--runtime-source", default="", help="Préfix d'une installation Python à embarquer")
    ap.add_argument("--skip-tools", action="store_true", help="Ne pas copier tools/ (test rapide)")
    ap.add_argument("--zip", action="store_true", help="Créer aussi une archive .zip")
    args = ap.parse_args()
    runtime_source = Path(args.runtime_source) if args.runtime_source else None
    report = build(Path(args.output), with_tools=not args.skip_tools,
                   runtime_source=runtime_source, make_zip=args.zip)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
