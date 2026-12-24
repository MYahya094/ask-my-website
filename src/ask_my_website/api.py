"""FastAPI application: the answer API, the demo page and the embeddable widget files."""

from __future__ import annotations

import html
import json
import logging
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator

from . import __version__
from .answer import MAX_HISTORY_TURNS, answer_question
from .config import Settings
from .index import SearchIndex
from .providers import ChatMessage, Provider, ProviderError, pick_provider
from .ratelimit import SlidingWindowRateLimiter

log = logging.getLogger(__name__)
answer_log = logging.getLogger("ask_my_website.answers")

STATIC_DIR = Path(__file__).parent / "static"
MAX_BODY_BYTES = 16 * 1024
_CACHE_HEADERS = {"Cache-Control": "public, max-age=300"}


class Turn(BaseModel):
    """One earlier message in the conversation."""

    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class AskRequest(BaseModel):
    """Body of ``POST /api/ask``."""

    question: str = Field(min_length=1)
    history: list[Turn] = Field(default_factory=list)

    @field_validator("history")
    @classmethod
    def _keep_last_turns(cls, value: list[Turn]) -> list[Turn]:
        return value[-MAX_HISTORY_TURNS:]


class SourceOut(BaseModel):
    """A page link shown under an answer."""

    url: str
    title: str


class AskResponse(BaseModel):
    """Reply of ``POST /api/ask``."""

    answer: str
    sources: list[SourceOut]
    handoff: bool
    handoff_email: str | None
    handoff_phone: str | None


class StatsResponse(BaseModel):
    """Reply of ``GET /api/stats``."""

    pages: int
    chunks: int
    questions_answered: int
    handoffs: int
    handoff_rate: float
    model_calls_skipped: int
    estimated_cost_usd: float


class AppState:
    """Mutable server state shared by all requests."""

    def __init__(
        self,
        settings: Settings,
        provider: Provider | None = None,
        index: SearchIndex | None = None,
    ) -> None:
        self.settings = settings
        self._provider = provider
        self.index = index
        self.limiter = SlidingWindowRateLimiter(settings.rate_limit_per_minute, 60.0)
        self.questions_answered = 0
        self.handoffs = 0
        self.model_calls_skipped = 0
        self.cost_total_usd = 0.0
        self.lock = threading.Lock()

    def load_index_if_missing(self) -> None:
        """Load the saved index from disk when none was given explicitly."""
        if self.index is None and self.settings.index_path.exists():
            self.index = SearchIndex.load(self.settings.index_path)
            log.info("loaded index: %d pages, %d chunks", self.index.pages, len(self.index))

    @property
    def provider(self) -> Provider:
        """Lazily create the LLM provider from the configured keys."""
        if self._provider is None:
            self._provider = pick_provider(self.settings)
        return self._provider

    def record(self, cost_usd: float, handoff: bool = False, model_called: bool = True) -> None:
        """Count one answered question, whether it was handed over, and its estimated cost.

        Only counts are kept here. Visitor questions stay in the answer log, because
        ``/api/stats`` is public and must not expose what people typed.
        """
        with self.lock:
            self.questions_answered += 1
            self.cost_total_usd += cost_usd
            if handoff:
                self.handoffs += 1
            if not model_called:
                self.model_calls_skipped += 1


def client_ip(request: Request, trusted_proxies: int = 0) -> str:
    """The visitor's address, used as the rate limit key.

    With ``trusted_proxies`` at 0 the X-Forwarded-For header is ignored, because
    any client can send one. With N trusted proxies in front of the server, the
    address is read N entries from the right: each proxy appends the address it
    saw, so that entry was written by your own outermost proxy and the entries
    to its left are whatever the client chose to send.
    """
    direct = request.client.host if request.client else "unknown"
    if trusted_proxies < 1:
        return direct
    forwarded = request.headers.get("x-forwarded-for", "")
    hops = [part.strip() for part in forwarded.split(",") if part.strip()]
    if len(hops) < trusted_proxies:
        return direct
    return hops[-trusted_proxies]


def public_base_url(request: Request, trusted_proxies: int = 0) -> str:
    """The URL visitors reach this server on, honouring X-Forwarded-Proto behind a proxy."""
    base = str(request.base_url).rstrip("/")
    if trusted_proxies < 1:
        return base
    proto = request.headers.get("x-forwarded-proto", "").split(",")[-1].strip()
    if proto in ("http", "https") and not base.startswith(proto + "://"):
        base = proto + "://" + base.split("://", 1)[1]
    return base


def render_widget_js(base_url: str, business_name: str) -> str:
    """The widget script with the API base and business name injected."""
    source = (STATIC_DIR / "widget.js").read_text(encoding="utf-8")
    name_js = json.dumps(business_name, ensure_ascii=False)[1:-1]
    return source.replace("__API_BASE__", base_url).replace("__BUSINESS_NAME__", name_js)


def render_demo_page(base_url: str, settings: Settings) -> str:
    """Small HTML page that embeds the widget and shows the embed snippet."""
    snippet = f'<script src="{base_url}/widget.js" defer></script>'
    name = html.escape(settings.business_name)
    site = html.escape(settings.site_url or "your website")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ask My Website demo for {name}</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; max-width: 720px;
         margin: 48px auto; padding: 0 20px; color: #1f2933; line-height: 1.5; }}
  h1 {{ font-size: 1.6rem; }}
  pre {{ background: #f3f4f6; padding: 14px; border-radius: 8px; overflow-x: auto; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  .muted {{ color: #52606d; }}
</style>
</head>
<body>
<h1>Ask My Website is running for {name}</h1>
<p>This widget answers visitor questions using only the pages found on {site}.
Try it with the round button in the bottom right corner.</p>
<h2>Add it to your website</h2>
<p>Paste this one line before the closing <code>&lt;/body&gt;</code> tag of your pages:</p>
<pre><code>{html.escape(snippet)}</code></pre>
<p class="muted">Stats: <a href="{base_url}/api/stats">{base_url}/api/stats</a>.
Health: <a href="{base_url}/health">{base_url}/health</a>.</p>
{snippet}
</body>
</html>
"""


def create_app(
    settings: Settings | None = None,
    provider: Provider | None = None,
    index: SearchIndex | None = None,
) -> FastAPI:
    """Build the FastAPI application. Tests pass a fake provider and a prebuilt index."""
    settings = settings or Settings()
    state = AppState(settings, provider=provider, index=index)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        state.load_index_if_missing()
        if state.index is None:
            log.warning("no index found at %s; run: ask-my-website crawl", settings.index_path)
        yield

    app = FastAPI(
        title="Ask My Website",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.amw = state

    origins = settings.origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
        max_age=600,
    )

    @app.middleware("http")
    async def limit_body_size(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "Request body too large"}, status_code=413)
        return await call_next(request)

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "index_loaded": state.index is not None,
        }

    @app.get("/api/stats", response_model=StatsResponse)
    def stats() -> StatsResponse:
        return StatsResponse(
            pages=state.index.pages if state.index else 0,
            chunks=len(state.index) if state.index else 0,
            questions_answered=state.questions_answered,
            handoffs=state.handoffs,
            handoff_rate=(
                round(state.handoffs / state.questions_answered, 3)
                if state.questions_answered
                else 0.0
            ),
            model_calls_skipped=state.model_calls_skipped,
            estimated_cost_usd=round(state.cost_total_usd, 6),
        )

    @app.post("/api/ask", response_model=AskResponse)
    def ask(body: AskRequest, request: Request) -> AskResponse:
        question = body.question.strip()
        if not question:
            raise HTTPException(status_code=422, detail="Question is empty")
        if len(question) > settings.max_question_chars:
            raise HTTPException(
                status_code=422,
                detail=f"Question is too long (max {settings.max_question_chars} characters)",
            )
        ip = client_ip(request, settings.trusted_proxies)
        if not state.limiter.allow(ip):
            raise HTTPException(
                status_code=429,
                detail="Too many questions, please wait a minute",
                headers={"Retry-After": "60"},
            )
        if state.index is None:
            raise HTTPException(
                status_code=503, detail="The website index is not built yet. Try again later."
            )
        try:
            provider_instance = state.provider
        except ProviderError as exc:
            log.error("provider not configured: %s", exc)
            raise HTTPException(status_code=503, detail="Answering is not configured") from exc

        history: list[ChatMessage] = [{"role": t.role, "content": t.content} for t in body.history]
        started = time.perf_counter()
        try:
            result = answer_question(question, history, state.index, provider_instance, settings)
        except ProviderError as exc:
            log.error("provider error: %s", exc)
            raise HTTPException(
                status_code=502, detail="The answer service is unavailable right now"
            ) from exc
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        state.record(result.cost_usd, handoff=result.handoff, model_called=result.passages > 0)
        answer_log.info(
            "answer",
            extra={
                "event": "answer",
                "question": question,
                "answer_chars": len(result.text),
                "handoff": result.handoff,
                "sources": len(result.sources),
                "passages": result.passages,
                "model": result.model,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "cost_usd": result.cost_usd,
                "ms": elapsed_ms,
                "client": ip,
            },
        )
        return AskResponse(
            answer=result.text,
            sources=[SourceOut(url=s.url, title=s.title) for s in result.sources],
            handoff=result.handoff,
            handoff_email=settings.handoff_email if result.handoff else None,
            handoff_phone=settings.handoff_phone if result.handoff else None,
        )

    @app.get("/widget.js")
    def widget_js(request: Request) -> Response:
        body = render_widget_js(
            public_base_url(request, settings.trusted_proxies), settings.business_name
        )
        return Response(
            content=body,
            media_type="application/javascript; charset=utf-8",
            headers=_CACHE_HEADERS,
        )

    @app.get("/widget.css")
    def widget_css() -> Response:
        body = (STATIC_DIR / "widget.css").read_text(encoding="utf-8")
        return Response(content=body, media_type="text/css; charset=utf-8", headers=_CACHE_HEADERS)

    @app.get("/", response_class=HTMLResponse)
    def demo(request: Request) -> HTMLResponse:
        return HTMLResponse(
            render_demo_page(public_base_url(request, settings.trusted_proxies), settings)
        )

    return app
