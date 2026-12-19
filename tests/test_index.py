"""BM25 index behaviour and persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from ask_my_website.chunker import Chunk
from ask_my_website.index import SearchIndex, tokenize


def test_query_returns_best_matching_chunk_first(sample_index: SearchIndex) -> None:
    hits = sample_index.query("what are your opening hours on Saturday", k=3)
    assert hits, "expected at least one hit"
    assert hits[0].chunk.url == "https://example.com/hours"
    assert hits[0].score > 0
    assert all(h.score > 0 for h in hits)


def test_query_respects_k_and_ignores_unknown_words(sample_index: SearchIndex) -> None:
    assert len(sample_index.query("bakery bread cakes hours", k=2)) == 2
    assert sample_index.query("xyzzy plugh", k=3) == []
    assert sample_index.query("", k=3) == []


def test_save_and_load_round_trip(sample_index: SearchIndex, tmp_path: Path) -> None:
    path = tmp_path / "nested" / "index.json"
    sample_index.save(path)
    assert path.exists()
    assert not path.with_suffix(".json.tmp").exists()

    loaded = SearchIndex.load(path)
    assert len(loaded) == len(sample_index)
    assert loaded.pages == 3
    assert loaded.site_url == "https://example.com"
    before = [h.chunk.url for h in sample_index.query("wedding cake tasting", k=2)]
    after = [h.chunk.url for h in loaded.query("wedding cake tasting", k=2)]
    assert before == after
    assert before[0] == "https://example.com/wedding-cakes"


def test_empty_index_is_safe() -> None:
    index = SearchIndex([], site_url="https://example.com", pages=0)
    assert len(index) == 0
    assert index.query("anything", k=5) == []


def test_unknown_format_version_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported index format"):
        SearchIndex.from_dict({"format_version": 99, "chunks": []})


def test_tokenize_lowercases_and_keeps_digits() -> None:
    assert tokenize("Open 7am to 6PM, Mon-Sat!") == ["open", "7am", "to", "6pm", "mon", "sat"]
    assert tokenize("Room 5") == ["room", "5"]


def test_chunk_text_is_preserved(sample_index: SearchIndex) -> None:
    chunk = sample_index.chunks[0]
    assert isinstance(chunk, Chunk)
    assert "sourdough" in chunk.text
