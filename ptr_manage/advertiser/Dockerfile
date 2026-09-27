FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN useradd --create-home app && chown app:app /app

FROM base AS test
RUN uv sync --frozen
COPY *.py ./
COPY tests/ ./tests/
USER app
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS runtime
RUN uv sync --frozen --no-dev
COPY *.py ./
COPY channels.txt.example ./
USER app
ENTRYPOINT ["python", "main.py"]
CMD ["--help"]
