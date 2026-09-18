# PostHog 설계

제품 분석·세션 리플레이·피처플래그를 PostHog Cloud 하나로 운영한다.
이벤트 명세는 [posthog-taxonomy.md](posthog-taxonomy.md)가 단일 기준이다.

## 구성 요소

- 프론트: `posthog-js` (브라우저 수집·리플레이·플래그 평가)
- 백엔드: `posthog` Python SDK 7.x (서버 이벤트·식별 컨텍스트)
- 수집 경로: Next.js rewrites 리버스 프록시(`/phx-relay/*` → PostHog Cloud).
  광고 차단 회피와 자사 도메인 단일화를 위해서다. 경로는 의도적으로
  `analytics` 같은 일반명을 피했다.
- `@posthog/next` 패키지는 프리릴리스라 쓰지 않는다. 표준 `posthog-js` +
  Django 컨텍스트 미들웨어 조합이 운영 기준이다.

## 식별 모델

- 익명: `posthog-js` 기본값(`$device_id`, 서브도메인 공유 쿠키).
  `cross_subdomain_cookie` 기본값(true)으로 main·인플루언서·광고주
  서브도메인이 같은 익명 ID를 쓴다. 로컬(localhost 포트)에서는 공유가
  안 되며, 로그인 식별 시점에 병합되므로 분석에 지장은 없다.
- 로그인 식별: 백엔드가 내려주는 불투명 `analytics_id`로
  `posthog.identify()`를 호출한다. `analytics_id`는
  `HMAC(POSTHOG_ID_SALT, "user:{pk}")` 앞 32자리이며, 순차 PK를
  클라이언트와 PostHog에 노출하지 않기 위한 것이다. 솔트 교체 시
  동일 유저가 새 person으로 잡히므로 교체는 person 병합 계획과 함께 한다.
- 서버 이벤트는 같은 `analytics_id`를 `distinct_id`로 찍는다.
  브라우저는 `tracing_headers`로 `X-POSTHOG-DISTINCT-ID`·
  `X-POSTHOG-SESSION-ID`를 같은-origin `/api` 호출에 붙이고,
  Django 컨텍스트 미들웨어가 읽어 세션을 이어 붙인다.
- 역할: 한 사람이 인플루언서·광고주 양쪽을 쓸 수 있다. person의
  `role`은 마지막 활성 역할로 덮어쓰고, 이벤트에는 항상 `surface`·
  `role`을 싣는다(슈퍼 속성 + 서버 기본 속성).
- 로그아웃: 클라이언트가 `posthog.reset()`으로 식별을 끊는다.
  식별 여부는 `sessionStorage` 표식으로 넘나들며, 새로고침 뒤에도
  "식별됐었는데 지금 익명" 전이를 감지한다.
- 탈퇴: 클라이언트 리셋 + 서버 이벤트 중단이 자동이다. PostHog person
  삭제 API 연동(개인 API 키 필요)은 후속 과제로 남긴다.

## 동의 (옵트인)

- `opt_out_capturing_by_default: true`로 시작한다. 배너에서 허용하기
  전까지 브라우저 수집·리플레이는 동작하지 않는다.
- 허용/거부 선택은 `posthog-js` 자체 저장 + 자사 쿠키
  `porturun_analytics_consent=granted|denied`에 함께 기록한다.
  자사 쿠키는 Django가 서버 이벤트를 걸러내는 용도다(서브도메인별 분리).
- 서버는 동의 쿠키가 `granted`일 때만 캡처한다. 미들웨어 요청 필터와
  캡처 래퍼가 이중으로 검사한다.
- 동의 선택은 서브도메인(진입점)마다 별도다. 자사 쿠키가 호스트 전용이고
  `posthog-js` 저장소도 오리진별로 분리되기 때문이다.
- 선택 변경은 개인정보 페이지의 수집 설정에서 다시 할 수 있다.

## 프라이버시 기본값

- 별도 PII 토글은 없고 아래를 명시 설정한다.
  - `capture_exceptions: false`: 에러는 Sentry 전담. PostHog 에러
    추적과는 중복 수집하지 않는다.
  - `person_profiles: 'identified_only'`: 익명 person 대량 생성을 막는다.
  - `before_send`: 모든 이벤트의 `$current_url`·`$referrer`·요소 `href`
    쿼리를 `?[REDACTED]`로 치환한다. OAuth `code`가 URL에 남지 않는다.
    토큰 형태 프래그먼트(`#access_token=...`)도 치환하고 일반 앵커는 유지한다.
    UTM은 캡처 시점에 별도 속성(`$utm_*`)으로 파싱되므로 유지된다.
  - 리플레이: 입력 마스킹 유지(기본값, 명시), 네트워크 요청 본문·
    응답 본문은 콜백에서 버리고 URL(쿼리 제거)과 상태만 남긴다.
    본문 캡처는 프로젝트 설정에서도 켜지 않는다.
  - `ph-no-capture` 클래스: 협업룸 메시지 목록, 연락처·정산 표시 등
    민감 서브트리에 지정한다. 해당 요소는 리플레이와 오토캡처에서 제외된다.
- Django 미들웨어 태그에서 `email`을 제거하고, `$current_url` 쿼리를
  제거한다. `$ip`는 지역 분석용으로 유지한다.
- 이벤트 속성에는 자유 텍스트(이름·제목·메시지·메모)를 싣지 않는다.
  ID·상태·분류·금액(숫자)까지만 허용한다. 택소노미 문서에 EVENT별로 명시한다.

## 플래그·실험

- v1은 인프라까지만: 프록시 경유 `decide` 호출, Django
  `evaluate_flags` 헬퍼. 코드에서 소비하는 플래그는 아직 없다.
- SSR 플래그 부트스트랩(깜빡임 제거)은 후속 과제다.
- 실험은 PostHog UI에서 플래그 기반으로 만들면 되며, 별도 코드 없이 동작한다.

## 환경 변수

- `NEXT_PUBLIC_POSTHOG_KEY`: 프로젝트 토큰(공개 가능).
- `NEXT_PUBLIC_POSTHOG_UI_HOST`: 기본 `https://us.posthog.com`.
  EU 리전이면 `https://eu.posthog.com`.
- `POSTHOG_HOST`: 수집 호스트. 기본 `https://us.i.posthog.com`.
  Django 직접 수집과 Next.js 프록시 목적지가 함께 쓴다.
- `POSTHOG_PROJECT_API_KEY`: Django용 토큰(서버 전용).
- `POSTHOG_ID_SALT`: `analytics_id` HMAC 솔트. 비어 있으면
  `DJANGO_SECRET_KEY`로 대체된다.
- `SENTRY_*`와 달리 DSN 개념이 없고, 키가 비어 있으면 SDK를
  초기화하지 않는다(프론트·백엔드 동일).

## 운영 검증

1. 스테이징/운영에서 배너 허용 → Live events에 `$pageview` 유입 확인.
2. 카카오 로그인 → person이 `analytics_id`로 식별되고,
   `auth_logged_in` 서버 이벤트가 같은 person에 붙는지 확인.
3. 리플레이 1건을 재생해 입력 마스킹·URL 쿼리 제거·차단 구간 확인.
4. 거부 선택 → 이후 이벤트·서버 캡처가 멈추는지 확인.
5. 쿼터: Cloud 무료 100만 events/월. 초과 조짐이면 샘플율·리플레이
   비율을 프로젝트 설정에서 낮춘다(코드 변경 불필요).

## 후속 과제 (v1 범위 밖)

- `@posthog/next` 안정화 후 전환 검토
- SSR 플래그 부트스트랩, `posthog-node` 도입 여부
- 그룹 분석(광고주 조직 단위)
- 탈퇴 시 person 삭제 API 연동
- 워커(youtube/matching) 서버 이벤트
- 서베이·웹 실험·툴바
