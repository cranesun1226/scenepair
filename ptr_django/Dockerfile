FROM python:3.14-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.10.9 /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./

FROM base AS development

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg poppler-utils && rm -rf /var/lib/apt/lists/*
RUN --mount=type=cache,id=porturun-uv,target=/root/.cache/uv,sharing=locked uv sync --frozen
COPY . .
EXPOSE 8000
CMD ["uvicorn", "config.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--reload"]

FROM base AS production

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg poppler-utils && rm -rf /var/lib/apt/lists/*
RUN --mount=type=cache,id=porturun-uv,target=/root/.cache/uv,sharing=locked uv sync --frozen --no-dev
COPY . .
RUN DEBUG=False DJANGO_SECRET_KEY=build-only-placeholder-key-with-more-than-fifty-characters-0000 \
    ADMIN_MFA_ENCRYPTION_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" \
    PUBLIC_SITE_URL=https://build.invalid INFLUENCER_SITE_URL=https://influencer.build.invalid \
    ADVERTISER_SITE_URL=https://advertiser.build.invalid python manage.py collectstatic --noinput \
    && useradd --create-home app \
    && mkdir -p /state/video-reviews \
    && chown -R app:app /app /state
USER app
EXPOSE 8000
CMD ["gunicorn", "config.asgi:application", "--config", "gunicorn.conf.py", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--timeout", "60", "--graceful-timeout", "45", "--keep-alive", "5", "--max-requests", "2000", "--max-requests-jitter", "200", "--access-logfile", "-", "--access-logformat", "%(m)s %(s)s %(L)s"]
