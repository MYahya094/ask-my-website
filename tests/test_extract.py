"""Boilerplate removal and title handling."""

from __future__ import annotations

from ask_my_website.extract import collapse_whitespace, extract_text

PAGE = """
<html>
<head><title>  Our Story |  Example Bakery </title>
<script>window.track("alert-me");</script>
<style>.x { color: red }</style>
</head>
<body>
<header><h1>Our Story</h1>
<nav><a href="/">Menu item one</a><a href="/b">Menu item two</a></nav></header>
<aside>Sidebar promo text</aside>
<main>
  <p>We   started baking    in 1998
  in a small kitchen.</p>
  <form><label>Newsletter</label><input name="email"></form>
  <p>Today we bake sourdough every morning.</p>
</main>
<footer>Copyright Example Bakery. Privacy policy.</footer>
</body>
</html>
"""


def test_extract_drops_boilerplate_and_keeps_main_content() -> None:
    page = extract_text(PAGE, "https://example.com/story")

    assert page.title == "Our Story | Example Bakery"
    assert "started baking in 1998 in a small kitchen" in page.text
    assert "sourdough every morning" in page.text
    junk_fragments = (
        "Menu item", "Sidebar promo", "Copyright", "Privacy policy", "track(", "Newsletter",
    )
    for junk in junk_fragments:
        assert junk not in page.text, junk


def test_extract_keeps_h1_even_when_it_sits_in_the_header() -> None:
    page = extract_text(PAGE, "https://example.com/story")
    assert page.text.startswith("Our Story")


def test_extract_falls_back_to_body_and_h1_title() -> None:
    html = "<html><body><h1>Plain page</h1><p>Some text here.</p><nav>Links</nav></body></html>"
    page = extract_text(html, "https://example.com/plain")
    assert page.title == "Plain page"
    assert "Some text here." in page.text
    assert "Links" not in page.text
    assert page.word_count == 5


def test_collapse_whitespace() -> None:
    assert collapse_whitespace("  a \n\t b   c ") == "a b c"
