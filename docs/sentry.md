# Sentry 에러 추적

Django와 Next.js 양쪽에 Sentry를 연동했다. DSN이 비어 있으면 조용히 비활성화되므로,
DSN을 넣기 전에도 빌드·배포·테스트가 그대로 통과한다.

## Sentry 프로젝트 준비

Sentry 조직에 프로젝트 2개를 만든다.

- `porturun-django` (플랫폼: Django)
- `porturun-next` (플랫폼: Next.js)

각 프로젝트의 DSN을 운영 환경 파일(`/etc/porturun/production.env`)에 넣는다.
키는 [production.env.example](../deploy/production.env.example)를 참조한다.

- `SENTRY_DSN`: Django용 DSN. `NEXT_PUBLIC_SENTRY_DSN`: 브라우저 번들용 DSN.
- `SENTRY_ENVIRONMENT` / `NEXT_PUBLIC_SENTRY_ENVIRONMENT`: 비어 있으면 운영 `production`,
  개발 `development`이 자동 적용된다.
- `SENTRY_TRACES_SAMPLE_RATE` / `NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE`: 비어 있으면
  운영 0.2(Django)·0.1(Next.js), 개발 1.0이 적용된다. 트래픽이 늘면 낮춘다.
- 릴리스(`SENTRY_RELEASE` / `NEXT_PUBLIC_SENTRY_RELEASE`)는 배포 SHA로 자동 주입된다.
  릴리스별로 이슈 발생 추이를 볼 수 있다.

## 소스맵 업로드 (Next.js)

`SENTRY_ORG`·`SENTRY_PROJECT`·`SENTRY_AUTH_TOKEN` 세 값이 모두 있을 때만 빌드 시
소스맵을 업로드한다. 없으면 업로드만 건너뛰고 빌드는 통과한다.

- 토큰은 해당 프로젝트에만 권한을 준 것을 사용한다.
- 토큰은 빌더 스테이지에서만 쓰이고 최종 `runner` 이미지에는 남지 않는다.

## 검증 방법

배포 후 DSN을 넣고 다음 순서로 확인한다.

1. Django: 운영 컨테이너에서 `python manage.py shell`을 열어
   `import sentry_sdk; sentry_sdk.capture_message("sentry-smoke")`를 실행하고
   Sentry Issues에 뜨는지 확인한 뒤 해당 이슈를 삭제한다.
2. Next.js: 개발 서버에서 일부러 에러를 던지는 임시 페이지를 띄우거나,
   에러 바운더리(`src/app/error.tsx`)가 있는 경로에서 예외를 유발해
   Issues와 Traces에 쌓이는지 확인한다. 검증용 페이지는 커밋하지 않는다.
3. 릴리스 태그(배포 SHA)와 환경(`production`)이 이벤트에 붙는지 확인한다.

## 알림과 쿼터 권장값

- Issue Alert를 만들어 새 이슈·급증 이슈를 Slack(또는 메일)으로 받는다.
  담당자 지정과 해결 흐름은 Sentry 안에서 관리한다.
- 무료 플랜 기준 에러 5,000건/월. 스팸성 에러(404, 봇 스캔 등)는
  `beforeSend`에서 버리도록 규칙을 추가하는 것을 검토한다.
- 트레이싱 쿼터는 샘플율로 조절한다. 초기값(운영 0.2/0.1)에서 시작해
  사용량을 보고 내린다.

## 개인정보 처리

- `send_default_pii=False`로 IP 등 기본 개인정보 수집을 끈다.
- 전송 직전(`before_send` / `beforeSend`, 트랜잭션 포함)에 URL 쿼리 전체와
  토큰 형태 프래그먼트(`#access_token=...`, 일반 앵커는 유지),
  `Cookie`·`Authorization`·`X-CSRFToken` 계열 헤더, 쿠키 값,
  예외·브레드크럼 안의 `code`·`state`·`token` 계열 파라미터 값,
  트랜잭션명·스팬 URL의 쿼리를 `[REDACTED]`로 바꾼다.
- 관련 로직은 `ptr_django/config/sentry.py`와 `ptr_nextjs/src/lib/sentry.ts`에 있고,
  회귀 테스트가 `config/test_sentry.py`·`tests/sentry-scrub.test.mjs`에 있다.

## PostHog와 역할 분담

제품 분석·리플레이는 [PostHog 설계](posthog.md) 전담이다. 에러 추적은
Sentry가 맡고 PostHog 예외 캡처(`capture_exceptions`)는 끈다.
