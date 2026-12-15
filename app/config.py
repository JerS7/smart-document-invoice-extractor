"""Application configuration loaded from environment variables and .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Strongly typed runtime configuration."""

    openrouter_api_key: str
    openrouter_model: str
    openrouter_base_url: str
    openrouter_timeout_seconds: float
    app_site_url: str
    app_name: str
    force_mock_ai: bool
    enable_mock_fallback: bool
    database_url: str
    max_upload_size_mb: int

    @property
    def has_valid_api_key(self) -> bool:
        key = self.openrouter_api_key.strip()
        if not key:
            return False
        placeholder_prefixes = ("your_", "sk-or-v1-your", "<your", "changeme", "replace")
        return not key.lower().startswith(placeholder_prefixes)

    @property
    def normalized_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql://", 1)
        return url

    @property
    def is_sqlite(self) -> bool:
        return self.normalized_database_url.startswith("sqlite")

    @property
    def max_upload_bytes(self) -> int:
        return max(1, self.max_upload_size_mb) * 1024 * 1024


def get_settings() -> Settings:
    """Read current settings from environment variables."""
    default_sqlite_path = (BASE_DIR / "data" / "extractor.db").as_posix()
    return Settings(
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
        openrouter_model=os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini").strip()
        or "openai/gpt-4o-mini",
        openrouter_base_url=os.getenv(
            "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
        )
        .strip()
        .rstrip("/"),
        openrouter_timeout_seconds=float(
            os.getenv("OPENROUTER_TIMEOUT_SECONDS", "45")
        ),
        app_site_url=os.getenv("APP_SITE_URL", "http://localhost:8000").strip(),
        app_name=os.getenv("APP_NAME", "Smart Document & Invoice Extractor").strip(),
        force_mock_ai=_parse_bool(os.getenv("FORCE_MOCK_AI"), default=False),
        enable_mock_fallback=_parse_bool(
            os.getenv("ENABLE_MOCK_FALLBACK"), default=True
        ),
        database_url=os.getenv("DATABASE_URL", f"sqlite:///{default_sqlite_path}"),
        max_upload_size_mb=int(os.getenv("MAX_UPLOAD_SIZE_MB", "10")),
    )
