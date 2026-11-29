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

CLOUD_PROVIDERS = frozenset({
    "groq", "deepseek", "openrouter", "requesty", "huggingface",
})


def make_ollama(model: str, temperature: float = 0.7, num_ctx: int = 8192, timeout: float | None = None):
    from langchain_ollama import ChatOllama

    timeout = float(timeout if timeout is not None else getattr(settings, "llm_request_timeout", 90) or 90)
    # Ollama utilise des clients httpx séparés pour les appels sync et async.
    kwargs = {"timeout": timeout}
    return ChatOllama(
        base_url=settings.ollama_base_url,
        model=model,
        temperature=temperature,
        num_ctx=num_ctx,
        client_kwargs=dict(kwargs),
        sync_client_kwargs=dict(kwargs),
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
    # Offline-first : les clés déjà présentes dans .env ne suffisent pas ;
    # OFFLINE_ONLY=false est un opt-in explicite pour autoriser le cloud.
    if getattr(settings, "offline_only", True) and name in CLOUD_PROVIDERS:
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
            return ChatGroq(
                api_key=settings.groq_api_key, model=groq_model, temperature=temp,
                request_timeout=float(getattr(settings, "llm_request_timeout", 90) or 90),
            )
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
                    llm._master_agent_role = role
                    llm._master_agent_model = model
                    llm._master_agent_temp = temp
                    llm._master_agent_ctx = ctx
                except (AttributeError, ValueError, TypeError):
                    pass  # provider non tagable : pas de circuit-breaker runtime
                record_success(name)
                return llm
    return make_ollama(model, temperature=temp, num_ctx=ctx)


def _estimate_tokens(messages) -> int:
    """Estimation grossière du nombre de jetons d'entrée (4 caractères ≈ 1 token)."""
    total = 0
    for m in messages or []:
        total += len(str(getattr(m, "content", ""))) // 4 + 8
    return total


def _trim_messages(messages, max_tokens: int):
    """Réduit un prompt trop volumineux en gardant le système et la tâche finale.

    Le milieu de la conversation est supprimé ; le début et la fin du dernier
    message sont conservés (les instructions sont souvent à l'une des extrémités).
    """
    msgs = list(messages or [])
    if len(msgs) <= 1:
        return msgs
    budget_chars = max(512, int(max_tokens) * 4)
    if sum(len(str(getattr(m, "content", ""))) for m in msgs) <= budget_chars:
        return msgs

    def shorten(m, cap: int):
        content = str(getattr(m, "content", ""))
        if len(content) <= cap:
            return m
        half = max(0, cap // 2 - 24)
        marker = "\n…[tronqué pour limite ITPM]…\n"
        try:
            return m.model_copy(update={"content": content[:half] + marker + content[-half:]})
        except Exception:
            return type(m)(content=content[:half] + marker + content[-half:])

    first, last = msgs[0], msgs[-1]
    cap_first = max(512, budget_chars // 3)
    cap_last = max(512, budget_chars - cap_first)
    return [shorten(first, cap_first), shorten(last, cap_last)]


def _local_fallback(llm):
    """LLM Ollama local de secours, sans passer par le circuit-breaker cloud.

    On prend volontairement un petit modèle avec un timeout court : un 27B chargé
    à froid sur CPU met plus d'une minute à répondre, ce qui transformait un
    simple quota épuisé en helper bloqué pendant deux minutes.
    """
    try:
        return make_ollama(
            getattr(settings, "llm_fallback_model", "llama3.2:3b"),
            temperature=float(getattr(llm, "_master_agent_temp", 0.7)),
            num_ctx=min(int(getattr(llm, "_master_agent_ctx", 8192)), 4096),
            timeout=float(getattr(settings, "llm_fallback_timeout", 20) or 20),
        )
    except Exception:
        return None


def _try_local(llm, messages, kwargs, reason: str):
    """Repli Ollama local. Retourne None si le local est lui aussi indisponible."""
    provider = getattr(llm, "_master_agent_provider", None)
    if provider == "ollama":
        return None  # déjà local : inutile de réessayer le même serveur
    local = _local_fallback(llm)
    if local is None:
        return None
    try:
        out = local.invoke(messages, **kwargs)
        try:
            from src.observability.events import emit

            emit("llm_local_fallback", provider=provider or "unknown", reason=reason)
        except Exception:
            pass
        return out
    except Exception:
        return None


def invoke_with_retry(llm, messages, max_retries: int = 10, **kwargs):
    """Appelle un LLM avec backoff borné, garde-fou ITPM et repli local.

    Une erreur « requête trop volumineuse » n'est pas un 429 : réessayer à
    l'identique ne libère pas le quota ITPM. On réduit le prompt, puis on
    bascule sur Ollama (gratuit, local). Les 429 sont aussi bornés dans le
    temps : dix backoffs pouvaient endormir un helper pendant plus de 3 minutes.
    """
    from src.llm.fallback import looks_like_limit, looks_like_oversized

    delay = 2.0
    deadline = time.monotonic() + max(0.0, float(getattr(settings, "llm_max_retry_wait", 20) or 0))
    provider = getattr(llm, "_master_agent_provider", None)
    itpm_limit = int(getattr(settings, "groq_max_input_tokens", 6500) or 0)
    if provider == "groq" and itpm_limit > 0 and _estimate_tokens(messages) > itpm_limit:
        messages = _trim_messages(messages, itpm_limit)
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
            if looks_like_oversized(text):
                # Pas de backoff : on réduit encore, puis on part sur le local.
                if provider == "groq" and itpm_limit > 0 and attempt == 0:
                    smaller = _trim_messages(messages, max(1024, itpm_limit // 2))
                    try:
                        return llm.invoke(smaller, **kwargs)
                    except Exception:
                        pass
                out = _try_local(llm, messages, kwargs, "oversized_itpm")
                if out is not None:
                    return out
                raise
            # Quota journalier épuisé : aucun backoff ne le libérera. On tente le
            # secours local une fois, puis on laisse l'appelant synthétiser.
            if "per day" in text.lower() or "daily" in text.lower():
                out = _try_local(llm, messages, kwargs, "daily_quota")
                if out is not None:
                    return out
                raise
            limited = ("429" in text or "rate_limit" in text.lower() or "rate limit" in text.lower()
                       or looks_like_limit(text))
            m = re.search(r"try again in\s+([\d.]+)s", text, re.I)
            wait = min(max(float(m.group(1)) + 0.7 if m else delay, 1.0), 30.0)
            if not limited or attempt >= max_retries or time.monotonic() + wait > deadline:
                # Un repli local n'a de sens que sur une limite de provider :
                # sur une erreur d'arguments, réessayer ailleurs ne corrige rien.
                if limited:
                    out = _try_local(llm, messages, kwargs, "rate_limit")
                    if out is not None:
                        return out
                raise
            time.sleep(wait)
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
