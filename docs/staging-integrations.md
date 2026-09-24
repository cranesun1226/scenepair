# 외부 연동 스테이징 검증

로컬 QA 시드는 실제 카카오·Google·SMTP를 호출하지 않는다. 배포 전에는 격리된 스테이징 DB와 전용 테스트 계정·메일함·YouTube 채널을 사용해 아래 절차를 실행한다. 운영 계정이나 운영 채널을 재사용하지 않는다.

## 사전 점검

스테이징의 세 HTTPS 진입점을 환경 변수로 지정하고 읽기 전용 점검을 실행한다.

```bash
STAGING_PUBLIC_URL=https://example-staging.test \
STAGING_CREATOR_URL=https://creator.example-staging.test \
STAGING_ADVERTISER_URL=https://advertiser.example-staging.test \
scripts/check-staging-integrations
```

이 명령은 세 진입점의 접근성, 비로그인 세션, 카카오·YouTube OAuth 설정 여부만 검사한다. 비밀값은 출력하지 않는다. 통과 후 카카오 개발자 콘솔과 Google Cloud Console에 등록한 콜백 URI가 각각 스테이징의 `/api/auth/kakao/callback/`와 `/api/auth/google/callback/`로 정확히 일치하는지 확인한다. 이메일 발송 설정은 `MATCHING_EMAIL_ENABLED`, `EMAIL_HOST`, 발신 주소와 전용 테스트 수신함을 확인한다.

## 실제 제공자 검증

| 경로 | 실행 | 합격 조건 |
| --- | --- | --- |
| 카카오 로그인 | 새 테스트 카카오 계정으로 인플루언서 진입점에서 로그인하고, 같은 브라우저에서 다시 로그인한다. | 동의 후 인플루언서 콘솔로 돌아오고 같은 계정이 유지된다. 취소·잘못된 state는 로그인되지 않는다. |
| 광고주 이메일 확인 | 전용 테스트 이메일로 광고주 가입 후 받은 확인 링크를 연다. | 메일이 실제 수신함에 도착하고, 확인 전 로그인은 제한되며 확인 후 같은 신청으로 이어진다. |
| 비밀번호 재설정 | 확인된 광고주 계정에 재설정 메일을 요청해 링크로 비밀번호를 바꾼다. | 새 비밀번호 로그인은 성공하고 이전 비밀번호와 사용한 링크는 재사용할 수 없다. |
| YouTube 연결 | 테스트 인플루언서로 Google 동의를 거쳐 전용 채널을 선택한다. | 채널 연결 뒤 채널명·영상이 표시되고 동기화 작업이 완료된다. 28/90/365일 성과와 시청자 화면이 오류 없이 열린다. |
| 재연결·실패 | 테스트 Google 계정에서 권한을 철회하고 동기화한 뒤 재연결한다. | 재인증 필요 상태가 표시되고 재연결 후 동기화가 복구된다. 원문 토큰은 관리자 화면·로그에 나타나지 않는다. |

검증 결과에는 실행 일시, 배포 SHA, 각 단계의 성공/실패와 관련 작업 ID만 기록한다. OAuth `code`·`state`, 메일 링크·토큰, 고객 연락처, 원문 제공자 payload, 스크린샷의 민감 영역은 기록하지 않는다. 실패 시 관리자 센터의 동기화 작업·이메일 알림 실패와 Sentry 오류 코드를 확인한다.

## 로컬 모의 테스트

```bash
just check
docker compose exec -T django python manage.py test accounts.tests_provider_integration
scripts/test-e2e
```

모의 테스트는 카카오·Google HTTP 응답, OAuth 콜백·채널 연결·동기화, 로컬 SMTP 전송을 검증한다. 브라우저 E2E는 [로컬 QA 시드](local-qa.md)를 재설정하므로 개발 데이터가 필요한 경우 실행 전에 확인한다.
