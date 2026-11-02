FROM python:3.11-slim

# uv installs exactly what uv.lock says
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv

# Laid out like the repo (/repo/engine) because the engine finds config/llm.yaml and the
# mock-mode fixtures relative to its own location.
WORKDIR /repo/engine
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY config ./config
COPY tests/fixtures/llm ./tests/fixtures/llm
RUN uv sync --frozen --no-dev

# Market data, the evidence store and the holiday cache all live under one folder: mount it.
ENV ENGINE_DATA_DIR=/data \
    PATH="/repo/engine/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
VOLUME /data

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/engine/health', timeout=4)"
CMD ["uvicorn", "engine.main:app", "--host", "0.0.0.0", "--port", "8000"]
