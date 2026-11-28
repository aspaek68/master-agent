"""Contrats P8 : ne pas laisser une limite ITPM Groq (413) casser un run.

Un quota « tokens par minute » n'est pas un 429 : réessayer à l'identique ne
libère pas de budget. Le prompt est tronqué, puis le routeur bascule sur Ollama
local. Les nœuds de rédaction/restauration restent tolérants aux erreurs LLM.
Aucun réseau, LLM réel ou Docker dans ces tests.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from src.agents import tool_loop
from src.agents.reviewer import ReviewerAgent
from src.agents.writer import WriterAgent
from src.llm import fallback, health, router
from src.orchestrator import graph

OVERSIZED = (
    "groq.APIStatusError : Code d'erreur : 413 - {'error': {'message': "
    "\"Requête trop volumineuse pour le modèle `qwen/qwen3.8-27b` ... pour un "
    "nombre de jetons par minute (ITPM) limité à 7 000, demandé à 7 218. "
    "Veuillez réduire la taille de votre requête et réessayer.\", "
    "'type': 'tokens', 'code': 'rate_limit_exceeded'}}"
)


class FakeLLM:
    def __init__(self, error=None, reply="réponse locale"):
        self.error = error
        self.reply = reply
        self.calls = 0
        self._master_agent_provider = "groq"
        self._master_agent_model = "qwen3.8:27b"
        self._master_agent_temp = 0.7
        self._master_agent_ctx = 8192

    def invoke(self, messages, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return AIMessage(content=self.reply)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    health.reset_breakers()
    yield
    health.reset_breakers()


def test_oversized_error_is_not_treated_as_a_plain_rate_limit():
    assert fallback.looks_like_oversized(OVERSIZED) is True
    assert fallback.looks_like_limit(OVERSIZED) is True  # le routeur teste oversized d'abord
    assert fallback.looks_like_oversized("429 too many requests") is False


def test_trim_keeps_system_and_task_within_budget():
    msgs = [
        SystemMessage(content="Système"),
        HumanMessage(content="DÉBUT " + ("x" * 20000) + " FIN"),
    ]
    out = router._trim_messages(msgs, 1000)
    assert len(out) == 2
    assert out[0].content == "Système"
    assert "DÉBUT" in out[1].content
    assert "FIN" in out[1].content
    assert "tronqué" in out[1].content
    assert router._estimate_tokens(out) <= 1100


def test_oversized_calls_local_fallback_without_ten_retries(monkeypatch):
    groq = FakeLLM(error=RuntimeError(OVERSIZED))
    local = FakeLLM(reply="ok local")
    monkeypatch.setattr(router, "_local_fallback", lambda llm: local)
    out = router.invoke_with_retry(groq, [HumanMessage(content="question")])
    assert out.content == "ok local"
    assert groq.calls == 2  # appel initial + une tentative réduite, pas 11
    assert local.calls == 1


def test_daily_quota_does_not_burn_two_minutes_of_retries(monkeypatch):
    """Un quota 'tokens per day' n'est pas libéré par un backoff."""
    error = RuntimeError("Rate limit reached ... tokens per day, service tier on_demand")
    groq = FakeLLM(error=error)
    local = FakeLLM(reply="secours")
    monkeypatch.setattr(router, "_local_fallback", lambda llm: local)
    out = router.invoke_with_retry(groq, [HumanMessage(content="question")])
    assert out.content == "secours"
    assert groq.calls == 1
    assert local.calls == 1


def test_local_fallback_uses_a_small_fast_model(monkeypatch):
    seen = {}
    monkeypatch.setattr(router, "make_ollama", lambda model, **kw: seen.update(model=model, **kw) or object())
    assert router._local_fallback(FakeLLM()) is not None
    assert seen["model"] == settings.llm_fallback_model
    assert seen["timeout"] == settings.llm_fallback_timeout
    assert seen["num_ctx"] <= 4096


def test_build_target_comes_from_query_or_ingested_zip():
    """Le court résumé du planner ne doit pas reconstruire DBZ à la place de Shadowrun."""
    assert tool_loop._target_paths(
        {"query": "refais Shadowrun en 2.5D"}, "construis le prototype"
    )[0].endswith("Shadowrun.zip")
    assert tool_loop._target_paths(
        {"query": "autre", "zip_manifest": {"files": ["Shadowrun.smc"]}}, "x"
    )[1].endswith("Shadowrun_HD")
    assert tool_loop._target_paths({"query": "DBZ"}, "x")[1].endswith("DBZ_HyperDimension_2_5D")


def test_explicit_param_normalizes_escaped_windows_path():
    task = r"rom_path='E:\\RetroBat\\roms\\snes\\Shadowrun.zip'"
    assert tool_loop._param("rom_path", task, "défaut") == r"E:\RetroBat\roms\snes\Shadowrun.zip"
    assert tool_loop._param("rom_path", "sans paramètre", "défaut") == "défaut"


def test_writer_context_is_capped(monkeypatch):
    monkeypatch.setattr(settings, "writer_context_chars", 2000)
    seen = {}

    def fake_invoke(llm, messages, **kwargs):
        seen["messages"] = messages
        return AIMessage(content="livrable")

    monkeypatch.setattr("src.agents.writer.get_llm", lambda *a, **k: FakeLLM())
    monkeypatch.setattr("src.agents.writer.invoke_with_retry", fake_invoke)
    agent = WriterAgent()
    out = agent.run({
        "query": "q",
        "current_task": "résumer",
        "results": ["A" * 30000, "B" * 30000],
    })
    assert out["final_answer"] == "livrable"
    prompt = seen["messages"][-1].content
    assert "tronqués" in prompt
    assert len(prompt) < 4000


def test_revise_survives_llm_error(monkeypatch):
    def boom(state):
        raise RuntimeError(OVERSIZED)

    monkeypatch.setattr(graph.AGENTS["writer"], "run", boom)
    out = graph.revise({
        "thread_id": "p8", "query": "q", "review": "à corriger",
        "results": ["[analyst] détail"], "final_answer": "ancienne",
    })
    assert out["revisions"] == 1
    assert out["final_answer"]
    assert "ancienne" not in out["final_answer"] or "synthèse locale" in out["final_answer"]


def test_writer_cites_the_verified_zip_filename(monkeypatch):
    """Le rédacteur recevoit les résultats sans le manifest : il inventait `game.sfc`."""
    seen = {}

    def fake_invoke(llm, messages, **kwargs):
        seen["prompt"] = messages[-1].content
        return AIMessage(content="réponse")

    monkeypatch.setattr("src.agents.writer.get_llm", lambda *a, **k: FakeLLM())
    monkeypatch.setattr("src.agents.writer.invoke_with_retry", fake_invoke)
    WriterAgent().run({
        "query": "qu'elle ROM ?", "current_task": "répondre",
        "results": ["[coder] une ROM SNES"],
        "zip_manifest": {"ok": True, "files": ["Shadowrun.smc"]},
    })
    assert "FAITS VÉRIFIÉS" in seen["prompt"]
    assert "Shadowrun.smc" in seen["prompt"]
    assert "game.sfc" not in seen["prompt"]


def test_rate_limit_retry_budget_falls_back_to_local(monkeypatch):
    """Un 429 avec « essayez dans 30 s » ne doit pas endormir le helper."""
    monkeypatch.setattr(settings, "llm_max_retry_wait", 0.1)
    groq = FakeLLM(error=RuntimeError("429 rate_limit_exceeded : try again in 30s"))
    local = FakeLLM(reply="ok local")
    monkeypatch.setattr(router, "_local_fallback", lambda llm: local)
    started = time.monotonic()
    out = router.invoke_with_retry(groq, [HumanMessage(content="question")])
    assert out.content == "ok local"
    assert groq.calls == 1          # pas de backoff de 30 s, pas de 11 appels
    assert time.monotonic() - started < 2.0


def test_final_text_does_not_call_llm_when_helper_budget_is_spent():
    msgs = [ToolMessage(content="preuve déterministe", tool_call_id="1")]
    out = tool_loop._final_text(object(), msgs, deadline=time.monotonic() - 1)
    assert "budget helper épuisé" in out
    assert "preuve déterministe" in out


def test_execute_one_watchdog_returns_instead_of_hanging(monkeypatch):
    """Un helper figé est marqué en erreur ; le graphe continue."""
    monkeypatch.setattr(settings, "helper_max_seconds", 0.001)

    def slow(state):
        time.sleep(2)
        return {"results": ["arrivé trop tard"]}

    monkeypatch.setattr(graph.AGENTS["analyst"], "run", slow)
    out = graph._execute_one(
        {"thread_id": "p8", "query": "q", "results": [], "started_at": time.time(),
         "max_wall_time": 600, "tokens_used": 0},
        {"id": "sub-timeout", "agent": "analyst", "task": "q"},
    )
    assert out["_task_status"]["sub-timeout"] == "error"
    assert "dépassé" in out["results"][0]


def test_reviewer_sees_verified_zip_files(monkeypatch):
    """Le reviewer ne doit pas traiter un fichier réellement extrait comme une hallucination."""
    seen = {}

    def fake_invoke(llm, messages, **kwargs):
        seen["prompt"] = messages[-1].content
        return AIMessage(content='{"score":5,"issues":[],"verdict":"ok","suggestions":""}')

    monkeypatch.setattr("src.agents.reviewer.get_llm", lambda *a, **k: FakeLLM())
    monkeypatch.setattr("src.agents.reviewer.invoke_with_retry", fake_invoke)
    out = ReviewerAgent().run({
        "query": "La ROM est-elle distribuable ?",
        "final_answer": "Shadowrun.smc n'est pas distribuable.",
        "results": ["[coder] Shadowrun.smc est une ROM SNES"],
        "zip_manifest": {
            "files": ["Shadowrun.smc"],
            "warnings": ["NE PAS DISTRIBUER"],
        },
    })
    assert "FAITS VÉRIFIÉS" in seen["prompt"]
    assert "Shadowrun.smc" in seen["prompt"]
    assert "PREUVES DES AGENTS" in seen["prompt"]
    assert out["verdict"] == "ok"


def test_reviewer_survives_otpm_quota(monkeypatch):
    """Un 429 OTPM sur le juge ne doit pas faire échouer le graphe."""
    def boom(llm, messages, **kwargs):
        raise RuntimeError("Error code: 429 - output tokens per minute (OTPM): Limit 1000, Requested 2048")

    monkeypatch.setattr("src.agents.reviewer.get_llm", lambda *a, **k: FakeLLM())
    monkeypatch.setattr("src.agents.reviewer.invoke_with_retry", boom)
    out = ReviewerAgent().run({
        "query": "q", "final_answer": "réponse",
        "results": ["[coder] preuve"],
        "zip_manifest": {"files": ["Shadowrun.smc"]},
    })
    assert out["verdict"] == "ok"
    assert "déterminative" in out["review"]


def test_synthesize_survives_llm_error(monkeypatch):
    def boom(state):
        raise RuntimeError(OVERSIZED)

    monkeypatch.setattr(graph.AGENTS["writer"], "run", boom)
    out = graph.synthesize({
        "thread_id": "p8", "query": "q", "results": ["[analyst] preuve"],
        "visual_validation": {},
    })
    assert "synthèse locale" in out["final_answer"]
    assert "preuve" in out["final_answer"]
