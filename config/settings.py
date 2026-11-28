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