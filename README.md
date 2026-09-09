# Porturun · 포투런

**Just send us your URL. We find your users.**

1인 창업자와 소규모 팀을 위한 제품 발견·사용자 연결 MVP. Founder는 URL만 제출하고, 운영자가 제품을 검토해 Growth Grant에 선정합니다. 두 질문에 맞는 제품을 추천하고 실제 제품 이동과 실험 비용을 측정합니다.

이번 버전에는 **AI 분석이 없습니다**. 제품 카테고리·핵심 가치·타깃·니즈는 운영자가 입력합니다. 광고 집행은 Meta Ads 등에서 수동으로 진행합니다. 광고 API, 결제, 메일 발송, 자동 전환 추적도 포함하지 않습니다.

## 실행

joorunner와 같은 Next.js / Django 분리 디렉터리와 Docker Compose 구성을 사용합니다. 기존 서비스와 포트가 겹치지 않도록 Web **3100**, API **8100**, PostgreSQL **5434**를 사용합니다.

```bash
# 최초 설치 시에만 복사합니다. 이미 .env가 있다면 덮어쓰지 마세요.
cp .env.example .env
docker compose up -d --build
docker compose exec django python manage.py createsuperuser
```

현재 작업 환경에는 `.env`가 구성되어 있습니다. 시크릿은 git에서 제외합니다. 관리자 비밀번호는 위 명령에서 직접 지정합니다. 기본 관리자나 공용 비밀번호는 만들지 않습니다.

- 서비스: [localhost:3100](http://localhost:3100)
- 제품 찾기: [localhost:3100/find](http://localhost:3100/find)
- 운영 관리자: [localhost:3100/admin/](http://localhost:3100/admin/)
- API 상태: [localhost:8100/api/health/](http://localhost:8100/api/health/)

PostgreSQL 데이터는 `porturun_pgdata` 볼륨에 유지됩니다. `docker compose down`으로 중지할 수 있습니다. 데이터 보존이 필요하면 `down -v`를 사용하지 마세요.

로컬에서 Node/Python을 직접 실행하려면:

```bash
docker compose up -d postgres
cd ptr_django
uv sync --frozen
uv run python manage.py migrate
uv run python manage.py runserver 127.0.0.1:8100

# 별도 터미널, 저장소 루트에서
cd ptr_nextjs
pnpm install --frozen-lockfile
pnpm dev
```

Docker의 Django/Next가 이미 실행 중이라면 먼저 `docker compose stop django next`로 같은 포트를 비워주세요. `.env`의 DATABASE_URL이 없으면 단독 개발을 위해 SQLite를 사용합니다. 기본 Compose는 PostgreSQL입니다.

## 첫 Growth Experiment 실행

1. 랜딩에서 제품 URL을 제출합니다. `/s/<비공개 토큰>` 접수 페이지에서 상태를 확인합니다. 계정·이메일 없이 제출하므로 Founder가 이 링크를 저장해야 합니다.
2. 관리자 → **제품 · 제출 및 선정**에서 URL을 확인합니다. 운영자가 사이트를 직접 검토하고 제품명, 핵심 가치, 카테고리, 타깃 역할, 니즈를 입력합니다. 내부 메모는 Founder에게 공개되지 않습니다.
3. 상태를 **Growth Grant 선정**으로 변경합니다. 필요한 정보가 빠져 있으면 선정할 수 없습니다. Founder에게 전달할 내용은 **공개 안내**에 입력합니다.
4. 관리자 → **성장 실험 · 집행 및 측정**에서 제품을 선택하고 가설·성공 기준, 예산, 매체, 시작/종료일을 입력합니다. **진행 중**으로 저장합니다.
5. 생성된 `/find?campaign=<식별자>` 링크를 광고 랜딩 URL로 사용합니다. 해당 실험의 제품만 매칭 대상으로 삼으며, 역할과 니즈가 모두 맞아야 추천됩니다. 맞지 않으면 추천 없음으로 기록합니다.
6. Meta Ads 등에서 실제 광고를 집행합니다. 관리자에 **누적 집행액**과 **실적 기준일**을 입력합니다. 예산 입력 자체로 광고가 집행되거나 자동 중지되지는 않습니다.
7. 캠페인 방문 → 질문 완료 → 제품 추천 → 제품 이동을 확인합니다. 실험 종료 후 상태를 **완료**로 바꾸고 배운 점을 기록합니다. 선택한 실험은 CSV로 내보낼 수 있습니다.

시작 전·일시 중지·완료·기간 만료 실험은 추천과 이동을 중단합니다. 운영자가 제품 선정을 취소해도 즉시 중단합니다. 기존 광고는 **광고 매체에서도 직접 중지**해야 합니다.

저장한 실험의 제품과 캠페인 식별자는 변경하지 못하게 고정했습니다. 다른 제품이나 캠페인을 실험하려면 새 실험을 만들어 과거 성과와 분리합니다.

## 측정 정의

| 지표 | 정의 |
| --- | --- |
| 캠페인 방문 | 유효한 캠페인으로 제품 찾기 화면을 연 익명 질문 세션. 사람 단위 순 방문자가 아님 |
| 질문 완료 | 해당 방문의 역할·니즈 최초 제출. 같은 답변 재시도는 중복 집계하지 않음 |
| 제품 추천 | 역할과 니즈가 모두 맞아 발급된 추천. 유료 캠페인은 해당 제품 1개만 대상 |
| 제품 이동 | 추천 링크의 첫 GET 요청. 같은 추천 링크 반복 요청은 1회만 집계 |
| 이동당 비용 | 누적 집행액 ÷ 캠페인 제품 이동 수. 이동이 없으면 미산출 |
| 일반 추천/이동 | 캠페인 없이 `/find`를 이용한 결과. 유료 광고 비용 계산에서 제외 |
| 수동 전환 | Founder가 확인한 누적 전환 수. 정의·근거·기준일을 함께 입력. 자동으로 검증된 전환이 아님 |

추천·이동 링크는 방문 생성 후 24시간까지 유효합니다. 새로고침이나 다른 조건으로 다시 찾기는 새 질문 세션입니다. 봇/프리페치 요청도 이동으로 기록될 수 있으므로 이 MVP 지표를 결제·정산 근거로 사용하지 않습니다. 광고 플랫폼의 클릭 수와 Porturun의 방문·제품 이동 수는 서로 다른 지표입니다.

외부 제품에는 `utm_source=porturun&utm_medium=referral&utm_campaign=<식별자>`를 붙입니다. 기존 URL의 다른 query 값은 보존합니다. 사용자 답변이나 비공개 접수 토큰은 전달하지 않습니다.

## API

모든 경로는 끝의 `/`를 유지합니다. Next가 같은 origin으로 Django에 프록시하므로 별도 CORS 설정이 필요하지 않습니다. 관리자 인증과 CSRF는 Django가 처리합니다.

| Method / 경로 | 입력 / 결과 |
| --- | --- |
| POST `/api/submissions/` | `{ "url": "https://example.com" }` → 비공개 `receipt_token` |
| GET `/api/submissions/<token>/` | 제출 URL, 상태, 공개 안내. 목록 API 없음 |
| GET `/api/options/` | 역할·니즈 선택지 |
| POST `/api/visits/` | `{ "campaign": "slug 또는 빈 문자열" }` → 익명 방문 `id` |
| POST `/api/matches/` | `{ "visit": "uuid", "role": "founder", "need": "productivity" }` → 추천 결과 |
| GET `/api/go/<추천 id>/` | 이동 기록 후 등록 제품 URL로 302 redirect |
| GET `/api/health/` | 데이터베이스 조회 포함 상태 확인 |

## 개발 및 검증

```bash
docker compose exec django python manage.py test
docker compose exec django python manage.py makemigrations --check --dry-run
cd ptr_nextjs
pnpm typecheck
pnpm build
```

로컬 Python lint: `cd ptr_django && uv run ruff check .`.

화면 확인용 데이터는 자동으로 넣지 않습니다. 필요할 때 `docker compose exec django python manage.py seed_demo`를 실행하면 **Example**로 표시되는 예시 제품 두 개를 생성합니다. 링크는 example.com이며 실제 등록/선정 제품이 아닙니다. 가짜 트래픽과 집행액은 만들지 않습니다. DEBUG=False에서는 명령이 거부됩니다.

## 운영 시 설정

기본 Compose는 localhost 개발용이며 자동으로 외부에 배포하지 않습니다. 배포할 때는 Django Dockerfile의 Gunicorn 명령, Next Dockerfile의 `runner` target을 사용하고 소스 bind mount를 제거합니다. Next 프록시의 `API_ORIGIN`은 빌드 시 확정되며 Docker 빌드 기본값은 `http://django:8000`입니다.

실제 도메인에 맞게 `PUBLIC_SITE_URL`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, 강한 `DJANGO_SECRET_KEY`, PostgreSQL 자격 증명을 설정하고 DEBUG=False로 실행합니다. HTTPS 종료 프록시 뒤에 배치해야 Secure 쿠키로 관리자 로그인이 동작합니다. DB 백업과 관리자 계정 관리는 운영자가 담당합니다.

API의 DRF 제한은 단일 프로세스의 보조 제한입니다. Next 프록시 뒤에서는 발신 IP가 집계되며, 다중 worker 간 카운터가 공유되지 않습니다. 공개 광고를 시작할 서버에서는 신뢰할 수 있는 진입 프록시에 클라이언트별 요청 제한을 설정해야 합니다. 전달된 IP 헤더를 무조건 신뢰하도록 열어두지는 않았습니다.

익명 방문 데이터는 90일 보관 기준입니다. 정리 전 완료 실험 성과를 CSV로 내보내세요. 아래 명령은 기본적으로 대상 수만 표시합니다. `--execute` 실행 시 방문과 연결된 추천이 삭제되어 실시간 집계도 줄어듭니다.

```bash
docker compose exec django python manage.py purge_visits
docker compose exec django python manage.py purge_visits --execute
```

## 추후 AI 분석 연결

`Product`의 `name`, `tagline`, `description`, `category`, `target_roles`, `needs`가 구조화된 제품 프로필입니다. 나중에 분석 작업이 이 필드의 초안을 채우도록 연결할 수 있습니다. 현재 URL 제출은 저장만 하며 원격 사이트 fetch나 AI 호출은 전혀 하지 않습니다. 운영자 선정과 실험 시작은 별도 상태로 남아 있으므로 분석을 붙여도 자동 집행으로 이어지지 않습니다.

## 구성

```text
ptr_nextjs/       Next.js 16 · TypeScript · Tailwind CSS 4 · Pretendard
ptr_django/       Django 5.2 · DRF · PostgreSQL · Django Admin
docker-compose.yml
docs/design/     생성한 디자인 기준 및 화면 검증 기록
```

## 브랜드 에셋

컬러 로고를 공통 헤더·푸터, 파비콘, Apple 홈 화면 아이콘, 웹 매니페스트 및 공유 미리보기에 사용합니다. 에셋 목록과 적용 기준은 [브랜드 에셋 안내](docs/design/logo/ASSETS.md)에 있습니다. 원본에서 다시 만들 때는 `cd ptr_nextjs && pnpm generate:brand`를 실행합니다.

운영 배포의 공유 이미지 URL에는 실제 공개 도메인이 필요합니다. Compose는 `.env`의 `PUBLIC_SITE_URL`을 전달하며, 직접 실행/빌드할 때는 `NEXT_PUBLIC_SITE_URL`을 설정합니다. Docker 직접 빌드 시에도 같은 이름의 build arg를 지정하세요.
