"""Routeur LLM unifié (P2) : local-first, health cache, circuit-breaker.

La signature publique `get_llm(role, effort)` reste inchangée : tous les agents
et les tests P1 continuent de fonctionner. L'ordre des providers est désormais
configurable (`settings.llm_provider_order`), les sondes réseau sont mises en
cache, et un provider en circuit-breaker est ignoré pendant son cooldown.
"""
from __future__ import annotations

import os
import re
import time

from config.settings import settings
from src.llm.health import cached_health, cached_models, is_open, record_success


def make_ollama(model: str, temperature: float = 0.7, num_ctx: int = 8192):
    from langchain_ollama import ChatOllama

    return ChatOllama(
        base_url=settings.ollama_base_url,
        model=model,
        temperature=temperature,
        num_ctx=num_ctx,
    )


def _probe(url: str):
    import requests

    def check():
        r = requests.get(url, timeout=settings.llm_probe_timeout)
        return r.status_code == 200

    return check


def _local_models(provider: str) -> tuple[str, list[str]]:
    if provider == "ollama":
        url = f"{settings.ollama_base_url}/api/tags"
        key = "models"
        field = "name"
    elif provider == "jan":
        url = f"{settings.jan_base_url}/models"
        key = "data"
        field = "id"
    else:
        url = f"{settings.lmstudio_base_url}/models"
        key = "data"
        field = "id"
    if not cached_health(provider, url, _probe(url)):
        return url, []
    def fetch():
        import requests

        r = requests.get(url, timeout=settings.llm_probe_timeout)
        return [m[field] for m in r.json().get(key, []) if m.get(field)]

    return url, cached_models(provider, url, fetch)


def _provider_available(name: str, effort: str, role: str) -> bool:
    if is_open(name):
        return False
    if name == "groq":
        return bool(settings.groq_api_key) and effort in ("high", "xhigh", "max") and role in ("brain", "coder")
    if name == "deepseek":
        return bool(settings.deepseek_api_key) and role == "brain" and effort in ("high", "xhigh", "max")
    if name == "openrouter":
        if not settings.openrouter_api_key or effort not in ("high", "xhigh", "max"):
            return False
        url = "https://openrouter.ai/api/v1/models"
        def check():
            import requests
            r = requests.get(url, headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
                             timeout=settings.llm_probe_timeout)
            return r.status_code == 200
        return cached_health("openrouter", url, check)
    if name == "requesty":
        return bool(settings.requesty_api_key) and effort in ("high", "xhigh", "max")
    if name == "huggingface":
        return effort in ("high", "xhigh", "max")
    return True  # providers locaux : disponibilité vérifiée dans _build_provider


def _build_provider(name: str, role: str, effort: str, model: str, ctx: int, temp: float):
    """Construit un provider. Retourne None s'il n'est pas réellement disponible."""
    try:
        if name == "ollama":
            return make_ollama(model, temperature=temp, num_ctx=ctx)
        if name in ("jan", "lmstudio"):
            url = settings.jan_base_url if name == "jan" else settings.lmstudio_base_url
            models = _local_models(name)[1]
            if not models:
                return None
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(base_url=url, api_key=name, model=models[0], temperature=temp)
        if name == "groq":
            from langchain_groq import ChatGroq

            groq_model = "qwen/qwen3.8-27b" if role == "brain" else "openai/gpt-oss-20b"
            return ChatGroq(api_key=settings.groq_api_key, model=groq_model, temperature=temp)
        if name == "deepseek":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(api_key=settings.deepseek_api_key, base_url="https://api.deepseek.com",
                              model="deepseek-reasoner", temperature=temp)
        if name == "openrouter":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(api_key=settings.openrouter_api_key, base_url="https://openrouter.ai/api/v1",
                              model="google/gemma-4-31b-it:free", temperature=temp)
        if name == "requesty":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(api_key=settings.requesty_api_key, base_url="https://router.requesty.ai/v1",
                              model="openai/gpt-4o-mini", temperature=temp)
        if name == "huggingface":
            from langchain_huggingface import HuggingFaceEndpoint

            return HuggingFaceEndpoint(
                repo_id="mistralai/Mistral-7B-Instruct-v0.3",
                huggingfacehub_api_token=settings.huggingface_api_key or os.getenv("HF_TOKEN") or None,
                temperature=temp,
                max_new_tokens=512,
            )
    except Exception:
        return None
    return None


def get_llm(role: str = "brain", effort: str = "high"):
    """Retourne un LLM selon le rôle et l'effort demandé (local-first en P2)."""
    role_map = {
        "brain": settings.model_brain,
        "coder": settings.model_coder,
        "vision": settings.model_vision,
        "fast": settings.model_fast,
        "embed": settings.model_embed,
    }
    model = role_map.get(role, settings.model_brain)
    ctx = {"low": 4096, "medium": 8192, "high": 16384, "xhigh": 32768, "max": 65536}.get(effort, 8192)
    temp = {"low": 0.3, "medium": 0.5, "high": 0.7, "xhigh": 0.7, "max": 0.8}.get(effort, 0.7)

    order = list(getattr(settings, "llm_provider_order", []) or [])
    if not getattr(settings, "llm_local_first", True):
        order = ["groq", "deepseek", "openrouter", "requesty", "huggingface", "ollama", "jan", "lmstudio"]
    # Always terminate on local Ollama, even if the configured order omits it.
    order = [p for p in order if p != "ollama"] + ["ollama"]

    for name in order:
        if _provider_available(name, effort, role):
            llm = _build_provider(name, role, effort, model, ctx, temp)
            if llm is not None:
                try:
                    llm._master_agent_provider = name  # noqa: SLF001 - tag circuit-breaker
                except (AttributeError, ValueError, TypeError):
                    pass  # provider non tagable : pas de circuit-breaker runtime
                record_success(name)
                return llm
    return make_ollama(model, temperature=temp, num_ctx=ctx)


def invoke_with_retry(llm, messages, max_retries: int = 10, **kwargs):
    """Appelle un LLM avec backoff sur 429 et circuit-breaker par provider."""
    from src.llm.fallback import looks_like_limit

    delay = 2.0
    provider = getattr(llm, "_master_agent_provider", None)
    for attempt in range(max_retries + 1):
        try:
            out = llm.invoke(messages, **kwargs)
            if provider:
                record_success(provider)
            return out
        except Exception as e:
            if provider:
                from src.llm.health import record_failure

                record_failure(provider)
            text = str(e)
            limited = ("429" in text or "rate_limit" in text.lower() or "rate limit" in text.lower()
                       or looks_like_limit(text))
            if not limited or attempt >= max_retries:
                raise
            m = re.search(r"try again in\s+([\d.]+)s", text, re.I)
            wait = float(m.group(1)) + 0.7 if m else delay
            time.sleep(min(max(wait, 1.0), 30.0))
            delay = min(delay * 1.8, 30.0)


def probe_local_servers() -> dict[str, list[str]]:
    """Détecte les serveurs LLM locaux (utilise le même cache que `get_llm`)."""
    result = {}
    for name in ("ollama", "jan", "lmstudio"):
        _, models = _local_models(name)
        if models:
            result[name] = models
    return result


def get_embedder():
    return make_ollama(settings.model_embed, temperature=0.0, num_ctx=8192)
