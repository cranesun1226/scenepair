# 운영 배포

운영 서비스는 단일 호스트의 고정 PostgreSQL·Caddy와 blue/green 앱 슬롯으로 구성한다. 새 릴리스는 기존 앱이 응답하는 동안 이미지 빌드, 설정 검사, 온라인 DB 백업, 마이그레이션, 컨테이너 준비를 마친다. 세 도메인의 HTTPS 응답을 확인한 후 Caddy 설정을 reload하고 worker를 교체한다. 첫 구형 구성 전환 때는 Caddyfile 바인드 마운트가 이전 파일 inode를 가리킬 수 있어 Caddy 컨테이너를 한 번 교체한다. 이후 슬롯 전환은 Caddy 컨테이너를 유지한다.

## 배포 전

GitHub Actions가 아닌 로컬 Docker 환경에서 다음 검사를 모두 통과시킨다.

```bash
just check
scripts/test-production
```

`just check`는 백엔드 검사·테스트와 프론트엔드 타입체크·단위 테스트·production build, 네트워크와 인증 파일이 없는 보조 도구 테스트를 실행한다. `scripts/test-production`은 실제 배포 명령으로 HTTPS, 백업 복원, 슬롯 전환, rollback을 격리된 Docker 환경에서 검사한다. merge commit으로 병합한 `main`의 전체 SHA만 배포한다.

`ptr_manage`는 웹서비스의 운영 Compose와 배포 슬롯에 포함하지 않는다. 보조 도구 실행은 [별도 안내](../ptr_manage/README.md)를 따르고, 웹서비스 환경 파일이나 DB·배포 자격 증명을 재사용하지 않는다. 정기 실행을 추가할 때는 단일 실행 보장과 실패 관측을 별도로 검증한다.

검증한 작업 브랜치를 push하고 `main`을 대상으로 PR을 만든다. PR에는 변경 내용, 검사 결과, 마이그레이션과 환경 설정 영향을 기록한다. 병합 직전에 원격 `main`과 PR head를 다시 확인하고, 검사한 head를 `--match-head-commit`으로 지정해 `gh pr merge <PR 번호> --merge --match-head-commit <검사한 전체 SHA>`로 병합한다. squash·rebase 병합은 사용하지 않는다. 병합 후 `git fetch origin`으로 받은 `origin/main`의 전체 SHA를 배포 대상으로 고정한다.

운영 서버 `porturun-production:/opt/porturun`에서 작업 트리, 디스크 공간, Docker 상태, `/etc/porturun/production.env` 존재·권한, 백업 경로를 확인한다. 비밀값은 출력하지 않는다. `BACKUP_DIR`은 저장소 밖의 절대 경로를 사용한다. 마이그레이션은 배포 중 이전 앱도 같은 DB를 사용하므로 확장 우선 방식으로 작성한다. 컬럼 삭제·이름 변경처럼 이전 앱과 호환되지 않는 변경은 별도 릴리스로 나눈다.

운영 저장소가 깨끗한 `main`인지 확인한 뒤 `git fetch origin`과 `git merge --ff-only origin/main`으로 갱신한다. HEAD가 고정한 병합 SHA와 일치하지 않으면 배포하지 않고 새 변경을 검토한다.

```bash
export DEPLOY_ENV_FILE=/etc/porturun/production.env
export BACKUP_DIR=/var/backups/porturun
export RELEASE_TAG="$(git rev-parse HEAD)"
scripts/production check
scripts/production deploy
```

배포 스크립트는 백업 파일을 검증하고 `COMPLETE` 표식을 만든다. 이미지와 작업 트리가 검증을 통과하지 못하거나 새 슬롯이 건강하지 않으면 기존 경로를 유지한다. 경로 전환 후 실패하면 이전 경로와 worker를 자동 복원한다.

## 환경 설정 동기화

로컬은 `.env.example`, 운영은 `deploy/production.env.example`을 기준으로 필요한 키와 기본값을 비교한다. 기존 환경 파일을 예시 파일로 덮어쓰지 않는다. 운영 파일은 저장소 밖에서 권한 `600`으로 백업한 뒤 필요한 항목만 수정하고, 백업도 같은 권한으로 보관한다. 비밀값·OAuth 앱·암호화 키·DB 비밀번호는 환경별 기존 값을 유지한다. 특히 YouTube 토큰 암호화 키를 바꾸면 저장된 연결 토큰을 읽지 못한다. `KAKAO_SIGNUP_TERMS_TAGS`는 실제 제공자 콘솔에 등록된 필수 약관 태그가 있을 때만 설정한다.

운영 Django와 worker는 환경 파일을 런타임에 읽는다. 프론트엔드의 `NEXT_PUBLIC_*`, 역할별 URL, Sentry 소스맵 설정은 이미지 빌드 때도 반영된다. 환경 수정 후에는 `scripts/production check`와 정상 배포를 실행하여 앱·worker·프론트엔드 빌드를 함께 갱신한다. 컨테이너 `restart`만으로는 변경된 환경이 적용되지 않는다. 확인할 때는 키의 존재 여부와 설정 일치 여부만 출력하고 환경 파일·Compose 전체 설정·컨테이너 환경을 그대로 출력하지 않는다.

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

로컬 자동 검증은 `just check`, `docker compose exec -T django python manage.py test accounts.tests_provider_integration`, `scripts/test-e2e`를 사용한다. E2E는 실행 전후에 QA 시드를 초기화한다.

## 광고주 시청자 분석 출시 게이트

`ADVERTISER_AUDIENCE_ENABLED`는 기본 `false`다. 기존 탐색은 그대로 제공하고, 새 연령·성별 집계와 타깃 CPV, 인플루언서의 별도 동의 UI는 숨긴다. 새 기능을 켜기 전에 YouTube 승인 데이터의 제공 대상을 인증된 광고주 전체로 지정할 수 있는지, 타깃 CPV 파생 지표에 필요한 YouTube 정책 개정 동의·승인을 갖췄는지, 개인정보 처리방침과 동의 문구가 실제 제공 범위에 맞는지 확인한다. 그 결과를 배포 기록에 남긴 뒤 환경 파일에서 `ADVERTISER_AUDIENCE_ENABLED=true`로 설정해 배포한다. 문제가 생기면 `false`로 재배포하여 새 분석 노출을 즉시 끈다. 기존 채널은 켠 뒤에도 별도 동의 전까지 공개 채널 정보만 보인다.

## 배포 후

`scripts/production verify`로 Caddy, PostgreSQL, 활성 슬롯의 컨테이너·이미지 태그·완료된 DB 백업·세 공개 HTTPS 진입점·`/api/health/`를 확인한다. `/data/active-slot`과 `/data/previous-slot`은 Caddy 데이터 볼륨에 있다. 원격 Git HEAD도 배포한 `main`의 전체 SHA인지 확인한다. 배포 명령은 서비스 전환 과정에서 같은 검증을 실행한다. GitHub Actions workflow는 사용하지 않으므로 주기적 공개 상태 확인이 필요하면 별도 모니터링 서비스를 운영자가 선택해 연결한다.

앱 문제가 생기면 이전 앱과 현재 DB 스키마의 호환성을 확인한 뒤 `scripts/production rollback`을 실행한다. 이 명령은 이전 슬롯이 살아 있고 건강할 때 경로와 worker를 되돌린다. DB 마이그레이션은 자동으로 되돌리지 않는다. 이미 기록된 백업은 별도 복구 판단에 사용한다.

이전 앱 슬롯은 빠른 복귀를 위해 유지한다. 다음 배포 때 비활성 슬롯에 새 이미지를 올린다. 배포 및 백업 명령은 같은 환경 파일의 lock을 사용하므로 동시 실행하지 않는다.

## 단일 호스트 장애 범위

현재 운영은 EC2 한 대와 그 안의 PostgreSQL 볼륨을 사용한다. blue/green은 앱 교체 중단을 줄이지만 호스트·디스크·가용 영역 장애를 흡수하지 못한다. 광고주 인증 자료와 협업 첨부도 데이터베이스에 저장된다. 백업 완료 여부와 복구 가능성을 배포 때마다 확인하고, 호스트 장애 시에는 백업으로 별도 복구가 필요하다.

## 구버전 앱으로 롤백할 때

`scripts/production rollback`은 앱 경로와 worker를 이전 슬롯으로 돌릴 뿐 데이터베이스 마이그레이션을 역으로 실행하지 않는다.

- `matching`의 마이그레이션은 롤백 구버전이 쓰는 단일 보수 필드를 보존한다. `matching_proposed_fee_bridge` 트리거가 구버전의 단일가와 현재 버전의 보수 범위를 양방향으로 동기화한다. 구버전 화면은 새 유형별 확정가·역제안 기능을 표현하지 못할 수 있다.
- `matching_pitch_offer_guard`와 DB 제약은 역제안 요청의 비공개·재사용 방지를 DB에서도 유지하므로 앱 롤백으로 해제되지 않는다.
- DB 컬럼, 기본값, 호환 트리거를 제거하기 전에는 지원하는 이전 슬롯이 해당 필드를 더 이상 읽거나 쓰지 않는지 확인한다. 앱 오류는 우선 전진 수정으로 복구하고 DB 복원은 백업 시점과 데이터 유실 범위를 확인한 뒤 별도로 결정한다.

## 공개 HTTPS 확인

`check-public`의 읽기 전용 HTTPS 검사는 Caddy 기동 중 일시적인 TLS 오류도 최대 5회, 재시도 시작 기준 60초 이내에 재시도한다. TLS 검증을 우회하지 않으며 지속적인 실패나 릴리스 헤더 불일치는 배포 중단·이전 경로 복원을 유발한다.

## 캐시·연결·쿼리 관측 운영

- Redis는 `compose.production.yml`의 고정 서비스다. 세션(`cached_db`)과 읽기 전용 집계가 사용하며 장애 시 DB로 폴백하므로 앱은 유지된다. 운영 환경 파일에 `REDIS_URL`을 두지 않으면 기본 주소(`redis://redis:6379/0`)를 사용한다.
- Django는 ASGI에서 영속 연결 대신 psycopg 풀(`DB_POOL`, 기본 켜짐)을 사용한다. 프로세스당 `DB_POOL_MAX_SIZE`(기본 10) 연결까지만 열며, 워커 증설 때는 합이 PostgreSQL `max_connections`를 넘지 않게 조절한다. 문장 타임아웃(`DB_STATEMENT_TIMEOUT_MS`, 기본 30000)은 장시간 마이그레이션 전에만 높인다.
- 쿼리별 통계는 `pg_stat_statements`로 모은다. 마이그레이션 0029가 확장을 켜지만 `shared_preload_libraries` 변경은 DB 재시작 후 적용되므로 점검 시간에 `compose.production.yml`의 postgres를 재시작한다. 느린 SQL은 다음 쿼리로 확인한다.

```sql
SELECT query, calls, total_exec_time, mean_exec_time, rows
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 20;
```
