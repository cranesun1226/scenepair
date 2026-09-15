# YouTube OAuth 개발 설정

## 로컬 실행

`just up`으로 Django·Next.js·PostgreSQL·YouTube worker와 게이트웨이를 시작한다.

- 메인: http://localhost:3000
- 인플루언서: http://localhost:3100
- 광고주: http://localhost:3200

세 포트는 같은 코드와 DB를 사용한다. 인플루언서 인증 API는 3100 진입점에서만 사용할 수 있다. 포트는 쿠키 경계를 제공하지 않으므로 전용 세션 이름과 서버의 진입점·소유권 검사를 함께 사용한다. 운영에서는 인플루언서 호스트에만 쿠키를 설정한다.

## Google Cloud 설정

1. Google Cloud 프로젝트를 만들고 **YouTube Data API v3**, **YouTube Analytics API**를 활성화한다.
2. Google Auth Platform에서 앱 이름, 지원 이메일, 개인정보처리방침·이용약관 URL과 승인 도메인을 설정한다. 공개 출시 전 운영자 정보·개인정보 문의 창구를 포함한 정식 개인정보처리방침을 확정한다.
3. 외부 테스트 앱으로 시작하고 실제 연결에 사용할 Google 계정을 테스트 사용자로 등록한다. 테스트 모드는 refresh token의 수명이 제한될 수 있으므로 자동 갱신이 영구적으로 유지된다고 가정하지 않는다.
4. 다음 범위를 등록한다: `openid`, `https://www.googleapis.com/auth/youtube.readonly`, `https://www.googleapis.com/auth/yt-analytics.readonly`. 영상 쓰기·수익 정보 범위는 사용하지 않는다.
5. 웹 애플리케이션 OAuth 클라이언트를 만들고 다음 승인 리디렉션 URI를 등록한다. 경로 끝 `/`까지 일치해야 한다.

```text
http://localhost:3100/api/auth/google/callback/
https://influencer.porturun.com/api/auth/google/callback/
```

현재 서버 리디렉션 방식은 JavaScript 승인 원본을 필요로 하지 않는다. 다른 Google 계정으로 채널을 추가하려면 그 계정도 테스트 사용자에 포함한다. 브랜드 채널은 OAuth에서 선택된 채널에 대해 API의 소유자 접근과 Analytics 요청이 성공하는 경우 연결한다. YouTube Studio의 위임 권한이 API 접근을 보장하지는 않는다.

## 환경변수

`.env.example`의 `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `YOUTUBE_TOKEN_ENCRYPTION_KEY`를 로컬 `.env`에서 설정한다. 실제 값을 코드·문서·채팅·로그에 남기지 않는다. Fernet 키는 안전한 로컬 환경에서 생성해 파일로 직접 보관하며 화면에 출력하지 않는다. 기존 암호화 키를 바꾸면 저장된 승인 정보를 읽을 수 없으므로 백업과 재연결을 고려한다.

두 YouTube API도 Google OAuth 클라이언트를 함께 사용하므로 별도의 `YOUTUBE_API_KEY`, YouTube client ID·secret은 필요하지 않다. `YOUTUBE_TOKEN_ENCRYPTION_KEY`는 Google 비밀키가 아니라 Porturun이 저장한 OAuth 토큰을 암호화하는 별도의 키다.

Google 클라이언트 값을 `.env`에 등록한 뒤 다음 명령으로 암호화 키를 직접 등록한다. 실제 키는 출력하지 않으며 기존 키가 있으면 교체하지 않는다. 환경 파일 권한은 `600`으로 설정한다.

```bash
python3 scripts/generate-youtube-key
```

운영에서는 서버에서 `python3 /opt/porturun/scripts/generate-youtube-key /etc/porturun/production.env`를 실행할 수 있다. 로컬과 운영에서 각각 생성하고 기존 키를 보존한다. 다운로드한 OAuth JSON은 앱이 직접 읽지 않으므로 저장소 밖에서 보관한다. `.env.example`에는 항목 이름과 빈 값만 유지한다.

설정 후 `just up django youtube-worker`로 재기동한다. 설정이 없거나 암호화 키가 유효하지 않으면 YouTube 연결 버튼을 비활성화하고 worker는 외부 API를 호출하지 않는다. 카카오 가입·로그인은 독립적으로 사용할 수 있다.

운영 환경 파일은 서버 전용 `/etc/porturun/production.env`를 사용하며 다음 호스트를 지정한다. 이 작업으로 운영 환경 파일이나 DNS를 변경하지 않는다.

```text
SITE_HOST=porturun.com
INFLUENCER_HOST=influencer.porturun.com
ADVERTISER_HOST=advertiser.porturun.com
```

필요하면 `PUBLIC_SITE_URL`, `INFLUENCER_SITE_URL`, `ADVERTISER_SITE_URL`을 전체 HTTPS URL로 지정한다. 실제 공개 서비스는 DNS·인증서, OAuth 앱 검증과 YouTube API 정책 검토를 완료한 뒤 출시한다.

## 연결 확인

1. 메인에서 인플루언서로 이동하고 카카오로 가입·로그인한 뒤 YouTube 채널 연결을 선택하고 데이터 수집 안내에 동의한다.
2. YouTube 계정 선택·권한 승인을 사용자가 직접 완료한다. 이 승인으로 포투런 계정이 새로 생성되거나 바뀌지 않는다.
3. 반환된 채널을 확인·선택한 뒤 연결한다. 채널 목록은 한 번의 OAuth가 모든 채널을 반환한다고 가정하지 않는다.
4. 첫 수집은 worker에서 실행한다. 이후 채널별 24시간마다 자동 수집하며 수동 갱신은 10분 간격으로 제한한다.
5. 28일·90일·365일과 채널 전환, 시청자 분석, 공개 영상 화면을 확인한다. Analytics 기간은 태평양 시간, 수집 시각은 한국 시간으로 표시한다.
6. 다른 Google 계정으로 채널을 추가하고 Porturun 로그인 계정이 유지되는지 확인한다.
7. 연결 해제·저장 데이터 삭제 후 로컬 데이터가 삭제되고 자동 수집이 중단되는지 확인한다. Google 권한 철회가 같은 Google 계정의 다른 연결에도 영향을 주면 해당 연결은 재승인하도록 표시한다.

공개 구독자 수는 유효숫자 세 자리로 내림된 값이다. 공개 누적 조회수와 기간별 인증 조회수는 다른 지표다. Shorts 여부를 영상 길이로 확정하지 않으며 Analytics의 콘텐츠 유형으로 구분한다. 빈 시청자 보고서는 활동 없음과 개인정보 보호 제한을 구별할 근거가 없으므로 `EMPTY_OR_LIMITED`로 보존한다. 값이 없다고 0으로 보정하지 않는다.

## 작업·보관 정책

PostgreSQL의 부분 고유 제약으로 채널당 활성 작업 하나를 보장하고 `SELECT FOR UPDATE SKIP LOCKED`로 worker가 작업을 가져간다. 20분 lease가 만료되면 재예약하고 이전 lease의 결과는 저장하지 않는다. 일시 오류는 최대 세 번 시도하며 1분·5분 후 재시도한다. 할당량 초과는 24시간 뒤 갱신으로 넘기고 인증 만료는 재연결을 요구한다.

각 보고서는 독립적으로 저장한다. 실패한 보고서의 이전 값은 원래 수집 시각·기간을 유지하고 실패 표시를 함께 보여준다. 30일이 지난 데이터는 삭제한다. 연결 해제 시 로컬 채널 데이터·작업을 즉시 삭제하며, 저장 데이터 삭제 시 YouTube 식별자와 승인도 제거하고 재연결을 위한 빈 로컬 자리만 유지한다. 마지막 채널의 Google 승인 철회는 worker가 처리하고 실패하면 한 시간 간격으로 재시도한다. 철회를 위해 필요한 암호화 토큰은 완료 시 삭제한다.

백업·배포 시에는 worker도 앱과 함께 중지한다. `scripts/test-production`은 별도 일회성 DB·HTTPS 환경에서 실행하고 실제 Google 설정을 전달하지 않는다.

승인 만료·철회가 확인되면 해당 승인의 저장된 통계·영상·토큰을 삭제하고 재연결을 요구한다. 같은 Google 주체에 대한 철회가 다른 승인에도 영향을 줄 수 있어 해당 연결도 데이터를 정리한다. 사용자가 데이터를 삭제하면 진행 중인 채널 확인 요청도 취소하여 재연결 전 수집이 다시 시작되지 않도록 한다.

## 검증

- `just check`: Django 검사·마이그레이션 일치·테스트·Ruff·Next.js 타입·빌드
- `scripts/test-production`: 일회성 운영 이미지·세 진입점·HTTPS·보안 쿠키·DB 백업 복원
- 자동 테스트와 브라우저 모의 응답은 실제 OAuth 성공이나 고객 채널 분석의 증거가 아니다. Google 콘솔 설정 후 실제 연결 검증이 별도로 필요하다.

참고: [Google 서버 OAuth](https://developers.google.com/identity/protocols/oauth2/web-server), [YouTube 채널 보고서](https://developers.google.com/youtube/analytics/channel_reports), [YouTube 데이터 정책](https://developers.google.com/youtube/terms/developer-policies)
