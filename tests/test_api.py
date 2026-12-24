"""API tests with the FakeProvider. Nothing here touches the network."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient

from ask_my_website.answer import HANDOFF_MARKER, NO_ANSWER_TEXT, estimate_cost_usd
from ask_my_website.api import create_app
from ask_my_website.config import Settings
from ask_my_website.index import SearchIndex
from ask_my_website.providers import FakeProvider

SettingsFactory = Callable[..., Settings]


def make_client(
    settings: Settings, provider: FakeProvider, index: SearchIndex | None
) -> Iterator[TestClient]:
    app = create_app(settings=settings, provider=provider, index=index)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider(text="We are open Monday to Saturday from 7am to 6pm [1].")


@pytest.fixture
def client(
    settings: Settings, provider: FakeProvider, sample_index: SearchIndex
) -> Iterator[TestClient]:
    yield from make_client(settings, provider, sample_index)


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["index_loaded"] is True


def test_ask_returns_answer_with_sources(client: TestClient, provider: FakeProvider) -> None:
    response = client.post("/api/ask", json={"question": "What are your opening hours?"})
    assert response.status_code == 200
    body = response.json()

    assert body["answer"] == "We are open Monday to Saturday from 7am to 6pm."
    assert body["handoff"] is False
    assert body["handoff_email"] is None
    assert body["sources"][0] == {"url": "https://example.com/hours", "title": "Opening hours"}

    system, messages = provider.calls[0]
    assert "Example Bakery" in system
    assert "Opening hours: we are open" in system
    assert "hello@example.com" in system
    assert messages == [{"role": "user", "content": "What are your opening hours?"}]


def test_ask_handoff_path(settings: Settings, sample_index: SearchIndex) -> None:
    provider = FakeProvider(
        text=f"{NO_ANSWER_TEXT} You can email hello@example.com. {HANDOFF_MARKER}"
    )
    client = next(make_client(settings, provider, sample_index))
    response = client.post("/api/ask", json={"question": "Do you deliver bread to Mars?"})
    assert response.status_code == 200
    body = response.json()

    assert body["handoff"] is True
    assert body["handoff_email"] == "hello@example.com"
    assert body["handoff_phone"] == "+1 555 0100"
    assert body["sources"] == []
    assert HANDOFF_MARKER not in body["answer"]
    assert body["answer"].startswith(NO_ANSWER_TEXT)


def test_ask_without_matching_passages_skips_the_model(
    client: TestClient, provider: FakeProvider
) -> None:
    response = client.post("/api/ask", json={"question": "xyzzy plugh frobnicate"})
    assert response.status_code == 200
    body = response.json()
    assert body["handoff"] is True
    assert body["answer"] == NO_ANSWER_TEXT
    assert body["handoff_email"] == "hello@example.com"
    assert provider.calls == []


def test_refusal_from_provider_becomes_handoff(
    settings: Settings, sample_index: SearchIndex
) -> None:
    provider = FakeProvider(text="", refused=True)
    client = next(make_client(settings, provider, sample_index))
    body = client.post("/api/ask", json={"question": "opening hours"}).json()
    assert body["handoff"] is True
    assert body["answer"] == NO_ANSWER_TEXT


def test_history_is_trimmed_to_six_turns(client: TestClient, provider: FakeProvider) -> None:
    history = []
    for i in range(10):
        role = "user" if i % 2 == 0 else "assistant"
        history.append({"role": role, "content": f"turn {i}"})
    response = client.post(
        "/api/ask", json={"question": "opening hours please", "history": history}
    )
    assert response.status_code == 200
    _, messages = provider.calls[0]
    assert len(messages) <= 7
    assert messages[0]["role"] == "user"
    assert messages[-1] == {"role": "user", "content": "opening hours please"}
    assert all(a["role"] != b["role"] for a, b in pairwise(messages))


def test_question_too_long_is_rejected(
    make_settings: SettingsFactory, sample_index: SearchIndex
) -> None:
    settings = make_settings(max_question_chars=20)
    client = next(make_client(settings, FakeProvider(), sample_index))
    response = client.post("/api/ask", json={"question": "x" * 21})
    assert response.status_code == 422
    assert "too long" in response.json()["detail"]


def test_empty_question_is_rejected(client: TestClient) -> None:
    assert client.post("/api/ask", json={"question": "   "}).status_code == 422
    assert client.post("/api/ask", json={}).status_code == 422


def test_oversized_body_is_rejected(client: TestClient) -> None:
    response = client.post("/api/ask", json={"question": "y" * 20_000})
    assert response.status_code == 413


def test_rate_limit(make_settings: SettingsFactory, sample_index: SearchIndex) -> None:
    settings = make_settings(rate_limit_per_minute=2)
    client = next(make_client(settings, FakeProvider(), sample_index))
    payload = {"question": "opening hours"}

    assert client.post("/api/ask", json=payload).status_code == 200
    assert client.post("/api/ask", json=payload).status_code == 200
    blocked = client.post("/api/ask", json=payload)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "60"

    spoofed = client.post("/api/ask", json=payload, headers={"X-Forwarded-For": "203.0.113.9"})
    assert spoofed.status_code == 429, "with no trusted proxy the header is ignored"


def test_rate_limit_behind_one_proxy(
    make_settings: SettingsFactory, sample_index: SearchIndex
) -> None:
    settings = make_settings(rate_limit_per_minute=1, trusted_proxies=1)
    client = next(make_client(settings, FakeProvider(), sample_index))
    payload = {"question": "opening hours"}

    def ask(forwarded: str) -> int:
        return client.post(
            "/api/ask", json=payload, headers={"X-Forwarded-For": forwarded}
        ).status_code

    assert ask("198.51.100.7") == 200
    assert ask("198.51.100.7") == 429
    assert ask("203.0.113.1, 198.51.100.7") == 429, "a made up left entry does not help"
    assert ask("203.0.113.2, 198.51.100.7") == 429
    assert ask("198.51.100.8") == 200, "a different real visitor has its own window"


def test_missing_index_returns_503(settings: Settings) -> None:
    client = next(make_client(settings, FakeProvider(), None))
    assert client.get("/health").json()["index_loaded"] is False
    response = client.post("/api/ask", json={"question": "opening hours"})
    assert response.status_code == 503


def test_index_is_loaded_from_disk_on_startup(
    settings: Settings, sample_index: SearchIndex
) -> None:
    sample_index.save(settings.index_path)
    client = next(make_client(settings, FakeProvider(), None))
    assert client.get("/health").json()["index_loaded"] is True
    assert client.get("/api/stats").json()["pages"] == 3


def test_stats_count_answers_and_cost(settings: Settings, sample_index: SearchIndex) -> None:
    provider = FakeProvider(
        text="Open 7am to 6pm [1].", model="claude-opus-5-5", input_tokens=1000, output_tokens=100
    )
    client = next(make_client(settings, provider, sample_index))

    before = client.get("/api/stats").json()
    assert before == {
        "pages": 3,
        "chunks": 3,
        "questions_answered": 0,
        "handoffs": 0,
        "handoff_rate": 0.0,
        "model_calls_skipped": 0,
        "estimated_cost_usd": 0.0,
    }

    client.post("/api/ask", json={"question": "opening hours"})
    after = client.get("/api/stats").json()
    assert after["questions_answered"] == 1
    assert after["estimated_cost_usd"] == pytest.approx(0.006)


def test_stats_count_handoffs_and_skipped_model_calls(
    settings: Settings, sample_index: SearchIndex
) -> None:
    provider = FakeProvider(
        text=f"{NO_ANSWER_TEXT} You can email hello@example.com. {HANDOFF_MARKER}"
    )
    client = next(make_client(settings, provider, sample_index))

    client.post("/api/ask", json={"question": "Do you deliver bread to Mars?"})
    client.post("/api/ask", json={"question": "xyzzy plugh frobnicate"})
    stats = client.get("/api/stats").json()

    assert stats["questions_answered"] == 2
    assert stats["handoffs"] == 2
    assert stats["handoff_rate"] == 1.0
    assert stats["model_calls_skipped"] == 1, "no matching passage means no model call"
    assert len(provider.calls) == 1
    assert "Mars" not in str(stats), "stats are public, so they never include visitor questions"


def test_stats_handoff_rate_mixes_answers_and_handoffs(
    settings: Settings, sample_index: SearchIndex
) -> None:
    client = next(make_client(settings, FakeProvider(), sample_index))
    client.post("/api/ask", json={"question": "opening hours"})
    client.post("/api/ask", json={"question": "opening hours"})
    client.post("/api/ask", json={"question": "opening hours"})
    client.post("/api/ask", json={"question": "xyzzy plugh frobnicate"})
    stats = client.get("/api/stats").json()

    assert stats["handoffs"] == 1
    assert stats["handoff_rate"] == 0.25
    assert stats["model_calls_skipped"] == 1


def test_cors_header_for_allowed_origin(client: TestClient) -> None:
    response = client.post(
        "/api/ask",
        json={"question": "opening hours"},
        headers={"Origin": "https://www.example.com"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"


def test_estimate_cost_table() -> None:
    assert estimate_cost_usd("claude-opus-5-5", 1_000_000, 0) == 4.0
    assert estimate_cost_usd("claude-opus-5-5", 0, 1_000_000) == 20.0
    assert estimate_cost_usd("claude-haiku-5-5", 1_000_000, 1_000_000) == 0.6
    assert estimate_cost_usd("claude-opus-5-5-20260101", 1_000_000, 0) == 4.0
    assert estimate_cost_usd("mystery-model", 1_000_000, 1_000_000) == 0.0
