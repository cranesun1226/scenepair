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
| `auth_signed_up` | `accounts/views.py` `callback` 신규 분기, `matching/business_auth.py` `business_signup` | `surface`, `role`, `method=kakao\|email` | `email`은 광고주 전용 |
| `auth_logged_in` | `accounts/views.py` `callback` 기존 분기, `matching/business_auth.py` `business_login` | `surface`, `role`, `method=kakao\|email` | `email`은 광고주 전용 |
| `auth_logged_out` | `matching/views.py` `business_logout`, `creators/views.py` `signout` | `surface`, `role` | 세션 파기 전 캡처 |
| `auth_withdrawn` | `accounts/views.py` `withdraw` | `surface`, `role` | 세션 파기 전 캡처 |
| `creator_youtube_connected` | `creators/views.py` `confirm_connection` | `surface`, `channel_count` | 채널 ID는 싣지 않음 |
| `creator_matching_onboarded` | `matching/views.py` `save_collaboration` (비노출→노출 전환) | `surface`, `role=creator`, `ppl_types` | 유형 코드 목록만. 금액·채널 ID 제외. 조건 수정 저장에서는 찍지 않음 |
| `creator_matching_paused` | `matching/views.py` `clear_collaboration` (노출 중단) | `surface`, `role=creator` | 조건 전체 삭제 + 광고주 노출 중단, 직접 거래의 미확정 지원·관심 철회 |
| `advertiser_waitlist_submitted` | `matching/views.py` `submit_waitlist` | `surface` | 재신청이면 다시 찍힘 |
| `advertiser_application_submitted` | `business_signup` 통합 가입 정보 저장 | `surface=advertiser`, `role=business` | 이메일 확인 전 신청 저장. 연락처·광고주명·URL 제외 |
| `advertiser_email_verified` | 이메일 링크·비밀번호 재설정으로 최초 소유 확인 | `surface=advertiser`, `role=business` | 최초 확인 1회. 완성된 신청은 이때 `advertiser_waitlist_submitted`도 발화 |
| `advertiser_started` | 승인 후 첫 이용 시작 | `surface=advertiser`, `role=business` | 최초 시작 1회. 반복 요청은 중복 발화하지 않음 |
| `business_verified` | `matching/admin.py` 광고주 승인 저장 | `surface=advertiser`, `role=business` | 귀속은 광고주 유저 |
| `campaign_published` | `matching/views.py` `publish_campaign` (공개) | `surface`, `budget_min`, `budget_max`, `desired_ppl_type?`, `campaign_id` | 제목·브랜드·URL 제외. `desired_ppl_type`은 `BRANDED`·`PLANNED`·`SIMPLE`·`SHORTS` 중 하나이며 없으면 생략 |
| `campaign_unpublished` | `publish_campaign` (비공개 전환) | `surface`, `campaign_id` | |
| `campaign_closed` | `matching/views.py` `close_campaign` | `surface`, `campaign_id` | |
| `offer_created` | `propose_creator`·`apply_campaign`·`pitch_company` | `surface`, `role`(행위자), `source`, `ppl_type?`, `campaign_id`, `offer_id` | 제안·지원·역제안 모두 이 하나로. `source`는 `OPERATOR_SOURCED`·`CREATOR_APPLIED`·`BUSINESS_SOURCED`·`CREATOR_PITCHED` 중 하나. `ppl_type`은 `BRANDED`·`PLANNED`·`SIMPLE`·`SHORTS` 중 하나이며 없으면 생략 |
| `offer_responded` | `offer_action_view` 관심·역제안 | `surface`, `role`, `source`, `response`, `ppl_type?`, `campaign_id`, `offer_id` | `CREATOR_PITCHED` 오퍼의 숏리스트·거절·철회도 기존 `offer_selected`·`offer_declined`·`offer_withdrawn`으로 찍힘. 역제안 전용 이벤트를 신설하지 않음 |
| `offer_selected` | `offer_action_view` 협의 요청·숏리스트 | `surface`, `role`, `source`, `action`, `campaign_id`, `offer_id` | |
| `offer_declined` | `offer_action_view` 거절 처리 | `surface`, `role`, `source`, `campaign_id`, `offer_id` | 양쪽 거절 모두 |
| `offer_withdrawn` | `offer_action_view` 철회·공유 철회 | `surface`, `role`, `source`, `campaign_id`, `offer_id` | |
| `offer_terms_proposed` | `offer_action_view` 최종 조건 제안 | `surface`, `role`, `source`, `terms_version`, `campaign_id`, `offer_id` | 조건 본문 제외 |
| `offer_terms_approved` | `offer_action_view` 최종 조건 승인 | `surface`, `role`, `source`, `terms_version`, `campaign_id`, `offer_id` | 편별 승인 |
| `offer_confirmed` | 양측 승인 확정(`confirm_if_approved`) | `surface`, `source`, `campaign_id`, `offer_id` | 계약 성립 |
| `room_message_sent` | `room_messages_view` 생성 시 | `surface`, `role`, `kind`(TEXT·SYSTEM·CARD), `offer_id` | 본문·길이 제외, 중복 제외 |
| `room_workflow_completed` | `room_progress_view` 제작·검수·공개 작업 성공 | `surface`, `role`, `action`, `offer_id` | `share_brief`·`acknowledge_brief`·`submit_work`·`review`·`resolve_comment`·`report_live`·`verify_live`만. 본문·링크·제출물/코멘트 순차 ID 제외. 지급은 기존 전용 이벤트 유지 |
| `settlement_reported` | `room_progress_view` 정산 보고 | `surface`, `role`, `amount`, `offer_id` | 보고는 광고주만 가능 |
| `settlement_confirmed` | `room_progress_view` 정산 확정 | `surface`, `role`, `amount`, `offer_id` | 확정은 인플루언서만 가능 |
| `safety_report_created` | `reports_view` 신고 접수 | `surface`, `role`, `reason`, `offer_id?`, `campaign_id?` | 사유 라벨만, 본문 제외 |

역제안은 인플루언서가 광고주 디렉터리에서 `pitch_company`로 보내며, 광고주 명의
쉘 캠페인(`origin=PITCH`, 비공개 유지)과 `CREATOR_PITCHED` 오퍼 1건으로
기록된다. 이후 숏리스트·채팅·조건 확정은 기존 직접 거래 이벤트를 그대로
사용하고, 쉘 캠페인은 `campaign_published`를 찍지 않는다. 광고주·인플루언서
디렉터리 조회는 별도 이벤트 없이 `$pageview`·`$autocapture`로 본다.

광고주 가입 퍼널은 신청 저장 → 이메일 확인 → 전화 심사 대기 → 승인 → 첫 이용으로 측정한다.
이메일 인증은 계정 소유 확인이고, 광고주 심사·승인 안내는 필수 담당자 전화번호로 운영진이 직접 진행한다.
기존 이메일만 가입한 계정은 로그인 후 광고주 정보 제출을 이어간다. 대기 중 단순 정보 수정은
`advertiser_waitlist_submitted`를 다시 찍지 않고 보완 후 재신청에만 다시 발화한다.

## 클라이언트 이벤트 (posthog-js)

| 이벤트 | 발화점 | 속성 | 비고 |
|---|---|---|---|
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

탐색의 제안·지원 상세(`.market-detail`)와 좌측 채팅 패널(`.chat-panel`)·채팅 메인(`.collaboration-workspace.chat-main`), 제안 카드·상담방은 `ph-no-capture`로 자동 수집과 세션 리플레이를 차단한다. 자유 입력 아이디어·메시지·조건, 채팅 검색어와 채팅 목록의 미리보기가 DOM 텍스트로 수집되지 않게 유지한다. 공개 목록과 검색 컨트롤의 측정은 유지한다. 패널의 기능 목록 선택은 별도 이벤트 없이 `$autocapture`로 보고, 채팅방 선택은 미리보기와 함께 차단 범위에 두어 측정하지 않는다. 방 안의 활동은 `room_message_sent` 등 서버 이벤트로 본다.

흰색 콘솔 개편: 다음 할 일의 확인 버튼은 기존 폼·조건·일정 화면을 여는 바로가기이며 별도 이벤트를 추가하지 않는다. 제출·승인은 기존 서버 이벤트로만 측정한다. 공용 모달의 `.dialog-body`에도 `ph-no-capture`를 적용해 네이티브 최상위 레이어로 열린 연락처·제작 가이드·제안·정산 정보가 자동 수집되지 않도록 한다.

2026-09-23 채팅 메인 개편: 좌측 패널은 유지한다. 업무 카드와 우측 협업 도구도 `ph-no-capture`로 보호하고, 카드·할 일 열기는 별도 이벤트 없이 제출 성공을 서버에서 측정한다. 읽음은 업무 승인으로 취급하지 않는다. 방별 작성 초안은 현재 페이지 메모리에만 보관하고 로그아웃·페이지 종료 시 폐기한다. 전송 실패 재시도는 동일 client_key를 사용하며 `room_message_sent`를 중복 발화하지 않는다.
