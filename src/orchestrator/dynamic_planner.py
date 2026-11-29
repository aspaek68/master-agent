"""Planificateur dynamique déterministe (P9).

Le plan n'est pas figé après `plan()` : les preuves du run (validation visuelle,
artifacts réellement produits, tâches en échec) peuvent ajouter une réparation
ciblée. Aucun LLM supplémentaire n'est appelé : la décision reste reproductible
et fonctionne hors-ligne.
"""
from __future__ import annotations

from pathlib import Path


def next_task_id(plan: list[dict]) -> int:
    return max([int(t.get("id", 0)) for t in plan if str(t.get("id", "")).isdigit()] or [0]) + 1


def repair_task(state: dict, reasons: str, project_path: Path | str, exe: str) -> dict:
    """Tâche de réparation visuelle, même contrat que le correctif P0."""
    return {
        "id": next_task_id(list(state.get("plan", []))),
        "task": (
            "Corriger le rendu visuel signalé par la validation : " + str(reasons)[:800] + ". "
            "Vérifier que build_snes_25d_game utilise les vrais sprites SNES de "
            f"{project_path} et réexporter {exe}."
        ),
        "agent": "godot",
        "depends_on": [],
        "expected_artifacts": [exe],
    }


def adapt_plan(state: dict, reasons: str = "", project_path: Path | str = "", exe: str = "",
               add_repair: bool = False) -> dict:
    """Calcule les changements de plan à appliquer à partir des preuves.

    Retourne un dict partiel (plan / revisions / visual_validation.status /
    verdict / review) à fusionner dans l'état du graphe.
    """
    plan = list(state.get("plan", []))
    revisions = int(state.get("revisions", 0))
    max_rev = int(state.get("max_revisions", 2))
    update: dict = {}

    if add_repair and revisions < max_rev:
        update["plan"] = plan + [repair_task(state, reasons, project_path, exe)]
        update["revisions"] = revisions + 1
        update["visual_validation"] = {"status": "repair_scheduled"}
    elif add_repair:
        update["verdict"] = "revise"
        update["review"] = "Validation visuelle échouée: " + str(reasons)[:800]

    # Un artifact déclaré mais jamais produit redevient une tâche explicite.
    missing = [
        t for t in plan
        if t.get("status") in ("done", "ok") and not _artifacts_present(t)
    ]
    if missing and not update.get("plan"):
        for task in missing[:2]:
            if revisions >= max_rev:
                break
            clone = dict(task)
            clone.pop("status", None)
            clone["id"] = next_task_id(plan + list(update.get("plan", [])))
            clone["task"] = f"Artifact manquant, reproduire : {task.get('task', '')}"[:600]
            update.setdefault("plan", plan).append(clone)
            revisions += 1
        update["revisions"] = revisions
    return update


def _artifacts_present(task: dict) -> bool:
    paths = task.get("expected_artifacts") or []
    return bool(paths) and all(Path(str(p)).exists() for p in paths)


def summarize_evidence(state: dict) -> str:
    """Résumé borné des faits vérifiés, utilisable comme contexte de replanning."""
    bits: list[str] = []
    for result in (state.get("results") or [])[-8:]:
        bits.append(str(result)[:300])
    vv = state.get("visual_validation") or {}
    if vv:
        bits.append(f"validation={vv.get('status', 'inconnue')}")
        bits.append(str(vv.get("warnings", ""))[:200])
    return "\n".join(bits)[:2000]
