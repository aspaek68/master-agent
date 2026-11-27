"""Routeur LLM unifié : Ollama (local) + Groq + DeepSeek + OpenRouter, avec fallback et cascade d'effort."""
from __future__ import annotations

import os

from config.settings import settings


def make_ollama(model: str, temperature: float = 0.7, num_ctx: int = 8192):
    from langchain_ollama import ChatOllama

    return ChatOllama(
        base_url=settings.ollama_base_url,
        model=model,
        temperature=temperature,
        num_ctx=num_ctx,
    )


def get_llm(role: str = "brain", effort: str = "high"):
    """Retourne un LLM selon le rôle et l'effort demandé (cascade : cloud gratuit → local)."""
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

    # 1) Groq (gratuit, ultra rapide) — pour brain/coder en effort élevé
    if settings.groq_api_key and effort in ("high", "xhigh", "max") and role in ("brain", "coder"):
        try:
            from langchain_groq import ChatGroq

            groq_model = "qwen/qwen3.8-27b" if role == "brain" else "openai/gpt-oss-20b"
            return ChatGroq(api_key=settings.groq_api_key, model=groq_model, temperature=temp)
        except Exception:
            pass

    # 2) DeepSeek API (raisonnement profond)
    if getattr(settings, "deepseek_api_key", "") and role == "brain" and effort in ("high", "xhigh", "max"):
        try:
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                api_key=settings.deepseek_api_key,
                base_url="https://api.deepseek.com",
                model="deepseek-reasoner",
                temperature=temp,
            )
        except Exception:
            pass

    # 3) OpenRouter (modèles gratuits) — avec health check
    if getattr(settings, "openrouter_api_key", "") and effort in ("high", "xhigh", "max"):
        try:
            import requests
            r = requests.get("https://openrouter.ai/api/v1/models", headers={"Authorization": f"Bearer {settings.openrouter_api_key}"}, timeout=3)
            if r.status_code == 200:
                from langchain_openai import ChatOpenAI
                return ChatOpenAI(
                    api_key=settings.openrouter_api_key,
                    base_url="https://openrouter.ai/api/v1",
                    model="google/gemma-4-31b-it:free",
                    temperature=temp,
                )
        except Exception:
            pass

    # 3.5) Jan (serveur local OpenAI-compatible)
    try:
        import requests

        r = requests.get(f"{settings.jan_base_url}/models", timeout=2)
        if r.status_code == 200:
            models = [m["id"] for m in r.json().get("data", [])]
            if models:
                from langchain_openai import ChatOpenAI

                return ChatOpenAI(
                    base_url=settings.jan_base_url,
                    api_key="jan",
                    model=models[0],
                    temperature=temp,
                )
    except Exception:
        pass

    # 3.6) LM Studio (serveur local OpenAI-compatible)
    try:
        import requests

        r = requests.get(f"{settings.lmstudio_base_url}/models", timeout=2)
        if r.status_code == 200:
            models = [m["id"] for m in r.json().get("data", [])]
            if models:
                from langchain_openai import ChatOpenAI

                return ChatOpenAI(
                    base_url=settings.lmstudio_base_url,
                    api_key="lmstudio",
                    model=models[0],
                    temperature=temp,
                )
    except Exception:
        pass

    # 4) Requesty (OpenAI-compatible router, clé disponible)
    rqsty_key = settings.requesty_api_key
    if rqsty_key and effort in ("high", "xhigh", "max"):
        try:
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                api_key=rqsty_key,
                base_url="https://router.requesty.ai/v1",
                model="openai/gpt-4o-mini",
                temperature=temp,
            )
        except Exception:
            pass

    # 5) Hugging Face Inference API (gratuit, sans clé pour certains modèles)
    hf_key = settings.huggingface_api_key or os.getenv("HF_TOKEN", "")
    if effort in ("high", "xhigh", "max"):
        try:
            from langchain_huggingface import HuggingFaceEndpoint

            return HuggingFaceEndpoint(
                repo_id="mistralai/Mistral-7B-Instruct-v0.3",
                huggingfacehub_api_token=hf_key or None,
                temperature=temp,
                max_new_tokens=512,
            )
        except Exception:
            pass

    # 6) Ollama local (toujours disponible)
    return make_ollama(model, temperature=temp, num_ctx=ctx)


def probe_local_servers() -> dict[str, list[str]]:
    """Détecte les serveurs LLM locaux disponibles (Ollama, Jan, LM Studio)."""
    import requests

    result = {}
    # Ollama
    try:
        r = requests.get(f"{settings.ollama_base_url}/api/tags", timeout=2)
        if r.status_code == 200:
            models = [m["name"] for m in r.json().get("models", [])]
            result["ollama"] = models
    except Exception:
        pass
    # Jan
    try:
        r = requests.get(f"{settings.jan_base_url}/models", timeout=2)
        if r.status_code == 200:
            result["jan"] = [m["id"] for m in r.json().get("data", [])]
    except Exception:
        pass
    # LM Studio
    try:
        r = requests.get(f"{settings.lmstudio_base_url}/models", timeout=2)
        if r.status_code == 200:
            result["lmstudio"] = [m["id"] for m in r.json().get("data", [])]
    except Exception:
        pass
    return result


def get_embedder():
    return make_ollama(settings.model_embed, temperature=0.0, num_ctx=8192)