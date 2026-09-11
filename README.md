# Porturun · 포투런

1인 창업자와 작은 팀의 제품을 필요한 사용자와 연결하는 Growth Experiment MVP입니다. 운영자가 제품을 검토·선정하고, 두 질문을 바탕으로 제품을 추천하며 방문과 제품 이동을 측정합니다.

광고주 계정은 카카오 로그인 한 가지 수단을 사용합니다. AI 광고 소재는 제품 URL 또는 직접 제공한 자료로 초안 3개를 만들고, 사용자가 승인한 소재만 다운로드하거나 Meta에 `PAUSED` 상태로 등록합니다. 결제, 메일 발송, 광고 자동 활성화·예산 변경은 포함하지 않습니다.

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
| `just seed-creative` | AI 광고 소재 화면용 데모 데이터와 로그인 세션 생성 |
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

광고 집행과 중지는 광고 매체에서 직접 처리해야 합니다. 신규 제품 제출은 카카오 광고주 계정으로만 가능합니다.

## 개발 및 검증

```bash
just check
just test-backend
just check-backend
just check-frontend
```

화면 확인용 예시 제품은 `docker compose exec django python manage.py seed_demo`로 생성합니다.
Meta 성과 화면용 연결·캠페인·14일 집계와 8시간 로그인 세션은 DEBUG 환경에서 다음 명령으로 만들 수 있습니다.

```bash
just seed-meta
just seed-creative
```

명령이 출력하는 `sessionid`는 로컬 브라우저 검증에만 사용하고 운영 환경이나 문서에 저장하지 않습니다.

Docker를 거치지 않고 개별 앱을 직접 실행해야 할 때는 기존 `uv`와 `pnpm` 명령도 사용할 수 있지만, 팀 공통 검증 기준은 `just check`입니다.

## Lightsail 배포

운영 서버 사양, 개발·스테이징 분리, HTTPS, 배포 명령과 백업·복원 절차는 [Lightsail 배포 문서](docs/lightsail-deployment.md)를 따릅니다. 운영에서는 개발 Compose 대신 `compose.production.yml`과 `scripts/production`을 사용합니다.

## 운영 설정

운영 환경에서는 `PUBLIC_SITE_URL`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DJANGO_SECRET_KEY`, PostgreSQL 자격 증명을 설정하고 HTTPS를 사용합니다. 공개 트래픽에는 진입 프록시의 요청 제한이 필요합니다.

### 카카오 로그인

포투런은 카카오 REST API 로그인만 사용하며 JavaScript SDK, OpenID Connect, 이메일·닉네임·프로필 같은 추가 동의항목은 사용하지 않습니다. 카카오디벨로퍼스의 테스트 앱에서 먼저 검증하고, 실제 서비스에는 원본 앱 키를 사용합니다.

가입, 카카오 연결 해제, 포투런·카카오 계정 탈퇴, 데이터 정리와 재가입의 제품 정책은 [계정 생명주기 정책](docs/policy/account-lifecycle.md)을 단일 기준으로 사용합니다.

`.env.example`을 복사한 `.env`에서 다음 값을 설정합니다. 키와 시크릿은 서버에만 주입하고 저장소에 커밋하지 않습니다.

| 환경변수 | 값과 출처 |
| --- | --- |
| `KAKAO_APP_ID` | 앱 관리 페이지 상단에 표시되는 숫자 앱 ID |
| `KAKAO_REST_API_KEY` | [앱] > [플랫폼 키] > [REST API 키]의 대표 키 |
| `KAKAO_CLIENT_SECRET` | 같은 REST API 키의 [클라이언트 시크릿]에서 활성화한 코드 |
| `KAKAO_ADMIN_KEY` | [앱] > [플랫폼 키] > [어드민 키]의 대표 키 |
| `KAKAO_IDENTITY_HMAC_KEY` | `openssl rand -hex 32`처럼 별도로 만든 충분히 긴 랜덤값. 운영 사용 후 임의 변경 금지 |

카카오디벨로퍼스 앱은 다음 순서로 설정합니다.

1. [카카오 로그인] > [사용 설정]에서 상태를 `ON`으로 설정합니다.
2. [앱] > [플랫폼 키] > [REST API 키]에서 `${PUBLIC_SITE_URL}/api/auth/kakao/callback/`을 리다이렉트 URI로 등록합니다. 경로 끝의 `/`까지 일치해야 합니다.
3. 같은 REST API 키의 클라이언트 시크릿을 `ON`으로 설정하고 코드를 `KAKAO_CLIENT_SECRET`에 저장합니다.
4. [앱] > [플랫폼 키] > [어드민 키]에서 대표 키의 사용 가능 API에 `카카오 로그인`을 허용합니다. 운영 환경에서는 서버의 고정 송신 IP도 허용 목록에 등록합니다.
5. [앱] > [웹훅] > [연결 해제 웹훅]에 `${PUBLIC_SITE_URL}/api/webhooks/kakao/unlink/`을 `POST` 방식으로 등록합니다. 카카오는 대표 어드민 키를 인증 헤더에 담아 보내므로 별도 웹훅 시크릿은 필요하지 않습니다.
6. [카카오 로그인] > [동의항목]에서 추가 개인정보 항목을 요청하지 않는지 확인합니다. 이 구현은 앱 단위 회원번호만 사용합니다.

환경변수를 바꾼 뒤 `just up django account-worker next`로 컨테이너를 다시 생성합니다. 테스트 앱에서 신규 로그인, 재로그인, 로그인 취소, 연결 해제 웹훅, 회원 탈퇴를 확인한 뒤 공개합니다. 카카오 설정이 완료되지 않은 환경에서는 광고주 로그인과 신규 제품 제출을 사용할 수 없습니다.

출시 전에는 실제 약관·처리방침의 사업자 정보와 운영 문의 경로도 확정합니다.

`.env`에는 `.env.example`의 `# Django`, `# PostgreSQL`, `# Kakao`, `# OpenAI`, `# Meta` 구역에 있는 비밀키와 환경별 외부 앱 식별자만 둡니다. 포트, API 버전, 모델, 이미지 크기, 제한값 같은 그 밖의 비민감 설정은 코드의 검토 가능한 기본값을 사용합니다.

### AI 광고 소재

AI 기능은 기본적으로 꺼져 있습니다. `OPENAI_API_KEY`를 서버와 `creative-worker`에 주입하고 제한된 광고주 검증을 마친 뒤 `AI_CREATIVE_ENABLED=True`로 전환합니다. 생성 작업과 비공개 광고 자산은 Django HTTP 프로세스와 분리된 `creative-worker`, `creative_media` 볼륨에서 처리합니다.

```bash
just start creative-worker
just logs creative-worker
just manage check_creative_providers
just manage check_creative_providers --include-image
```

마지막 명령은 실제 이미지 생성 비용이 발생하므로 배포 키·모델 변경을 확인할 때만 실행합니다. 탈퇴·보존기간 만료 자산은 삭제 큐로 넘기며, AI 기능을 꺼도 삭제 worker 처리는 유지해야 합니다.

Meta 직접 등록은 쓰기 권한용 `META_PUBLISH_LOGIN_CONFIG_ID`가 설정되면 사용할 수 있습니다. 광고 계정과 Facebook Page task를 실제 Meta 테스트 계정에서 확인한 뒤 운영 값을 설정합니다. 등록되는 Campaign, Ad Set, Ad는 모두 `PAUSED`이며 사용자가 Meta 광고 관리자에서 직접 검토·활성화합니다.

### Meta 광고 성과 연결

Meta 성과 연결은 필수 설정값이 모두 채워지면 자동으로 사용할 수 있습니다. 운영 전에 아래 서버 전용 값을 Django와 `meta-worker`에 동일하게 주입합니다. 암호화 키와 앱 비밀값은 `NEXT_PUBLIC_` 환경변수로 노출하지 않습니다.

- `META_APP_ID`, `META_APP_SECRET`, 읽기 권한용 `META_READ_LOGIN_CONFIG_ID`
- Fernet 형식의 `META_TOKEN_ENCRYPTION_KEY`와 충분히 긴 `META_SUBJECT_HMAC_KEY`
- 키 회전 중 이전 키를 읽어야 할 때만 사용하는 `META_TOKEN_ENCRYPTION_KEY_RING`

Graph API 버전은 `ptr_django/config/settings.py`에 고정하며, 지원 종료일과 호환성을 검토한 코드 변경으로만 갱신합니다.

Meta App Dashboard에는 `${PUBLIC_SITE_URL}/api/integrations/meta/callback/`을 로그인 리다이렉트 URI로, `${PUBLIC_SITE_URL}/api/integrations/meta/deauthorize/`와 `${PUBLIC_SITE_URL}/api/integrations/meta/data-deletion/`을 각각 연결 해제·데이터 삭제 callback으로 등록합니다. 실제 앱 설정과 테스트 계정에서 `ads_read`, 계정 통화 `KRW`, 시간대 `Asia/Seoul`, Insights 필드와 pagination을 확인한 뒤 운영 값을 설정합니다.

별도 `meta-worker`가 15초 주기로 연결 검증·메타데이터·일별 성과·삭제 작업을 처리합니다.

```bash
just start meta-worker
just logs meta-worker
just manage rebuild_experiment_visit_daily
```

출시 전에는 외부 광고주 접근 심사와 Marketing API 사용량 등급, token 기한·갱신, callback 실제 서명 재전송, 24시간 이내 삭제, 키 회전·백업 복원 절차를 실제 Meta 앱에서 검증해야 합니다. 롤백 시 신규 연결·성과 UI는 플래그로 닫되 데이터 삭제 callback과 정리 worker는 계속 운영합니다.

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
