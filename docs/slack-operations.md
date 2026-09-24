# Slack 가입·승인 운영 알림

Porturun Ops 앱은 광고주 가입·승인 상태 전이를 비공개 Slack 운영 채널에
거의 실시간으로 전달한다. Slack은 상태를 확인하는 알림판이며 승인·보완
입력은 권한·감사 기록이 적용되는 Django 운영자 센터에서만 수행한다.
광고주 상태 흐름은 [가입·승인 퍼널](onboarding-funnel.md), Admin 재시도 위치는
[운영자 센터 가이드](admin-operations.md)를 따른다.

## 앱과 채널

- 재현 가능한 앱 정의는 `deploy/slack-app-manifest.yml`이다.
- Bot OAuth 권한은 `chat:write`만 사용한다. 공개 채널 임의 가입, 멤버·메시지
  조회, 사용자 대행 전송 권한을 요청하지 않는다.
- 앱은 비공개 `#가입-승인` 채널에만 초대한다. 채널 이름이 바뀌어도
  안정적인 채널 ID를 환경 변수에 저장한다.
- 단방향 알림만 사용하므로 Events API, Interactivity, 공개 Request URL,
  Signing Secret은 설정하지 않는다.

## 알림 기준

| 상태 전이 | Slack |
|---|---|
| 이메일 확인 전 `UNVERIFIED` | 미전송 |
| 이메일 확인 후 `WAITLIST` | 새 심사 스레드 |
| `NEEDS_INFO` | 기존 스레드에 보완 요청 기록 |
| 보완 재제출로 `WAITLIST` | 기존 스레드에 재검토 알림 |
| `REVIEW_APPROVED` | 기존 스레드에 승인 완료 |
| `started_at` 최초 기록 | 기존 스레드에 첫 이용 시작 |

일반 로그인 성공·실패는 Slack으로 보내지 않는다. 가입 퍼널은 PostHog,
예상하지 못한 오류와 반복 실패는 Sentry, 사용자에게 보여주는 진행 안내는
기존 서비스 알림이 담당한다.

## 개인정보와 비밀값

Slack 메시지에는 광고주명, 사이트, 담당자 이름·이메일·전화번호,
검수 안내 원문을 넣지 않는다. 메시지의 운영자 센터 링크는 스태프 인증·권한을
다시 검사한다. Slack API 토큰, Authorization 헤더, 전송 payload·응답 원문은
로그·Sentry·Admin에 저장하지 않는다.

Bot Token은 운영 서버의 `/etc/porturun/production.env`에만 저장하고 파일
권한을 `600`으로 유지한다. 코드, Slack 메시지, 문서, 터미널 출력에 토큰을
남기지 않는다.

## 운영 설정

```dotenv
SLACK_NOTIFICATIONS_ENABLED=True
SLACK_BOT_TOKEN=<Bot User OAuth Token>
SLACK_SIGNUP_CHANNEL_ID=<private channel ID>
```

`SLACK_NOTIFICATIONS_ENABLED=False`이면 아웃박스를 만들지 않아 나중에 낡은
알림이 대량 발송되지 않는다. 기능을 켜는데 토큰이나 채널 ID가 비어 있으면
worker는 발송을 시도하지 않고 대기 행을 보존한다.

## 발송·재시도

상태 전이와 `OperatorAlert` 행은 하나의 DB 트랜잭션에서 저장된다.
`matching-worker`가 30초 간격으로 대기 행을 가져가 `chat.postMessage`를 호출한다.
중복 상태 전이는 `event_key`로, 네트워크 타임아웃 재시도는 Slack `client_msg_id`로
중복을 줄인다. 같은 광고주의 전이는 첫 발송의 `slack_ts`를 루트로 삼아 스레드로
전송한다.

- HTTP 429는 `Retry-After`를 따른다.
- 네트워크·5xx·Slack 임시 오류는 최대 5회 지수 백오프로 재시도한다.
- 권한·채널·payload 오류는 즉시 `FAILED`로 남겨 불필요한 재전송을 막는다.
- 예상 밖의 오류도 해당 1건만 `FAILED`(`unexpected_error`)로 남기고 Sentry에 기록한 뒤 다음 알림을 이어서 처리한다.
- 같은 광고주의 앞선 알림이 실패하면 스레드 순서를 지키기 위해 이후 알림도
  대기하며, 앞선 실패를 재시도해 성공하면 차례대로 이어서 발송한다.
- 최종 실패는 Django Admin 첫 화면의 **Slack 운영 알림 실패**에 나타나고
  Sentry에 알림 종류·오류 코드만 남긴다.
- 원인을 해결한 뒤 Admin의 **선택한 실패 Slack 알림을 다시 대기열에 등록**
  액션을 사용한다.

## 검증

1. 비공개 테스트 채널에서 테스트 광고주의 이메일 확인을 완료한다.
2. 60초 안에 심사 대기 메시지가 한 번만 도착하는지 확인한다.
3. Admin에서 보완 요청 후 재제출·승인·첫 이용을 순서대로 진행한다.
4. 모든 알림이 하나의 스레드에 쌓이고 개인정보·검수 메모가 없는지 확인한다.
5. 봇을 채널에서 일시적으로 제거해 실패 행과 Admin 재시도 동작을 확인한다.
