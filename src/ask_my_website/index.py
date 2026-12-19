"""Local BM25 search index stored as JSON on disk."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rank_bm25 import BM25Okapi

from .chunker import Chunk

log = logging.getLogger(__name__)

INDEX_FORMAT_VERSION = 1
_TOKEN = re.compile(r"[\w']+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    """Lower case word tokens used for both indexing and queries."""
    return [t for t in _TOKEN.findall(text.lower()) if len(t) > 1 or t.isdigit()]


@dataclass(slots=True)
class Hit:
    """A chunk returned by a query together with its BM25 score."""

    chunk: Chunk
    score: float


class SearchIndex:
    """BM25 index over text chunks with JSON persistence."""

    def __init__(
        self,
        chunks: list[Chunk],
        site_url: str = "",
        pages: int = 0,
        built_at: str | None = None,
    ) -> None:
        self.chunks = chunks
        self.site_url = site_url
        self.pages = pages
        self.built_at = built_at or datetime.now(UTC).isoformat(timespec="seconds")
        self._bm25: BM25Okapi | None = None
        if chunks:
            self._bm25 = BM25Okapi([tokenize(c.text) for c in chunks])

    def __len__(self) -> int:
        return len(self.chunks)

    def query(self, question: str, k: int = 6) -> list[Hit]:
        """Return the top ``k`` chunks for ``question`` with positive scores, best first."""
        if self._bm25 is None or k <= 0:
            return []
        tokens = tokenize(question)
        if not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        hits = [Hit(chunk=self.chunks[i], score=float(scores[i])) for i in ranked[:k]]
        return [h for h in hits if h.score > 0.0]

    def to_dict(self) -> dict[str, Any]:
        """Serializable representation of the index."""
        return {
            "format_version": INDEX_FORMAT_VERSION,
            "site_url": self.site_url,
            "pages": self.pages,
            "built_at": self.built_at,
            "chunks": [c.to_dict() for c in self.chunks],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SearchIndex:
        """Rebuild an index (and its BM25 statistics) from a stored dict."""
        version = int(data.get("format_version", 0))
        if version != INDEX_FORMAT_VERSION:
            raise ValueError(f"Unsupported index format {version}; rebuild with the crawl command")
        chunks = [Chunk.from_dict(c) for c in data.get("chunks", [])]
        return cls(
            chunks,
            site_url=str(data.get("site_url", "")),
            pages=int(data.get("pages", 0)),
            built_at=data.get("built_at"),
        )

    def save(self, path: Path) -> None:
        """Write the index to ``path`` as JSON, creating parent folders as needed."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        log.info("index saved to %s (%d chunks)", path, len(self.chunks))

    @classmethod
    def load(cls, path: Path) -> SearchIndex:
        """Read an index previously written with :meth:`save`."""
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(data)


def build_index(chunks: list[Chunk], site_url: str, pages: int) -> SearchIndex:
    """Create a new index from chunks."""
    return SearchIndex(chunks, site_url=site_url, pages=pages)
