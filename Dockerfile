# syntax=docker/dockerfile:1

# ---- Stage 1: build the wheel -------------------------------------------------
FROM python:3.12-slim AS builder

WORKDIR /build
RUN python -m pip install --no-cache-dir --upgrade pip build
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN python -m build --wheel --outdir /build/dist

# ---- Stage 2: runtime ---------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system app && useradd --system --gid app --create-home --home-dir /app app

WORKDIR /app
COPY --from=builder /build/dist/*.whl /tmp/
RUN python -m pip install --no-cache-dir /tmp/*.whl && rm -f /tmp/*.whl

RUN mkdir -p /app/data && chown -R app:app /app
USER app

VOLUME ["/app/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

# Crawls the site on first start if no index exists yet, then serves the widget.
CMD ["ask-my-website", "serve", "--host", "0.0.0.0", "--port", "8000", "--crawl-if-missing"]
