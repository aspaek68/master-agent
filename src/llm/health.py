"""Cache de santé des providers LLM + circuit-breaker local (P2).

But : ne plus sonder le réseau à chaque `get_llm`, et ne plus appeler un
provider qui vient d'échouer pendant le cooldown. Le cache est keyé par
`(provider, base_url)` et partagé par `get_llm` et `probe_local_servers`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from config.settings import settings


@dataclass
class _Health:
    ok: bool
    probed_at: float
    detail: str = ""


@dataclass
class _Breaker:
    failures: int = 0
    opened_at: float | None = None


_HEALTH: dict[tuple[str, str], _Health] = {}
_BREAKERS: dict[str, _Breaker] = {}


def _ttl() -> float:
    return float(getattr(settings, "health_cache_ttl", 120))


def cached_health(provider: str, url: str, probe) -> bool:
    """Retourne la santé d'un provider en sondant au plus une fois par TTL."""
    key = (provider, url)
    now = time.monotonic()
    entry = _HEALTH.get(key)
    if entry is not None and now - entry.probed_at < _ttl():
        return entry.ok
    try:
        ok = bool(probe())
        detail = ""
    except Exception as exc:
        ok = False
        detail = str(exc)[:180]
    _HEALTH[key] = _Health(ok=ok, probed_at=now, detail=detail)
    return ok


_MODELS: dict[tuple[str, str], tuple[float, list[str]]] = {}


def cached_models(provider: str, url: str, fetch) -> list[str]:
    """Mise en cache de la liste des modèles d'un serveur local."""
    key = (provider, url)
    now = time.monotonic()
    hit = _MODELS.get(key)
    if hit is not None and now - hit[0] < _ttl():
        return list(hit[1])
    try:
        models = list(fetch() or [])
    except Exception:
        models = []
    _MODELS[key] = (now, models)
    return models


def forget_health(provider: str | None = None) -> None:
    """Invalide le cache (utile après changement de configuration ou pour les tests)."""
    if provider is None:
        _HEALTH.clear()
        _MODELS.clear()
    else:
        for store in (_HEALTH, _MODELS):
            for key in [k for k in store if k[0] == provider]:
                store.pop(key, None)


def _threshold() -> int:
    return max(1, int(getattr(settings, "circuit_breaker_threshold", 3)))


def _cooldown() -> float:
    return float(getattr(settings, "circuit_breaker_cooldown", 60))


def is_open(provider: str) -> bool:
    b = _BREAKERS.get(provider)
    if b is None or b.opened_at is None:
        return False
    if time.monotonic() - b.opened_at >= _cooldown():
        _BREAKERS[provider] = _Breaker()
        return False
    return b.failures >= _threshold()


def record_success(provider: str) -> None:
    _BREAKERS.pop(provider, None)


def record_failure(provider: str) -> None:
    b = _BREAKERS.setdefault(provider, _Breaker())
    b.failures += 1
    if b.failures >= _threshold() and b.opened_at is None:
        b.opened_at = time.monotonic()


def breaker_state() -> dict[str, dict]:
    return {
        name: {"failures": b.failures, "open": is_open(name)}
        for name, b in _BREAKERS.items()
    }


def reset_breakers() -> None:
    _BREAKERS.clear()
