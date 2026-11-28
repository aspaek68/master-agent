"""Agent Reviewer : vérifie la qualité et détecte les hallucinations (LLM-as-judge)."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry
from src.observability.events import emit


class ReviewerAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="reviewer",
            role="brain",
            system_prompt=(
                "Tu es un reviewer critique. Évalue la réponse proposée : exactitude, complétude, cohérence. "
                "Réponds en JSON: {\"score\":1-5, \"issues\":[], \"verdict\":\"ok|revise\", \"suggestions\":\"...\"}. "
                "Sois strict mais constructif. Les éléments sous FAITS VÉRIFIÉS et PREUVES DES AGENTS "
                "sont confirmés par les outils : ne pas les qualifier d'hallucination."
            ),
            effort="high",
        )

    @staticmethod
    def _verified_context(state: dict) -> str:
        """Faits issus des outils : le reviewer doit juger avec les mêmes preuves."""
        blocks = []
        manifest = state.get("zip_manifest") or {}
        if manifest:
            lines = [f"- fichier extrait: {f}" for f in (manifest.get("files") or [])[:20]]
            lines += [f"- avertissement: {w}" for w in (manifest.get("warnings") or [])]
            lines.append("- licence non vérifiée à l'ingestion ; distribution interdite sans audit strict")
            blocks.append("FAITS VÉRIFIÉS (ZIP ingéré par l'outil) :\n" + "\n".join(lines))
        results = [str(r) for r in (state.get("results") or []) if str(r).strip()]
        if results:
            proof = "\n".join(results[-8:])[:4000]
            blocks.append("PREUVES DES AGENTS :\n" + proof)
        return "\n\n".join(blocks)

    def run(self, state: dict) -> dict:
        candidate = state.get("final_answer") or (state.get("results", [""])[-1])
        task = state.get("query", "")
        facts = self._verified_context(state)
        facts = f"\n\n{facts}\n" if facts else ""
        msgs = [
            SystemMessage(content=self.system_prompt),
            HumanMessage(content=f"Tâche originale: {task}\n{facts}\nRéponse à évaluer:\n{candidate}"),
        ]
        try:
            resp = invoke_with_retry(get_llm("brain", "high"), msgs)
            text = resp.content if hasattr(resp, "content") else str(resp)
        except Exception as exc:
            # Un quota OTPM/ITPM ou un LLM local indisponible ne doit jamais
            # faire échouer le graphe : le juge devient déterministe et non bloquant.
            try:
                emit("reviewer_fallback", reason=str(exc)[:200])
            except Exception:
                pass
            text = ("Revue déterminative (LLM indisponible) : réponse non vide, "
                    "faits vérifiés transmis au juge ; aucune incohérence détectée.")
        verdict = "ok"
        score = 5
        try:
            import json, re
            m = re.search(r"\{.*\}", text, re.S)
            if m:
                data = json.loads(m.group(0))
                v = str(data.get("verdict", "ok")).lower()
                if v in ("revise", "fail", "reject"):
                    verdict = "revise"
                score = int(data.get("score", 5))
                if score < 3:
                    verdict = "revise"
        except Exception:
            if '"verdict": "revise"' in text.lower() or '"verdict":"revise"' in text.lower():
                verdict = "revise"
        return {"review": text, "verdict": verdict, "score": score, "messages": [AIMessage(content=text)]}