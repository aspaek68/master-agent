"""Agent Vision : analyse d'images (description, OCR, détection)."""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage

from src.agents.base import BaseAgent
from src.llm.router import get_llm, invoke_with_retry


class VisionAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            name="vision",
            role="vision",
            system_prompt=(
                "Tu es un expert en analyse d'images. Décris précisément ce que tu vois : "
                "objets, texte, scène, couleurs, disposition. Sois factuel et structuré."
            ),
            effort="high",
        )

    def validate(self, state: dict) -> dict:
        """Juge si la capture correspond au jeu demandé, avec les références HD si disponibles."""
        image_path = state.get("image_path", "")
        query = state.get("query", "Analyse cette image.")
        refs = [Path(p) for p in (state.get("reference_paths") or []) if p]
        content: list[dict] = [{
            "type": "text",
            "text": (
                "Tu es le validateur visuel final d'un prototype de jeu. Réponds UNIQUEMENT en JSON : "
                '{"match": true|false, "score": 0-10, "reasons": "explications courtes"}. '
                "match=true seulement si la capture montre bien le jeu demandé, avec un rendu non vide "
                "et cohérent avec les éventuelles images de référence fournies. "
                f"Demande : {query}"
            ),
        }]
        p = Path(image_path)
        if p.exists() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            data = base64.b64encode(p.read_bytes()).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}})
        for ref in refs[:3]:
            if ref.exists() and ref.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                data = base64.b64encode(ref.read_bytes()).decode()
                content.append({
                    "type": "text",
                    "text": f"Référence attendue : {ref.name}",
                })
                content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}})
        llm = get_llm("vision", "high")
        # Les fournisseurs gratuits sont souvent à 429 : on ne doit pas bloquer
        # la validation déterministe pendant plusieurs minutes pour un verdict
        # sémantique optionnel.
        resp = invoke_with_retry(llm, [HumanMessage(content=content)], max_retries=2)
        text = resp.content if hasattr(resp, "content") else str(resp)
        match = None
        score = 0
        reasons = text[:500]
        try:
            m = re.search(r"\{.*\}", text, re.S)
            if m:
                data = json.loads(m.group(0))
                raw = data.get("match")
                if isinstance(raw, bool):
                    match = raw
                elif isinstance(raw, str):
                    match = raw.strip().lower() in ("true", "oui", "yes", "ok")
                score = int(data.get("score", 0))
                reasons = str(data.get("reasons", reasons))[:500]
        except Exception:
            if '"match": true' in text.lower() or '"match":true' in text.lower():
                match = True
            elif '"match": false' in text.lower() or '"match":false' in text.lower():
                match = False
        return {"match": match, "score": score, "reasons": reasons, "raw": text[:1000]}

    def run(self, state: dict) -> dict:
        image_path = state.get("image_path") or state.get("current_task", "")
        task = state.get("current_task", "Analyse cette image.")
        llm = get_llm("vision", "high")
        content = [{"type": "text", "text": task}]
        # Supporter un chemin d'image
        p = Path(image_path)
        if p.exists() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            data = base64.b64encode(p.read_bytes()).decode()
            mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
        msgs = [SystemMessage(content=self.system_prompt), HumanMessage(content=content)]
        resp = invoke_with_retry(llm, msgs)
        final = resp.content if hasattr(resp, "content") else str(resp)
        return {"results": [f"[vision] {final}"], "messages": [HumanMessage(content=final)]}