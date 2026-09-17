# porturun 작업 지침

## 기본 원칙

- 응답, 주석, docstring, 문서, PR 설명은 한국어를 기본으로 합니다.
- 식별자, API·DB 필드, 상태값, 외부 고유명사는 영어를 유지할 수 있습니다.
- 현재 코드와 설정을 먼저 확인하고, 요청 범위를 벗어난 기능이나 문서를 임의로 확장하지 않습니다.
- 비밀키와 개인정보는 저장소, 로그, 문서에 남기지 않습니다.

## 개발과 검증

- 로컬 개발의 기준은 Docker Compose와 `just`입니다.
- 최초 실행은 `just setup`, 일반 실행은 `just up`, 전체 검증은 `just check`를 사용합니다.
- 작업 중에는 영향 범위에 맞는 검사를 실행하고, 커밋이나 PR 전에는 가능하면 `just check`를 통과시킵니다.
- 운영 이미지나 배포 구성을 바꿀 때는 `scripts/test-production`도 실행합니다.
- 실제 비용이 발생하는 외부 API 호출과 `scripts/production`을 이용한 운영 작업은 사용자의 명시적 요청 없이 실행하지 않습니다.

## 로컬 마스터 계정과 역할 데이터

- 로컬 계정의 기준은 Compose PostgreSQL이며, 아이디·비밀번호를 문서·코드·로그에 기록하거나 공유하지 않는다. 가입과 브라우저 로그인은 비밀번호가 아닌 카카오 계정으로만 처리한다.
- 현재 실제 로그인 가능한 겸용 마스터는 카카오 연결 계정 1개다. 인플루언서 쪽에는 `건강한 습관 연구소` 채널(`CONNECTED`, 협업 참여)을, 광고주 쪽에는 `비타랩` 기업(`EMAIL_CONFIRMED`)을 보유한다. 같은 카카오 계정은 두 역할을 함께 가질 수 있으므로, 각 진입점에서 별도 로그인 상태를 확인한다.
- 데이터 검증용 고정 레코드는 `qa-creator`(채널 `QA 검증 채널`, `CONNECTED`, 협업 참여)와 `qa-business`(기업 `QA 검증기업`, `EMAIL_CONFIRMED`)다. 이 둘은 카카오 연결과 로그인용 비밀번호가 없으므로 일반 브라우저 로그인 계정으로 취급하지 않는다. 현재 역할·연결 상태는 `just manage shell`에서 `CreatorProfile`, `Channel`, `CollaborationProfile`, `BusinessAccount`, `KakaoIdentity`를 조회해 먼저 확인한다.
- 새로 사용할 실제 계정은 인플루언서 `http://localhost:3100` 또는 광고주 `http://localhost:3200`에서 카카오 로그인으로 만든다. 인플루언서는 YouTube 읽기 전용 연결 후 채널의 협업 조건을 등록하고, 광고주는 기업 정보 저장 후 회사 이메일 확인 또는 인증자료 검수로 인증 상태를 만든다. 테스트용 역할 데이터가 필요하면 기존 `qa-*` 레코드를 임의로 비밀번호 계정으로 전환하지 말고, 테스트 코드·데이터 마이그레이션 또는 검증 목적의 새 카카오 계정으로 분리한다.
- 정보 수정은 각 역할의 화면에서 한다. 인플루언서는 채널별 협업 조건과 연결 관리에서, 광고주는 기업 정보·인증·캠페인 화면에서 변경한다. 기업명·사이트·담당자 변경은 인증 상태를 다시 `UNVERIFIED`로 돌리므로 재인증까지 검증한다.
- 정리는 영향 범위를 먼저 확인한다. 인플루언서 채널은 연결 관리에서 연결 해제 또는 저장 데이터 삭제를 사용하고, 광고주는 인증자료를 화면에서 삭제하고 캠페인은 종료한다. 계정 자체의 연결 해제·탈퇴는 카카오의 연결된 서비스 관리로 처리하며 DB에서 사용자·토큰을 직접 삭제하지 않는다. 로컬 DB 전체 초기화가 정말 필요할 때만 확인 프롬프트가 있는 `just reset`을 사용한다.

## 운영 환경과 외부 콘솔

- 운영은 AWS Lightsail의 `porturun-production` SSH 별칭으로 접속하며, 저장소는 `/opt/porturun`입니다. 메인·인플루언서·기업 진입점은 각각 `porturun.com`, `influencer.porturun.com`, `advertiser.porturun.com`입니다.
- 로컬 설정은 `.env`, 운영 설정은 서버 전용 `/etc/porturun/production.env`입니다. 운영 비밀값을 로컬로 복사하지 않으며, 환경 파일은 `600` 권한으로 보호합니다.
- 배포는 PR을 `main`에 병합한 뒤 서버에서 `DEPLOY_ENV_FILE=/etc/porturun/production.env`, `RELEASE_TAG=<병합한 전체 SHA>`, `BACKUP_DIR=/var/backups/porturun`을 지정해 `scripts/production deploy`로 실행합니다. 이후 SHA·실제 컨테이너 이미지 ID·서비스 상태·공개 HTTPS 응답을 확인합니다.
- [Google Cloud Console](https://console.cloud.google.com/)은 Google 로그인과 YouTube Data·Analytics API를 관리합니다. OAuth 범위·콜백 URL·암호화 키는 현재 저장소 설정과 콘솔 등록값을 먼저 대조하며, 기존 토큰 암호화 키를 임의로 교체하지 않습니다.
- [Google Workspace 관리자](https://admin.google.com/)는 기업 인증·매칭 알림 메일을 관리합니다. SMTP는 `smtp-relay.gmail.com:587`, TLS, `noreply@porturun.com`이며 운영 서버 IP로 인증하므로 SMTP 아이디·비밀번호는 비웁니다. 로컬에 같은 설정이 있어도 허용 IP 밖에서는 발송할 수 없습니다. 개발 검증을 위해 릴레이 허용 범위를 넓히지 않습니다.
- [Google Search Console](https://search.google.com/search-console)과 [Naver Search Advisor](https://searchadvisor.naver.com/)는 `porturun.com`의 소유권·사이트맵·색인을 관리합니다. 제출 성공을 실제 색인·검색 노출로 간주하지 않습니다.
- 콘솔의 현재 설정을 먼저 확인하고 필요한 항목만 변경합니다. 로그인·본인 확인·권한 동의는 사용자가 직접 처리하며, 새 유료 자원·보안 허용 범위 변경·실제 메일 발송은 명시적으로 승인된 범위에서만 진행합니다.

## Git과 PR

- 별도 지시가 없으면 최신 `main`에서 `feat/`, `fix/`, `docs/` 등 작업 성격에 맞는 브랜치를 만듭니다.
- `main` 직접 push, force push, 우회 병합은 하지 않습니다.
- 검증 결과를 한국어 PR에 기록하고 기본적으로 merge commit으로 병합합니다.
- 병합 후 로컬 작업 브랜치만 삭제하며, 원격 브랜치는 명시 요청 없이 삭제하지 않습니다.
- 커밋 제목은 `[플래그] 한국어 현재형 요약` 형식으로 쓰고 마침표를 붙이지 않습니다.
- 플래그는 `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `build`, `ci`, `perf`, `revert` 중에서 선택합니다.

## 브라우저 활용 및 실사용 점검 (Browser Automation)

Use `agent-browser` for web automation. Run `agent-browser --help` for all commands.

Core workflow:

1. `agent-browser open <url>` - Navigate to page
2. `agent-browser snapshot -i` - Get interactive elements with refs (@e1, @e2)
3. `agent-browser click @e1` / `fill @e2 "text"` - Interact using refs
4. Re-snapshot after page changes
