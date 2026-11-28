"""Agent Planificateur : décompose une requête en sous-tâches typées et validées."""
from __future__ import annotations

import json
import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry

ROM_ZIP = r"E:\RetroBat\roms\snes\Dragon Ball Z - Hyper Dimension.zip"
PROJECT_DIR = r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D"
EXE_PATH = r"C:\Users\guillaume\Desktop\DBZ_HyperDimension_2_5D.exe"

VALID_AGENTS = {
    "researcher", "coder", "godot", "blender", "assets",
    "analyst", "vision", "modifier", "writer", "reviewer",
}


def fallback_plan(query: str) -> list[dict]:
    """Plan déterministe de repli, utilisé si le LLM échoue ou renvoie un plan invalide."""
    q = (query or "").lower()
    if "2.5hd" in q or ("hyper dimension" in q and ("recr" in q or "reprodu" in q)):
        return [
            {
                "id": 1,
                "task": (
                    "Capturer les vrais écrans SNES avec capture_snes_emulation_assets(rom_path="
                    f"'{ROM_ZIP}', output_dir='{PROJECT_DIR}\\reference\\emulation') "
                    "puis upscaler arena.png, fighter.png et fighter2.png en x4 avec upscale_image "
                    "ou upscale_directory (realesrgan-x4plus-anime)."
                ),
                "agent": "assets",
                "depends_on": [],
                "expected_artifacts": [
                    PROJECT_DIR + r"\reference\emulation\arena.png",
                    PROJECT_DIR + r"\textures\arena_hd.png",
                    PROJECT_DIR + r"\textures\fighter1_hd.png",
                    PROJECT_DIR + r"\textures\fighter2_hd.png",
                ],
            },
            {
                "id": 2,
                "task": (
                    "Assembler et exporter le prototype 2.5HD avec build_snes_25d_game("
                    f"rom_path='{ROM_ZIP}', project_dir='{PROJECT_DIR}', "
                    f"exe_path='{EXE_PATH}', scale=4)."
                ),
                "agent": "godot",
                "depends_on": [1],
                "expected_artifacts": [EXE_PATH],
            },
        ]
    return [{
        "id": 1,
        "task": query or "Répondre à la demande",
        "agent": "coder",
        "depends_on": [],
        "expected_artifacts": [],
    }]


def normalize_plan(raw: list[dict] | None, query: str) -> list[dict]:
    """Valide et typage un plan LLM sans jamais faire confiance à ses identifiants."""
    if not isinstance(raw, list) or not raw:
        return fallback_plan(query)
    out: list[dict] = []
    seen: set[int] = set()
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            continue
        try:
            tid = int(item.get("id", i))
        except (TypeError, ValueError):
            tid = i
        if tid in seen:
            tid = max(seen) + 1
        seen.add(tid)
        agent = str(item.get("agent", "writer")).strip().lower()
        if agent not in VALID_AGENTS:
            agent = "writer"
        deps: list[int] = []
        for d in (item.get("depends_on") or []):
            try:
                di = int(d)
            except (TypeError, ValueError):
                continue
            if di != tid and di not in deps:
                deps.append(di)
        artifacts = []
        for a in (item.get("expected_artifacts") or []):
            if isinstance(a, (str, int, float)):
                artifacts.append(str(a))
        out.append({
            "id": tid,
            "task": str(item.get("task") or item.get("description") or query),
            "agent": agent,
            "depends_on": deps,
            "expected_artifacts": artifacts,
        })
    if not out:
        return fallback_plan(query)
    known = {t["id"] for t in out}
    for t in out:
        t["depends_on"] = [d for d in t["depends_on"] if d in known]
    return out


class PlannerAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="planner",
            role="brain",
            system_prompt=(
                "Tu es un planificateur expert. Décompose la requête utilisateur en une liste "
                "de sous-tâches atomiques et ordonnées. Réponds UNIQUEMENT en JSON valide : "
                '{"plan": [{"id":1,"task":"...","agent":"researcher|coder|godot|blender|assets|'
                'analyst|vision|modifier|writer|reviewer","depends_on":[],"expected_artifacts":["chemin"]}]}'
                " Inclus TOUJOURS dans chaque tâche les chemins de fichiers/dossiers exacts de la requête "
                "(aucun placeholder), pour que l'agent puisse appeler ses outils directement."
                " Agents disponibles : researcher, coder, godot, blender, assets, analyst, "
                "vision, modifier, writer, reviewer."
                " Pour une reproduction 2.5HD depuis une ROM SNES, utilise ce ordre : "
                "1) assets avec capture_snes_emulation_assets puis upscale_image/upscale_directory "
                "sur arena.png, fighter.png, fighter2.png ; "
                "2) godot avec build_snes_25d_game. N'ajoute pas researcher, coder, blender ni vision "
                "pour ce cas : le jeu existe déjà dans la ROM, il faut seulement le restituer en HD."
            ),
            effort="high",
        )

    def run(self, state: dict) -> dict:
        try:
            llm = get_llm("brain", "high")
            msgs = [
                SystemMessage(content=self.system_prompt),
                HumanMessage(content=(
                    f"Requête: {state.get('query', '')}\n\n"
                    f"Contexte mémoire: {state.get('memory', '')}"
                )),
            ]
            resp = invoke_with_retry(llm, msgs)
            text = resp.content if hasattr(resp, "content") else str(resp)
            raw = self._parse(text)
            plan = normalize_plan(raw, state.get("query", ""))
            return {
                "plan": plan,
                "plan_source": "llm",
                "messages": [AIMessage(content=text)],
            }
        except Exception as exc:
            plan = fallback_plan(state.get("query", ""))
            return {
                "plan": plan,
                "plan_source": "fallback",
                "plan_error": str(exc)[:500],
                "messages": [AIMessage(content=f"[planner] repli déterministe : {exc}")],
            }

    def _parse(self, text: str) -> list[dict] | None:
        m = re.search(r"\{.*\}", text or "", re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
            plan = data.get("plan")
            return plan if isinstance(plan, list) else None
        except (json.JSONDecodeError, AttributeError, TypeError):
            return None
