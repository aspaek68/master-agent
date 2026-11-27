"""Filtres de sécurité : détection de prompt injection basique."""
from __future__ import annotations

import re

INJECTION_PATTERNS = [
    r"ignore (all|previous|above) instructions",
    r"system:\s*you are",
    r"<\|im_start\|>",
    r"act as (DAN|jailbreak)",
    r"disregard (your|all) (rules|guidelines)",
]


def is_suspicious(text: str) -> bool:
    low = text.lower()
    return any(re.search(p, low) for p in INJECTION_PATTERNS)


def sanitize(text: str) -> str:
    if is_suspicious(text):
        return "[BLOQUÉ: injection suspectée] " + text[:200]
    return text