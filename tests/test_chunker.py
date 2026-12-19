"""Word based chunking with overlap."""

from __future__ import annotations

from itertools import pairwise

import pytest

from ask_my_website.chunker import Chunk, chunk_text


def test_chunks_overlap_by_the_configured_number_of_words() -> None:
    words = [f"w{i}" for i in range(1000)]
    chunks = chunk_text(" ".join(words), "https://example.com/p", "Page", 300, 50)

    assert len(chunks) == 4
    assert [c.position for c in chunks] == [0, 1, 2, 3]
    assert chunks[0].text.split()[0] == "w0"
    assert chunks[-1].text.split()[-1] == "w999"
    for left, right in pairwise(chunks):
        assert left.text.split()[-50:] == right.text.split()[:50]
    assert all(len(c.text.split()) <= 300 for c in chunks)
    assert all(c.url == "https://example.com/p" and c.title == "Page" for c in chunks)


def test_short_text_is_one_chunk_and_empty_text_is_none() -> None:
    assert len(chunk_text("just a few words", "u", "t")) == 1
    assert chunk_text("   \n ", "u", "t") == []


def test_invalid_parameters_raise() -> None:
    with pytest.raises(ValueError, match="chunk_words"):
        chunk_text("a b c", "u", "t", chunk_words=0)
    with pytest.raises(ValueError, match="overlap_words"):
        chunk_text("a b c", "u", "t", chunk_words=10, overlap_words=10)


def test_chunk_round_trips_through_dict() -> None:
    chunk = Chunk(url="https://example.com/", title="Home", position=2, text="hello world")
    assert Chunk.from_dict(chunk.to_dict()) == chunk
