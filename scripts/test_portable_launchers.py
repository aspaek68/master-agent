"""Test des 3 lanceurs portables SANS Python système dans le PATH.

    python scripts/test_portable_launchers.py [--bundle D:\\MasterAgentPortable]

Le bundle est construit si absent. Le test neutralize Python système, PYTHONHOME,
PYTHONPATH et les clés API, puis exécute UI.cmd / CLI.cmd / Doctor.cmd.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(ROOT))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def sanitized_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PYTHON", "VIRTUAL_ENV", "CONDA", "GROQ_API_KEY", "DEEPSEEK_API_KEY"))}
    # Windows a besoin de System32 ; aucun Python n'est laissé accessible.
    env["PATH"] = r"C:\Windows\System32;C:\Windows;C:\Windows\System32\Wbem"
    env["MASTER_AGENT_PYTHON"] = ""
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_cmd(bundle: Path, name: str, args: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    cmd = str(bundle / name)
    return subprocess.run(["cmd", "/c", cmd, *args], cwd=str(bundle), env=sanitized_env(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, check=False)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", default="")
    ap.add_argument("--skip-tools", action="store_true", help="Construire sans tools/ (test rapide)")
    args = ap.parse_args()

    from scripts.build_portable import build

    bundle = (Path(args.bundle).resolve() if args.bundle
              else Path(tempfile.gettempdir()) / "master_agent_portable_test")
    if not (bundle / ".portable-manifest.json").exists():
        build(bundle, with_tools=not args.skip_tools)
    manifest = json.loads((bundle / ".portable-manifest.json").read_text(encoding="utf-8"))
    print("Bundle:", bundle, "Python:", manifest["python"], "tools:", manifest["tools"])

    failures: list[str] = []

    doctor = run_cmd(bundle, "Doctor.cmd", ["--json"], timeout=180)
    try:
        report = json.loads(doctor.stdout[doctor.stdout.find("{"):doctor.stdout.rfind("}") + 1])
        assert "checks" in report and "summary" in report
        print("[Doctor.cmd] OK —", report["summary"])
    except Exception as exc:
        failures.append(f"Doctor.cmd: {exc}: {doctor.stdout[-500:]}{doctor.stderr[-300:]}")

    cli = run_cmd(bundle, "CLI.cmd", ["--help"], timeout=120)
    if cli.returncode == 0 and "offline-first" in cli.stdout:
        print("[CLI.cmd] OK")
    else:
        failures.append(f"CLI.cmd rc={cli.returncode}: {cli.stdout[-400:]}{cli.stderr[-300:]}")

    port = free_port()
    ui = run_cmd(bundle, "UI.cmd", ["--check", "--port", str(port)], timeout=180)
    if ui.returncode == 0 and "ui-check" in ui.stdout and "ok" in ui.stdout:
        print(f"[UI.cmd] OK — health sur {port}")
    else:
        failures.append(f"UI.cmd rc={ui.returncode}: {ui.stdout[-400:]}{ui.stderr[-500:]}")

    if failures:
        for f in failures:
            print("ÉCHEC", f)
        return 1
    print("✅ 3 lanceurs portables OK sans Python système ni clé API.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
