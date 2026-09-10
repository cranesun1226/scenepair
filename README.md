# Porturun · 포투런

1인 창업자와 작은 팀의 제품을 필요한 사용자와 연결하는 Growth Experiment MVP입니다. 운영자가 제품을 검토·선정하고, 두 질문을 바탕으로 제품을 추천하며 방문과 제품 이동을 측정합니다.

광고주 계정은 카카오 로그인 한 가지 수단을 사용합니다. 현재 버전은 AI 분석, 광고 자동 집행, 결제, 메일 발송을 포함하지 않습니다.

## 로컬 개발 환경

Docker Desktop(또는 Docker Engine + Compose v2)과 [just](https://github.com/casey/just)가 필요합니다. 처음에는 다음 한 명령으로 환경 파일 생성, 이미지 빌드, 데이터베이스 마이그레이션, 전체 서비스 기동을 처리합니다.

```bash
just setup
```

- 서비스: [localhost:3100](http://localhost:3100)
- 제품 찾기: [localhost:3100/find](http://localhost:3100/find)
- 관리자: [localhost:3100/admin/](http://localhost:3100/admin/)
- API 상태: [localhost:8100/api/health/](http://localhost:8100/api/health/)

관리자 계정과 화면 확인용 예시 데이터는 필요할 때 생성합니다.

```bash
just manage createsuperuser
just seed
```

자주 쓰는 개발 명령은 다음과 같습니다. 전체 목록은 `just` 또는 `just --list`로 확인할 수 있습니다.

| 명령 | 용도 |
| --- | --- |
| `just up` | 이미지를 빌드하고 전체 서비스를 실행 |
| `just start` | 기존 이미지로 빠르게 실행 |
| `just stop` | 컨테이너를 보존한 채 중지 |
| `just down` | 컨테이너와 네트워크를 정리하고 DB 데이터는 보존 |
| `just restart django` | 지정 서비스만 다시 시작 |
| `just status` | 상태와 포트 확인 |
| `just logs django` | 지정 서비스 로그 추적 |
| `just django-shell` | Django 컨테이너 셸 접속 |
| `just next-shell` | Next.js 컨테이너 셸 접속 |
| `just db-shell` | PostgreSQL 콘솔 접속 |
| `just manage <명령>` | Django 관리 명령 실행 |
| `just check` | 백엔드 테스트·정적 검사와 프론트엔드 타입·빌드 검사 |

`just up django next`처럼 서비스 이름을 뒤에 붙이면 일부 서비스만 대상으로 삼을 수 있습니다. 다만 의존 서비스는 Compose가 함께 준비합니다.

PostgreSQL 데이터와 Next.js 개발 캐시는 이름 있는 Docker 볼륨에 유지됩니다. `just reset`은 로컬 데이터까지 삭제하므로 실행 전에 확인을 요구합니다.

## 운영 흐름

1. 랜딩에서 제품 URL을 입력하고 카카오로 로그인합니다.
2. 표시 이름과 필수 동의를 확인한 뒤 제품을 제출합니다.
3. 관리자가 제품 정보와 타깃·니즈를 입력하고 Growth Grant 선정 여부를 정합니다.
4. 성장 실험의 가설, 예산, 매체, 기간을 입력하고 시작합니다.
5. `/find?campaign=<식별자>`를 광고 랜딩 URL로 사용합니다.
6. 방문, 질문 완료, 추천, 제품 이동과 수동 전환을 확인합니다.

광고 집행과 중지는 광고 매체에서 직접 처리해야 합니다. 계정 기능 전환 전에 발급된 비공개 접수 링크는 `LEGACY_RECEIPT_SUNSET_AT`까지 조회할 수 있으며, 계정 귀속은 운영자 확인 후 승인합니다.

## 개발 및 검증

```bash
just check
just test-backend
just check-backend
just check-frontend
```

Docker를 거치지 않고 개별 앱을 직접 실행해야 할 때는 기존 `uv`와 `pnpm` 명령도 사용할 수 있지만, 팀 공통 검증 기준은 `just check`입니다.

## 운영 설정

운영 환경에서는 `PUBLIC_SITE_URL`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DJANGO_SECRET_KEY`, PostgreSQL 자격 증명을 설정하고 HTTPS를 사용합니다. 공개 트래픽에는 진입 프록시의 요청 제한이 필요합니다.

카카오 테스트 앱에서 다음 값을 확정한 뒤에만 `ADVERTISER_KAKAO_ENABLED=True`로 전환합니다.

- `KAKAO_APP_ID`, `KAKAO_REST_API_KEY`, `KAKAO_CLIENT_SECRET`
- API 호출용 `KAKAO_ADMIN_KEY`와 unlink 웹훅 검증용 `KAKAO_WEBHOOK_ADMIN_KEY`
- `${PUBLIC_SITE_URL}/api/auth/kakao/callback/` 리다이렉트 URI와 `/api/webhooks/kakao/unlink/` 웹훅
- 출시일 기준 고정된 `LEGACY_RECEIPT_SUNSET_AT`, 충분히 긴 `IDENTITY_HMAC_KEY`
- 실제 약관·처리방침의 사업자 정보와 운영 문의 경로

기능 플래그가 `False`이면 기존 비회원 접수 UI/API가 유지됩니다. 계정 기능 전환 시에는 Django·worker·Next.js 배포를 끝낸 후 짧게 신규 접수를 닫고 플래그를 켜야 합니다. 실제 카카오 키는 저장소에 커밋하지 않습니다.

익명 방문 데이터는 90일 보관 기준입니다.

```bash
just manage purge_visits
just manage purge_visits --execute
```

## 구성

```text
ptr_nextjs/    Next.js 16 · TypeScript · Tailwind CSS
ptr_django/    Django 5.2 · DRF · PostgreSQL
docs/design/   디자인 기준과 화면 자료
```

브랜드 기준과 재생성 방법은 [브랜드 에셋 문서](docs/design/logo/ASSETS.md)를 참고하세요.
