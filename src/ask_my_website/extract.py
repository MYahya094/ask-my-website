"""Turn raw HTML into clean readable text."""

from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

_BOILERPLATE_TAGS = (
    "script", "style", "noscript", "nav", "footer", "header", "aside", "form",
    "iframe", "svg", "canvas", "template", "button", "select", "input", "textarea",
)
_WHITESPACE = re.compile(r"\s+")


@dataclass(slots=True)
class ExtractedPage:
    """Readable content of one page."""

    url: str
    title: str
    text: str

    @property
    def word_count(self) -> int:
        """Number of whitespace separated words in the text."""
        return len(self.text.split())


def collapse_whitespace(value: str) -> str:
    """Collapse runs of whitespace into single spaces and trim."""
    return _WHITESPACE.sub(" ", value).strip()


def extract_text(html: str, url: str) -> ExtractedPage:
    """Extract title and main text from HTML, dropping navigation and other boilerplate.

    The ``<main>`` or ``<article>`` element is used when present, otherwise ``<body>``.
    The page title and first ``<h1>`` are kept even when they sit inside dropped regions.
    """
    soup = BeautifulSoup(html, "lxml")

    title = ""
    if soup.title and soup.title.string:
        title = collapse_whitespace(soup.title.string)
    h1_tag = soup.find("h1")
    h1 = collapse_whitespace(h1_tag.get_text(" ")) if h1_tag else ""
    if not title:
        title = h1 or url

    for tag in soup.find_all(_BOILERPLATE_TAGS):
        tag.decompose()
    for hidden in soup.select("[hidden], [aria-hidden='true']"):
        hidden.decompose()

    root = soup.find("main") or soup.find("article") or soup.body or soup
    text = collapse_whitespace(root.get_text(" "))
    if h1 and h1.lower() not in text.lower():
        text = f"{h1}. {text}" if text else h1

    return ExtractedPage(url=url, title=title, text=text)
