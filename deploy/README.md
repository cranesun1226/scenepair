# 운영 배포

운영 서비스는 단일 호스트의 고정 PostgreSQL·Caddy와 blue/green 앱 슬롯으로 구성한다. 새 릴리스는 기존 앱이 응답하는 동안 이미지 빌드, 설정 검사, 온라인 DB 백업, 마이그레이션, 컨테이너 준비를 마친다. 세 도메인의 HTTPS 응답을 확인한 후 Caddy 설정을 reload하고 worker를 교체한다. 첫 구형 구성 전환 때는 Caddyfile 바인드 마운트가 이전 파일 inode를 가리킬 수 있어 Caddy 컨테이너를 한 번 교체한다. 이후 슬롯 전환은 Caddy 컨테이너를 유지한다.

메인·인플루언서와 광고주 도메인 개편은 [통합 인증의 도메인 전환](../docs/unified-home-auth.md#도메인-전환)을 따른다. 메인·인플루언서 URL은 같게, 광고주 URL은 별도로 설정하며 이전 호스트는 슬롯별 화면 리다이렉트와 복귀를 위해 유지한다.

## 업무별 운영 문서

| 작업 | 참조 |
| --- | --- |
| 릴리스·환경 변경·전환·rollback | 이 문서의 배포 전·후와 해당 전환 절차 |
| 관리자 MFA·복구·사람의 AWS 권한 | [보안과 접근 권한](security.md) |
| 결제 활성화·동의·환불·고객지원·대사 | [과금과 출시 운영](commerce.md) |
| 백업·알림 설치·호스트 복구·서버 이전 | [백업과 복구](recovery.md) |
| 기업 검수·로고·공개·가입 인계·삭제 | [기업 디렉터리 운영](advertisers.md) |
| 미연결 역제안·Slack 알림 | [제안 운영](proposals.md) |
| 스키마 단계·이전 슬롯·제한 복구 | [호환성과 복구](compatibility.md) |
| 캐시·쿼리·콘솔 성능 | [성능 관측](performance.md) |
| 서버 수집기 설치·승인·중지 | [수집기 운영](../ptr_django/automation/collector/README.md#서버-설치와-슬롯-전환) |

아래는 운영 방법이며 현재 배포·계약·승인 완료의 증거가 아니다. 작업할 때 활성 릴리스와 실제 설정·운영 기록을 확인한다. 명령은 별도 표시가 없으면 저장소 루트에서 실행한다. `python manage.py` 예시는 backend 컨테이너 내부 기준이며 운영에서는 `scripts/production manage <명령>`, 로컬에서는 `just manage <명령>`으로 실행한다.

## 인프라의 판단 배경

앱 슬롯 둘은 한 호스트와 같은 DB를 사용한다. blue/green의 목적은 앱 교체와 복귀이며 호스트 장애의 자동 복구가 아니다. 낮은 고정비와 운영 단순성을 유지하되 데이터 복원·외부 알림을 별도로 준비한다. 정상 백업 주기의 RPO 목표는 약 1시간이며 확정된 RTO나 고가용성 SLA를 약속한 구성은 아니다. [복구 절차](recovery.md#호스트-장애-복구와-서버-축소)에서 실제 백업 시점과 복원 결과를 확인한다.

공개 요청은 Caddy·gateway를 거친다. DB·앱 원점·조사 내부 API는 공개 진입점으로 사용하지 않는다. 웹서비스, 전용 수집기, 호스트 백업 도구는 서로 다른 자격 증명을 사용한다. 앱 교체 때는 기존 데이터·금융 기록·동의·worker 단일 실행을 보존한다. 환경별 실제 주소·자격 증명·승인 증빙은 저장소 밖에서 관리한다.

## 배포 전

운영 센터의 접속 경로는 `/vhxnfjsqnwkehlwk!/`이며 마지막 `/`를 생략하면 같은 경로로 이동한다. 기존 `/admin` 및 하위 경로는 404로 응답하고 새 주소를 안내하지 않는다. 경로를 변경할 때는 Django의 `config/admin_route.py`, 개발용 Nginx 설정과 릴리스 Nginx 템플릿과 Next.js의 서버 리라이트를 같은 릴리스에 반영한다. 새 경로를 `robots.txt`에 나열하지 않으며 관리자 HTML의 `noindex, nofollow`를 유지한다. 경로 변경은 접근 제어를 대체하지 않는다. 운영자에게 새 북마크를 전달하고, rollback 대상에도 동일한 관리자 경로와 [관리자 인증 보호](security.md#운영-센터-보안-초기-설정과-복구)가 포함되어 있는지 확인한다.

### 검사와 릴리스

검사는 [변경별 검사 기준](../docs/development.md#변경에-맞는-검증)으로 자동 선택한다. 모든 운영 릴리스의 두 전체 검사 요구와 고정된 과거 5개 버전 매트릭스는 폐지한다. 운영의 실제 직전 배포 SHA를 기준으로 계획을 확인한 뒤 한 번 실행한다.

```bash
scripts/verify-release --base <직전 배포 전체 SHA> --plan
scripts/verify-release --base <직전 배포 전체 SHA>
# Git 밖의 운영 설정도 바뀐 경우 두 명령에 --runtime-config를 추가한다.
```

일반 프런트엔드는 빠른 정적·단위 검사와 일반 릴리스 스모크·관련 E2E를 사용한다. 일반 백엔드는 백엔드 정적·변경 앱 테스트와 일반 릴리스 스모크를 사용한다. DB·인증·권한·금융·배포 호환성 경계·배포 스모크 실행 경로, 분류되지 않은 코드와 운영 환경 변경에만 전체 서비스 검사와 확장 스모크를 요구한다. 수집 보조 도구·문서만의 변경은 서비스 스모크와 웹서비스 배포를 자동 요구하지 않는다. 판별 결과와 관련 QA를 확인하며, 검증한 내용·환경·이미지가 같은 결과는 재사용하고 추가 변경에 영향을 받는 검사만 갱신한다.

`scripts/test-production`은 변경별 자동 선택만 제공한다. 일반 스모크는 격리 Docker 환경에서 현재와 실제 이전 SHA 하나의 이미지, 백업 복원·HTTPS·슬롯 전환·왕복 rollback·worker를 검사한다. 확장 스모크도 두 버전만 사용하며 확장/제거 DB 복원·제한 복구·인증 전환 실패·암호화 백업 복구를 한 번 추가한다. 이전 SHA는 임시 경로에 Git archive로 추출해 실제 소스로 빌드하고 원본 지문을 확인한다. 새 보호 관문과 호환되지 않는 이전 버전은 일반 rollback 성공으로 취급하지 않으며 확장 검사와 제한 복구 절차가 필요하다. 배포 자체의 환경·승인·백업·공개 응답·worker 검증은 모든 릴리스에서 유지한다. 전체 검사 안의 별도 production build는 통합 실행에서 생략하고 뒤따르는 스모크의 실제 슬롯 이미지 빌드로 확인해 같은 컴파일을 반복하지 않는다. merge commit으로 병합한 `main`의 전체 SHA만 배포한다.

배포 전 검사 4개와 마이그레이션 직후 검사 3개는 각각 `release_check preflight`, `release_check migrated`로 한 Django 프로세스에서 실행한다. 기존 검사 순서와 계약 불일치·인증·실결제 실패 조건을 유지하며 migration·cutover·rollback 시점의 실행 슬롯 보호 검사는 계속 새로 확인한다. 시작 중인 앱·gateway·수집기는 1초 간격으로 준비 상태를 확인하고 정상 실행 시 기존 healthcheck 간격·실패 임계값을 유지한다. `start_interval`을 지원하는 Docker Engine 25 이상과 기존 Compose override 구문을 지원하는 Compose v2가 필요하다. 시간·종료 코드는 화면과 OS 임시 디렉터리의 `timings.jsonl`에 기록하며 명령 인자·비밀 환경 값은 기록하지 않는다.

`automation.collector`는 별도 프로세스·서비스로 실행한다. 환경 원본은 공통 파일로 관리하되 Compose와 CLI는 수집 값·후보 등록 토큰만 전달하고 DB·관리자·결제 자격 증명은 넘기지 않는다. Admin 요청용 수집기는 공유 연구 볼륨을 보존하며 슬롯 전환에 연동한다. 실행·환경 경계는 [보조 도구 안내](../ptr_django/automation/README.md)를 따른다. 정기 실행을 추가할 때는 단일 실행 보장과 실패 관측을 별도로 검증한다.

구현 완료만으로 push·PR 공개·병합·운영 배포가 승인된 것은 아니며 현재 사용자 승인 범위를 확인한다. 최종 변경 상태의 검사 결과, 전체 HEAD SHA와 작업 트리 상태, 변경별로 필요한 독립 검토·사람 QA의 결과와 미확인 범위를 기록한다. 독립 검토는 DB·인증·권한·금융·배포 및 검사 실행 경로 변경에 적용하며 사람 QA는 자동 검사로 확인하지 못한 사용자 흐름이나 실제 제공자 확인이 필요할 때 추가한다. 변경이 추가되면 영향받는 검사와 검토를 갱신한다. 승인된 경우 검증한 작업 브랜치를 push하고 `main`을 대상으로 PR을 만든다. PR에는 변경 내용, 검사 결과, 마이그레이션과 환경 설정 영향을 기록한다. 병합 직전에 원격 `main`과 PR head를 다시 확인하고, 검사한 head를 `--match-head-commit`으로 지정해 `gh pr merge <PR 번호> --merge --match-head-commit <검사한 전체 SHA>`로 병합한다. squash·rebase 병합은 사용하지 않는다. 병합 후 `git fetch origin`으로 받은 `origin/main`의 전체 SHA를 배포 대상으로 고정한다.

운영 서버 `porturun-production`에서 실행 중 Compose 컨테이너의 `com.docker.compose.project.working_dir` label로 실제 릴리스 저장소를 확인한다. 현재 릴리스는 `/srv/porturun-company/release-<전체 SHA>` 형식이며 `/opt/porturun`을 고정 경로로 가정하지 않는다. 저장소·Docker 작업은 해당 운영 권한으로 실행한다. 실제 저장소에서 작업 트리, 디스크 공간, Docker 상태, `/etc/porturun/production.env` 존재·권한, 백업 경로를 확인한다. 비밀값은 출력하지 않는다. `BACKUP_DIR`은 저장소 밖의 절대 경로를 사용한다. 마이그레이션은 배포 중 이전 앱도 같은 DB를 사용하므로 확장 우선 방식으로 작성한다. 컬럼 삭제·이름 변경처럼 이전 앱과 호환되지 않는 변경은 별도 릴리스로 나눈다.

운영 저장소가 깨끗하고 병합된 `main`을 기준으로 준비됐는지 확인한다. 고정 SHA 릴리스 디렉터리는 그 SHA의 checkout 상태를 유지하며, 기존 branch checkout을 갱신하는 방식이라면 `git fetch origin`과 `git merge --ff-only origin/main`으로 갱신한다. HEAD가 고정한 병합 SHA와 일치하지 않으면 배포하지 않고 새 변경을 검토한다.

```bash
export DEPLOY_ENV_FILE=/etc/porturun/production.env
export BACKUP_DIR=/var/backups/porturun
export RELEASE_TAG="$(git rev-parse HEAD)"
scripts/production check
scripts/production deploy
```

배포 스크립트는 백업 파일을 검증하고 `COMPLETE` 표식을 만든다. 이미지와 작업 트리가 검증을 통과하지 못하거나 새 슬롯이 건강하지 않으면 기존 경로를 유지한다. 경로 전환 후 실패하면 호환되는 이전 경로와 worker를 복원한다. 광고주 전환 후 구 캠페인 코드로의 복귀는 차단한다.

## 환경 설정 동기화

로컬은 `.env.example`, 운영은 `deploy/production.env.example`을 기준으로 필요한 키와 기본값을 비교한다. 기존 환경 파일을 예시 파일로 덮어쓰지 않는다. 운영 파일은 저장소 밖에서 권한 `600`으로 백업한 뒤 필요한 항목만 수정하고, 백업도 같은 권한으로 보관한다. 비밀값·OAuth 앱·암호화 키·DB 비밀번호는 환경별 기존 값을 유지한다. 특히 YouTube 토큰 암호화 키를 바꾸면 저장된 연결 토큰을 읽지 못한다. `KAKAO_SIGNUP_TERMS_TAGS`는 실제 제공자 콘솔에 등록된 필수 약관 태그가 있을 때만 설정한다.

운영 Django와 worker는 환경 파일을 런타임에 읽는다. 프론트엔드의 `NEXT_PUBLIC_*`, 역할별 URL, Sentry 소스맵 설정은 이미지 빌드 때도 반영된다. Sentry 업로드 토큰은 Compose의 환경 기반 BuildKit secret으로 전달하고 빌드 명령에서만 사용한다. Docker의 `ARG`·`ENV`에 토큰을 저장하지 않으며 Django·worker 런타임에서는 빈 값으로 덮어쓴다. 토큰이 없거나 빈 값이면 기존처럼 소스맵 업로드를 생략할 수 있다. 환경 수정 후에는 `scripts/production check`와 정상 배포를 실행하여 앱·worker·프론트엔드 빌드를 함께 갱신한다. 컨테이너 `restart`만으로는 변경된 환경이 적용되지 않는다. 확인할 때는 키의 존재 여부와 설정 일치 여부만 출력하고 환경 파일·Compose 전체 설정·컨테이너 환경을 그대로 출력하지 않는다.

## 스테이징 외부 연동 확인

운영 계정·채널·메일함 대신 격리된 스테이징 DB와 전용 Kakao·Google 계정, 메일함, YouTube 채널을 사용한다. 배포 전 아래 사전 검사를 실행한다.

```bash
STAGING_PUBLIC_URL=https://example-staging.test \
STAGING_CREATOR_URL=https://creator.example-staging.test \
STAGING_ADVERTISER_URL=https://advertiser.example-staging.test \
scripts/check-staging-integrations
```

사전 검사는 HTTPS 진입점, 비로그인 세션과 OAuth 설정을 확인한다. Kakao callback은 `ptr_django/accounts/kakao.py`, Google callback은 `ptr_django/creators/google.py`가 각 `*_SITE_URL`에서 만든 URI를 제공자 콘솔 등록값과 대조한다. [인증 활성화](../docs/unified-home-auth.md#활성화-준비)도 함께 확인한다. 이메일 검증에는 스테이징의 `MATCHING_EMAIL_ENABLED`, `EMAIL_HOST`, `DEFAULT_FROM_EMAIL` 설정과 전용 수신함을 사용한다.

실제 사용자 흐름에서는 Kakao 가입·재로그인·취소, 광고주 이메일 확인·비밀번호 재설정, YouTube 연결·동기화·권한 철회·재연결을 확인한다. 인증 전 제한, 사용한 재설정 링크의 재사용 불가, 원문 토큰·개인정보가 Admin·로그에 노출되지 않는 상태를 확인한다. 결과에는 실행 일시, 배포 SHA, 단계별 성공 여부와 작업 ID만 기록한다.

로컬 자동 검증은 `just check`, `docker compose exec -T django python manage.py test accounts.tests_provider_integration`, `scripts/test-e2e`를 사용한다. E2E는 별도 Compose 프로젝트의 새 DB에 합성 QA 데이터를 만들고 종료 시 해당 테스트 볼륨만 제거한다.

## 배포 후

`scripts/production verify`로 Caddy, PostgreSQL, 활성 슬롯의 컨테이너·이미지 태그·완료된 DB 백업·세 공개 HTTPS 진입점·`/api/health/`를 확인한다. `/data/active-slot`과 `/data/previous-slot`은 Caddy 데이터 볼륨에 있다. 원격 Git HEAD도 배포한 `main`의 전체 SHA인지 확인한다. 배포 명령은 서비스 전환 과정에서 같은 검증을 실행한다. 주기적 확인은 [운영 백업·알림 구성](recovery.md#운영-백업알림-설치)으로 별도 설치한다.

앱 문제가 생기면 이전 앱과 현재 DB 스키마의 호환성을 확인한 뒤 `scripts/production rollback`을 실행한다. 이 명령은 이전 슬롯이 살아 있고 건강할 때 경로와 worker를 되돌린다. DB 마이그레이션은 자동으로 되돌리지 않는다. 이미 기록된 백업은 별도 복구 판단에 사용한다.

이전 앱 슬롯은 빠른 복귀를 위해 유지한다. 다음 배포 때 비활성 슬롯에 새 이미지를 올린다. 배포 및 백업 명령은 같은 환경 파일의 lock을 사용하므로 동시 실행하지 않는다.

## 공개 HTTPS 확인

`check-public`의 읽기 전용 HTTPS 검사는 Caddy 기동 중 일시적인 TLS 오류도 최대 5회, 재시도 시작 기준 60초 이내에 재시도한다. TLS 검증을 우회하지 않으며 지속적인 실패나 릴리스 헤더 불일치는 배포 중단·이전 경로 복원을 유발한다.

스키마·인증·과금·공식 자료 검수의 이전 슬롯 조건과 제한 복구는 [호환성 안내](compatibility.md)를 따른다. 호스트 장애와 DB 복원은 [백업·복구 안내](recovery.md)를 따른다.


## 검증 증거 보관

작업 중 로그·스크린샷·패치는 OS 임시 디렉터리를 사용하고 저장소 루트에 `output/`을 만들지 않는다. 임시 경로는 OS 정리로 사라질 수 있으므로 출시·복구 완료의 장기 근거로 삼지 않는다.

| 자료 | 보관 위치와 정리 |
| --- | --- |
| 탐색·중간 검사 로그, 미채택 화면 캡처 | OS 임시 디렉터리. 민감 값 제거 후 작업 종료 시 정리 |
| 출시·복구 판단에 채택한 검사 결과·QA·승인 참조 | 저장소 밖의 접근 제한된 지속 보관 위치. 릴리스 또는 사고 식별자로 묶고 보관 책임자·종료 시점을 지정 |
| DB 백업·복호화 키·금융·동의·개인정보 감사 | 각 운영 보존·권한 정책을 적용. 일반 검증 산출물 정리로 삭제하지 않음 |

보관할 결과에는 전체 SHA, 미커밋 diff의 지문 또는 보호된 패치 참조, 실행 명령·환경 구분·시각·결과·미확인 범위와 승인 기록의 참조를 남긴다. 비밀 환경 파일·토큰·개인정보 원문을 결과 묶음에 복제하지 않는다. 필요한 패치·화면 자료도 비밀값과 개인정보가 없는지 확인한다.

운영자는 승인된 지속 보관 위치와 접근 권한·보관 기한을 확인하고 최종 결과를 옮긴 뒤 읽기 가능한지 검증한다. 보관 위치가 준비되지 않았다면 완료 기록에 미보관 상태와 임시 경로를 명시하고 정리가 필요한 책임을 남긴다. 임의의 외부 공유 서비스에 업로드하지 않는다. 저장소에는 결과 요약과 보호된 증거 식별자만 남긴다.
