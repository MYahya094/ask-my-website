"""Polite same-site crawler built on httpx.

Only pages on the same registrable domain as the start URL are fetched. robots.txt is
respected, non HTML responses are skipped, and pages are deduplicated by their canonical URL.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from urllib import robotparser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from . import USER_AGENT

log = logging.getLogger(__name__)

ROBOTS_AGENT = "AskMyWebsite"

_SKIP_EXTENSIONS = {
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".bmp", ".avif",
    ".zip", ".gz", ".tar", ".rar", ".7z", ".mp4", ".mp3", ".wav", ".mov", ".avi",
    ".css", ".js", ".mjs", ".map", ".xml", ".json", ".rss", ".atom", ".txt",
    ".woff", ".woff2", ".ttf", ".eot", ".otf",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv",
}
_SKIP_SCHEMES = ("mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:")
_TWO_LEVEL_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "ltd.uk", "plc.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.nz", "org.nz", "net.nz", "co.za", "org.za",
    "com.br", "com.mx", "com.ar", "com.co", "com.pe",
    "co.jp", "co.kr", "co.in", "com.sg", "com.hk", "com.tr", "com.pk", "com.my",
    "com.ng", "co.ke", "com.eg", "com.sa", "com.ae", "co.il",
}


@dataclass(slots=True)
class CrawledPage:
    """One fetched HTML page."""

    url: str
    html: str


def registrable_domain(host: str) -> str:
    """Return the registrable domain of a host, e.g. ``shop.example.co.uk`` to ``example.co.uk``."""
    host = host.lower().rstrip(".")
    if host.replace(".", "").isdigit() or ":" in host:
        return host
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if ".".join(parts[-2:]) in _TWO_LEVEL_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def normalize_url(url: str) -> str:
    """Canonical form of a URL: lower case host, no fragment, no tracking params."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = parts.hostname or ""
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    query_pairs = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "mc_"))
    ]
    query = urlencode(sorted(query_pairs))
    return urlunsplit((scheme, host, path, query, ""))


def same_site(url: str, root_domain: str) -> bool:
    """True when the URL belongs to the same registrable domain."""
    host = urlsplit(url).hostname or ""
    return bool(host) and registrable_domain(host) == root_domain


def is_html_response(response: httpx.Response) -> bool:
    """True when the content type says the body is HTML."""
    ctype = response.headers.get("content-type", "").lower()
    return "text/html" in ctype or "application/xhtml" in ctype


def looks_like_page(url: str) -> bool:
    """Cheap pre-fetch filter for links that are clearly not HTML pages."""
    lowered = url.lower()
    if lowered.startswith(_SKIP_SCHEMES):
        return False
    path = urlsplit(lowered).path
    dot = path.rfind(".")
    if dot != -1 and "/" not in path[dot:]:
        return path[dot:] not in _SKIP_EXTENSIONS
    return True


def extract_links(html: str, base_url: str) -> list[str]:
    """All absolute http(s) links found in ``<a href>`` tags."""
    soup = BeautifulSoup(html, "lxml")
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith("#") or href.lower().startswith(_SKIP_SCHEMES):
            continue
        absolute = urljoin(base_url, href)
        if absolute.startswith(("http://", "https://")):
            links.append(absolute)
    return links


def canonical_link(html: str, base_url: str) -> str | None:
    """The ``<link rel="canonical">`` target when the page declares one."""
    soup = BeautifulSoup(html, "lxml")
    tag = soup.find("link", rel=lambda value: value and "canonical" in value)
    if tag is None or not tag.get("href"):
        return None
    return urljoin(base_url, str(tag["href"]).strip())


class Crawler:
    """Breadth first crawler for a single website."""

    def __init__(
        self,
        site_url: str,
        max_pages: int = 200,
        delay_seconds: float = 0.5,
        client: httpx.Client | None = None,
        timeout: float = 15.0,
    ) -> None:
        if not site_url.startswith(("http://", "https://")):
            site_url = "https://" + site_url
        self.site_url = site_url
        self.max_pages = max_pages
        self.delay_seconds = delay_seconds
        self.root_domain = registrable_domain(urlsplit(site_url).hostname or "")
        self._own_client = client is None
        self.client = client or httpx.Client(
            follow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )
        self.robots = self._load_robots()

    def close(self) -> None:
        """Close the HTTP client if this crawler created it."""
        if self._own_client:
            self.client.close()

    def _load_robots(self) -> robotparser.RobotFileParser:
        parser = robotparser.RobotFileParser()
        parts = urlsplit(self.site_url)
        robots_url = urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))
        try:
            response = self.client.get(robots_url)
        except httpx.HTTPError as exc:
            log.warning("robots.txt could not be fetched (%s); allowing all", exc)
            parser.allow_all = True
            return parser
        if response.status_code == 200:
            parser.parse(response.text.splitlines())
            parser.modified()
            delay = parser.crawl_delay(ROBOTS_AGENT)
            if delay is not None:
                self.delay_seconds = max(self.delay_seconds, float(delay))
        elif response.status_code in (401, 403):
            parser.disallow_all = True
        else:
            parser.allow_all = True
        return parser

    def allowed(self, url: str) -> bool:
        """robots.txt verdict for a URL."""
        return self.robots.can_fetch(ROBOTS_AGENT, url)

    def _fetch(self, url: str) -> httpx.Response | None:
        try:
            response = self.client.get(url)
        except httpx.HTTPError as exc:
            log.warning("fetch failed %s: %s", url, exc)
            return None
        if response.status_code != 200:
            log.info("skip %s: status %s", url, response.status_code)
            return None
        if not is_html_response(response):
            log.info("skip %s: not HTML", url)
            return None
        return response

    def crawl(self) -> list[CrawledPage]:
        """Fetch up to ``max_pages`` HTML pages starting at ``site_url``."""
        start = normalize_url(self.site_url)
        queue: deque[str] = deque([start])
        queued: set[str] = {start}
        seen: set[str] = set()
        pages: list[CrawledPage] = []
        first = True

        while queue and len(pages) < self.max_pages:
            url = queue.popleft()
            if url in seen or not self.allowed(url):
                continue
            seen.add(url)
            if not first and self.delay_seconds > 0:
                time.sleep(self.delay_seconds)
            first = False

            response = self._fetch(url)
            if response is None:
                continue
            final_url = normalize_url(str(response.url))
            if not same_site(final_url, self.root_domain):
                continue
            seen.add(final_url)

            html = response.text
            canonical = canonical_link(html, final_url)
            page_key = final_url
            if canonical and same_site(canonical, self.root_domain):
                page_key = normalize_url(canonical)
            if page_key in seen and page_key != final_url and page_key != url:
                continue
            seen.add(page_key)

            pages.append(CrawledPage(url=page_key, html=html))
            log.info("crawled %s (%d/%d)", page_key, len(pages), self.max_pages)

            for link in extract_links(html, final_url):
                if not looks_like_page(link) or not same_site(link, self.root_domain):
                    continue
                candidate = normalize_url(link)
                if candidate not in queued and candidate not in seen:
                    queued.add(candidate)
                    queue.append(candidate)

        return pages


def crawl_site(
    site_url: str,
    max_pages: int = 200,
    delay_seconds: float = 0.5,
    client: httpx.Client | None = None,
) -> list[CrawledPage]:
    """Convenience wrapper: crawl a site and return its HTML pages."""
    crawler = Crawler(site_url, max_pages=max_pages, delay_seconds=delay_seconds, client=client)
    try:
        return crawler.crawl()
    finally:
        crawler.close()
