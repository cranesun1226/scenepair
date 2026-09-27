FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /bin/uv
COPY --from=docker:28-cli /usr/local/bin/docker /usr/local/bin/docker
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen
COPY *.py ./
COPY tests/ ./tests/
RUN useradd --create-home app
USER app
CMD ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]
