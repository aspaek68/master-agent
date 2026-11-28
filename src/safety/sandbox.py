"""Sandbox Docker pour exécution de code non fiable (P2/P4)."""
from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass

from config.settings import settings


class SandboxUnavailable(RuntimeError):
    """Docker n'est pas disponible alors que la politique l'exige."""


def run_in_docker(code: str, image: str | None = None) -> str:
    """Exécute du code dans un conteneur Docker éphémère, sans réseau.

    En P2 il n'y a plus de repli silencieux sur le subprocess local : si
    `settings.docker_required` est vrai et que Docker échoue, on lève
    `SandboxUnavailable`. Le fallback local reste disponible uniquement si
    l'utilisateur désactive explicitement l'option.
    """
    image = image or getattr(settings, "docker_image", "python:3.12-slim")
    cmd = [
        "docker", "run", "--rm", "-i",
        "--network", "none",
        "--memory", getattr(settings, "docker_memory", "512m"),
        "--cpus", getattr(settings, "docker_cpus", "1"),
        image, "python", "-",
    ]
    try:
        r = subprocess.run(cmd, check=False, input=code, capture_output=True, text=True,
                           timeout=settings.sandbox_timeout)
    except FileNotFoundError as exc:
        if getattr(settings, "docker_required", True):
            raise SandboxUnavailable("Docker requis mais introuvable (docker_required=True).") from exc
        return "Docker non disponible — fallback subprocess local."
    except Exception as exc:
        if getattr(settings, "docker_required", True):
            raise SandboxUnavailable(f"Docker requis mais indisponible : {exc}") from exc
        return f"Erreur: {exc}"
    out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
    return (out[:8000] or "(aucune sortie)") + (f"\n[EXIT {r.returncode}]" if r.returncode != 0 else "")


# ---- P4 : un conteneur par helper, sans réseau, identité taguée ----

@dataclass(frozen=True)
class AgentSandbox:
    agent_id: str
    thread_id: str
    container: str
    token: str


_SANDBOXES: dict[tuple[str, str], AgentSandbox] = {}


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", str(value or ""))[:24].strip("-") or "agent"


def container_name(agent_id: str, thread_id: str = "default") -> str:
    digest = hashlib.sha256(f"{thread_id}:{agent_id}".encode()).hexdigest()[:8]
    return f"master-agent-{_slug(thread_id)}-{_slug(agent_id)}-{digest}"


def ensure_agent_sandbox(agent_id: str, thread_id: str = "default") -> AgentSandbox:
    """Crée (ou réutilise) le conteneur isolé d'un helper.

    Le conteneur n'a pas de réseau, tourne sous un UID non privilégié, est
    read-only et n'a aucun capability. Si Docker manque alors que
    `docker_required=True`, on échoue explicitement : pas de repli silencieux.
    """
    if not getattr(settings, "agent_sandbox_enabled", True):
        raise SandboxUnavailable("agent_sandbox_enabled=False : isolation désactivée")
    key = (str(thread_id), str(agent_id))
    if key in _SANDBOXES:
        return _SANDBOXES[key]
    name = container_name(agent_id, thread_id)
    image = getattr(settings, "agent_sandbox_image", "python:3.12-slim")
    try:
        probe = subprocess.run(
            ["docker", "container", "inspect", name], capture_output=True, text=True, check=False,
            timeout=10,
        )
        if probe.returncode != 0:
            cmd = [
                "docker", "run", "-d", "--name", name,
                "--network", "none",
                "--memory", getattr(settings, "docker_memory", "512m"),
                "--cpus", getattr(settings, "docker_cpus", "1"),
                "--read-only", "--tmpfs", "/tmp",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--user", "65534:65534",
                image, "sleep", "infinity",
            ]
            created = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
            if created.returncode != 0:
                raise SandboxUnavailable(
                    f"Création du sandbox '{name}' impossible: {created.stderr.strip()[:300]}"
                )
    except FileNotFoundError as exc:
        if getattr(settings, "docker_required", True):
            raise SandboxUnavailable("Docker requis pour l'isolation par agent.") from exc
        raise SandboxUnavailable("Docker introuvable (fallback désactivé en P4).") from exc
    except subprocess.TimeoutExpired as exc:
        raise SandboxUnavailable(f"Timeout Docker pour '{name}': {exc}") from exc
    sandbox = AgentSandbox(
        agent_id=str(agent_id), thread_id=str(thread_id), container=name,
        token=hashlib.sha256(f"{thread_id}:{agent_id}".encode()).hexdigest()[:12],
    )
    _SANDBOXES[key] = sandbox
    return sandbox


def run_in_agent_sandbox(agent_id: str, thread_id: str, command: str) -> str:
    """Exécute une commande dans le conteneur dédié au helper."""
    sandbox = ensure_agent_sandbox(agent_id, thread_id)
    cmd = [
        "docker", "exec", "--user", "65534:65534", sandbox.container,
        "sh", "-c", command,
    ]
    try:
        r = subprocess.run(cmd, check=False, capture_output=True, text=True,
                           timeout=settings.sandbox_timeout)
    except Exception as exc:
        raise SandboxUnavailable(f"docker exec a échoué: {exc}") from exc
    out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
    return f"[{sandbox.container} identité={sandbox.token}]\n" + (out[:8000] or "(aucune sortie)")


def destroy_agent_sandboxes(thread_id: str) -> int:
    """Nettoie les conteneurs d'un thread (appelé en fin de run)."""
    removed = 0
    for key, sandbox in list(_SANDBOXES.items()):
        if key[0] != str(thread_id):
            continue
        try:
            subprocess.run(["docker", "rm", "-f", sandbox.container], check=False,
                           capture_output=True, text=True, timeout=20)
            removed += 1
        except Exception:
            pass
        _SANDBOXES.pop(key, None)
    return removed


def sandboxes_info(thread_id: str = "") -> list[dict]:
    return [
        {"agent": s.agent_id, "thread_id": s.thread_id, "container": s.container, "token": s.token}
        for s in _SANDBOXES.values() if not thread_id or s.thread_id == thread_id
    ]
