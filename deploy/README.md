# 운영 배포

운영 서비스는 단일 호스트의 고정 PostgreSQL·Caddy와 blue/green 앱 슬롯으로 구성한다. 새 릴리스는 기존 앱이 응답하는 동안 이미지 빌드, 설정 검사, 온라인 DB 백업, 마이그레이션, 컨테이너 준비를 마친다. 세 도메인의 HTTPS 응답을 확인한 후 Caddy 설정을 reload하고 worker를 교체한다. 첫 구형 구성 전환 때는 Caddyfile 바인드 마운트가 이전 파일 inode를 가리킬 수 있어 Caddy 컨테이너를 한 번 교체한다. 이후 슬롯 전환은 Caddy 컨테이너를 유지한다.

## 배포 전

GitHub Actions가 아닌 로컬 Docker 환경에서 다음 검사를 모두 통과시킨다.

```bash
just check
scripts/test-production
```

`just check`는 백엔드 검사·테스트와 프론트엔드 타입체크·단위 테스트·production build를 실행한다. `scripts/test-production`은 실제 배포 명령으로 HTTPS, 백업 복원, 슬롯 전환, rollback을 격리된 Docker 환경에서 검사한다. merge commit으로 병합한 `main`의 전체 SHA만 배포한다.

운영 서버 `porturun-production:/opt/porturun`에서 작업 트리, 디스크 공간, Docker 상태, `/etc/porturun/production.env` 존재·권한, 백업 경로를 확인한다. 비밀값은 출력하지 않는다. `BACKUP_DIR`은 저장소 밖의 절대 경로를 사용한다. 마이그레이션은 배포 중 이전 앱도 같은 DB를 사용하므로 확장 우선 방식으로 작성한다. 컬럼 삭제·이름 변경처럼 이전 앱과 호환되지 않는 변경은 별도 릴리스로 나눈다.

```bash
export DEPLOY_ENV_FILE=/etc/porturun/production.env
export BACKUP_DIR=/var/backups/porturun
export RELEASE_TAG="$(git rev-parse HEAD)"
scripts/production check
scripts/production deploy
```

배포 스크립트는 백업 파일을 검증하고 `COMPLETE` 표식을 만든다. 이미지와 작업 트리가 검증을 통과하지 못하거나 새 슬롯이 건강하지 않으면 기존 경로를 유지한다. 경로 전환 후 실패하면 이전 경로와 worker를 자동 복원한다.

## 배포 후

`scripts/production verify`로 Caddy, PostgreSQL, 활성 슬롯의 컨테이너·이미지 태그·완료된 DB 백업·세 공개 HTTPS 진입점·`/api/health/`를 확인한다. `/data/active-slot`과 `/data/previous-slot`은 Caddy 데이터 볼륨에 있다. 원격 Git HEAD도 배포한 `main`의 전체 SHA인지 확인한다. 배포 명령은 서비스 전환 과정에서 같은 검증을 실행한다. GitHub Actions workflow는 사용하지 않으므로 주기적 공개 상태 확인이 필요하면 별도 모니터링 서비스를 운영자가 선택해 연결한다.

앱 문제가 생기면 이전 앱과 현재 DB 스키마의 호환성을 확인한 뒤 `scripts/production rollback`을 실행한다. 이 명령은 이전 슬롯이 살아 있고 건강할 때 경로와 worker를 되돌린다. DB 마이그레이션은 자동으로 되돌리지 않는다. 이미 기록된 백업은 별도 복구 판단에 사용한다.

이전 앱 슬롯은 빠른 복귀를 위해 유지한다. 다음 배포 때 비활성 슬롯에 새 이미지를 올린다. 배포 및 백업 명령은 같은 환경 파일의 lock을 사용하므로 동시 실행하지 않는다.

## 서버 장애 복구 범위

현재 운영은 EC2 한 대와 그 안의 PostgreSQL 볼륨을 사용한다. blue/green은 앱 배포 중단을 줄이지만 서버·디스크·가용 영역 장애를 흡수하지 못한다. 서버 장애에도 서비스를 유지하려면 서로 다른 가용 영역의 앱 노드 2대 이상, 상태 검사와 연결 해제를 지원하는 로드 밸런서, 공유 고가용성 PostgreSQL, 외부 백업과 복구 연습이 필요하다. 특히 로컬 DB를 공유 DB로 옮기기 전에는 두 노드를 동시에 쓰기 가능하게 띄우지 않는다. 광고주 인증 자료와 협업 첨부는 DB에 보관된다. worker는 두 노드에서 중복 실행하지 않도록 단일 리더 또는 작업 단위 잠금이 필요하다. 이 구성은 별도 인프라 권한과 비용 승인을 받고 마이그레이션 계획을 확정한 뒤 적용한다.


### PPL 유형별 가격 전환의 DB 호환성

- matching 0014~0021은 기존 `main`(matching 0013)의 협업 조건, 캠페인 업종·형식, 단일 보수 컬럼을 보존한다. 0015~0018의 컬럼 삭제는 병합 전 리뷰에서 취소했으며 운영에 적용하기 전에 반드시 이 수정이 포함된 `main` SHA를 사용한다.
- `origin`, `client_key`, `proposed_fee_min`에는 DB 기본값이 있어 마이그레이션 후에도 구 슬롯이 INSERT할 수 있다. PostgreSQL `matching_proposed_fee_bridge` 트리거는 구 슬롯의 단일 보수 변경을 범위 양끝으로 반영하고 신 슬롯의 범위 변경을 구 컬럼에도 기록한다.
- 구 슬롯으로 앱만 롤백하면 이전 UI는 유한 범위의 상한(상한이 없으면 하한)을 단일 보수로 표시한다. 전체 범위와 새 PPL 정보는 DB에 보존된다. 구 UI에서 금액을 다시 수정하면 단일가 범위로 반영된다. 역제안·유형별 가격 기능은 신 버전에서만 지원하므로 가능하면 전진 수정으로 복구한다. 운영 DB 마이그레이션을 역으로 실행하지 않는다.
- 0021은 역제안 캠페인의 공개·운영 중재 전환을 DB 제약으로 막고, PostgreSQL `matching_pitch_offer_guard`로 타 인플루언서 재제안도 차단한다. 이 보호는 구 슬롯으로 롤백한 후에도 유지된다.
- 0020은 수정 전 브랜치 마이그레이션을 이미 실행한 개발 DB의 누락 컬럼도 복구한다. 이전 실행에서 삭제된 자유 입력 데이터는 이 마이그레이션으로 되살릴 수 없으며 백업이 필요하다. 기존 `main`에서 업그레이드하는 운영 DB에는 해당 삭제가 발생하지 않는다.
- 평균 조회수 컬럼 추가는 집계 전체 기간에 걸쳐 테이블 잠금을 유지하지 않는다. 기존 참여자의 희망 보수 범위는 확정가로 추정하지 않으며, 채널 조건에서 본인이 유형별 가격을 다시 저장하도록 안내한다.
- `matching.tests_migrations.RollingMigrationTests`가 실제 PostgreSQL에서 기존 데이터 보존, 구 슬롯 읽기·쓰기, 새 범위의 롤백 표현을 검증한다.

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
