set dotenv-load
set shell := ["bash", "-euo", "pipefail", "-c"]

compose := "docker compose"

# 사용 가능한 명령을 표시한다.
default:
    @just --list

# 로컬 개발 환경을 처음부터 준비하고 실행한다.
setup: doctor env up
    @echo ""
    @echo "Porturun 개발 환경이 준비되었습니다."
    @echo "웹: http://localhost:${NEXT_HOST_PORT:-3100}"
    @echo "API 상태: http://localhost:${DJANGO_HOST_PORT:-8100}/api/health/"

# 필수 로컬 도구가 설치되어 있고 Docker가 실행 중인지 확인한다.
doctor:
    @command -v docker >/dev/null || { echo "오류: Docker를 설치해 주세요." >&2; exit 1; }
    @docker compose version >/dev/null || { echo "오류: Docker Compose v2가 필요합니다." >&2; exit 1; }
    @docker info >/dev/null 2>&1 || { echo "오류: Docker 데몬을 실행해 주세요." >&2; exit 1; }
    @echo "Docker 개발 환경을 사용할 수 있습니다."

# .env가 없으면 예제 파일로 생성한다.
env:
    @if [[ -f .env ]]; then \
        echo ".env가 이미 존재합니다."; \
    else \
        cp .env.example .env; \
        echo ".env를 생성했습니다. 외부 연동 키가 필요하면 값을 채워 주세요."; \
    fi

# 전체 또는 지정한 서비스를 빌드하고 백그라운드에서 실행한다.
up *services: env
    {{ compose }} up --detach --build --wait {{ services }}

# 기존 이미지로 전체 또는 지정한 서비스를 실행한다.
start *services: env
    {{ compose }} up --detach --wait {{ services }}

# 전체 또는 지정한 서비스를 중지한다(컨테이너는 유지).
stop *services:
    {{ compose }} stop {{ services }}

# 전체 또는 지정한 서비스를 다시 시작한다.
restart *services:
    {{ compose }} restart {{ services }}

# 컨테이너와 네트워크를 내린다(데이터 볼륨은 유지).
down:
    {{ compose }} down --remove-orphans

# 컨테이너, 네트워크, 로컬 데이터 볼륨을 모두 제거한다.
[confirm("PostgreSQL 로컬 데이터를 포함한 Docker 볼륨을 모두 삭제할까요?")]
reset:
    {{ compose }} down --volumes --remove-orphans

# 실행 상태와 포트를 확인한다.
status:
    {{ compose }} ps

# 전체 또는 지정한 서비스 로그를 계속 출력한다.
logs *services:
    {{ compose }} logs --follow --tail=200 {{ services }}

# 이미지를 다시 빌드한다.
build *services:
    {{ compose }} build {{ services }}

# Compose 설정 파일을 검증하고 렌더링한다.
config:
    {{ compose }} config --quiet

# Django 관리 명령을 실행한다. 예: just manage createsuperuser
manage *args:
    {{ compose }} exec django python manage.py {{ args }}

# Django 컨테이너 셸을 연다.
django-shell:
    {{ compose }} exec django bash

# Next.js 컨테이너 셸을 연다.
next-shell:
    {{ compose }} exec next bash

# PostgreSQL 콘솔을 연다.
db-shell:
    {{ compose }} exec postgres psql -U "${POSTGRES_USER:-porturun}" -d "${POSTGRES_DB:-porturun}"

# Django 마이그레이션을 적용한다.
migrate:
    {{ compose }} exec django python manage.py migrate

# 화면 확인용 예시 데이터를 생성한다.
seed:
    {{ compose }} exec django python manage.py seed_demo

# Meta 성과 대시보드용 예시 데이터와 로컬 세션을 생성한다.
seed-meta:
    {{ compose }} exec django python manage.py seed_meta_demo

# AI 광고 소재 화면용 예시 데이터와 로컬 세션을 생성한다.
seed-creative:
    {{ compose }} exec django python manage.py seed_creative_demo

# Seed 준비 전체 상태의 로컬 화면 검증용 데이터를 만든다.
seed-preparation:
    {{ compose }} exec django python manage.py seed_preparation_demo

# Seed worker와 운영 검토 대기를 확인한다.
seed-health:
    {{ compose }} exec django python manage.py seed_preparation_health

# Seed 테스트 참가 결제 worker와 원장 정합성을 확인한다.
billing-health:
    {{ compose }} exec django python manage.py billing_health

# Seed 테스트 참가 화면용 예시 데이터를 만든다.
seed-billing:
    {{ compose }} exec django python manage.py seed_billing_demo

# 결제·참가·연결 회귀 테스트를 격리 PostgreSQL에서 실행한다.
test-billing: env
    {{ compose }} up --detach --build --wait postgres
    {{ compose }} --profile tools build django-check
    {{ compose }} --profile tools run --rm --no-deps django-check python manage.py test billing seed_enrollment seed_preparation.tests

# Django 테스트를 격리된 일회성 컨테이너에서 실행한다.
test-backend: env
    {{ compose }} up --detach --build --wait postgres
    {{ compose }} --profile tools build django-check
    {{ compose }} --profile tools run --rm --no-deps django-check python manage.py test

# Django 시스템, 마이그레이션, Ruff 검사를 실행한다.
check-backend: env
    {{ compose }} up --detach --build --wait postgres
    {{ compose }} --profile tools build django-check
    {{ compose }} --profile tools run --rm --no-deps django-check python manage.py check
    {{ compose }} --profile tools run --rm --no-deps django-check python manage.py makemigrations --check --dry-run
    {{ compose }} --profile tools run --rm --no-deps django-check ruff check .

# Next.js 타입과 프로덕션 빌드를 검사한다.
check-frontend: env
    {{ compose }} --profile tools build next-check
    {{ compose }} --profile tools run --rm --no-deps next-check pnpm typecheck
    {{ compose }} --profile tools run --rm --no-deps next-check pnpm build

# 백엔드와 프론트엔드 전체 검증을 실행한다.
check: config check-backend test-backend check-frontend
