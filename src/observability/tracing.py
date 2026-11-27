"""Observabilité : Langfuse (primaire) + Phoenix (optionnel)."""
from __future__ import annotations

import os


def setup_langfuse(project_name: str = "master-agent") -> bool:
    """Initialise Langfuse si les clés sont présentes."""
    pk = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    sk = os.getenv("LANGFUSE_SECRET_KEY", "")
    if not pk or not sk:
        return False
    try:
        from langfuse import Langfuse

        Langfuse(public_key=pk, secret_key=sk, host=os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"))
        return True
    except Exception as e:
        print(f"[tracing] Langfuse indisponible: {e}")
        return False


def setup_phoenix(project_name: str = "master-agent") -> bool:
    """Lance Phoenix localement si disponible."""
    try:
        import phoenix as px

        px.launch_app()
        return True
    except Exception as e:
        print(f"[tracing] Phoenix indisponible: {e}")
        return False


def setup_tracing(project_name: str = "master-agent", use_phoenix: bool = False) -> dict:
    """Initialise l'observabilité disponible. Retourne un dict des providers actifs."""
    active = {}
    if setup_langfuse(project_name):
        active["langfuse"] = True
    if use_phoenix and setup_phoenix(project_name):
        active["phoenix"] = True
    # Instrumentation LangChain via OpenTelemetry si phoenix actif
    if "phoenix" in active:
        try:
            from openinference.instrumentation.langchain import LangChainInstrumentor
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            endpoint = os.getenv("PHOENIX_ENDPOINT", "http://localhost:6006")
            provider = TracerProvider()
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")))
            trace.set_tracer_provider(provider)
            LangChainInstrumentor().instrument()
        except Exception as e:
            print(f"[tracing] instrumentation OTel échouée: {e}")
    return active