"""Split page text into overlapping word based chunks."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_CHUNK_WORDS = 300
DEFAULT_OVERLAP_WORDS = 50


@dataclass(slots=True)
class Chunk:
    """A passage of text that remembers where it came from."""

    url: str
    title: str
    position: int
    text: str

    def to_dict(self) -> dict[str, Any]:
        """Plain dict for JSON storage."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Chunk:
        """Rebuild a chunk from its stored dict."""
        return cls(
            url=str(data["url"]),
            title=str(data.get("title", "")),
            position=int(data.get("position", 0)),
            text=str(data["text"]),
        )


def chunk_text(
    text: str,
    url: str,
    title: str,
    chunk_words: int = DEFAULT_CHUNK_WORDS,
    overlap_words: int = DEFAULT_OVERLAP_WORDS,
) -> list[Chunk]:
    """Split ``text`` into chunks of about ``chunk_words`` words with ``overlap_words`` overlap."""
    if chunk_words <= 0:
        raise ValueError("chunk_words must be positive")
    if overlap_words < 0 or overlap_words >= chunk_words:
        raise ValueError("overlap_words must be between 0 and chunk_words - 1")

    words = text.split()
    if not words:
        return []

    step = chunk_words - overlap_words
    chunks: list[Chunk] = []
    start = 0
    while start < len(words):
        end = min(start + chunk_words, len(words))
        passage = " ".join(words[start:end])
        chunks.append(Chunk(url=url, title=title, position=len(chunks), text=passage))
        if end >= len(words):
            break
        start += step
    return chunks
