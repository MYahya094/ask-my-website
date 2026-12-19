"""Shared fixtures. No test touches the network."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from ask_my_website.chunker import Chunk
from ask_my_website.config import Settings
from ask_my_website.index import SearchIndex

_ENV_VARS = (
    "SITE_URL", "BUSINESS_NAME", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "MODEL", "MAX_PAGES",
    "CRAWL_DELAY_SECONDS", "HANDOFF_EMAIL", "HANDOFF_PHONE", "ALLOWED_ORIGINS", "DATA_DIR",
    "RATE_LIMIT_PER_MINUTE", "MAX_QUESTION_CHARS", "TOP_K",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)


SettingsFactory = Callable[..., Settings]


def build_settings(tmp_path: Path, **overrides: object) -> Settings:
    """Settings that ignore any .env file on the machine."""
    values: dict[str, object] = {
        "site_url": "https://example.com",
        "business_name": "Example Bakery",
        "handoff_email": "hello@example.com",
        "handoff_phone": "+1 555 0100",
        "data_dir": tmp_path,
        "rate_limit_per_minute": 20,
        "top_k": 3,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@pytest.fixture
def make_settings(tmp_path: Path) -> SettingsFactory:
    """Factory fixture: ``make_settings(rate_limit_per_minute=2)``."""

    def factory(**overrides: object) -> Settings:
        return build_settings(tmp_path, **overrides)

    return factory


@pytest.fixture
def settings(make_settings: SettingsFactory) -> Settings:
    return make_settings()


@pytest.fixture
def sample_chunks() -> list[Chunk]:
    return [
        Chunk(
            url="https://example.com/",
            title="Example Bakery",
            position=0,
            text=(
                "Example Bakery bakes sourdough bread and croissants fresh every morning "
                "in downtown Springfield. Our bakers start at four in the morning."
            ),
        ),
        Chunk(
            url="https://example.com/hours",
            title="Opening hours",
            position=0,
            text=(
                "Opening hours: we are open Monday to Saturday from 7am to 6pm "
                "and closed on Sundays and public holidays."
            ),
        ),
        Chunk(
            url="https://example.com/wedding-cakes",
            title="Wedding cakes",
            position=0,
            text=(
                "Custom wedding cakes need two weeks notice. Tastings are available "
                "by appointment on Tuesday afternoons."
            ),
        ),
    ]


@pytest.fixture
def sample_index(sample_chunks: list[Chunk]) -> SearchIndex:
    return SearchIndex(sample_chunks, site_url="https://example.com", pages=3)
