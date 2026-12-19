"""LLM providers behind one small interface.

The Anthropic SDK is used when ``ANTHROPIC_API_KEY`` is set, otherwise the OpenAI SDK when
``OPENAI_API_KEY`` is set. ``FakeProvider`` exists for tests and offline demos.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol, TypedDict

from .config import DEFAULT_ANTHROPIC_MODEL, DEFAULT_OPENAI_MODEL, Settings

log = logging.getLogger(__name__)

DEFAULT_MAX_OUTPUT_TOKENS = 1024


class ChatMessage(TypedDict):
    """One conversation turn in provider neutral form."""

    role: str
    content: str


@dataclass(slots=True)
class ProviderResult:
    """Text returned by a model together with usage information."""

    text: str
    input_tokens: int
    output_tokens: int
    model: str
    refused: bool = False


class Provider(Protocol):
    """Anything that can turn a system prompt and messages into an answer."""

    name: str
    model: str

    def answer(self, system: str, messages: Sequence[ChatMessage]) -> ProviderResult:
        """Generate a reply for the conversation."""
        ...


class ProviderError(RuntimeError):
    """Raised when the model provider cannot be used or returns an error."""


class AnthropicProvider:
    """Claude models through the official ``anthropic`` SDK."""

    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_ANTHROPIC_MODEL,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        effort: str = "low",
    ) -> None:
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.max_output_tokens = max_output_tokens
        self.effort = effort

    def answer(self, system: str, messages: Sequence[ChatMessage]) -> ProviderResult:
        """Call the Messages API once and return the text blocks joined together."""
        sdk = self._anthropic
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=self.max_output_tokens,
                system=system,
                messages=[{"role": m["role"], "content": m["content"]} for m in messages],
                output_config={"effort": self.effort},
            )
        except sdk.AuthenticationError as exc:
            raise ProviderError("Anthropic rejected the API key") from exc
        except sdk.RateLimitError as exc:
            raise ProviderError("Anthropic rate limit reached, try again shortly") from exc
        except sdk.APIStatusError as exc:
            raise ProviderError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except sdk.APIConnectionError as exc:
            raise ProviderError("Could not reach the Anthropic API") from exc

        refused = response.stop_reason == "refusal"
        if refused:
            log.warning("model refused the request", extra={"model": response.model})
        text = "".join(block.text for block in response.content if block.type == "text")
        return ProviderResult(
            text=text.strip(),
            input_tokens=int(response.usage.input_tokens),
            output_tokens=int(response.usage.output_tokens),
            model=response.model,
            refused=refused,
        )


class OpenAIProvider:
    """OpenAI chat models through the official ``openai`` SDK."""

    name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_OPENAI_MODEL,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        import openai

        self._openai = openai
        self._client = openai.OpenAI(api_key=api_key)
        self.model = model
        self.max_output_tokens = max_output_tokens

    def answer(self, system: str, messages: Sequence[ChatMessage]) -> ProviderResult:
        """Call the Chat Completions API once."""
        sdk = self._openai
        payload = [{"role": "system", "content": system}]
        payload.extend({"role": m["role"], "content": m["content"]} for m in messages)
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=payload,  # type: ignore[arg-type]
                max_completion_tokens=self.max_output_tokens,
            )
        except sdk.AuthenticationError as exc:
            raise ProviderError("OpenAI rejected the API key") from exc
        except sdk.RateLimitError as exc:
            raise ProviderError("OpenAI rate limit reached, try again shortly") from exc
        except sdk.APIStatusError as exc:
            raise ProviderError(f"OpenAI API error {exc.status_code}: {exc.message}") from exc
        except sdk.APIConnectionError as exc:
            raise ProviderError("Could not reach the OpenAI API") from exc

        choice = response.choices[0] if response.choices else None
        text = (choice.message.content or "") if choice else ""
        refused = bool(choice and getattr(choice.message, "refusal", None))
        usage = response.usage
        return ProviderResult(
            text=text.strip(),
            input_tokens=int(usage.prompt_tokens) if usage else 0,
            output_tokens=int(usage.completion_tokens) if usage else 0,
            model=response.model or self.model,
            refused=refused,
        )


@dataclass(slots=True)
class FakeProvider:
    """Deterministic provider for tests. Records every call it receives."""

    text: str = "This is a test answer. [1]"
    input_tokens: int = 100
    output_tokens: int = 20
    model: str = "fake-model"
    refused: bool = False
    name: str = "fake"
    calls: list[tuple[str, list[ChatMessage]]] = field(default_factory=list)

    def answer(self, system: str, messages: Sequence[ChatMessage]) -> ProviderResult:
        """Return the configured text and remember the call."""
        self.calls.append((system, list(messages)))
        return ProviderResult(
            text=self.text,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            model=self.model,
            refused=self.refused,
        )


def pick_provider(settings: Settings) -> Provider:
    """Choose a provider from the configured keys, Anthropic first."""
    if settings.anthropic_api_key:
        return AnthropicProvider(settings.anthropic_api_key, model=settings.resolved_model)
    if settings.openai_api_key:
        return OpenAIProvider(settings.openai_api_key, model=settings.resolved_model)
    raise ProviderError("Set ANTHROPIC_API_KEY or OPENAI_API_KEY to answer questions")
