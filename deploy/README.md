# 운영 배포

운영 서비스는 단일 호스트의 고정 PostgreSQL·Caddy와 blue/green 앱 슬롯으로 구성한다. 새 릴리스는 기존 앱이 응답하는 동안 이미지 빌드, 설정 검사, 온라인 DB 백업, 마이그레이션, 컨테이너 준비를 마친다. 세 도메인의 HTTPS 응답을 확인한 후 Caddy 설정을 reload하고 worker를 교체한다. 첫 구형 구성 전환 때는 Caddyfile 바인드 마운트가 이전 파일 inode를 가리킬 수 있어 Caddy 컨테이너를 한 번 교체한다. 이후 슬롯 전환은 Caddy 컨테이너를 유지한다.

## 배포 전

PR의 전체 diff와 관련 테스트를 검토하고 `scripts/test-production`을 통과시킨다. 현재 PR에 CI 검사가 없으므로 검사 목록이 비어 있으면 통과로 취급하지 않는다. merge commit으로 병합한 `main`의 전체 SHA만 배포한다.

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

`scripts/production status`로 Caddy, PostgreSQL, 활성 슬롯의 컨테이너 상태를 확인한다. `/data/active-slot`과 `/data/previous-slot`은 Caddy 데이터 볼륨에 있다. 백업 디렉터리의 최신 `COMPLETE`, 원격 Git HEAD와 이미지 태그, 세 공개 HTTPS 진입점과 `/api/health/`를 확인한다. 이 점검은 배포 명령의 자동 검사와 별개로 운영 네트워크에서도 수행한다.

앱 문제가 생기면 이전 앱과 현재 DB 스키마의 호환성을 확인한 뒤 `scripts/production rollback`을 실행한다. 이 명령은 이전 슬롯이 살아 있고 건강할 때 경로와 worker를 되돌린다. DB 마이그레이션은 자동으로 되돌리지 않는다. 이미 기록된 백업은 별도 복구 판단에 사용한다.

이전 앱 슬롯은 빠른 복귀를 위해 유지한다. 다음 배포 때 비활성 슬롯에 새 이미지를 올린다. 배포 및 백업 명령은 같은 환경 파일의 lock을 사용하므로 동시 실행하지 않는다.
