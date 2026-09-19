# PostHog 이벤트 택소노미 (v1)

이 문서가 이벤트 이름·속성·발화점의 단일 기준이다. 새 이벤트를
추가할 때는 이 표를 먼저 갱신하고 코드·테스트를 맞춘다.

## 명명 규칙

- `snake_case`, `{객체}_{동작}` 순서. 예: `offer_accepted`.
- 자동 수집(`$pageview`, `$autocapture`, `$identify` 등)은 PostHog
  기본 이름을 그대로 둔다.
- ID는 UUID·불투명 문자열만 싣는다. 순차 PK·이메일·이름·자유
  텍스트(제목·메모·메시지)는 절대 싣지 않는다.
- 금액은 숫자 범위 그대로 싣는다(개인정보 아님).

## 공통 속성

| 속성 | 출처 | 설명 |
|---|---|---|
| `surface` | 전부 | `main`·`influencer`·`advertiser` |
| `role` | 로그인 영역 | `creator`·`business` |
| `app_version` | 프론트 | 배포 SHA (릴리스 추적용) |

프론트는 슈퍼 속성으로, Django는 캡처 래퍼 기본값으로 붙인다.

## 서버 이벤트 (Django)

| 이벤트 | 발화점 | 속성 | 비고 |
|---|---|---|---|
| `auth_signed_up` | `accounts/views.py` `callback` 신규 분기 | `surface`, `role`, `method=kakao` | |
| `auth_logged_in` | `accounts/views.py` `callback` 기존 분기 | `surface`, `role`, `method=kakao` | |
| `auth_logged_out` | `matching/views.py` `business_logout`, `creators/views.py` `signout` | `surface`, `role` | 세션 파기 전 캡처 |
| `auth_withdrawn` | `accounts/views.py` `withdraw` | `surface`, `role` | 세션 파기 전 캡처 |
| `creator_youtube_connected` | `creators/views.py` `confirm_connection` | `surface`, `channel_count` | 채널 ID는 싣지 않음 |
| `business_profile_submitted` | `matching/views.py` `submit_document`의 `IN_REVIEW` 진입 시 | `surface` | 재진입이면 다시 찍힘 |
| `business_verified` | `matching/admin.py` 기업 승인 저장 | `surface=advertiser`, `role=business` | 운영자 행위라 동의 게이트 예외, 귀속은 기업 유저 |
| `campaign_published` | `matching/views.py` `publish_campaign` (공개) | `surface`, `category`, `format`, `budget_min`, `budget_max`, `campaign_id` | 제목·브랜드·URL 제외 |
| `campaign_unpublished` | `publish_campaign` (비공개 전환) | `surface`, `campaign_id` | |
| `campaign_closed` | `matching/views.py` `close_campaign` | `surface`, `campaign_id` | |
| `offer_created` | `propose_creator`·`apply_campaign` | `surface`, `role`(행위자), `source`, `campaign_id`, `offer_id` | 제안·지원 모두 이 하나로 |
| `offer_responded` | `offer_action_view` 관심·역제안 | `surface`, `role`, `source`, `response`, `campaign_id`, `offer_id` | |
| `offer_selected` | `offer_action_view` 협의 요청·숏리스트 | `surface`, `role`, `source`, `action`, `campaign_id`, `offer_id` | |
| `offer_declined` | `offer_action_view` 거절 처리 | `surface`, `role`, `source`, `campaign_id`, `offer_id` | 양쪽 거절 모두 |
| `offer_withdrawn` | `offer_action_view` 철회·공유 철회 | `surface`, `role`, `source`, `campaign_id`, `offer_id` | |
| `offer_terms_proposed` | `offer_action_view` 최종 조건 제안 | `surface`, `role`, `source`, `terms_version`, `campaign_id`, `offer_id` | 조건 본문 제외 |
| `offer_terms_approved` | `offer_action_view` 최종 조건 승인 | `surface`, `role`, `source`, `terms_version`, `campaign_id`, `offer_id` | 편별 승인 |
| `offer_confirmed` | 양측 승인 확정(`confirm_if_approved`) | `surface`, `source`, `campaign_id`, `offer_id` | 계약 성립 |
| `room_message_sent` | `room_messages_view` 생성 시 | `surface`, `role`, `kind`(TEXT·SYSTEM·CARD), `offer_id` | 본문·길이 제외, 중복 제외 |
| `settlement_reported` | `room_progress_view` 정산 보고 | `surface`, `role`, `amount`, `offer_id` | 보고는 기업만 가능 |
| `settlement_confirmed` | `room_progress_view` 정산 확정 | `surface`, `role`, `amount`, `offer_id` | 확정은 크리에이터만 가능 |
| `safety_report_created` | `reports_view` 신고 접수 | `surface`, `role`, `reason`, `offer_id?`, `campaign_id?` | 사유 라벨만, 본문 제외 |

## 클라이언트 이벤트 (posthog-js)

| 이벤트 | 발화점 | 속성 | 비고 |
|---|---|---|---|
| `consent_updated` | 동의 배너 허용 클릭 | `choice=granted`, `surface` | 거부 선택은 수집 자체가 꺼져 기록 불가 |
| `$pageview` | 자동 | 표준 + 공통 | `history_change` 모드 |
| `$autocapture` | 자동 | 표준 + 공통(쿼리 제거) | 민감 요소는 `ph-no-capture` |

## person 속성

| 속성 | 설정 시점 | 설명 |
|---|---|---|
| `role` | 식별 시 `$set` | 마지막 활성 역할 |
| `initial_surface` | 식별 시 `$set_once` | 최초 식별 면 |

## 제외 목록 (수집하지 않음)

- 예외·에러: Sentry 전담 (`capture_exceptions: false`)
- 관리자(`admin/`)·헬스체크 요청
- 폼 입력값(리플레이 마스킹 + 오토캡처 미수집)
- 네트워크 요청·응답 본문
- 이메일·이름·연락처·메시지 본문·문서 파일명
