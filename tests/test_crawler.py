"""Crawler tests against an in-memory fake website (httpx.MockTransport)."""

from __future__ import annotations

import httpx
import pytest

from ask_my_website import USER_AGENT
from ask_my_website.crawler import (
    Crawler,
    crawl_site,
    normalize_url,
    registrable_domain,
    same_site,
)

ROBOTS = "User-agent: *\nDisallow: /blocked/\n"

PAGES = {
    "/": """
        <html><head><title>Home</title></head><body>
        <main><h1>Home</h1><p>Welcome to the bakery.</p>
        <a href="/about">About</a>
        <a href="/about/">About with slash</a>
        <a href="/about?utm_source=newsletter">About with tracking</a>
        <a href="/blocked/secret">Secret</a>
        <a href="/brochure.pdf">Brochure</a>
        <a href="/download">Download</a>
        <a href="https://other.example.org/page">Other site</a>
        <a href="mailto:hello@example.com">Mail</a>
        <a href="#top">Top</a>
        </main></body></html>
    """,
    "/about": """
        <html><head><title>About</title></head><body>
        <main><h1>About us</h1><p>We bake bread every day.</p>
        <a href="/">Home</a><a href="/contact">Contact</a></main></body></html>
    """,
    "/contact": """
        <html><head><title>Contact</title></head><body>
        <main><h1>Contact</h1><p>Call us.</p><a href="/blocked/secret">Secret</a></main>
        </body></html>
    """,
    "/blocked/secret": "<html><head><title>Secret</title></head><body>hidden</body></html>",
}


class FakeSite:
    """Serves PAGES and records every request it receives."""

    def __init__(self, robots_status: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.robots_status = robots_status

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["user-agent"] == USER_AGENT
        if request.url.host != "example.com":
            raise AssertionError(f"external fetch attempted: {request.url}")
        path = request.url.path
        if path == "/robots.txt":
            if self.robots_status != 200:
                return httpx.Response(self.robots_status, text="")
            return httpx.Response(200, text=ROBOTS, headers={"content-type": "text/plain"})
        if path == "/brochure.pdf" or path == "/download":
            return httpx.Response(
                200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"}
            )
        html = PAGES.get(path)
        if html is None:
            return httpx.Response(404, text="not found")
        return httpx.Response(
            200, text=html, headers={"content-type": "text/html; charset=utf-8"}
        )

    def client(self) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(self.handler),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )


def test_crawl_collects_same_site_html_pages_only() -> None:
    site = FakeSite()
    pages = crawl_site("https://example.com", max_pages=50, delay_seconds=0, client=site.client())

    urls = sorted(p.url for p in pages)
    assert urls == [
        "https://example.com/",
        "https://example.com/about",
        "https://example.com/contact",
    ]
    assert all("<html" in p.html for p in pages)


def test_crawl_respects_robots_and_skips_non_html() -> None:
    site = FakeSite()
    crawl_site("https://example.com", max_pages=50, delay_seconds=0, client=site.client())

    fetched = [r.url.path for r in site.requests]
    assert "/blocked/secret" not in fetched
    assert "/brochure.pdf" not in fetched, "pdf extension should be skipped before fetching"
    assert "/download" in fetched, "unknown URLs are fetched once then dropped by content type"
    assert fetched.count("/about") == 1, "trailing slash and utm variants must be deduplicated"


def test_crawl_honours_max_pages() -> None:
    site = FakeSite()
    pages = crawl_site("https://example.com", max_pages=1, delay_seconds=0, client=site.client())
    assert len(pages) == 1
    assert pages[0].url == "https://example.com/"


def test_forbidden_robots_blocks_everything() -> None:
    site = FakeSite(robots_status=403)
    pages = crawl_site("https://example.com", max_pages=10, delay_seconds=0, client=site.client())
    assert pages == []


def test_robots_crawl_delay_raises_configured_delay() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nCrawl-delay: 2\n")
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    crawler = Crawler("https://example.com", delay_seconds=0.5, client=client)
    assert crawler.delay_seconds == 2.0


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("example.com", "example.com"),
        ("www.example.com", "example.com"),
        ("shop.example.co.uk", "example.co.uk"),
        ("localhost", "localhost"),
        ("127.0.0.1", "127.0.0.1"),
    ],
)
def test_registrable_domain(host: str, expected: str) -> None:
    assert registrable_domain(host) == expected


def test_same_site_allows_subdomains_and_rejects_others() -> None:
    assert same_site("https://blog.example.com/post", "example.com")
    assert not same_site("https://example.org/", "example.com")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HTTPS://Example.com/About/#team", "https://example.com/About"),
        ("https://example.com:443/", "https://example.com/"),
        ("https://example.com/p?utm_source=x&b=2&a=1", "https://example.com/p?a=1&b=2"),
        ("https://example.com", "https://example.com/"),
    ],
)
def test_normalize_url(raw: str, expected: str) -> None:
    assert normalize_url(raw) == expected
