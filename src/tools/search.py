"""Outil de recherche web (DuckDuckGo, gratuit, sans langchain-community)."""
from __future__ import annotations

from langchain_core.tools import tool


@tool
def web_search(query: str) -> str:
    """Recherche sur le web via DuckDuckGo. Retourne un résumé textuel."""
    try:
        from duckduckgo_search import DDGS

        with DDGS() as client:
            results = client.text(query, max_results=5) or []
        if not results:
            return "Aucun résultat."
        return "\n\n".join(
            f"{r.get('title', '')}\n{r.get('href', '')}\n{r.get('body', '')}"
            for r in results
        ).strip()
    except Exception as e:
        return f"Erreur recherche: {e}"
