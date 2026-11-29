"""État persistant d'un projet (inspiré d'ocagent/ProjectTools.cs)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Cycle:
    number: int
    title: str = ""
    tasks: list[str] = field(default_factory=list)
    summaries: list[str] = field(default_factory=list)
    succeeded: int = 0
    failed: int = 0
    started_at: str = ""
    ended_at: str = ""
    node: str = ""
    checkpoint_id: str = ""
    artifacts: list[str] = field(default_factory=list)


@dataclass
class ProjectState:
    objective: str = ""
    status: str = "en cours"  # en cours, terminé, arrêté
    cycle: int = 0
    max_cycles: int = 20
    no_progress: int = 0
    final_summary: str = ""
    stop_reason: str = ""
    created_at: str = ""
    updated_at: str = ""
    thread_id: str = ""
    last_node: str = ""
    checkpoint_id: str = ""
    artifacts: list[str] = field(default_factory=list)
    cycles: list[Cycle] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "objective": self.objective,
            "status": self.status,
            "cycle": self.cycle,
            "max_cycles": self.max_cycles,
            "no_progress": self.no_progress,
            "final_summary": self.final_summary,
            "stop_reason": self.stop_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "thread_id": self.thread_id,
            "last_node": self.last_node,
            "checkpoint_id": self.checkpoint_id,
            "artifacts": list(self.artifacts),
            "cycles": [asdict(c) for c in self.cycles],
        }

    @classmethod
    def from_dict(cls, d: dict) -> ProjectState:
        fields = {k: d.get(k) for k in (
            "objective", "status", "cycle", "max_cycles", "no_progress",
            "final_summary", "stop_reason", "created_at", "updated_at",
            "thread_id", "last_node", "checkpoint_id",
        ) if d.get(k) is not None}
        st = cls(**fields)
        st.artifacts = list(d.get("artifacts") or [])
        for c in d.get("cycles", []) or []:
            if not isinstance(c, dict):
                continue
            allowed = {k: v for k, v in c.items() if k in Cycle.__dataclass_fields__}
            st.cycles.append(Cycle(**allowed))
        return st


def state_dir(working_dir: str = ".") -> Path:
    p = Path(working_dir) / ".master" / "projects"
    p.mkdir(parents=True, exist_ok=True)
    return p


def state_path(working_dir: str, objective: str) -> Path:
    import re

    slug = re.sub(r"[^a-z0-9]+", "-", objective.lower()).strip("-")[:60] or "projet"
    return state_dir(working_dir) / f"{slug}.json"


def save_state(working_dir: str, state: ProjectState):
    state.updated_at = datetime.now(timezone.utc).isoformat()
    path = state_path(working_dir, state.objective)
    path.write_text(json.dumps(state.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def load_state(working_dir: str, objective: str) -> ProjectState | None:
    path = state_path(working_dir, objective)
    if not path.exists():
        return None
    try:
        return ProjectState.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return None
