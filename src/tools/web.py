"""Scraping web léger (requests + BeautifulSoup)."""
from __future__ import annotations

from langchain_core.tools import tool

import requests
from bs4 import BeautifulSoup


@tool
def fetch_url(url: str) -> str:
    """Récupère et extrait le texte principal d'une page web."""
    try:
        r = requests.get(url, timeout=20, headers={"User-Agent": "MasterAgent/1.0"})
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer"]):
            tag.decompose()
        text = " ".join(soup.get_text(" ").split())
        return text[:12000]
    except Exception as e:
        return f"Erreur: {e}"