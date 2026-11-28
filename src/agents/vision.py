"""Agent Vision : analyse d'images (description, OCR, détection)."""
from __future__ import annotations

import base64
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