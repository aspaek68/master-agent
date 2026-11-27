"""Outil de recherche web (DuckDuckGo, gratuit)."""
from __future__ import annotations

from langchain_community.tools import DuckDuckGoSearchRun
from langchain_core.tools import tool


@tool
def web_search(query: str) -> str:
    """Recherche sur le web via DuckDuckGo. Retourne un résumé textuel."""
    try:
        return DuckDuckGoSearchRun().run(query)
    except Exception as e:
        return f"Erreur recherche: {e}"