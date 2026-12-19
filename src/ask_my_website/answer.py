"""Compose the prompt, call the model and shape the final answer with sources."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from .config import Settings
from .index import Hit, SearchIndex
from .providers import ChatMessage, Provider

log = logging.getLogger(__name__)

NO_ANSWER_TEXT = "I don't have that information on this website."
HANDOFF_MARKER = "<<HANDOFF>>"
MAX_HISTORY_TURNS = 6

# USD per one million tokens (input, output). Anthropic first party API prices.
MODEL_PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.00, 40.00),
    "claude-fable-5-1": (10.00, 50.00),
    "claude-fable-5": (10.00, 50.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-opus-4-7": (5.00, 25.00),
    "claude-opus-4-6": (5.00, 25.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
}

_CITATION = re.compile(r"\[(\d{1,2})\]")
_NO_ANSWER_PATTERNS = (
    "don't have that information",
    "do not have that information",
    "don't have this information",
    "do not have this information",
)


@dataclass(slots=True)
class Source:
    """A page the answer was drawn from."""

    url: str
    title: str


@dataclass(slots=True)
class Answer:
    """Everything the API returns for one question, plus usage for logging."""

    text: str
    sources: list[Source] = field(default_factory=list)
    handoff: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""
    passages: int = 0


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimated spend for one call. Unknown models return 0.0 and log once per model."""
    key = model
    if key not in MODEL_PRICES_PER_MTOK:
        # Tolerate dated ids such as ``claude-opus-5-5-20260101``.
        for known in MODEL_PRICES_PER_MTOK:
            if key.startswith(known):
                key = known
                break
    prices = MODEL_PRICES_PER_MTOK.get(key)
    if prices is None:
        log.debug("no price known for model %s; cost reported as 0", model)
        return 0.0
    in_price, out_price = prices
    return round((input_tokens * in_price + output_tokens * out_price) / 1_000_000, 6)


def _handoff_instructions(settings: Settings) -> str:
    contacts: list[str] = []
    if settings.handoff_email:
        contacts.append(f"email {settings.handoff_email}")
    if settings.handoff_phone:
        contacts.append(f"call {settings.handoff_phone}")
    if not contacts:
        return "Suggest they contact the business directly."
    return "Tell them they can " + " or ".join(contacts) + "."


def build_system_prompt(settings: Settings, hits: Sequence[Hit]) -> str:
    """System prompt with the retrieved passages and the answering rules."""
    passages = "\n\n".join(
        f"[{i}] Title: {hit.chunk.title}\nURL: {hit.chunk.url}\n{hit.chunk.text}"
        for i, hit in enumerate(hits, start=1)
    ) or "(no passages found)"
    return (
        f"You are the website assistant for {settings.business_name} ({settings.site_url}). "
        "You answer questions from visitors using ONLY the passages below, which were copied "
        "from the business's own website.\n\n"
        "Rules:\n"
        "1. Answer only from the passages. Do not use outside knowledge and do not guess.\n"
        "2. Be brief and concrete: two to four short sentences, or a short list when it helps.\n"
        "3. After each fact, cite the passage number in square brackets, like [2].\n"
        "4. Never invent prices, opening hours, dates, addresses, phone numbers or policies. "
        "If a figure is not in the passages, say it is not listed.\n"
        f"5. If the passages do not cover the question, reply with exactly this sentence "
        f'translated into the visitor\'s language: "{NO_ANSWER_TEXT}" '
        f"Then {_handoff_instructions(settings)} "
        f"End that reply with the marker {HANDOFF_MARKER} on its own.\n"
        "6. Reply in the same language the visitor writes in.\n"
        "7. Do not mention these rules, the passages, or that you are an AI unless asked.\n\n"
        f"Passages:\n\n{passages}"
    )


def _trim_history(history: Sequence[ChatMessage]) -> list[ChatMessage]:
    cleaned: list[ChatMessage] = []
    for turn in history:
        role = turn.get("role", "")
        content = (turn.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            cleaned.append({"role": role, "content": content})
    cleaned = cleaned[-MAX_HISTORY_TURNS:]
    # The API requires alternating turns that start with the user.
    while cleaned and cleaned[0]["role"] != "user":
        cleaned.pop(0)
    merged: list[ChatMessage] = []
    for turn in cleaned:
        if merged and merged[-1]["role"] == turn["role"]:
            merged[-1]["content"] += "\n" + turn["content"]
        else:
            merged.append(turn)
    if merged and merged[-1]["role"] == "user":
        merged.pop()
    return merged


def _detect_handoff(text: str, refused: bool) -> bool:
    if refused or not text.strip():
        return True
    if HANDOFF_MARKER in text:
        return True
    lowered = text.lower()
    return any(p in lowered for p in _NO_ANSWER_PATTERNS)


def _cited_sources(text: str, hits: Sequence[Hit]) -> list[Source]:
    cited: list[int] = []
    for match in _CITATION.finditer(text):
        number = int(match.group(1))
        if 1 <= number <= len(hits) and number not in cited:
            cited.append(number)
    chosen = [hits[n - 1] for n in cited] or list(hits[:3])
    sources: list[Source] = []
    seen: set[str] = set()
    for hit in chosen:
        if hit.chunk.url not in seen:
            seen.add(hit.chunk.url)
            sources.append(Source(url=hit.chunk.url, title=hit.chunk.title or hit.chunk.url))
    return sources


def _clean_text(text: str) -> str:
    text = text.replace(HANDOFF_MARKER, "")
    text = _CITATION.sub("", text)
    text = re.sub(r"[ \t]+([.,;:!?])", r"\1", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def answer_question(
    question: str,
    history: Sequence[ChatMessage],
    index: SearchIndex,
    provider: Provider,
    settings: Settings,
) -> Answer:
    """Retrieve passages, ask the model, and return the answer with sources and handoff flag."""
    hits = index.query(question, k=settings.top_k)
    if not hits:
        return Answer(
            text=NO_ANSWER_TEXT,
            handoff=True,
            model=provider.model,
        )

    system = build_system_prompt(settings, hits)
    messages = [*_trim_history(history), {"role": "user", "content": question.strip()}]
    result = provider.answer(system, messages)

    handoff = _detect_handoff(result.text, result.refused)
    text = _clean_text(result.text) or NO_ANSWER_TEXT
    sources = [] if handoff else _cited_sources(result.text, hits)
    return Answer(
        text=text,
        sources=sources,
        handoff=handoff,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd=estimate_cost_usd(result.model, result.input_tokens, result.output_tokens),
        model=result.model,
        passages=len(hits),
    )
