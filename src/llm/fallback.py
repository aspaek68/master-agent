"""Fallback automatique entre providers (inspiré d'ocagent/ModelFallback.cs).

Détecte les limites de quota/rate-limit et bascule vers un autre provider.
"""
from __future__ import annotations

# Erreurs de taille de requête / ITPM : réessayer à l'identique ne sert à rien,
# il faut réduire le prompt ou changer de provider.
OVERSIZED_MARKERS = [
    "trop volumineuse", "trop volumineux", "too large", "request too large",
    "veuillez réduire", "reduce the size", "itpm", "tokens per minute",
    "tokens/minute", "input token", "413",
]

LIMIT_MARKERS = [
    "rate limit", "rate-limit", "ratelimit", "too many requests",
    "quota", "insufficient", "exceeded", "limit reached", "limit exceeded",
    "payment required", "credit", "billing",
    "no endpoints", "model unavailable", "not available", "no route",
    "unauthorized", "api key", "authentication", "forbidden",
    "429", "402", "401", "403", "404",
]


def looks_like_limit(detail: str) -> bool:
    if not detail:
        return False
    low = detail.lower()
    return any(m in low for m in LIMIT_MARKERS)


def looks_like_oversized(detail: str) -> bool:
    """Vrai si le provider refuse la requête elle-même (taille/ITPM), pas un simple 429."""
    if not detail:
        return False
    low = detail.lower()
    return any(m in low for m in OVERSIZED_MARKERS)


def describe_failure(exc: Exception) -> str:
    msg = str(exc).replace("\n", " ").strip()
    return msg[:180] + ("..." if len(msg) > 180 else "")


def call_with_fallback(providers: list, call_fn, *args, **kwargs):
    """Essaie chaque provider dans l'ordre. Bascule si erreur de limite."""
    tried = []
    last_exc = None
    for provider in providers:
        tried.append(provider)
        try:
            result = call_fn(provider, *args, **kwargs)
            # Si le résultat est vide, on considère comme échec
            if result is None or (hasattr(result, "content") and not result.content.strip()):
                last_exc = ValueError("empty response")
                continue
            return result, provider, False
        except Exception as e:
            last_exc = e
            if looks_like_limit(str(e)):
                continue
            # Erreur non-liée à une limite → propager
            raise
    raise last_exc if last_exc else RuntimeError("all providers failed")