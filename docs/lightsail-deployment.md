# Lightsail 배포와 팀 개발 흐름

## 권장 구성과 범위

초기 운영은 **서울 리전, Ubuntu 24.04 LTS OS 전용, 퍼블릭 IPv4 포함 일반형 2 vCPU / 8 GB RAM / 160 GB SSD**를 권장한다. 월 기본 요금은 $44이며 세금·스냅샷·초과 전송·외부 API 비용은 별도다. 소규모 스테이징은 2 vCPU / 4 GB / 80 GB($24)로 시작할 수 있다. 가격은 2026-09-10 [AWS 공식 번들 표](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html) 기준이며 실제 구매 화면을 확인한다.

8 GB 권장은 부하 측정 결과가 아니라 Next.js 빌드, PostgreSQL, Gunicorn 2개 프로세스, 세 worker, 이미지 렌더링이 한 서버에서 공존하는 점을 고려한 시작값이다. 부하 테스트로 수용량을 정하고 메모리·CPU burst 잔량·디스크·DB 지연·작업 큐 지연을 관찰한다. 지속 CPU 부하나 생성 대기가 늘면 worker/DB 분리와 외부 이미지 빌드부터 검토한다. 단일 서버 구성은 무중단·고가용성을 제공하지 않으며 배포와 일관된 백업 중 짧은 중단이 있다. 실행 중 creative 작업의 종료 대기는 최대 660초다.

```text
인터넷 → Caddy :80/:443 (자동 인증서)
       → Nginx (API/IP 요청 제한)
       → /api, /admin, /static: Gunicorn + Django + WhiteNoise
       → 나머지: Next.js standalone
Django + account/meta/creative worker → PostgreSQL
Django + creative worker → 비공개 creative_media 볼륨
```

앱·DB·Nginx는 호스트 포트를 열지 않는다. Caddy는 전달 헤더를 덮어쓰고 Django는 이 경로에서만 HTTPS·클라이언트 IP를 신뢰한다. CDN/로드밸런서를 앞에 추가할 때는 신뢰 프록시와 IP 제한을 다시 검증한다. Nginx 제한은 IP당 초당 10건, burst 40건이며 DRF 업무별 제한은 DB 캐시로 프로세스 간 공유한다. DRF 제한은 경쟁 상황에서 근사치이므로 엄밀한 과금 한도에 사용하지 않는다. OAuth 쿼리가 접근 로그에 저장되지 않도록 프록시 접근 로그를 끄고 Gunicorn은 경로만 기록한다.

## 개발자별 작업 흐름

| 상황 | 실행 방식 | 데이터·키 원칙 |
| --- | --- | --- |
| 일상 개발 | `just setup`, `just up`, `just check` | 개인 `.env`, 로컬 볼륨, 테스트 앱 키 |
| 동시에 여러 checkout | checkout마다 `COMPOSE_PROJECT_NAME`, `NEXT_HOST_PORT`, `DJANGO_HOST_PORT`, `POSTGRES_HOST_PORT`를 다르게 지정 | 포트·볼륨 분리, PUBLIC_SITE_URL/CSRF 및 callback도 포트에 맞춤 |
| PR 검증 | `just check`와 운영 이미지 검증 | 테스트 DB, 실제 API 비용 명령 제외 |
| 스테이징 | 별도 서버·도메인·환경 파일, 동일 운영 Compose | 운영 DB/비밀키/광고 계정 복사 금지 |
| 운영 배포 | 병합된 검증 SHA를 checkout 후 `scripts/production deploy` | 운영 전용 checkout·환경 파일·백업 |
| 긴급 수정 | 브랜치 → 검증 → PR → 병합 → SHA 배포 | 서버에서 직접 코드 수정 금지 |

운영 Compose는 `docker-compose.yml`에 덧붙이지 않는다. `just`는 로컬 `.env`를 자동 로드하므로 운영에서는 `scripts/production`만 사용한다. Compose는 셸 변수를 env 파일보다 우선하므로 로컬 환경을 export한 셸을 운영에 재사용하지 않는다. 서버는 운영 전용 사용자·새 로그인 셸을 사용한다. 모든 개발자는 PR에 검사 결과와 마이그레이션·롤백 영향을 남긴다. 배포 담당자 한 명이 배포하고 스크립트의 `flock`이 같은 환경 파일에 대한 동시 실행을 차단한다.

## 사용자가 준비할 항목

1. 위 사양의 인스턴스를 생성하고 [고정 IP를 연결](https://docs.aws.amazon.com/lightsail/latest/userguide/lightsail-create-static-ip.html)한다. 도메인의 A 레코드를 이 IP로 지정한다. IPv6를 운영하지 않으면 AAAA를 등록하지 않는다.
2. [Lightsail 방화벽](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-firewall-and-port-mappings-in-amazon-lightsail.html)에서 TCP 80/443을 공개하고 SSH 22는 관리자 IP로 제한한다. IPv6 사용 시 방화벽도 별도로 확인한다. 5432/8000/3000/8080은 열지 않는다.
3. [Docker 공식 Ubuntu 설치 절차](https://docs.docker.com/engine/install/ubuntu/)로 Engine, Buildx, Compose v2를 설치하고 재부팅 시 Docker 자동 시작을 확인한다. 배포 사용자의 Docker 권한은 호스트 관리자 권한에 해당하므로 담당자를 제한한다. Git, curl, openssl, util-linux(flock)도 준비한다. Node/Python/just를 서버에 별도로 설치할 필요는 없다.
4. 저장소를 `/opt/porturun`에 clone한다. private 저장소는 읽기 전용 deploy key 등 최소 권한 인증을 별도로 설정한다. 앱 컨테이너에 GitHub 자격 증명을 전달하지 않는다.
5. `/etc/porturun`과 `/var/backups/porturun`을 배포 사용자 소유·권한 700으로 만들고 `deploy/production.env.example`을 `/etc/porturun/production.env`로 복사한다. 파일 권한은 600으로 설정한다. 파일은 저장소 밖에 두고 별도 암호화 보관한다.
6. 자동 인스턴스 스냅샷, AWS 예산 알림, 외부 HTTPS 가용성 알림과 암호화된 외부 백업 저장소를 설정한다. 스냅샷만으로 DB와 이미지의 논리적 일관성을 보장하지 않는다.

환경 파일 값은 다음 기준으로 입력한다.

| 값 | 설정 |
| --- | --- |
| `SITE_HOST` | `app.example.com`처럼 스킴·경로·포트 없는 실제 도메인 |
| `ACME_EMAIL` | 인증서 운영 연락용 실제 이메일 |
| `PREVIEW_BASIC_AUTH_USERNAME` | 프리뷰 접근에 사용할 공유 사용자명 |
| `PREVIEW_BASIC_AUTH_PASSWORD_HASH` | `caddy hash-password --plaintext '<비밀번호>'`로 만든 해시. bcrypt의 `$`가 Compose 변수로 해석되지 않도록 `'$2a$...'`처럼 전체 값을 단일 인용부호로 감싸고 평문 비밀번호는 파일·저장소에 남기지 않음 |
| `DJANGO_SECRET_KEY` | `openssl rand -hex 48` 결과, 환경별로 독립 생성 |
| `POSTGRES_PASSWORD` | `openssl rand -hex 32` 결과(URL 안전), 운영 시작 후 단순 env 변경으로 DB 암호가 바뀌지 않음 |
| `KAKAO_*` | README의 운영 카카오 앱 설정 및 독립 HMAC 키 |
| `META_*` | 사용할 경우 운영 Meta 앱과 Fernet 키, 독립 HMAC 키 |
| `AI_CREATIVE_ENABLED` | 최초 `False`, 제한된 외부 연동 검증 후 `True` |
| `OPENAI_API_KEY` | AI 활성화 시 비용 한도를 둔 서버 전용 키 |

HMAC 키는 `openssl rand -hex 32`로 각각 따로 만든다. Fernet 키는 이미지 빌드 후 `docker run --rm --entrypoint python porturun-django:<SHA> -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`로 생성할 수 있다. 키 출력은 채팅·PR·로그에 저장하지 않는다. 설정 변경은 컨테이너 `restart`만으로 반영되지 않으며 `scripts/production up`으로 재생성한다. 도메인은 Next.js 빌드에도 포함되므로 도메인 변경 시 재빌드·배포한다.

카카오 리다이렉트는 `https://<도메인>/api/auth/kakao/callback/`, 연결 해제 웹훅은 `/api/webhooks/kakao/unlink/`이다. 어드민 키의 허용 송신 IP에 고정 IP를 등록한다. Meta 로그인은 `/api/integrations/meta/callback/`, 연결 해제는 `/api/integrations/meta/deauthorize/`, 삭제는 `/api/integrations/meta/data-deletion/`이다. 상세 권한은 README대로 설정한다. 실제 사업자 정보·약관·처리방침·문의 경로를 확정한 뒤 공개한다.

프리뷰 Basic Auth는 사이트 전체에 적용되므로 외부 헬스체크와 Kakao·Meta 서버 웹훅도 인증 없이는 차단된다. 프리뷰 단계에서 해당 연동을 실제 검증하려면 경로별 예외와 애플리케이션 서명 검증을 별도로 설계한다. 공개 전에는 Basic Auth 지시어와 두 환경 변수 의존성을 함께 제거한다.

## 첫 배포와 후속 배포

아래 명령은 운영 서버의 새 로그인 셸에서 실행한다. `<검증한-SHA>`를 PR 병합 후 확정한 전체 SHA로 교체한다.

```bash
cd /opt/porturun
git fetch origin
git checkout --detach <검증한-SHA>
export DEPLOY_ENV_FILE=/etc/porturun/production.env
export RELEASE_TAG=$(git rev-parse HEAD)
export BACKUP_DIR=/var/backups/porturun
scripts/production deploy
scripts/production status
scripts/production manage createsuperuser
curl --fail https://<도메인>/api/health/
```

`deploy`는 변경 없는 checkout/SHA 일치 확인 → 이미지 빌드 → Django 배포 보안 검사 → DB 기동 → 요청·worker 중지 → DB/비공개 자산 백업 → migrate/cache table 생성 → 전체 기동 순서다. 처음에는 빈 DB도 백업한다. 다음 배포도 동일하게 검증한 SHA를 사용한다. 새 코드와 이전 스키마가 호환되어야 백업 일회성 컨테이너도 안전하게 사용할 수 있다. 데이터 마이그레이션의 실행 시간과 역호환성을 PR에서 검토한다.

HSTS는 출시 초기 1시간만 적용하고 하위 도메인 강제/preload는 사용하지 않는다. 그래서 Django의 해당 선택 경고 `security.W005`, `security.W021`만 명시 제외한다. 나머지 배포 경고는 실패 처리한다. Caddy가 인증서를 발급하려면 DNS가 먼저 연결되고 80/443이 접근 가능해야 한다. `up --wait`는 외부 인증서 발급이나 worker 작업 성공까지 검증하지 않으므로 아래 확인은 별도로 수행한다.

배포 후 HTTPS 인증서·HTTP→HTTPS 이동, `/api/health/`, 관리자 CSS/로그인/CSRF, 카카오 신규·재로그인·취소·탈퇴/웹훅, 비공개 자산 접근 제어, worker 작업 처리와 재부팅 후 자동 복구를 확인한다. Meta는 읽기 연동·서명 callback·삭제를 확인하고 쓰기 등록이 `PAUSED`인지 검증한다. AI는 먼저 `scripts/production manage check_creative_providers`로 확인한다. `--include-image`는 실제 비용이 발생하므로 담당자가 결정해 실행한다.

## 백업, 복원, 실패 시 대응

배포 전에 **현재 서비스 SHA도 별도로 기록**한다. 백업 폴더 이름/release.txt는 명령을 실행한 SHA이며 이전 서비스 버전을 자동 추론하지 않는다. 백업은 동일 서버에만 두지 말고 DB dump, creative tar, 현재/이전 SHA, 암호화한 환경 파일을 외부 저장소에 보관한다. `COMPLETE`가 없는 디렉터리는 복원에 사용하지 않는다. 기존 이미지 태그를 보존하고 `docker system prune -a`를 무분별하게 실행하지 않는다. 기반 이미지 태그는 패치 업데이트를 허용하므로 바이트 단위 재현이 필요하면 레지스트리에 이미지 digest를 보관한다. Apple Silicon에서 만든 arm64 이미지를 x86 서버로 그대로 옮기지 않는다. 현재 절차는 서버 아키텍처에서 빌드한다.

```bash
# 운영 서버에서 정기 백업. 짧은 점검 시간을 공지한다.
scripts/production backup
# COMPLETE 및 외부 복사 성공을 확인한 뒤 서비스 재기동
scripts/production up
```

실패하면 중간 상태에서 자동으로 서비스를 다시 열지 않는다. `scripts/production logs`와 `status`로 원인을 확인한다. DB 변경이 아직 없거나 이전 코드와 호환되면 이전 SHA checkout과 RELEASE_TAG 변경 후 `up`으로 기존 이미지를 올린다. 스키마가 호환되지 않으면 무작정 이전 코드로 되돌리거나 역방향 migrate를 하지 않는다. 수정 배포 또는 백업 복원으로 진행하고 백업 이후 데이터 손실 범위를 확인한다.

복원 연습은 **운영과 분리된 서버/새 Compose 프로젝트 및 빈 볼륨**에서 먼저 수행한다. 백업 당시 코드와 비밀키가 있어야 암호화된 Meta token/사용자 식별자를 복원할 수 있다. 아래 `dc`는 해당 복원 환경 파일과 SHA를 지정한 셸 함수다. 운영 DB 위에서 실행하지 않는다.

```bash
export DEPLOY_ENV_FILE=/etc/porturun/restore.env
export RELEASE_TAG=<백업과-호환되는-코드-SHA>
export DEPLOY_PROJECT=porturun-restore
dc() { docker compose --env-file "$DEPLOY_ENV_FILE" -f compose.production.yml -p "$DEPLOY_PROJECT" "$@"; }
dc up -d --wait postgres
# 새 DB에만 복원한다. 실패하면 즉시 중지하고 원인을 확인한다.
dc exec -T postgres pg_restore -U porturun -d porturun --exit-on-error --no-owner < /복원경로/database.dump
dc run --rm --no-deps -T django tar xzf - -C /var/lib/porturun/creative < /복원경로/creative.tar.gz
dc run --rm --no-deps django python manage.py migrate --noinput
dc run --rm --no-deps django python manage.py createcachetable
dc up -d --wait
```

운영 개인정보를 복원했다면 worker가 실제 외부 API를 호출할 수 있으므로 격리·접근 제한과 외부 송신 차단을 먼저 준비한다. 복원 환경용 다른 도메인은 Next.js 이미지를 재빌드해야 한다. 로그인·자산 열람·레코드 수를 확인한 뒤 실제 복구 절차를 확정한다. 기본 목표는 일 1회 백업(RPO 최대 24시간), 복원 연습으로 RTO를 측정하는 것이다. 복구 요구가 더 엄격하면 DB 분리/PITR/객체 저장소 도입이 필요하다.

## 정기 운영

운영 담당자는 아래 관리 명령을 cron/systemd timer로 매일 실행하고 실패 알림을 연결한다. 스크립트 환경 변수와 절대 경로를 명시하고 배포 lock으로 실행이 생략/실패한 경우 재시도한다. 예약 등록은 서버 생성 후 별도로 한다.

```bash
scripts/production manage clearsessions
scripts/production manage purge_visits --execute
scripts/production manage purge_creative_data
```

탈퇴·연동 해제 작업을 위해 AI/Meta 기능을 사용하지 않아도 세 worker를 유지한다. 컨테이너의 running 상태만으로 성공을 판단하지 말고 작업 실패·오래된 pending/lease·삭제 지연을 관찰한다. 로그는 컨테이너당 10 MB × 3으로 제한된다. 월 1회 OS/기반 이미지 보안 업데이트와 스테이징 검증을 하고 디스크 여유 25% 아래, 메모리 지속 80% 이상, CPU burst 고갈을 증설 검토 기준으로 삼는다. 백업 보관 기간은 개인정보 삭제 정책과 맞추고 만료 백업도 삭제한다.

## 운영 이미지 로컬 검증

```bash
just check
scripts/test-production
```

두 번째 명령은 운영 이미지를 빌드하고 임시 프로젝트·새 DB·새 볼륨으로 실제 HTTPS, 관리자 CSS/보안 쿠키, 비공개 자산 쓰기 권한, DB dump 복원과 자산 tar 복원을 확인한 뒤 임시 컨테이너·볼륨을 삭제한다. Docker, curl, openssl이 필요하며 기본 테스트 포트 19080/19443을 쓴다. 충돌 시 `SMOKE_HTTP_PORT`, `SMOKE_HTTPS_PORT`로 변경한다. 남은 `smoke-*` 이미지는 검증 후 수동 정리할 수 있다. 테스트의 `curl -k`는 localhost의 자체 인증서에만 사용하며 실제 공개 배포에서는 사용하지 않는다. ARM 로컬 검증 이후 x86 Lightsail에서도 배포 보안 검사와 공개 HTTPS 검증을 수행한다.
