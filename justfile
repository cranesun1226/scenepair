set dotenv-load
set shell := ["bash", "-euo", "pipefail", "-c"]

compose := "docker compose"

default:
    @just --list

setup: doctor env hooks up
    @echo ""
    @echo "Porturun 개발 환경이 준비되었습니다."
    @echo "메인: http://localhost:3000 · 인플루언서: http://localhost:3100 · 광고주: http://localhost:3200"
    @echo "API 상태: http://localhost:${DJANGO_HOST_PORT:-8100}/api/health/"

doctor:
    @command -v docker >/dev/null || { echo "오류: Docker를 설치해 주세요." >&2; exit 1; }
    @docker compose version >/dev/null || { echo "오류: Docker Compose v2가 필요합니다." >&2; exit 1; }
    @docker info >/dev/null 2>&1 || { echo "오류: Docker 데몬을 실행해 주세요." >&2; exit 1; }
    @echo "Docker 개발 환경을 사용할 수 있습니다."

hooks:
    @git config core.hooksPath .githooks
    @echo "git hooks 경로를 .githooks로 설정했습니다. (main 직접 push 차단)"

env:
    @if [[ -f .env ]]; then \
        echo ".env가 이미 존재합니다."; \
    else \
        umask 077; \
        cp .env.example .env; \
        echo ".env를 생성했습니다."; \
    fi

up *services: env
    {{ compose }} up --detach --build --wait --remove-orphans {{ services }}

start *services: env
    {{ compose }} up --detach --wait --remove-orphans {{ services }}

stop *services:
    {{ compose }} stop {{ services }}

restart *services:
    {{ compose }} restart {{ services }}

down:
    {{ compose }} down --remove-orphans

[confirm("PostgreSQL 로컬 데이터를 포함한 Docker 볼륨을 모두 삭제할까요?")]
reset:
    {{ compose }} down --volumes --remove-orphans

status:
    {{ compose }} ps

logs *services:
    {{ compose }} logs --follow --tail=200 {{ services }}

build *services:
    {{ compose }} build {{ services }}

config:
    {{ compose }} config --quiet

manage *args:
    {{ compose }} exec django python manage.py {{ args }}

qa-seed:
    @if [[ ! -s .qa-password ]]; then umask 077; {{ compose }} exec -T django python -c 'import secrets; print(secrets.token_urlsafe(24))' > .qa-password; fi
    @chmod 600 .qa-password
    @QA_ACCOUNT_PASSWORD="$(cat .qa-password)" {{ compose }} exec -T -e QA_ACCOUNT_PASSWORD django python manage.py seed_local_qa

upgrade-local-advertisers: env
    scripts/upgrade-local-advertisers

test-e2e:
    scripts/test-e2e

django-shell:
    {{ compose }} exec django bash

next-shell:
    {{ compose }} exec next bash

db-shell:
    {{ compose }} exec postgres psql -U "${POSTGRES_USER:-porturun}" -d "${POSTGRES_DB:-porturun}"

migrate:
    {{ compose }} exec django python manage.py migrate

test-backend: env
    {{ compose }} up --detach --build --wait --remove-orphans postgres redis
    {{ compose }} --profile tools build django-check
    {{ compose }} --profile tools run --rm --no-deps django-check python manage.py test

check-backend: env
    {{ compose }} up --detach --build --wait --remove-orphans postgres redis
    {{ compose }} --profile tools build django-check
    {{ compose }} --profile tools run --rm --no-deps django-check python manage.py check
    {{ compose }} --profile tools run --rm --no-deps django-check python manage.py makemigrations --check --dry-run
    {{ compose }} --profile tools run --rm --no-deps django-check ruff check .
    {{ compose }} --profile tools run --rm --no-deps django-check ruff format --check .

check-frontend: env
    {{ compose }} --profile tools build next-check
    {{ compose }} --profile tools run --rm --no-deps next-check pnpm lint
    {{ compose }} --profile tools run --rm --no-deps next-check pnpm format:check
    {{ compose }} --profile tools run --rm --no-deps next-check pnpm typecheck
    {{ compose }} --profile tools run --rm --no-deps next-check pnpm test:unit
    {{ compose }} --profile tools run --rm --no-deps next-check pnpm build

format-backend: env
    {{ compose }} --profile tools build django-check
    {{ compose }} --profile tools run --rm --no-deps --user "$(id -u):$(id -g)" --volume "$(pwd)/ptr_django:/workspace" --workdir /workspace django-check ruff format --no-cache .

format-frontend: env
    {{ compose }} --profile tools build next-check
    {{ compose }} --profile tools run --rm --no-deps --user "$(id -u):$(id -g)" --volume "$(pwd)/ptr_nextjs:/workspace" --workdir /workspace next-check /app/node_modules/.bin/prettier --write .

setup-automation: env
    python3 ptr_django/automation/collector/cli.py setup

# 기존 명령 이름은 로컬 스크립트 호환을 위해 유지한다.
setup-manage: setup-automation

# --dry-run도 YouTube API를 호출한다. 옵션을 생략하면 설정한 시트에 기록한다.
[positional-arguments]
advertiser *args:
    python3 ptr_django/automation/collector/cli.py advertiser "$@"

check-automation:
    {{ compose }} --profile tools build advertiser-check
    {{ compose }} --profile tools run --rm --no-deps advertiser-check

check-manage: check-automation

check-operations:
    python3 scripts/test-production-routing.py
    {{ compose }} --profile tools build operations-check
    {{ compose }} --profile tools run --rm --no-deps operations-check

check-legal:
    python3 scripts/sync-legal-content --check

check-ppl-policy:
    python3 scripts/sync-ppl-policy --check

check: check-legal check-ppl-policy config check-backend test-backend check-frontend check-automation check-operations
