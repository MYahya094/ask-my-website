"""Crawl, extract, chunk and index a website in one call."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from .chunker import Chunk, chunk_text
from .config import Settings
from .crawler import crawl_site
from .extract import extract_text
from .index import SearchIndex, build_index

log = logging.getLogger(__name__)

MIN_WORDS_PER_PAGE = 20


@dataclass(slots=True)
class BuildResult:
    """Outcome of one crawl and index build."""

    pages: int
    chunks: int
    index: SearchIndex


def build_site_index(settings: Settings, client: httpx.Client | None = None) -> BuildResult:
    """Crawl ``settings.site_url`` and write a fresh index to ``settings.index_path``."""
    if not settings.site_url:
        raise ValueError("SITE_URL is not set")

    pages = crawl_site(
        settings.site_url,
        max_pages=settings.max_pages,
        delay_seconds=settings.crawl_delay_seconds,
        client=client,
    )
    chunks: list[Chunk] = []
    kept = 0
    for page in pages:
        extracted = extract_text(page.html, page.url)
        if extracted.word_count < MIN_WORDS_PER_PAGE:
            log.info("skip %s: only %d words", page.url, extracted.word_count)
            continue
        kept += 1
        chunks.extend(chunk_text(extracted.text, extracted.url, extracted.title))

    index = build_index(chunks, site_url=settings.site_url, pages=kept)
    index.save(settings.index_path)
    log.info("indexed %d pages into %d chunks", kept, len(chunks))
    return BuildResult(pages=kept, chunks=len(chunks), index=index)
