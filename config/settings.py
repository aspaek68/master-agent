"""Configuration centralisée via pydantic-settings + .env."""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM
    ollama_base_url: str = "http://localhost:11434"
    jan_base_url: str = "http://localhost:1337/v1"
    lmstudio_base_url: str = "http://localhost:1234/v1"
    groq_api_key: str = ""
    deepseek_api_key: str = ""
    openrouter_api_key: str = ""
    requesty_api_key: str = ""
    huggingface_api_key: str = ""
    # Timeouts réseau : sans eux, un appel Ollama/Groq peut bloquer un helper
    # indéfiniment (P8). Le retry ne doit pas non plus consommer tout le budget.
    llm_request_timeout: float = 90.0
    llm_max_retry_wait: float = 20.0
    # Repli d'urgence : petit modèle local et timeout court. Un 27B sur CPU peut
    # mettre plus d'une minute à charger ; le secours doit rendre la main vite.
    llm_fallback_model: str = "llama3.2:3b"
    llm_fallback_timeout: float = 20.0

    model_brain: str = "deepseek-r1:14b"
    model_coder: str = "qwen2.5-coder:14b"
    model_vision: str = "qwen2.5vl:7b"
    model_fast: str = "llama3.2:3b"
    model_embed: str = "nomic-embed-text"

    # Mémoire
    chroma_path: str = "./data/chroma"
    sqlite_path: str = "./data/master.db"

    # Sécurité
    sandbox_timeout: int = 60
    max_agent_iterations: int = 15
    helper_max_seconds: int = 180    # borne défensive : un helper ne bloque pas le graphe
    enable_human_in_loop: bool = True
    # False = prototype local avec assets extraits autorisés (avis ASSET_NOTICE.md).
    # True = blocage avant distribution.
    asset_policy_strict: bool = False

    # Budget du graphe (P0 : garde-fou temps/tokens/révisions)
    budget_max_wall_time: int = 1800      # 30 min par run
    budget_max_tokens: int = 200_000      # estimation tokens, pas facturation
    budget_max_revisions: int = 2         # boucles de révision, indépendant des tâches

    # Orchestration P1
    max_parallel_helpers: int = 2         # helpers lead exécutés au plus en parallèle

    # Orchestration P3 : tableau noir SQL partagé (self-claim, sous-tâches dynamiques)
    board_enabled: bool = True          # False = ancien lead/helpers P1 uniquement
    max_board_helpers: int = 6          # helpers revendiquant en parallèle (Fable : 1000, ici machine locale)
    board_max_depth: int = 8            # profondeur max de l'arbre de sous-tâches
    board_sql_timeout: float = 5.0      # limite d'une requête SQL partagée
    board_max_rows: int = 200
    board_max_bytes: int = 262_144      # 256 KiB en local (pas de contexte 1M)
    board_max_attempts: int = 3         # un helper ne retry pas indéfiniment

    # Sécurité P4 : isolation par agent, classifier temps réel, monitor hors-ligne
    agent_sandbox_enabled: bool = True  # conteneur dédié par helper quand un shell est demandé
    agent_sandbox_image: str = "python:3.12-slim"
    monitor_enabled: bool = True        # classifier local sur chaque appel d'outil
    monitor_block_on: str = "helper"    # "helper" = on retire l'agent, "team" = on arrête tout

    # Orchestration P5 : long-horizon (rappels de temps, reprise, helpers inactifs)
    time_reminders_enabled: bool = True  # le lead reçoit des rappels pendant le run
    time_reminder_count: int = 12        # Fable en a envoyé 19 ; 0 désactive
    helper_idle_timeout: int = 900       # secondes avant reprise d'une sous-tâche non rendue
    long_run_auto_resume: bool = False   # opt-in : le superviseur relance après budget
    long_run_max_hours: float = 24.0     # plafond d'une session supervisée
    long_run_pass_minutes: int = 30      # budget d'une passe dans la session supervisée

    # Mémoire P6 : hiérarchie working / settled / archived, compaction sans LLM
    hierarchical_memory: bool = True     # False = ancien contexte P1/P3 uniquement
    memory_working_events: int = 40      # événements récents gardés « chauds »
    memory_snapshot_events: int = 150    # événements par snapshot archivé
    memory_context_chars: int = 6000     # plafond du contexte reconstruit
    memory_journal_cap: int = 20_000     # lignes de journal lues au plus
    memory_compact_on_load: bool = True  # compacter avant d'injecter le contexte

    # Entrée ZIP P7 : collage/import libre pour tester, sans contrôle licence à l'ingestion.
    # La politique stricte ne s'applique qu'à la distribution (asset_policy_strict).
    zip_ingest_enabled: bool = True
    zip_ingest_dir: str = ""            # vide = %TEMP%/dbz_zip_ingest
    zip_max_entries: int = 500
    zip_max_file_bytes: int = 64 * 1024 * 1024
    zip_max_total_bytes: int = 512 * 1024 * 1024
    zip_max_ratio: int = 500           # garde-fou anti zip-bomb (non licence)

    # Routeur LLM P2 (local-first, cache de santé, circuit-breaker)
    llm_local_first: bool = True          # False = ancien ordre cloud-first
    # Offline-first : aucune clé requise, aucun provider cloud tant que l'utilisateur
    # n'a pas explicitement opt-in (même si une clé est présente dans le .env).
    offline_only: bool = True
    llm_provider_order: list[str] = ["ollama", "jan", "lmstudio", "groq", "deepseek", "openrouter", "requesty", "huggingface"]
    # Modèles Ollama considérés comme nécessaires par `doctor --provision`.
    provision_models: list[str] = ["llama3.2:3b", "nomic-embed-text"]
    health_cache_ttl: int = 120           # secondes entre deux sondes du même provider
    llm_probe_timeout: float = 2.0
    circuit_breaker_threshold: int = 3   # échecs avant ouverture du circuit
    circuit_breaker_cooldown: int = 60   # secondes avant nouveau essai
    # Garde-fou ITPM Groq (7 000 tokens/min sur le niveau gratuit) : on reste dessous.
    groq_max_input_tokens: int = 6500
    writer_context_chars: int = 12000     # contexte maximal injecté dans le rédacteur

    # Sécurité P2
    docker_required: bool = True          # code non fiable : Docker obligatoire, pas de fallback local
    docker_image: str = "python:3.12-slim"
    docker_memory: str = "512m"
    docker_cpus: str = "1"
    tool_registry_enabled: bool = True    # journalise chaque appel d'outil + niveau de risque
    hitl_risk_levels: list[str] = ["high"]  # niveaux nécessitant une approbation explicite

    # Génération d'assets (gratuit / local)
    blender_path: str = r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
    psxpackager_path: str = str(Path(__file__).resolve().parents[1] / "tools" / "psxpackager" / "psxpackager.exe")
    huggingface_image_model: str = "stabilityai/stable-diffusion-2-1"
    realesrgan_path: str = str(
        Path(__file__).resolve().parents[1] / "tools" / "realesrgan"
        / "realesrgan-ncnn-vulkan-v0.2.0-windows" / "realesrgan-ncnn-vulkan.exe"
    )
    realesrgan_models_dir: str = str(Path(__file__).resolve().parents[1] / "tools" / "realesrgan" / "models")

    # Chemins
    root_dir: Path = Path(__file__).resolve().parents[1]

    @property
    def data_dir(self) -> Path:
        p = self.root_dir / "data"
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()