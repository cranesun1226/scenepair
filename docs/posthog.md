# PostHog 분석·세션 리플레이

제품 분석, 세션 리플레이, 피처 플래그 기반 평가에 PostHog Cloud를 사용한다. 이 문서는 수집 구조와 이벤트 정의의 단일 기준이다. 이벤트 이름·속성·발화점을 바꾸면 이 문서를 먼저 갱신하고 코드와 회귀 검사를 함께 맞춘다.

## 수집 구조

- 브라우저는 `posthog-js`, Django는 `posthog` Python SDK 7.x를 사용한다.
- 브라우저 수집은 Next.js의 `/phx-relay/*` 리버스 프록시를 거친다. `POSTHOG_HOST`는 프런트 빌드 시 리라이트 대상과 Django 수집 주소에 사용한다.
- 로그인한 사용자는 순차 DB 키 대신 `u-`와 HMAC 결과 앞 32자를 합친 `analytics_id`로 식별한다. HMAC 입력은 `user:{pk}`이고 솔트는 `POSTHOG_ID_SALT`, 미설정 시 `DJANGO_SECRET_KEY`다. 솔트를 바꾸면 기존 사용자와 새 ID가 다른 person으로 기록된다.
- 서버 이벤트와 브라우저 식별에 같은 `analytics_id`를 쓴다. 프런트는 같은 도메인의 `/api` 요청에 distinct ID와 세션 ID 헤더를 붙여 Django 이벤트와 세션을 연결한다.
- 익명 브라우저 ID는 서브도메인 쿠키를 공유한다. 로컬의 서로 다른 포트는 쿠키를 공유하지 않으며, 로그인 식별 시점에 익명 활동을 합친다.
- 활성 역할은 person의 `role` 속성에 반영한다. 이벤트에는 `surface`와 `role`을 포함한다. 로그아웃 후에는 `posthog.reset()`으로 익명 상태로 돌아가며, 세션 저장소 표식으로 새로고침 뒤의 로그아웃도 처리한다.
- 탈퇴 시 브라우저 식별을 초기화하고 서버 캡처를 중단한다. PostHog person 삭제 API는 연동되어 있지 않다.

## 수집과 개인정보 기본값

PostHog 키가 설정되면 로그인 여부와 관계없이 브라우저 수집·리플레이와 Django 서버 이벤트를 활성화한다. 별도의 수집 동의 쿠키나 설정 화면은 구현되어 있지 않다.

- 예외 수집은 끈다. 오류 추적은 Sentry가 담당한다.
- person profile은 식별된 사용자에 대해서만 만든다.
- 이벤트의 현재 URL, referrer, 요소 링크에서 쿼리를 `[REDACTED]`로 바꾼다. 토큰 형태의 URL fragment도 정리하고 일반 앵커는 유지한다. UTM은 쿼리 제거 전에 별도 속성으로 파싱된 값만 남는다.
- 리플레이는 입력값을 마스킹하고 요청·응답 본문을 기록하지 않는다. 네트워크 URL은 쿼리를 제거하고 상태 정보만 남긴다.
- 가입·인증, 연락처, 제안 상세, 정산, 채팅 등 민감한 화면과 폼은 `ph-no-capture`로 자동 수집과 리플레이를 차단한다. 새 민감 UI도 적용 여부를 확인한다.
- Django 미들웨어는 `/api/health/`, `/admin/`, `/static/` 요청을 제외한다. 기본 태그에서 이메일을 제거하고 현재 URL 쿼리를 정리한다.
- 이벤트 속성에 이메일, 이름, 연락처, 메시지·메모 등 자유 입력을 넣지 않는다. ID는 UUID처럼 외부에서 예측할 수 없는 값만 사용하고, 금액은 숫자 집계에 필요한 경우에만 보낸다.
- 서버 SDK는 GeoIP 처리를 끄지 않는다. 원격 주소 기반 지역 분석을 유지한다.

## 설정

| 환경 변수 | 용도 |
|---|---|
| `NEXT_PUBLIC_POSTHOG_KEY` | 브라우저 프로젝트 키. 공개 가능한 값 |
| `NEXT_PUBLIC_POSTHOG_UI_HOST` | PostHog UI 주소. 기본 `https://us.posthog.com` |
| `POSTHOG_HOST` | 서버 수집 및 프런트 프록시 목적지. 기본 `https://us.i.posthog.com` |
| `POSTHOG_PROJECT_API_KEY` | Django 서버 SDK 키 |
| `POSTHOG_ID_SALT` | 불투명 분석 ID용 HMAC 솔트. 미설정 시 Django secret 사용 |

키가 비어 있으면 해당 SDK는 초기화되지 않는다. 환경 변수는 루트·운영 예시 파일, Compose, Next.js 빌드 인자에 함께 연결되어 있다.

## 피처 플래그

브라우저 SDK는 프록시를 통해 플래그 평가를 지원하고, Django에는 `feature_enabled()` 헬퍼가 있다. 현재 제품 코드에는 플래그를 사용하는 기능이 없다. 서버 평가가 실패하거나 SDK가 비활성화된 경우 헬퍼는 호출자가 지정한 기본값을 반환한다.

## 이벤트 택소노미

이벤트는 `{객체}_{동작}`의 `snake_case`를 사용한다. `$pageview`, `$autocapture`, `$identify` 등 PostHog 자동 이벤트 이름은 그대로 둔다.

### 공통 속성

| 속성 | 설명 |
|---|---|
| `surface` | `main`, `influencer`, `advertiser`. 서버가 알려지지 않은 호스트를 받으면 `unknown` |
| `role` | `creator` 또는 `business`. 현재 역할을 판정할 수 없으면 생략될 수 있음 |
| `app_version` | 브라우저 이벤트의 배포 SHA |

브라우저는 공통 속성을 super property로 등록하고, Django 캡처 래퍼는 서버 요청의 surface와 role을 기본 속성으로 추가한다.

### Django 서버 이벤트

| 이벤트 | 발화점 | 추가 속성 |
|---|---|---|
| `auth_signed_up` | 카카오 또는 광고주 이메일 가입 | `method=kakao\|email` |
| `auth_logged_in` | 카카오 또는 광고주 이메일 로그인 | `method=kakao\|email` |
| `auth_logged_out` | 로그아웃 | 없음 |
| `auth_withdrawn` | 회원 탈퇴 | 없음 |
| `creator_youtube_connected` | YouTube 연결 확인 | `channel_count` |
| `creator_matching_onboarded` | 인플루언서가 처음 협업 조건을 공개 | `ppl_types` |
| `creator_matching_paused` | 확정가 삭제와 미확정 공유 철회를 완료. 가역적인 탐색 숨김에는 사용하지 않음 | 없음 |
| `channel_visibility_changed` | 인플루언서가 광고주 탐색 공개 상태를 실제로 변경한 뒤 서버에서 기록 | `state` (`visible`/`hidden`) |
| `advertiser_application_submitted` | 광고주 가입 정보 제출 | 가입 표면·역할만. 광고주명·연락처 제외 |
| `advertiser_email_verified` | 광고주 이메일을 처음 확인 | 가입 표면·역할만 |
| `advertiser_waitlist_submitted` | 완성된 신청의 심사 대기 진입 또는 보완 후 재제출 | 가입 표면·역할만 |
| `advertiser_started` | 승인 후 첫 탐색 또는 캠페인 작성 시작 | 최초 1회 |
| `business_verified` | Django Admin에서 광고주 승인 | 광고주 사용자에게 귀속 |
| `campaign_published` | 캠페인 공개 | `budget_min`, `budget_max`, `desired_ppl_type?`, `campaign_id` |
| `campaign_unpublished` | 캠페인 비공개 전환 | `campaign_id` |
| `campaign_closed` | 캠페인 종료 | `campaign_id` |
| `offer_created` | 광고주 직접 제안, 인플루언서 지원 또는 역제안 생성 | `source`, `ppl_type?`, `campaign_id`, `offer_id` |
| `offer_responded` | 인플루언서가 참여 의향 또는 조건 조정을 선택 | `source`, `response`, `ppl_type?`, `campaign_id`, `offer_id` |
| `offer_selected` | 광고주가 협의 요청 또는 지원 후보를 추림 | `source`, `action`, `campaign_id`, `offer_id` |
| `offer_declined` | 제안·지원·역제안 거절 | `source`, `campaign_id`, `offer_id` |
| `offer_withdrawn` | 지원·직접 제안·역제안 또는 정보 공유 철회 | `source`, `campaign_id`, `offer_id` |
| `offer_terms_proposed` | 직접 거래 최종 조건 제안 | `source`, `terms_version`, `campaign_id`, `offer_id` |
| `offer_terms_approved` | 최종 조건 승인 | `source`, `terms_version`, `campaign_id`, `offer_id` |
| `offer_confirmed` | 양측의 같은 버전 최종 조건 승인으로 협업 확정 | `source`, `campaign_id`, `offer_id` |
| `room_message_sent` | 채팅 메시지 저장 성공 | `kind`, `offer_id`. 같은 키로 재시도한 중복은 제외 |
| `room_workflow_completed` | 브리프·제작·검수·공개 작업 성공 | 허용된 `action`, `offer_id` |
| `settlement_reported` | 광고주가 외부 지급 완료 보고 | `amount`, `offer_id` |
| `settlement_confirmed` | 인플루언서가 수령 확인 | `amount`, `offer_id` |
| `safety_report_created` | 신고 접수 | `reason`, `offer_id?`, `campaign_id?` |

`advertiser_waitlist_submitted`는 이메일 확인 후 완성된 신청이 처음 심사 대기로 들어갈 때와 보완 후 다시 제출할 때 발화한다. `WAITLIST` 상태에서 단순 정보 수정은 새 신청 이벤트가 아니다. `advertiser_email_verified`는 최초 확인에 한 번만 발화한다.

`offer_created`는 역제안도 포함한다. 역제안은 비공개 쉘 캠페인과 `CREATOR_PITCHED` 오퍼로 저장되며, 공개 캠페인 이벤트를 발화하지 않는다. 후속 응답은 기존 제안 이벤트를 사용하고 역제안 전용 이벤트를 만들지 않는다.

`room_workflow_completed.action`은 `share_brief`, `acknowledge_brief`, `submit_work`, `review`, `resolve_comment`, `report_live`, `verify_live`로 제한한다. 제출물·검수 의견·게시 URL은 속성에 포함하지 않는다. 신고 사유는 자유 입력이 아닌 분류 코드만 보낸다.

코드 속성값은 고정 분류를 사용한다. `source`는 `OPERATOR_SOURCED`, `CREATOR_APPLIED`, `BUSINESS_SOURCED`, `CREATOR_PITCHED`; `ppl_type`은 `BRANDED`, `PLANNED`, `SIMPLE`, `SHORTS`; `response`는 `interested` 또는 `counter`; `offer_selected.action`은 `select` 또는 `shortlist`; 메시지 `kind`는 `TEXT`, `SYSTEM`, `CARD`다. 신고 `reason`은 `SPAM`, `OFF_PLATFORM`, `ABUSE`, `INAPPROPRIATE`, `OTHER`다. `campaign_id`와 `offer_id`는 UUID다.

### 브라우저 이벤트와 person 속성

| 이름 | 발화 방식 | 참고 |
|---|---|---|
| `$pageview` | 페이지 변경 자동 수집 | `history_change` |
| `$autocapture` | 허용된 UI 상호작용 자동 수집 | 민감 영역은 `ph-no-capture` |
| `directory_external_opened` | 탐색 목록에서 YouTube 채널 또는 광고주 사이트 링크 클릭 | `target_type=creator\|business`. 주소·회사명·채널명·DB 키 제외 |
| `directory_action_started` | 탐색 목록에서 제안·지원·역제안 폼 열기 | `action=propose\|apply\|pitch`. 폼 내용·DB 키 제외 |
| `channel_section_viewed` | 채널 메뉴 선택 또는 사이드바 채널 진입 | `section=performance\|audience\|collaboration\|manage\|videos`, `entry=sidebar\|internal` |
| `channel_period_changed` | 분석 기간 선택 | `period=28\|90\|365` |
| `channel_video_opened` | 상위 영상 또는 공개 목록의 YouTube 링크 클릭 | `source=top\|recent`. 영상 ID·제목·주소 제외 |
| `channel_preview_opened` | 저장된 광고주 미리보기 응답 성공 | `scope=directory`. 공개값 제외 |
| `role` | identify 시 설정 | 마지막 활성 역할 |
| `initial_surface` | 최초 identify 때 한 번 설정 | 최초 식별 표면 |

캠페인·오퍼 ID는 UUID이고 PPL 유형, 업무 상태, 신고 분류는 코드값으로 보낸다. 이벤트 본문, 메시지 길이, URL, 연락처, 파일명, 순차 DB 키는 보내지 않는다. 채팅 작성·전송 실패 재시도는 같은 client key를 사용하며, 메시지 저장이 성공한 첫 요청만 이벤트를 기록한다.

## 운영 확인

스테이징에서 페이지 이벤트, 로그인 식별과 서버 이벤트 연결, 입력 마스킹, URL 쿼리 제거, 민감 영역 차단을 확인한다. 이벤트 속성이나 호출 위치를 바꿀 때는 이 택소노미와 서버·프런트 회귀 검사를 함께 갱신한다. 사용량과 보존 설정은 현재 PostHog 프로젝트의 구독·관리 화면에서 확인한다.
