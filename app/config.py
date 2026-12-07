"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Central settings for MemoraX read from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    repository_backend: Literal["in_memory", "postgres"] = "in_memory"
    database_url: Optional[str] = None
    db_pool_min_size: int = 1
    db_pool_max_size: int = 10
    app_env: str = "development"
    log_level: str = "INFO"
    context_taxonomy_path: Path = BASE_DIR / "config" / "context_taxonomy.json"
    predicate_registry_path: Path = BASE_DIR / "config" / "predicate_registry.json"
    entity_aliases_path: Path = BASE_DIR / "config" / "entity_aliases.json"
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = 20.0
    gemini_max_retries: int = 2
    gemini_cache_enabled: bool = False
    demo_mode_enabled: bool = False
    evaluator_seed_allowed: bool = False
    google_auth_enabled: bool = False
    google_client_id: Optional[str] = None
    auth_secret_key: Optional[str] = None
    auth_token_ttl_seconds: int = 86400
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
