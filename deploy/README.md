# 운영 배포

운영 서비스는 단일 호스트의 고정 PostgreSQL·Caddy와 blue/green 앱 슬롯으로 구성한다. 새 릴리스는 기존 앱이 응답하는 동안 이미지 빌드, 설정 검사, 온라인 DB 백업, 마이그레이션, 컨테이너 준비를 마친다. 세 도메인의 HTTPS 응답을 확인한 후 Caddy 설정을 reload하고 worker를 교체한다. 첫 구형 구성 전환 때는 Caddyfile 바인드 마운트가 이전 파일 inode를 가리킬 수 있어 Caddy 컨테이너를 한 번 교체한다. 이후 슬롯 전환은 Caddy 컨테이너를 유지한다.

## 배포 전

PR의 전체 diff를 검토하고 필수 CI 검사 `verify`와 `release-smoke`가 모두 통과했는지 확인한다. `release-smoke`는 실제 배포 명령으로 HTTPS, 백업 복원, 슬롯 전환, rollback을 격리된 Docker 환경에서 검사한다. merge commit으로 병합한 `main`의 전체 SHA만 배포한다.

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

`scripts/production verify`로 Caddy, PostgreSQL, 활성 슬롯의 컨테이너·이미지 태그·완료된 DB 백업·세 공개 HTTPS 진입점·`/api/health/`를 확인한다. `/data/active-slot`과 `/data/previous-slot`은 Caddy 데이터 볼륨에 있다. 원격 Git HEAD도 배포한 `main`의 전체 SHA인지 확인한다. 배포 명령은 서비스 전환 과정에서 같은 검증을 실행한다. GitHub Actions의 `Production health`는 30분마다 외부에서 원본 서버의 HTTPS와 API를 검사한다. Cloudflare가 GitHub 러너의 공개 경로 요청에 HTML을 돌려주는 경우가 있어, 원본 IP는 저장소 비밀 설정 `PRODUCTION_ORIGIN_IP`로 전달하고 로그에 남기지 않는다. Cloudflare를 거친 경로는 배포 중과 배포 후 `scripts/production verify`에서 확인한다. 이 일정은 즉시 장애 감지를 대신하지 않으며, 검사 실패 알림을 받을 운영자는 GitHub Actions 알림 설정을 확인한다.

앱 문제가 생기면 이전 앱과 현재 DB 스키마의 호환성을 확인한 뒤 `scripts/production rollback`을 실행한다. 이 명령은 이전 슬롯이 살아 있고 건강할 때 경로와 worker를 되돌린다. DB 마이그레이션은 자동으로 되돌리지 않는다. 이미 기록된 백업은 별도 복구 판단에 사용한다.

이전 앱 슬롯은 빠른 복귀를 위해 유지한다. 다음 배포 때 비활성 슬롯에 새 이미지를 올린다. 배포 및 백업 명령은 같은 환경 파일의 lock을 사용하므로 동시 실행하지 않는다.

## 서버 장애 복구 범위

현재 운영은 EC2 한 대와 그 안의 PostgreSQL 볼륨을 사용한다. blue/green은 앱 배포 중단을 줄이지만 서버·디스크·가용 영역 장애를 흡수하지 못한다. 서버 장애에도 서비스를 유지하려면 서로 다른 가용 영역의 앱 노드 2대 이상, 상태 검사와 연결 해제를 지원하는 로드 밸런서, 공유 고가용성 PostgreSQL, 외부 백업과 복구 연습이 필요하다. 특히 로컬 DB를 공유 DB로 옮기기 전에는 두 노드를 동시에 쓰기 가능하게 띄우지 않는다. 기업 인증 자료와 협업 첨부는 DB에 보관된다. worker는 두 노드에서 중복 실행하지 않도록 단일 리더 또는 작업 단위 잠금이 필요하다. 이 구성은 별도 인프라 권한과 비용 승인을 받고 마이그레이션 계획을 확정한 뒤 적용한다.
