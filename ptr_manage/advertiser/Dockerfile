FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN useradd --create-home app && mkdir /state && chown app:app /app /state

FROM base AS test
RUN uv sync --frozen
COPY *.py ./
COPY tests/ ./tests/
COPY research_terms.json ./
USER app
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS runtime
RUN uv sync --frozen --no-dev
COPY *.py ./
COPY channels.txt.example ./
COPY research_terms.json ./
USER app
ENTRYPOINT ["python", "main.py"]
CMD ["--help"]

# 기업 사이트 렌더링을 사용할 때만 선택한다. 검사 이미지에는 브라우저가 필요 없다.
FROM runtime AS browser
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright RESEARCH_BROWSER=true
RUN playwright install --with-deps chromium && chmod -R a+rX /opt/playwright
USER app
