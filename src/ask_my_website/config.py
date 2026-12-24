"""Application settings loaded from environment variables or a .env file."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


class Settings(BaseSettings):
    """All runtime configuration. Every field maps to an upper case env var."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    site_url: str = Field(default="", description="Website to crawl, e.g. https://example.com")
    business_name: str = Field(default="Our website", description="Shown in the widget header")
    anthropic_api_key: str | None = Field(default=None)
    openai_api_key: str | None = Field(default=None)
    model: str | None = Field(default=None, description="Model id; defaults per provider")
    max_pages: int = Field(default=200, ge=1)
    crawl_delay_seconds: float = Field(default=0.5, ge=0.0)
    handoff_email: str | None = Field(default=None)
    handoff_phone: str | None = Field(default=None)
    allowed_origins: str = Field(default="*", description="Comma separated list or *")
    data_dir: Path = Field(default=Path("./data"))
    rate_limit_per_minute: int = Field(default=20, ge=1)
    trusted_proxies: int = Field(
        default=0,
        ge=0,
        description="Reverse proxies in front of the server; 0 ignores X-Forwarded-* headers",
    )
    max_question_chars: int = Field(default=500, ge=1)
    top_k: int = Field(default=6, ge=1)

    @property
    def origins(self) -> list[str]:
        """Parsed ALLOWED_ORIGINS list."""
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()] or ["*"]

    @property
    def index_path(self) -> Path:
        """Location of the saved search index."""
        return self.data_dir / "index.json"

    @property
    def provider_name(self) -> str | None:
        """Which provider the configured keys select, Anthropic first."""
        if self.anthropic_api_key:
            return "anthropic"
        if self.openai_api_key:
            return "openai"
        return None

    @property
    def resolved_model(self) -> str:
        """The model id to use, falling back to the provider default."""
        if self.model:
            return self.model
        if self.provider_name == "openai":
            return DEFAULT_OPENAI_MODEL
        return DEFAULT_ANTHROPIC_MODEL

    @property
    def has_handoff(self) -> bool:
        """True when at least one handover contact is configured."""
        return bool(self.handoff_email or self.handoff_phone)


def load_settings() -> Settings:
    """Load settings from the environment and an optional .env file."""
    return Settings()
