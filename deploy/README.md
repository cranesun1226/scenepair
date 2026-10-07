# 운영 배포

운영 서비스는 단일 호스트의 고정 PostgreSQL·Caddy와 blue/green 앱 슬롯으로 구성한다. 새 릴리스는 기존 앱이 응답하는 동안 이미지 빌드, 설정 검사, 온라인 DB 백업, 마이그레이션, 컨테이너 준비를 마친다. 세 도메인의 HTTPS 응답을 확인한 후 Caddy 설정을 reload하고 worker를 교체한다. 첫 구형 구성 전환 때는 Caddyfile 바인드 마운트가 이전 파일 inode를 가리킬 수 있어 Caddy 컨테이너를 한 번 교체한다. 이후 슬롯 전환은 Caddy 컨테이너를 유지한다.

## 업무별 운영 문서

| 작업 | 참조 |
| --- | --- |
| 릴리스·환경 변경·전환·rollback | 이 문서의 배포 전·후와 해당 전환 절차 |
| 관리자 MFA·복구·사람의 AWS 권한 | [보안과 접근 권한](security.md) |
| 결제 활성화·동의·환불·고객지원·대사 | [과금과 출시 운영](commerce.md) |
| 백업·알림 설치·호스트 복구·서버 이전 | [백업과 복구](recovery.md) |
| 기업 등록·연락·가입 인계·서버 수집기 | 이 문서의 기업 운영·Admin 수집기 절차 |

아래는 운영 방법이며 현재 배포·계약·승인 완료의 증거가 아니다. 작업할 때 활성 릴리스와 실제 설정·운영 기록을 확인한다. 명령은 별도 표시가 없으면 저장소 루트에서 실행한다.

## 인프라의 판단 배경

앱 슬롯 둘은 한 호스트와 같은 DB를 사용한다. blue/green의 목적은 앱 교체와 복귀이며 호스트 장애의 자동 복구가 아니다. 낮은 고정비와 운영 단순성을 유지하되 데이터 복원·외부 알림을 별도로 준비한다. 정상 백업 주기의 RPO 목표는 약 1시간이며 확정된 RTO나 고가용성 SLA를 약속한 구성은 아니다. [복구 절차](recovery.md#호스트-장애-복구와-서버-축소)에서 실제 백업 시점과 복원 결과를 확인한다.

공개 요청은 Caddy·gateway를 거친다. DB·앱 원점·조사 내부 API는 공개 진입점으로 사용하지 않는다. 웹서비스, 전용 수집기, 호스트 백업 도구는 서로 다른 자격 증명을 사용한다. 앱 교체 때는 기존 데이터·금융 기록·동의·worker 단일 실행을 보존한다. 환경별 실제 주소·자격 증명·승인 증빙은 저장소 밖에서 관리한다.

## 배포 전

운영 센터의 접속 경로는 `/vhxnfjsqnwkehlwk!/`이며 마지막 `/`를 생략하면 같은 경로로 이동한다. 기존 `/admin` 및 하위 경로는 404로 응답하고 새 주소를 안내하지 않는다. 경로를 변경할 때는 Django의 `config/admin_route.py`, 개발용 Nginx 설정과 릴리스 Nginx 템플릿과 Next.js의 서버 리라이트를 같은 릴리스에 반영한다. 새 경로를 `robots.txt`에 나열하지 않으며 관리자 HTML의 `noindex, nofollow`를 유지한다. 경로 변경은 접근 제어를 대체하지 않는다. 운영자에게 새 북마크를 전달하고, rollback 대상에도 동일한 관리자 경로와 [관리자 인증 보호](security.md#운영-센터-보안-초기-설정과-복구)가 포함되어 있는지 확인한다.

### 운영 센터 보안 초기 설정과 복구

[운영 센터 보안 초기 설정과 복구](security.md#운영-센터-보안-초기-설정과-복구) 절차를 따른다.

### 검사와 릴리스

GitHub Actions가 아닌 로컬 Docker 환경에서 다음 검사를 모두 통과시킨다.

```bash
just check
scripts/test-production
```

`just check`는 백엔드 검사·테스트와 프론트엔드 타입체크·단위 테스트·production build, 네트워크와 인증 파일이 없는 보조 도구·운영 백업 테스트를 실행한다. `scripts/test-production`은 실제 배포 명령으로 HTTPS, 백업 복원, 슬롯 전환, rollback을 격리된 Docker 환경에서 검사한다. 새 운영 백업 도구도 해당 테스트 DB를 dump하고, 네트워크가 없는 임시 PostgreSQL에 복원한 뒤 암호화·다운로드 검증·복호화 후 재복원을 확인한다. merge commit으로 병합한 `main`의 전체 SHA만 배포한다.

개발 중에는 `just check-fast`, 변경한 테스트를 지정한 `just test-backend`, `scripts/test-production --current`를 사용할 수 있다. `--current`는 과거 버전 5개의 호환성·제한 복구 반복만 제외하며 현재 버전의 백업 복원·슬롯 전환·rollback·HTTPS·worker·통합 인증 검사는 유지한다. PR 전에는 옵션 없는 `scripts/test-production` 또는 `--full`로 과거 버전까지 검증한다. 기본 전체 관문을 빠른 검사 결과로 대체하지 않는다. 실행 단계의 시간·종료 코드는 화면과 OS 임시 디렉터리의 `timings.jsonl`에 기록하며 명령 인자·비밀 환경 값은 기록하지 않는다.

`automation.collector`의 수동 보조 도구는 웹서비스 운영 환경을 공유하지 않는다. Admin 요청용 광고주 수집기만 전용 환경 파일·공유 작업 볼륨을 가진 별도 서비스로 슬롯 전환에 연동한다. 보조 도구 실행은 [별도 안내](../ptr_django/automation/README.md)를 따르고, 웹서비스 환경 파일이나 DB·배포 자격 증명을 재사용하지 않는다. 정기 실행을 추가할 때는 단일 실행 보장과 실패 관측을 별도로 검증한다.

구현 완료만으로 push·PR 공개·병합·운영 배포가 승인된 것은 아니며 현재 사용자 승인 범위를 확인한다. 최종 변경 상태의 검사 결과, 전체 HEAD SHA와 작업 트리 상태, 독립 검토 및 사람의 QA 결과·미확인 범위를 기록한다. 변경이 추가되면 영향받는 검사와 검토를 갱신한다. 승인된 경우 검증한 작업 브랜치를 push하고 `main`을 대상으로 PR을 만든다. PR에는 변경 내용, 검사 결과, 마이그레이션과 환경 설정 영향을 기록한다. 병합 직전에 원격 `main`과 PR head를 다시 확인하고, 검사한 head를 `--match-head-commit`으로 지정해 `gh pr merge <PR 번호> --merge --match-head-commit <검사한 전체 SHA>`로 병합한다. squash·rebase 병합은 사용하지 않는다. 병합 후 `git fetch origin`으로 받은 `origin/main`의 전체 SHA를 배포 대상으로 고정한다.

운영 서버 `porturun-production:/opt/porturun`에서 작업 트리, 디스크 공간, Docker 상태, `/etc/porturun/production.env` 존재·권한, 백업 경로를 확인한다. 비밀값은 출력하지 않는다. `BACKUP_DIR`은 저장소 밖의 절대 경로를 사용한다. 마이그레이션은 배포 중 이전 앱도 같은 DB를 사용하므로 확장 우선 방식으로 작성한다. 컬럼 삭제·이름 변경처럼 이전 앱과 호환되지 않는 변경은 별도 릴리스로 나눈다.

운영 저장소가 깨끗한 `main`인지 확인한 뒤 `git fetch origin`과 `git merge --ff-only origin/main`으로 갱신한다. HEAD가 고정한 병합 SHA와 일치하지 않으면 배포하지 않고 새 변경을 검토한다.

```bash
export DEPLOY_ENV_FILE=/etc/porturun/production.env
export BACKUP_DIR=/var/backups/porturun
export RELEASE_TAG="$(git rev-parse HEAD)"
scripts/production check
scripts/production deploy
```

배포 스크립트는 백업 파일을 검증하고 `COMPLETE` 표식을 만든다. 이미지와 작업 트리가 검증을 통과하지 못하거나 새 슬롯이 건강하지 않으면 기존 경로를 유지한다. 경로 전환 후 실패하면 호환되는 이전 경로와 worker를 복원한다. 광고주 전환 후 구 캠페인 코드로의 복귀는 차단한다.

## 광고주 중심 전환의 세 릴리스

캠페인 제거는 기본 `deploy`에서 한 번에 실행하지 않는다. `advertiser_schema`는 마이그레이션 단계와 계정·채널·단가·동의·분석의 건수·SHA256 지문을 출력한다. 원본 연락처나 인증 정보는 출력하지 않는다. 확장 전 활성 Django에서 해당 명령을 사용할 수 없다면 새 이미지의 일회성 컨테이너로 읽기 전용 기준을 기록한다. 운영의 기존 캠페인·상담·광고주 관계가 없는 제안·문의가 발견되면 전환은 중단된다. 이관 계획을 보완하고 기존 데이터를 보존한다.

1. 확장 릴리스의 병합된 `main` SHA에서 `scripts/production expand`를 실행한다. 검증된 백업 후 `matching.0038`까지만 적용하며 공개 경로는 바꾸지 않는다. 승인 광고주·채널·가격·동의·로고의 보존 기준과 백업 복원을 확인한다.
2. 호환 코드 릴리스의 병합된 SHA에서 `scripts/production deploy transition`을 실행한다. `0039`는 공통 광고주를 이관하고 구 테이블·컬럼을 남긴다. 첫 전환에서 구 코드가 실행 중이면 Caddy의 503 점검 응답과 구 Django·worker 정지로 동시 캠페인 쓰기를 막는다. 마이그레이션 후 준비된 새 슬롯으로 전환한다. 전환 스키마 적용 후 실패하면 구 코드로 돌아가지 않고 점검 상태를 유지한다. 호환 릴리스를 정방향으로 다시 배포한다.
3. 실제 운영 등록 → 역제안 → 연락 → 가입 인계 → 조건 승인 → 제작·검수 → 정산을 확인한다. `deploy transition`을 다시 실행해 두 슬롯과 해당 worker 이미지 모두 호환 코드로 확보하고 지원하는 이전 슬롯의 rollback을 확인한다. 접수 대기·미전달·연락 예정·알림 실패·인가 오류를 운영 대시보드에서 점검한다.
4. 제거 릴리스의 병합된 SHA에서 `scripts/production deploy contract`를 실행한다. 두 슬롯의 `advertiser-compatible-v1` 응답과 worker 이미지 일치를 확인한 후 `0040`을 적용한다. 남아 있는 legacy Django·worker 컨테이너는 퇴역한 뒤 제거해야 한다. 예전 캠페인·상담 데이터가 한 건이라도 있으면 삭제를 차단한다. 개별 협업 금액의 호환 트리거는 유지한다.

모든 단계에서 저장소 밖의 백업, 실제 복원 검사와 보존 지문 비교를 수행한다. 단계별 명령은 적용한 스키마의 `post_migrate` 신호도 실행해 새 Admin 권한과 운영 그룹을 동기화하며 기존 그룹 회원은 보존한다. 기본 `deploy`는 전환 단계까지 적용하며, 제거 완료 DB에서는 과거 단계를 역으로 실행하지 않는다. `rollback`은 전환 후 데이터를 읽을 수 있는 이전 슬롯만 허용한다. DB 마이그레이션을 자동으로 되돌리지 않는다. `scripts/test-production`은 세 단계의 백업 복원·운영 권한과 전환·제거 뒤 호환 슬롯 rollback을 임시 프로젝트에서 검사한다.

## 광고주 크레딧의 확장·테스트·운영 전환

[광고주 크레딧의 확장·테스트·운영 전환](commerce.md#광고주-크레딧의-확장테스트운영-전환) 절차를 따른다.

## 사업자 정보·동의·유료 출시 조건

[사업자 정보·동의·유료 출시 조건](commerce.md#사업자-정보동의유료-출시-조건) 절차를 따른다.

## 회원과 사업자 심사

[회원과 사업자 심사](commerce.md#회원과-사업자-심사) 절차를 따른다.

## 활성화와 중지

[활성화와 중지](commerce.md#활성화와-중지) 절차를 따른다.

## 환불·고객지원·대사

[환불·고객지원·대사](commerce.md#환불고객지원대사) 절차를 따른다.

## 동의 철회·파기·복구

[동의 철회·파기·복구](commerce.md#동의-철회파기복구) 절차를 따른다.

## 기업 수집·연락·가입 인계

### 미가입 기업 등록

운영 관리자는 Django Admin의 **광고주 기업**에서 기업 정보·선택적 로고·광고 근거 URL과 확인일을 입력한다. 저장하면 초안으로 남으며, **공개 미리보기 → 기업 공개**에서 확인 후 인플루언서 탐색에 노출한다. 운영 등록 기업은 공식 사이트와 광고 근거가 최소 한 개 필요하고 내부 연락처·메모는 공개하지 않는다. 공개 중인 정보는 저장 즉시 반영되며, 마지막 광고 근거를 지우려면 먼저 사유를 기록해 비공개 처리한다.

동일 기업이 가입·승인되면 **가입 계정 연결**에서 기업명과 사이트를 비교하고 사유를 기록한다. 연결 후에도 같은 기업 ID·공개 정보·제안·대화를 유지한다. 연결 해제 후에는 비공개 상태로 남으므로 다시 검수·공개해야 한다. 운영 조회자는 정보와 이력만 확인할 수 있다. `just qa-seed`에는 공개된 조사 브랜드 예시가 포함되며, QA 운영 계정으로 등록한 기업은 시드 재실행 시 초기화된다.

기업 영구 삭제의 대상 제한·감사 보존·출시 전 확인은 [기업 삭제 안내](../docs/directory-removal-local.md)를 따른다.

### 수집과 연락

`automation.collector`에서 기록한 시트를 UTF-8 CSV로 내보내고 Admin의 **수집 영상 검수 → CSV 가져오기**에서 미리보기 후 가져온다. 영상URL/videoId, 영상제목, 채널명, 게시일, 수집일시, 추정광고주, 근거발췌 열을 사용한다. BOM·광고주 미상·복수 추정값도 후보로 보관한다. 같은 영상의 재가져오기는 검수 결과를 덮어쓰지 않는다. 공식 사이트와 실제 광고주를 수동 확인해 기존 기업에 연결하거나 기업 초안을 만들고, 로고·소개·제품·광고 근거를 검수한 뒤 별도로 공개한다. 후보 생성은 자동 공개나 외부 발송을 수행하지 않는다.

공통 기업 목록의 진행 중 역제안·미전달·다음 연락과 제안 담당자를 확인한다. 실제 메일·전화·문의 폼 연락 후 **기업 연락 기록**에 시각·회신·후속 연락을 기록한다. 공개 안내에는 연락처와 회신 원문을 넣지 않는다. 전달을 기록하기 전에는 접수 상태이며 검토 기한이 없다. 실제 전달부터 14일 검토 기한을 적용한다. 미가입 기업에 보내는 자료는 해당 제안에서 동의한 제안 정보와 공개 채널 정보로 제한한다. 비공개 분석 자료는 승인 계정과 기존 제안 공유 조건을 모두 충족한 콘솔에서만 조회한다.

기업 가입 시 광고주 인증 화면에서 공식 사이트·기업 실체를 확인하고 기존 공통 기업을 명시적으로 지정한다. 이름·이메일 도메인으로 자동 연결하지 않는다. 같은 기업 UUID와 제안·대화·첨부·읽음 위치를 유지하며 내부 연락 기록은 담당자 콘솔에 공개하지 않는다. 가입·인증 전 최종 조건 승인과 제작 시작은 서버가 거부한다. 운영은 기업 이름을 가장한 메시지 대신 포투런 명의의 진행 기록을 사용한다.

미연결 기업의 운영 대기함·Slack 알림 설정·호환 마이그레이션·배포 경계는 [미연결 역제안 운영](../docs/unlinked-proposal-operations.md)을 따른다.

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

사전 검사는 HTTPS 진입점, 비로그인 세션과 OAuth 설정을 확인한다. 실제 callback URI가 각각 `/api/auth/kakao/callback/`, `/api/auth/google/callback/`인지 제공자 콘솔에서도 확인한다. 이메일 검증에는 스테이징의 `MATCHING_EMAIL_ENABLED`, `EMAIL_HOST`, `DEFAULT_FROM_EMAIL` 설정과 전용 수신함을 사용한다.

실제 사용자 흐름에서는 Kakao 가입·재로그인·취소, 광고주 이메일 확인·비밀번호 재설정, YouTube 연결·동기화·권한 철회·재연결을 확인한다. 인증 전 제한, 사용한 재설정 링크의 재사용 불가, 원문 토큰·개인정보가 Admin·로그에 노출되지 않는 상태를 확인한다. 결과에는 실행 일시, 배포 SHA, 단계별 성공 여부와 작업 ID만 기록한다.

로컬 자동 검증은 `just check`, `docker compose exec -T django python manage.py test accounts.tests_provider_integration`, `scripts/test-e2e`를 사용한다. E2E는 별도 Compose 프로젝트의 새 DB에 합성 QA 데이터를 만들고 종료 시 해당 테스트 볼륨만 제거한다.

## 광고주 시청자 분석 출시 게이트

[광고주 시청자 분석 출시 게이트](commerce.md#광고주-시청자-분석-출시-게이트) 절차를 따른다.

## 배포 후

`scripts/production verify`로 Caddy, PostgreSQL, 활성 슬롯의 컨테이너·이미지 태그·완료된 DB 백업·세 공개 HTTPS 진입점·`/api/health/`를 확인한다. `/data/active-slot`과 `/data/previous-slot`은 Caddy 데이터 볼륨에 있다. 원격 Git HEAD도 배포한 `main`의 전체 SHA인지 확인한다. 배포 명령은 서비스 전환 과정에서 같은 검증을 실행한다. 주기적 확인은 [운영 백업·알림 구성](recovery.md#운영-백업알림-설치)으로 별도 설치한다.

앱 문제가 생기면 이전 앱과 현재 DB 스키마의 호환성을 확인한 뒤 `scripts/production rollback`을 실행한다. 이 명령은 이전 슬롯이 살아 있고 건강할 때 경로와 worker를 되돌린다. DB 마이그레이션은 자동으로 되돌리지 않는다. 이미 기록된 백업은 별도 복구 판단에 사용한다.

이전 앱 슬롯은 빠른 복귀를 위해 유지한다. 다음 배포 때 비활성 슬롯에 새 이미지를 올린다. 배포 및 백업 명령은 같은 환경 파일의 lock을 사용하므로 동시 실행하지 않는다.

## 단일 호스트 장애 범위

[단일 호스트 장애 범위](recovery.md#단일-호스트-장애-범위) 절차를 따른다.

## 운영 백업·알림 설치

[운영 백업·알림 설치](recovery.md#운영-백업알림-설치) 절차를 따른다.

## 사람의 운영 권한

[사람의 운영 권한](security.md#사람의-운영-권한) 절차를 따른다.

## 호스트 장애 복구와 서버 축소

[호스트 장애 복구와 서버 축소](recovery.md#호스트-장애-복구와-서버-축소) 절차를 따른다.

## 구버전 앱으로 롤백할 때

광고주 조사 테이블은 별도 `advertiser_research` 앱의 확장 마이그레이션으로 추가한다.
`matching.0038`에 의존하므로 기존 확장·전환·제거 단계와 함께 적용되며 `0040` 제거를 앞당기지 않는다.
수집기의 네이버·YouTube 인증값은 웹서비스 배포 환경에 추가하지 않는다.
조사 ZIP 가져오기·검수·공개는 Admin의 표준 운영 관리자 권한을 사용한다.
YouTube API 사본은 최소 일 단위 운영 점검에서 `python manage.py expire_advertiser_research`를 실행해 정리한다.
외부 요청은 하지 않으며 독립 기업 자료·사람이 확인한 근거와 기업 공개 상태를 유지한다.
수집기 작업 저장소·ZIP·보완 JSON의 만료 정리는 [수집기 운영 절차](../ptr_django/automation/collector/README.md)를 따른다.

`scripts/production rollback`은 앱 경로와 worker를 이전 슬롯으로 돌릴 뿐 데이터베이스 마이그레이션을 역으로 실행하지 않는다.

- 광고주 전환 후에는 `advertiser-compatible-v1`을 지원하는 이전 슬롯으로만 돌아갈 수 있다. 캠페인을 요구하는 버전으로의 롤백은 차단한다.
- 개별 제안 보수의 단일가·범위 호환 필드와 `matching_proposed_fee_bridge` 트리거는 유지한다. `0040`은 캠페인 전용 `matching_pitch_offer_guard`를 제거하며, 기업·채널별 진행 중 제안의 중복은 새 DB 제약과 서버 잠금으로 제한한다.
- DB 컬럼, 기본값, 호환 트리거를 제거하기 전에는 지원하는 이전 슬롯이 해당 필드를 더 이상 읽거나 쓰지 않는지 확인한다. 앱 오류는 우선 전진 수정으로 복구하고 DB 복원은 백업 시점과 데이터 유실 범위를 확인한 뒤 별도로 결정한다.

## 공개 HTTPS 확인

`check-public`의 읽기 전용 HTTPS 검사는 Caddy 기동 중 일시적인 TLS 오류도 최대 5회, 재시도 시작 기준 60초 이내에 재시도한다. TLS 검증을 우회하지 않으며 지속적인 실패나 릴리스 헤더 불일치는 배포 중단·이전 경로 복원을 유발한다.

## 캐시·연결·쿼리 관측 운영

- Redis는 `compose.production.yml`의 고정 서비스다. 세션(`cached_db`), 읽기 전용 집계, 협업방 변경 신호가 사용하며 장애 시 DB로 폴백하므로 앱은 유지된다. 운영 환경 파일에 `REDIS_URL`을 두지 않으면 기본 주소(`redis://redis:6379/0`)를 사용한다.
  - 협업방 SSE는 2초마다 변경 신호를 확인하고, 변경이 없으면 6초마다 DB 권한·메시지를 재검사한다. 변경 신호는 트랜잭션 커밋 후에만 기록하며 본문·권한을 캐시하지 않는다. Redis 장애·미설정 시 기존 2초 DB 조회로 돌아간다. 구 슬롯의 직접 기록·일괄 기록도 6초 재검사로 회수한다.
  - 브라우저 보조 조회는 SSE 연결 중 60초, 연결 실패 시 15초이며 읽음·협업 상태 변경도 SSE로 갱신한다. 서버는 8초마다 heartbeat를 보내며 브라우저는 15초 동안 신호가 없거나 연결이 종료되면 즉시 권한·증분 조회 후 재접속한다. heartbeat가 없는 구 슬롯도 이 복구 조회로 호환한다.
- Django는 ASGI에서 영속 연결 대신 psycopg 풀(`DB_POOL`, 기본 켜짐)을 사용한다. 프로세스당 `DB_POOL_MAX_SIZE`(기본 10) 연결까지만 열며, 워커 증설 때는 합이 PostgreSQL `max_connections`를 넘지 않게 조절한다. 문장 타임아웃(`DB_STATEMENT_TIMEOUT_MS`, 기본 30000)은 장시간 마이그레이션 전에만 높인다.
- 쿼리별 통계는 `pg_stat_statements`로 모은다. 마이그레이션 0029가 확장을 켜지만 `shared_preload_libraries` 변경은 DB 재시작 후 적용되므로 점검 시간에 `compose.production.yml`의 postgres를 재시작한다. 느린 SQL은 다음 쿼리로 확인한다.

```sql
SELECT query, calls, total_exec_time, mean_exec_time, rows
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 20;
```

## 콘솔 성능 확인과 복구

앱 PostgreSQL 연결은 `DB_JIT=False`를 기본으로 짧은 조회의 JIT 컴파일 비용을 피한다. 기존 연결 옵션·statement timeout·풀 설정은 함께 유지한다. 복구가 필요하면 운영 환경 파일에 `DB_JIT=True`를 설정하고 정상 배포로 Django와 worker 연결을 교체한다. DB 전체의 JIT 설정이나 다른 클라이언트의 연결은 바꾸지 않는다.

API의 `Server-Timing`은 전체 처리(`app`), DB 실행(`db`), JSON 직렬화(`serialize`)를 밀리초로 구분한다. SSR 세션 확인은 HTML 응답의 `auth`로 확인한다. Sentry 트레이스에는 라우트 템플릿·시간·쿼리 수·상태·응답 크기만 남기며 SQL·바인딩·사용자·본문을 제거한다. 브라우저의 `console_panel_painted`, `console_panel_ready`, `web_vital`은 고정 화면명과 시간·LCP·INP·CLS·기기 구분만 수집한다. PostHog 가명 식별자가 연결되는 이벤트를 익명 자료로 설명하지 않는다. 선택 동의와 실제 처리업체 근거는 [과금·개인정보 운영](commerce.md#동의-철회파기복구)을 따른다. URL 쿼리와 개인·채널 식별자는 성능 이벤트에 넣지 않는다. PostHog SDK는 첫 페인트 뒤에 준비하고 식별·리셋·초기 이벤트의 순서를 유지한다.

`/api/{business|matching}/workspace/`는 요약·필터·커서 페이지를 제공한다. 구 목록 API와 파라미터 없는 대화방·대시보드 응답은 이전 클라이언트와 rollback을 위해 유지한다. 대화 목록은 가시적인 채팅 화면에서 30초마다, 활성 문의방은 5초마다 확인한다. 숨겨진 탭은 조회·SSE를 중단하고 복귀 시 증분 조회한다. 재사용 자료는 현재 세션의 메모리에만 두며 로그아웃·권한 오류·동의 철회·열람 만료 시 보호된 상태를 폐기한다.

대표 데이터 측정은 외부 자격 증명이 없는 별도 PostgreSQL 17 프로젝트와 Django 테스트 DB에서 `PERFORMANCE_BENCHMARK=1 python manage.py test matching.tests_workspace_benchmark.WorkspaceBenchmark.test_representative_data`로 실행한다. `PERFORMANCE_REPORT_PATH`를 지정하면 화면명·건수·처리 시간·SQL 수·메시지 객체 적재량·Python peak 메모리·응답 크기만 JSON으로 저장한다. 운영 DB에 테스트 자료를 넣지 않는다.

배포 직후와 24시간·72시간에 같은 라우트·기기·대표 표본으로 API p95, 오류율, DB 풀 대기, CPU·메모리, worker 처리 상태를 비교한다. 주요 조회 p95 200ms·탐색 300ms, 탭 피드백 100ms·재사용 목록 300ms, 모바일·PC p75 LCP 2.5초·INP 200ms·CLS 0.1을 기준으로 삼는다. 운영 표본이 적으면 실험실 결과와 구분한다. 권한·계약 회귀, 비교 가능한 p95의 20% 이상 악화 또는 오류율 증가가 확인되면 위의 호환 슬롯 rollback 절차를 따른다. 증설은 개선 후에도 지속되는 자원 포화와 지연의 상관관계가 확인될 때 판단한다.

## Admin 광고주 발굴 수집기

`ADVERTISER_RESEARCH_ENABLED=False` 상태로 확장 스키마·검수 화면·내부 API를 먼저 배포한다.
`ADVERTISER_RESEARCH_TOKEN`에는 새 수집 전용 무작위 인증값(32자 이상)을 설정한다. DB·관리자 비밀번호를 재사용하지 않는다.
수집 값(별도의 YouTube 수집 키, 네이버 검색 키, 기존 정책 승인 옵션)은 `production.env`의 광고주 발굴 수집기 항목에 저장한다.
`compose.release.yml`은 이 값과 `ADVERTISER_RESEARCH_TOKEN`만 수집기 컨테이너에 전달하며 DB·관리자·결제 값은 넘기지 않는다.
이전 `/etc/porturun/advertiser-collector.env`를 쓰던 서버는 배포 전에 값을 `production.env`로 옮기고(`RESEARCH_API_TOKEN` 제외),
`ADVERTISER_COLLECTOR_ENV_FILE` 항목을 지운다. 이전 파일은 rollback 기간 동안 권한 600으로 보관한다. 토큰·API 키는 로그·Git·채팅에 출력하지 않는다.

검수 기능은 기존 관리자 MFA·운영 관리자 그룹을 사용한다. 기능 비활성 상태에서도 기존 후보 검수는 가능하다.
내부 API `/internal/advertiser-research/v1/`은 전용 토큰을 요구하고 모든 공개 Nginx 경로에서 404로 차단된다.
수집기는 해당 릴리스의 Django 내부 주소만 사용하며 기계 토큰으로 확정·제외·기업 공개를 실행할 수 없다.

격리 검사 후 병합된 main의 전체 SHA로 배포한다. 설정과 공식 API 승인 범위를 확인한 뒤 기능을 true로 설정하고 같은 배포 절차를 실행한다.
배포 스크립트는 이전 수집기를 중지한 후 새 슬롯의 수집기 이미지와 내부 API 인증을 확인하고 시작한다.
일반 rollback은 복귀 슬롯의 `advertiser-purpose-guard-v1` 지원을 먼저 검사한다. 수집기의 enabled/PPL 버전 2만으로 목적별 관문을 보장하지 않는다. 관문 없는 구버전은 일반 rollback에서 거부하며 아래의 명시적 제한 복구만 가능하다.
공유 이름의 `${DEPLOY_PROJECT}-advertiser-research` 볼륨은 슬롯 교체·rollback 중 삭제하지 않는다.
`ADVERTISER_RESEARCH_ENABLED=False`로 다시 배포하면 새 수집을 끄고 기존 후보·검수 결과는 보존한다.

수집기는 내부 claim/heartbeat에 판정 버전과 기존 `YOUTUBE_EXTRACTION_APPROVED` 상태를 보고한다.
최근 240초 내 준비 보고·판정 버전 2·승인 true가 모두 확인되어야 새 수집/이어하기가 가능하다.
기존 정책 승인 설정을 임의 변경하지 않는다. 구버전 작업·배치는 차단하고 새 작업만 수동 시작한다.
상세 조회 수와 고지를 통과한 PPL 영상 수, 검수 후보 수, 확정 기업 수를 따로 확인한다.

기존 자동 수집의 미검수 후보는 백업 후 아래 명령으로 먼저 사전 점검한다. 구버전의 `--legacy-job`은 자동 배치 수신 기록,
요청자·생성 기간·수집 경로와 수동 가져오기 부재로 출처를 확인한다. 사람이 검수/수정했거나 기업·광고 근거에 연결된 자료와
출처 불명 자료는 보호한다. 동일 점검 지문으로만 적용하며 후보·제안 잠금 후 상태를 다시 확인한다.

```bash
python manage.py clean_unreviewed_ppl --actor <운영자명> --legacy-job <기존-작업-UUID>
python manage.py clean_unreviewed_ppl --actor <운영자명> --legacy-job <기존-작업-UUID> --apply --expected-digest <사전점검-digest>
```

삭제는 부적합 미검수 후보와 연결 원문·제안에 한정한다. 기업·사람의 기록·작업 체크포인트는 삭제하지 않는다.
구버전 수집기 임시 자료는 기존 30일 만료를 유지하며 해당 작업을 재개하거나 배치를 재전송하지 않는다.

운영자는 Admin에서 새 수집을 실행해 ZIP 없이 결과가 쌓이는지 확인한다. 부분 완료·중단은 자동 재실행하지 않고 이어하기를 누른다.
운영에서 새 영상 100건을 실제 재생·검수하고 브랜드 식별률, 공식 기업 확인률, 제외 사유, 영상당 검수 시간,
확정 광고주 기업 수를 기록한다. 자동 테스트 표본은 이 사람 검수를 대체하지 않는다.
matching-worker는 수집을 쉬는 동안에도 시간 단위로 Django API 사본을 만료 처리하고, 별도 수집기는 로컬 원문·ZIP·전송 대기 자료를 정리한다.
수집기 밖으로 복사한 자료는 기존 보관 절차에 따라 기한 내 정리한다.

100건 검수 기록은 서로 다른 새 영상 100개를 기준으로 한다. 영상마다 브랜드 식별 여부, 공식 기업 확인 여부,
확정·제외·보류, 제외 사유, 검수에 실제 사용한 초를 기록한다. 복수 광고주는 관계별로 기록하고 영상 수는 중복 집계하지 않는다.
브랜드 식별률과 기업 확인률의 분모는 100개 영상으로 고정하고, 기업 확인된 후보 수와 최종 확정 기업 UUID의 고유 개수도 별도로 보고한다.
자동 제안은 사람 확인 성공으로 계산하지 않는다. 검수 시간이 긴 영상은 보류 사유와 함께 남긴다.


### 광고주 관계 파생 사용의 목적별 관문

광고주 관계 추출·출력·신규 공개는 기본 중지한다. 서버의
`YOUTUBE_ADVERTISER_DERIVATION_APPROVED`와 `YOUTUBE_DERIVED_TERMS_ACCEPTED`가 모두 true이고,
현재 정책 지문의 유효한 `ReleaseApproval(kind=YOUTUBE)` 근거에 별도 줄로
`advertiser-relationships:v1`이 있을 때만 허용한다. 검토자·근거 참조·승인 시각과 만료/철회를
기존 승인 규칙대로 검사한다. 범위 표식은 제공자 승인 원문의 실제 허용 범위를 사람이 검토한
기록이며, 약관 수락·OAuth 검증·일반 지표 승인·worker의 `YOUTUBE_EXTRACTION_APPROVED`만으로
만들거나 추가하지 않는다. 승인 확인/기록은 별도 운영 검토 사항이고 이 패치가 제공자 승인을 뜻하지 않는다.

관문은 수동 ZIP/CSV import, 직접 검수 서비스, 수동 브랜드 추가, 구형 Admin 기업 확정,
YouTube 근거 저장, 보완 조사 export, worker 시작/재개/claim/heartbeat/배치 수신에 적용된다.
기존 수신 배치 재생도 미승인 상태에서는 새 출력/처리의 우회로 사용하지 못한다.
새 공개는 가입 계정 연결보다 먼저 YouTube/후보 근거를 검사한다. YouTube URL을 기타 출처로
바꾸거나 기존 근거의 출처·URL·후보를 함께 바꿔도 저장 관문을 지나야 한다.
직접 Admin에 입력한 YouTube 근거도 저장·수정·삭제 시 원문/영상 ID를 복사하지 않는
출처 감사 표시를 남긴다. 삭제 후 계정을 연결하거나 기타 근거만 남겨도 알려진 YouTube
출처의 신규 공개 관문이 유지된다. 과거 데이터를 일괄 수정하는 backfill은 실행하지 않는다.

파생 쓰기는 하나의 트랜잭션에서 처리하고 자원 잠금/쓰기 후 승인 행을 잠근 뒤 현재
만료·철회·범위를 다시 검사한다. 대기 중 승인이 철회되면 임시 쓰기와 감사가 함께 롤백된다.
승인 행 잠금은 commit까지 유지해 승인 철회와 성공한 쓰기의 순서를 직렬화한다.
최초 승인 검사는 DB 잠금 대기 후 최종 판정을 대신하지 않는다.

기존 공개 항목의 읽기와 이미 공개 상태인 항목의 공개 재요청, 정상 가입 프로필,
독립 공식 회사 정보 편집, 기존 만료 정리·삭제·중단은 유지한다. 기존 7개 항목을 자동으로
숨기거나 지우지 않는다. 변경을 함께 저장하지 않는 후보 제외도 가능하다.
이 관문은 임의 자유 입력의 실제 출처를 증명하는 장치가 아니며, API에서 복사한 내용을
비YouTube URL/기타 메모로 새 객체에 입력하면 코드만으로 출처를 식별할 수 없다.
그런 내용을 독립 자료로 취급하는 운영 승인은 허용하지 않는다.

배포 전 검사는 OFF 기본값의 직접 호출/우회 거절과 기존 읽기·정리·가입 프로필 호환을
합성 DB에서 확인한다. 배포 스모크의 합성 승인은 격리 프로젝트에서만 만든다.
이 변경은 보존 기한 문제의 해결이나 전체 30일 삭제 준수를 뜻하지 않는다. 과거 API 파생
필드·export·Sheet·백업의 실제 정리는 출처와 삭제 영향을 검토하고 별도 승인한 후 수행한다.
PR144의 검토 묶음 기능은 포함하지 않으며, 나중에 통합할 때 묶음 쓰기·출력·공개도 같은
관문에 연결해 추가 검증해야 한다. 결제 상품·크레딧 만료·환불·기존 전달 자격은 바꾸지 않는다.


### 목적별 관문의 첫 전환과 보호된 rollback baseline

`advertiser_collection_check --purpose-guard`의 `advertiser-purpose-guard-v1`은 이 코드의
목적별 파생 저장/출력/신규 공개 관문, 출처 감사 보존, 승인 commit 검사 지원 표식이다.
제공자 승인이나 승인 플래그의 활성화 표식이 아니다. 기존 `--enabled`/`--policy`와 별도로
새 이미지의 사전 검사, 실제 슬롯의 경로 전환/검증, 일반 rollback, worker 복원에서 검사한다.
표식은 검토된 구현 계약이다. 관문을 제거/약화한 릴리스에서 같은 표식을 유지하면 안 된다.

현재 운영 a22ac8c와 이전 fa848e7/78b0b8dd에는 이 관문이 없다.
활성 슬롯을 읽지 못했을 때 기존 blue/green 컨테이너를 legacy로 추정하지 않고 변경 전에 중단한다.
유효한 슬롯 기록은 그대로 사용한다. 기록이 없으면 성공한 Docker 전체 목록에서 release 슬롯이
없는 것을 확인하고, Caddy가 실행 중이라면 성공한 `/data` 목록에서 슬롯 파일 부재까지 확인해야
초기/legacy 구성을 허용한다. 파일이 있지만 읽지 못하거나 Docker/Caddy 조회가 실패하면 중단한다.
확인된 초기·legacy도 실행 중인 비보호 기존 앱이 있으면 명시적 bootstrap 옵션이 필요하다.
contract 호환/목적 관문과 legacy 퇴역 검사도 조건문 안에서 각 실패를 전파한다.
운영자의 첫 전환 복구 제한 승인이 없는 기본 deploy는
기존 비보호 슬롯을 발견하면 build·전환·worker 중지 전에 거부한다. 첫 관문 배포에 한해
`scripts/production deploy transition --bootstrap-restricted`를 사용한다. 이 옵션 선택은
단기 기능 제한과 실패 시 제한 복구를 승인하는 운영 결정이며 실제 사용 전 별도 확인한다.
Caddy에서 Admin/내부 경로·GET/HEAD/OPTIONS 외 요청·protocol upgrade를 먼저 차단하고,
기존 worker를 중지하고 기존 HTTP 요청을 drain/restart한 뒤 새 슬롯을 준비·전환한다.
첫 전환 중 새 슬롯이 실패하면 비보호 기존 슬롯에는 이 경로 제한을 유지하며 모든 worker를
중지한 채 제한된 조회를 복원한다. API는 확인한 읽기 경로만 허용한다:
health, 법적 문서, creator/business 로그인 상태 조회, creator 광고주 목록/상세와 광고주 로고 조회.
페이지·정적 파일 GET/HEAD는 전달하지만 협업방/콘솔·광고주의 크리에이터 검색·지갑 등 나머지
API GET도 503이다. 기존 로그인 상태 조회의 권한 검사는 유지한다. 정확한 `/api/auth/kakao/unlink/`, `/api/webhooks/kakao/unlink/`의 GET/POST는 기존
KakaoAK·app_id·subject 인증과 로컬 세션/연락처/채널 정리를 그대로 실행한다.
정확한 `/api/auth/kakao/callback/`, `/api/auth/google/callback/`의 GET도 기존 state·브라우저·
사용자·만료·PKCE·권한 검증을 거쳐 진행 중인 로그인/연결을 완료할 수 있다. 시작 POST,
채널 연결 최종 확정 POST, 광고주 이메일 인증과 새 미허용 API는 차단한다. 이 네 경로는
기존 계정 데이터를 변경하는 명시적 예외다. 그 외 POST/PUT/PATCH/DELETE와 protocol upgrade는
차단한다. 이 모드는 DB 권한 변경이나 모든 DB 쓰기 중지가 아니다. Admin export/검수와 내부 광고주 작업은 전달하지 않는다.
복구 슬롯에서 실제 Admin 경로를 읽어 차단 경로를 구성한다. 경로를 확인할 수 없거나
복구 backend/경로 검증이 실패하면 점검 503을 설치한다. 경로 파일·모드 파일 쓰기와 validate/reload는
조건문 안에서도 각 실패를 명시적으로 전파한다. worker 부재는 성공한 Docker 목록으로만 판정하고, stop 이후 실행 상태가 False인지 확인한다.
목록/inspect/stop 오류 또는 실행 지속은 중지 확인 실패다. HTTP drain/restart 직전에도 다시 확인한다.
worker 중지가 확인되지 않으면 점검 503 설치에 성공해도 Caddy와 두 backend를 중지한다.
수집기의 내부 backend 직접 쓰기는 Caddy만으로 막을 수 없기 때문이다. 점검 경로 설치 실패도
Caddy와 두 backend, 두 슬롯의 worker를 중지하여 이전 제한 없는 경로를 재개하지 않는다. 이때 503 대신 연결 실패가
발생할 수 있다. Docker 제어 자체가 실패하면 중지를 보장할 수 없으므로 즉시 운영자 확인이 필요하다.
이전 경로가 이미 제한 복구/점검
상태였다면 코드 표식이 있어도 전환 실패 때 HTTP 쓰기/worker를 재개하지 않는다. 약관·승인·기존 자료를 수정하지 않는다.

첫 배포 성공만으로 보호된 rollback 준비 완료가 아니다. 이전 슬롯에 관문이 없으면 일반
rollback은 계속 거부한다. 관문 릴리스를 한 번 더 `deploy transition`하여 두 슬롯을 준비하고
`scripts/production purpose-baseline`에서 두 backend/worker 이미지 전체 SHA·스키마 호환과
목적별 표식·gateway 건강 상태·protected 경로를 확인한다. 현재 PR147을 포함한 운영 main에 이 관문을 통합한 병합 main을
baseline으로 확보한 뒤 후속 릴리스를 전환하면 서로 다른 보호 SHA로 복귀할 수 있다.
실제 main 병합/릴리스 순서와 보호 baseline SHA는 부모의 출시 결정 사항이다.

가용성 복구에 관문 없는 이전 슬롯이 필요하면 `scripts/production rollback --restricted`를
명시적으로 선택할 수 있다. 기존 MFA/스키마/금융 호환 검사는 그대로 적용하며 모든 worker와
일반 HTTP 쓰기/운영 센터가 중지된다. 위의 인증된 계정 callback 예외는 유지한다. 신규 연락·로그인 POST·결제/환불 요청 등 쓰기 기능도 복구되지
않는다. 이 상태는 보호된 전체 서비스 롤백이 아니며 `verify`/`purpose-baseline`은 성공하지 않는다.
복귀 후 관문 릴리스를 전진 배포하여 기능을 복원한다. 상태 파일은 `/data/advertiser-route-mode`의
`protected`, `restricted`, `maintenance`이며 (`--read-only`·`--bootstrap-read-only`는 과거 인자의 호환 별칭) 지원 판단은 실제 코드 표식으로 다시 검사한다.

스모크는 실제 Git a22ac8c backend/worker image(원본 파일 지문 확인)에서 enabled/PPL 2는
통과하고 purpose 표식은 없는 상태를 만든다. 일반 rollback/무옵션 첫 deploy 거부, 명시적
제한 HTTPS 복구, 첫 cutover 후 실제 TLS 검사 실패와 worker 미재개, 보호 baseline 확보를
검사한다. 제한 복구 중 실패의 원래 보호 worker 복원과, 보호 코드의 기존 제한 복구
상태가 재전환 실패 후 유지되는지도 검사한다. 동일 새 SHA 두 슬롯 스모크만으로 구버전 rollback 보호를 주장하지 않는다.

제한 시작은 이미지 build·사전 검사·백업 이후이며, 제한을 설치한 뒤 기존 Django를 drain/restart한다.
이 과정에서 공개 조회도 일시 실패할 수 있다. 정상 전환에서 새 슬롯 준비·HTTPS 검사가 성공하면
보호 경로와 worker를 복원한다. 고정 유지 시간이나 자동 해제 타이머는 없다. backend 건강 검사
90초와 새 슬롯 시작 검사 180초는 개별 대기 한도이며 전체 중단 시간의 보장은 아니다. 실패 복구는
검토한 병합 main을 정방향으로 다시 배포하고 verify가 성공할 때까지 제한된다. 점검 설치 실패로
Caddy/backend가 중지됐다면 운영자가 경로·컨테이너 상태를 확인해 점검 경로를 복원한 뒤 전진한다.

### 공식 출처 검수 보호 기준 추가

PR146의 목적별 보호 baseline `9dbcb7df7a0c2c30fd734a3a37a7a7d66286dab2`에는
공식 출처 승인 스냅샷 검증이 없다. 위의 제한 복구 구현을 재사용하되 보호된 슬롯은 이제
`advertiser-purpose-guard-v1`과 `official-review-v2` 코드 계약, `official-review-schema-v1`
확장 스키마를 모두 지원해야 한다. 수집 비활성·YouTube 승인 OFF에서도 이 기준은 생략하지 않는다.
`official_source_check --compatible`은 마이그레이션 전 코드 계약이고,
`--schema-compatible`은 `advertiser_research.0004` 이력 및 두 검수 테이블/컬럼을 읽기 전용 검사한다.
어느 표식도 제공자·권리자 승인 또는 후보 공개 허가를 뜻하지 않는다.

배포·정상 rollback·protected 경로·worker 재개·verify·contract 검사는 같은 기준을 사용한다.
현재 목적별 관문만 있는 슬롯에서의 첫 배포는 기본 명령으로 build/worker 중지 전에 거부한다.
부모가 제한 전환을 승인한 출시에서만 `deploy transition --bootstrap-restricted`를 실행한다.
제한 경로 설치 뒤 **양쪽 슬롯의 모든 worker** 중지를 확인하고 기존 HTTP를 drain/restart한 뒤
마이그레이션한다. 실패 시 capability 또는 스키마가 부족한 이전 슬롯의 쓰기를 재개하지 않는다.
PR146의 인증된 계정 callback 예외·503/연결 차단·worker 중지 실패 처리도 그대로 유지한다.

첫 성공 뒤에도 목적별 관문만 있는 이전 슬롯으로 정상 rollback할 수 없다.
동일하게 검토된 병합 main을 `deploy transition`으로 다시 준비해 두 슬롯을 확보하고
`scripts/production official-baseline`으로 protected 경로, 실제 두 backend의 코드/스키마,
전체 SHA와 worker 이미지 일치, gateway 건강 상태를 확인한다. 존재하는 수집기 컨테이너도
backend SHA의 별도 수집기 이미지와 일치해야 한다. 비활성 수집기의 중지된 구 이미지
컨테이너는 새 슬롯 배포에서만 퇴역하며 공유 연구 볼륨은 보존한다. 실패 복귀의 worker
재개도 backend/worker 이미지 일치를 먼저 검사한다.
기존 `purpose-baseline`도 같은 강화된 검사를 실행한다. 이전 슬롯이 부족하면 부모가
명시적으로 선택한 `rollback --restricted`만 가능하며, 일반 기능/검수/worker는 복원되지 않는다.

검수 후보에 연결된 혼합 API 출처의 갱신·승인·초안 인계는 기업 잠금 후 PR146 목적별 관문을
호출하고 `advertiser_write()`로 commit 시 승인 철회까지 검사한다. 순수 공식 경로에는 API
승인이 필요하지 않는다. 실제 후보는 보류 자료로 유지하며 후보별 검수와 부모 출시 조율 전
운영 등록·로고 적용·공개하지 않는다.

격리 스모크는 원본 `a22ac8c`(목적 관문 없음)와 `9dbcb7df`(목적 관문만 지원)를 각각 실제
backend/worker 이미지로 검사한다. 원본 코드 지문·첫 전환 거부·일반 rollback 거부·명시적
제한 복구·TLS 실패 후 제한 유지와 worker 미재개·두 슬롯 공식 baseline을 확인한다.
API/수집 OFF인 별도 합성 공식 검수 시나리오도 검사하며 실제 후보 또는 권리자 승인으로
계산하지 않는다. 이 작업은 운영 배포를 자동 승인하지 않는다.

진행 중인 creator OAuth의 정확한 GET callback은 전달하며 기존 검증은 우회하지 않는다.
만료·소비된 state/code가 재사용 가능한 것은 아니다. 새 로그인/연결 시작은 제한되며,
Google callback이 저장한 PendingConnection의 최종 연결 POST도 보호 릴리스 복귀까지 제한된다. drain 이전에 전달된 요청의 일부 처리는
이미 완료됐을 수 있다. 이메일 인증 링크도 차단되며 복구 후 유효하면 재시도, 만료됐다면 재발급한다.
인증된 카카오 연결 해제 GET/POST는 정상 처리하며 로컬 세션 무효화·수집 데이터/연락처 정리를
즉시 수행한다. Google token 네트워크 철회는 기존 revoke_pending 상태로 보존되고 youtube-worker
재개 후 재시도하므로 제한 기간에는 지연된다. 새 webhook 큐나 제공자 재전달 보장은 만들지 않는다.
결제 webhook은 계속 제한되므로 결제 확인·환불 복구 지연과 재전달 여부는 별도 확인한다.

youtube-worker·matching-worker·advertiser-collector가 중지되므로 동기화, 알림(보안 알림 포함),
정리/보존 기한 처리, 제안 만료 처리, 결제 재조정도 지연된다. 저장된 절대 만료 시간은 멈추지 않으며
기존 168시간 상품/동의/환불 규칙을 바꾸거나 보상 시간을 추가하지 않는다. 첫 전환 승인은 이러한
서비스 제한과 재시도·누락 확인 부담을 포함해야 한다. 운영 env/security flag 수정은 필요하지 않다.
새 목적별 승인 플래그는 미설정 시 False이며 활성화·승인/약관 기록 생성 없이 이 보호 코드를 배포한다.
실제 변경되는 것은 배포 슬롯/컨테이너와 Caddy route/mode 운영 상태다.

출처 삭제 후 알려진 API 출처를 나타내는 정적 표식은 기존 OperationLog 저장소를 사용하되
일반 개인 감사와 보존 규칙을 분리한다. 기업 참조·고정 action·생성 시각만 있고 actor/business/offer/
reason이 빈 표식만 기업이 존재하는 동안 3년 감사 정리에서 제외한다. 같은 action에 개인/사유가
있는 감사와 그 외 감사는 기존 3년 후 삭제된다. 원문·영상 ID·개인 로그 전체 보존 기간을 늘리거나
과거 자료를 재수집·일괄 보정하지 않는다.
기존의 알려진 출처 검수 감사가 정상 만료될 때에도 같은 기업의 내용 없는 표식만 만든 뒤
개인 감사 원문은 기존 기한대로 지운다. 이 처리는 정상 정리 시점의 출처 보존이며 일괄 역사 보정이 아니다.

TEXT_ONLY 기업 사실 공개를 지원하는 코드 계약은 `official-review-v2`다. 원래 v1 슬롯
`39c51d116102d0661d91ba75206cf0b1d488d2ec`도 실제 이전 이미지 smoke 대상으로 검사한다.
v1 스키마 호환만으로 v2 공개 정책을 지원한다고 판정하지 않으며, 양 슬롯 v2 baseline 이전에는
정상 rollback이 차단된다. 2026-10-02 사용자 승인은 검증된 사실 프로필의 10건 단위 등록·공개를
포함한다. 불확실한 운영자·보관 근거·출처 자료는 보류하고 로고 없는 사실 라벨만 사용한다.

### 사실형 검수 로고 코드 계약 v3

사실형 `BUSINESS_PROFILE`의 `WITH_LOGO` 스냅샷을 지원하는 현재 계약은 `official-review-v3`다.
스키마는 `official-review-schema-v1`로 유지된다. 원본·표시 목적·사용 범위 검토 종류를
불변 승인에 기록하며 기존 로고 검수·MFA 적용·기업 공개 흐름을 재사용한다.
v2 슬롯은 새 스냅샷을 이해하지 못하므로 protected 전환·정상 rollback·worker 복원·verify·
contract 대상이 아니다. 승인된 제한 전환 후 같은 병합 main SHA의 두 슬롯으로
`official-baseline`을 확보한 다음 새 사실형 로고 입력을 시작한다. 제한 복구와 purpose 관문,
기존 승인 OFF 설정은 유지한다. 소스 URL 발견은 사용 허락이나 운영 적용 승인이 아니다.


## 광고주 로고 필수 보호 기준

현재 보호 경로·일반 rollback·worker 복원·verify·contract는 `official-review-v4` 및 `official-review-schema-v2`를 요구한다. 앞의 v2/v3 설명은 이전 출시 기록이다. `advertiser_logo_check --schema-compatible`은 실제 필드·지연 trigger·검증 키 일치를 읽기 전용으로 검사하며, `--backfill-status`는 기존 보완 대상과 새 완료/공개 결함을 분리한다. 이 검사가 이미지 사용 승인이나 브랜드 인증을 대신하지 않는다.

확장은 0045의 호환 필드부터 적용하며 0046의 로고 필수 관문과 0047의 계약 병합은 역마이그레이션하지 않는다. 이전 슬롯은 이 관문을 지원하지 않으므로 부모가 조율한 제한 최초 전환과 동일 SHA 양 슬롯 baseline이 필요하다. 기존 공개 상태·로고 바이트·환경·동의·회계 기록을 보존한다. 파생 검증 키 불일치나 기존 손상 이미지는 전환을 중단하며 비밀값을 임의 교체하지 않는다. [자세한 경계와 운영 제한](../docs/advertiser-logo-enforcement.md)을 따른다.
