# Porturun · 포투런

1인 창업자와 작은 팀의 제품을 필요한 사용자와 연결하는 Growth Experiment MVP입니다. 운영자가 제품을 검토·선정하고, 두 질문을 바탕으로 제품을 추천하며 방문과 제품 이동을 측정합니다.

현재 버전은 AI 분석, 광고 자동 집행, 결제, 메일 발송을 포함하지 않습니다.

## 실행

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec django python manage.py createsuperuser
```

- 서비스: [localhost:3100](http://localhost:3100)
- 제품 찾기: [localhost:3100/find](http://localhost:3100/find)
- 관리자: [localhost:3100/admin/](http://localhost:3100/admin/)
- API 상태: [localhost:8100/api/health/](http://localhost:8100/api/health/)

PostgreSQL 데이터는 `porturun_pgdata` 볼륨에 유지됩니다. 데이터 보존이 필요하면 `docker compose down -v`를 사용하지 마세요.

## 운영 흐름

1. 랜딩에서 제품 URL을 제출합니다.
2. 관리자가 제품 정보와 타깃·니즈를 입력하고 Growth Grant 선정 여부를 정합니다.
3. 성장 실험의 가설, 예산, 매체, 기간을 입력하고 시작합니다.
4. `/find?campaign=<식별자>`를 광고 랜딩 URL로 사용합니다.
5. 방문, 질문 완료, 추천, 제품 이동과 수동 전환을 확인합니다.

광고 집행과 중지는 광고 매체에서 직접 처리해야 합니다. 비공개 접수 링크는 계정 없이 상태를 확인하는 수단이므로 제출자가 보관해야 합니다.

## 개발 및 검증

```bash
docker compose exec django python manage.py test
docker compose exec django python manage.py makemigrations --check --dry-run

cd ptr_nextjs
pnpm typecheck
pnpm build
```

화면 확인용 예시 제품은 `docker compose exec django python manage.py seed_demo`로 생성합니다.

## 운영 설정

운영 환경에서는 `PUBLIC_SITE_URL`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DJANGO_SECRET_KEY`, PostgreSQL 자격 증명을 설정하고 HTTPS를 사용합니다. 공개 트래픽에는 진입 프록시의 요청 제한이 필요합니다.

익명 방문 데이터는 90일 보관 기준입니다.

```bash
docker compose exec django python manage.py purge_visits
docker compose exec django python manage.py purge_visits --execute
```

## 구성

```text
ptr_nextjs/    Next.js 16 · TypeScript · Tailwind CSS
ptr_django/    Django 5.2 · DRF · PostgreSQL
docs/design/   디자인 기준과 화면 자료
```

브랜드 기준과 재생성 방법은 [브랜드 에셋 문서](docs/design/logo/ASSETS.md)를 참고하세요.
