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

운영 설정을 바꾸기 전에 스테이징에서 두 프로젝트가 이벤트와 트랜잭션을
받는지 확인한다.

1. Django 스테이징 컨테이너의 `python manage.py shell`에서
   `import sentry_sdk; sentry_sdk.capture_message("sentry-smoke")`를 보내고
   해당 프로젝트의 Issues에서 확인한 뒤 테스트 이벤트를 정리한다.
2. Next.js 스테이징에서 에러 바운더리가 처리하는 통제된 예외를 발생시켜
   Issues와 Traces에서 확인한다. 임시 테스트 코드는 저장소에 커밋하지 않는다.
3. 두 이벤트의 배포 SHA·환경을 확인하고, 테스트 URL의 쿼리·토큰 및 민감
   헤더가 `[REDACTED]` 처리되는지 확인한다.

## 알림과 쿼터 권장값

- Issue Alert를 만들어 새 이슈·급증 이슈를 Slack(또는 메일)으로 받는다.
  담당자 지정과 해결 흐름은 Sentry 안에서 관리한다.
- 현재 Sentry 프로젝트의 쿼터와 알림 기준을 확인하고, 사용량에 맞춰
  트레이싱 샘플율을 조절한다. 기본 운영값은 Django 0.2, Next.js 0.1이다.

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
