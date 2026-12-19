"""Command line interface: crawl, serve and ask."""

from __future__ import annotations

import logging
from typing import Annotated

import typer

from . import __version__
from .config import Settings, load_settings
from .logging_setup import configure_logging

app = typer.Typer(
    help="Ask My Website: a chat widget that answers only from your own website.",
    no_args_is_help=True,
    add_completion=False,
)

log = logging.getLogger(__name__)


def _require_site(settings: Settings) -> None:
    if not settings.site_url:
        typer.echo("SITE_URL is not set. Add it to .env or the environment.", err=True)
        raise typer.Exit(code=2)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"ask-my-website {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version"),
    ] = False,
) -> None:
    """Ask My Website command line."""


@app.command()
def crawl(
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Log every page")] = False,
) -> None:
    """Crawl SITE_URL and build the local search index."""
    from .pipeline import build_site_index

    configure_logging(logging.INFO if verbose else logging.WARNING)
    settings = load_settings()
    _require_site(settings)
    typer.echo(f"Crawling {settings.site_url} (up to {settings.max_pages} pages)...")
    result = build_site_index(settings)
    typer.echo(f"Indexed {result.pages} pages into {result.chunks} chunks.")
    typer.echo(f"Saved to {settings.index_path}")


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on")] = 8000,
    crawl_if_missing: Annotated[
        bool, typer.Option("--crawl-if-missing", help="Build the index first if none exists")
    ] = False,
    log_level: Annotated[str, typer.Option(help="debug, info or warning")] = "info",
) -> None:
    """Run the web server that answers questions and serves the widget."""
    import uvicorn

    from .api import create_app

    configure_logging(getattr(logging, log_level.upper(), logging.INFO))
    settings = load_settings()
    if crawl_if_missing and not settings.index_path.exists():
        from .pipeline import build_site_index

        _require_site(settings)
        typer.echo(f"No index found. Crawling {settings.site_url} first...")
        result = build_site_index(settings)
        typer.echo(f"Indexed {result.pages} pages into {result.chunks} chunks.")
    typer.echo(f"Serving on http://{host}:{port}  (demo page and widget at /)")
    uvicorn.run(create_app(settings), host=host, port=port, log_config=None)


@app.command()
def ask(question: Annotated[str, typer.Argument(help="The question to answer")]) -> None:
    """Answer one question from the terminal using the saved index."""
    from .answer import answer_question
    from .index import SearchIndex
    from .providers import ProviderError, pick_provider

    configure_logging(logging.WARNING)
    settings = load_settings()
    if not settings.index_path.exists():
        typer.echo(f"No index at {settings.index_path}. Run: ask-my-website crawl", err=True)
        raise typer.Exit(code=2)
    index = SearchIndex.load(settings.index_path)
    try:
        provider = pick_provider(settings)
        result = answer_question(question, [], index, provider, settings)
    except ProviderError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(result.text)
    if result.sources:
        typer.echo("\nSources:")
        for source in result.sources:
            typer.echo(f"  - {source.title}: {source.url}")
    if result.handoff and settings.has_handoff:
        contact = " or ".join(c for c in (settings.handoff_email, settings.handoff_phone) if c)
        typer.echo(f"\nHandover suggested: {contact}")
    typer.echo(
        f"\n[{result.model}] {result.input_tokens} in / {result.output_tokens} out, "
        f"about ${result.cost_usd:.5f}"
    )


def main() -> None:
    """Console script entry point."""
    app()


if __name__ == "__main__":
    main()
