FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /uvx /bin/
WORKDIR /app
COPY automation/collector/pyproject.toml automation/collector/uv.lock ./automation/collector/
RUN useradd --create-home app && mkdir /state && chown app:app /app /state

FROM base AS sources
COPY automation/__init__.py automation/ppl_policy.py automation/ppl_samples.json ./automation/
COPY automation/collector/*.py automation/collector/research_terms.json automation/collector/channels.txt.example ./automation/collector/

FROM sources AS test
RUN uv sync --frozen --project automation/collector
COPY automation/collector/tests/ ./automation/collector/tests/
USER app
CMD ["python", "-m", "pytest", "automation/collector/tests", "-q", "-p", "no:cacheprovider"]

FROM sources AS runtime
RUN uv sync --frozen --no-dev --project automation/collector
USER app
ENTRYPOINT ["python", "-m", "automation.collector.main"]
CMD ["--help"]

FROM runtime AS browser
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright RESEARCH_BROWSER=true
RUN playwright install --with-deps chromium && chmod -R a+rX /opt/playwright
USER app
