# 운영 배포

운영 서비스는 단일 호스트의 고정 PostgreSQL·Caddy와 blue/green 앱 슬롯으로 구성한다. 새 릴리스는 기존 앱이 응답하는 동안 이미지 빌드, 설정 검사, 온라인 DB 백업, 마이그레이션, 컨테이너 준비를 마친다. 세 도메인의 HTTPS 응답을 확인한 후 Caddy 설정을 reload하고 worker를 교체한다. 첫 구형 구성 전환 때는 Caddyfile 바인드 마운트가 이전 파일 inode를 가리킬 수 있어 Caddy 컨테이너를 한 번 교체한다. 이후 슬롯 전환은 Caddy 컨테이너를 유지한다.

## 배포 전

운영 센터의 접속 경로는 `/vhxnfjsqnwkehlwk!/`이며 마지막 `/`를 생략하면 같은 경로로 이동한다. 기존 `/admin` 및 하위 경로는 404로 응답하고 새 주소를 안내하지 않는다. 경로를 변경할 때는 Django의 `config/admin_route.py`, 세 Nginx 설정과 Next.js의 서버 리라이트를 같은 릴리스에 반영한다. 새 경로를 `robots.txt`에 나열하지 않으며 관리자 HTML의 `noindex, nofollow`를 유지한다. 경로 변경은 접근 제어를 대체하지 않는다. 운영자에게 새 북마크를 전달하고, rollback 대상에도 동일한 관리자 경로와 아래 인증 보호가 포함되어 있는지 확인한다.

### 운영 센터 보안 초기 설정과 복구

관리자 로그인은 비밀번호와 인증 앱(TOTP) 또는 일회용 복구 코드를 모두 요구한다. 모든 관리자 URL과 직접 POST에 동일하게 적용되며 일반 포털 세션으로 우회할 수 없다. 전용 host-only 쿠키는 관리자 경로로 제한되고 유휴 30분·절대 8시간에 만료된다. 위험 작업은 최근 5분 이내의 MFA 재인증과 선택형 처리 사유가 필요하다. 미정산 강제 탈퇴 권한은 일반 운영 관리자 그룹에 포함되지 않는다. 조회자는 변경 액션을 직접 POST해도 실행할 수 없다.

1. 새 릴리스 전에 `/etc/porturun/production.env`에 별도의 `ADMIN_MFA_ENCRYPTION_KEY`를 추가한다. Fernet 키는 `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`로 안전한 관리 환경에서 생성하고 비밀 저장소에 보관한다. 개발용 키나 Django/YouTube 키를 재사용하지 않는다. 이 값은 백엔드 런타임에만 전달하며 프론트 빌드 인자로 넣지 않는다. Docker의 정적 파일 빌드에서는 일회용 키를 생성한다.
2. `ADMIN_SECURITY_ALERTS_ENABLED=True`, `SLACK_SECURITY_CHANNEL_ID`, `SLACK_BOT_TOKEN`을 설정한다. 채널은 보안 담당자만 열람하도록 하고 봇의 메시지 권한을 준비한다. 기존 가입 알림 채널과 별도다. 운영자 생성·MFA 복구·역할 부여 명령은 운영에서 이 설정 없이 실행되지 않는다. 실제 전달 여부는 운영 준비 과정에서 채널 수신과 감사 상태 `SENT`를 함께 확인한다.
3. 이 릴리스의 accounts `0007`은 인증·시도 제한·감사 테이블을 추가하는 확장 마이그레이션이다. 기존 회원과 권한 데이터를 삭제하지 않는다. 기존 staff도 서버의 `enroll` 절차를 거쳐야 하며 MFA를 생략할 수 없다.
4. 운영 담당자마다 별도 계정을 만들고, 일상 업무 계정과 비상 계정을 분리한다. 현재 활성 슬롯 이름을 확인한 뒤 아래 명령의 컨테이너 이름을 맞춘다. 초기 비밀번호는 터미널의 비표시 입력으로만 받는다. `--actor`에는 내부 운영 식별자를, `--reason`에는 `support`, `incident`, `policy`, `offboarding`, `recovery` 중 하나를 쓴다. 비밀·연락처·자유 메모는 인자에 넣지 않는다.

```bash
# 일반 운영 관리자. 사용자 이름과 담당자 식별자는 실제 내부 식별자로 교체한다.
docker exec -it porturun-production-blue-django-1 python manage.py admin_operator create --username ops-alice --role manager --actor ops-owner --reason policy
# 읽기 전용 계정
# 동일 명령에 --role viewer 사용
# 별도 보관하는 비상 최고 관리자 계정
# 동일 명령에 --role emergency 사용
```

명령이 한 번 표시하는 등록 코드는 30분 동안 유효하다. 비밀번호와 다른 안전한 경로로 담당자에게 전달하고 터미널 로그·메신저 공개 채널에 보관하지 않는다. 담당자는 비밀번호 확인 → 등록 코드 → 인증 앱 QR/직접 입력 → 첫 TOTP 검증을 완료한다. 복구 코드 10개는 이때 화면에 한 번만 표시되며 DB에는 해시만 저장된다. 복구 코드는 일회용이고, 사용하면 다른 관리자 세션도 폐기된다. 인증 앱은 서버 시간과 맞아야 하며 사용한 TOTP는 다음 코드로 바뀔 때까지 다시 사용할 수 없다.

```bash
# 기존 staff의 최초 등록 / 만료된 미등록 코드 재발급
docker exec -it porturun-production-blue-django-1 python manage.py admin_operator enroll --username ops-alice --actor ops-owner --reason policy
# 기기·복구 코드 분실: 별도 경로로 본인 확인 후 실행
docker exec -it porturun-production-blue-django-1 python manage.py admin_operator recover --username ops-alice --actor ops-owner --reason recovery
# 퇴사·사고 대응: 계정 비활성화와 세션 폐기
docker exec -it porturun-production-blue-django-1 python manage.py admin_operator disable --username ops-alice --actor ops-owner --reason offboarding
# 계정 활성 상태는 유지하고 모든 세션 폐기
docker exec -it porturun-production-blue-django-1 python manage.py admin_operator revoke --username ops-alice --actor ops-owner --reason incident
# 인증 실패 제한의 계정 버킷만 해제. IP 제한은 유지
docker exec -it porturun-production-blue-django-1 python manage.py admin_operator unlock --username ops-alice --actor ops-owner --reason recovery
# 표준 역할 재설정. 별도 승인된 담당자에게만 --allow-force-withdraw 추가
docker exec -it porturun-production-blue-django-1 python manage.py admin_operator role --username ops-alice --role manager --actor ops-owner --reason policy
# 운영자·비상 계정 MFA 등록과 경보 설정을 모두 마친 뒤 최종 준비 검사
docker exec -it porturun-production-blue-django-1 python manage.py admin_security_check --gate
```

`recover`는 MFA 비밀·복구 코드·기존 세션을 폐기하고 새 등록 코드를 발급한다. 비밀번호를 생략하거나 계정을 자동으로 활성화하지 않는다. 비밀번호도 유출·분실했다면 같은 본인 확인 절차에서 Django의 대화형 `changepassword` 명령으로 함께 재설정한다. 비활성화된 계정 재활성화는 다른 최고 관리자가 최근 재인증·사유와 함께 수행한다. 비상 계정 접근도 보안 경보와 감사에 남는다.

인증 시도는 계정 10회·IP 50회/15분 예산을 사용하며 비밀번호·MFA·재인증이 함께 소비한다. 성공하면 계정 예산만 초기화한다. IP는 신뢰된 Caddy가 설정한 주소만 사용하고 IPv6는 /64로 묶는다. 원본 앱·gateway 포트를 공개하면 이 전제가 깨지므로 게시하지 않는다. Redis 장애에서도 DB 제한과 MFA 사용 이력 잠금은 유지된다.

보안 감사에는 이벤트 코드·선택 사유·운영자 참조·HMAC 식별자만 보관하고 URL 쿼리·실제 IP·인증 코드·자유 입력을 기록하지 않는다. 최고 관리자는 운영 센터의 보안 감사를 조회할 수 있다. 보관 기간은 365일이며 matching-worker가 정리하고 보안 경보를 발송한다. 발송은 UUID 기반 중복 억제와 최대 5회 재시도를 사용한다. Slack의 전달 보장 특성상 타임아웃 뒤 중복 수신 가능성은 있으며, 감사 UUID로 같은 사건을 구분한다. 실패·15분 이상 지연은 기존 host heartbeat/SNS 모니터에도 표시된다. 채널·자격 증명 장애를 복구한 뒤 `python manage.py admin_security_alerts <감사-UUID> --actor ops-owner --reason incident`로 실패한 경보 하나를 재시도한다. 같은 UUID를 유지하며 이미 성공한 경보는 재발송하지 않는다. 이번 릴리스와 함께 host 운영 도구와 Lambda 모니터 코드를 갱신해야 한다. 갱신 전후 `admin_security_check`와 host 상태의 `admin_security` 필드를 확인한다.

DB 백업에는 암호화된 MFA 정보가 포함된다. 복원에는 당시의 `ADMIN_MFA_ENCRYPTION_KEY`와 HMAC용 `DJANGO_SECRET_KEY`가 필요하므로 키는 DB 백업과 다른 접근 경계의 비밀 저장소에서 별도 복구 가능하게 보관한다. MFA 키를 임의 변경하면 기존 인증 앱을 사용할 수 없다. 키 교체·유실 시 점검 시간에 새 키를 준비하고 개인별 `recover`와 재등록을 수행한다. 복원 후 `admin_operator revoke`로 계정별 세션을 폐기하고 등록/복구 코드 사용 이력이 복원 시점으로 돌아갔는지 검토한다. 오래된 백업의 복구 코드·TOTP 사용 이력을 그대로 신뢰하지 말고 `recover`로 재등록한다.

`admin_security_check --compatible`은 `admin-security-v1`을 반환한다. 배포 스크립트는 이 보호를 제공하지 않는 이전 슬롯으로의 수동 rollback을 차단한다. 최초 보안 릴리스 전환 후에는 계정 개통 전에 두 슬롯을 모두 보호 버전으로 준비해 안전한 rollback 대상을 확보한다. 문제 발생 시 관리자 경계를 닫고 전진 수정하며 인증을 끄는 우회 설정을 만들지 않는다. 자동 배포 실패 복귀는 계정 개통 전 초기 전환에만 구형 슬롯을 사용할 수 있으므로, 준비되지 않은 초기 전환 중에는 운영 계정을 발급하지 않는다.

로컬 브라우저 검사는 `scripts/test-e2e`가 외부 자격 증명이 없는 격리 DB와 매 실행 무작위 MFA 시드를 사용한다. `seed_local_qa`의 기존 DEBUG·계정 소유권 검사 뒤에만 테스트용 인증 기기를 만들며 운영에서 실행할 수 없다. 운영 모드의 별도 스모크 DB에서는 `deploy/smoke_admin.py`로 Secure 쿠키·CSRF·비밀번호 단독 접근 거부·MFA·복구를 확인한다.

GitHub Actions가 아닌 로컬 Docker 환경에서 다음 검사를 모두 통과시킨다.

```bash
just check
scripts/test-production
```

`just check`는 백엔드 검사·테스트와 프론트엔드 타입체크·단위 테스트·production build, 네트워크와 인증 파일이 없는 보조 도구·운영 백업 테스트를 실행한다. `scripts/test-production`은 실제 배포 명령으로 HTTPS, 백업 복원, 슬롯 전환, rollback을 격리된 Docker 환경에서 검사한다. 새 운영 백업 도구도 해당 테스트 DB를 dump하고, 네트워크가 없는 임시 PostgreSQL에 복원한 뒤 암호화·다운로드 검증·복호화 후 재복원을 확인한다. merge commit으로 병합한 `main`의 전체 SHA만 배포한다.

`ptr_manage`의 수동 보조 도구는 웹서비스 운영 환경을 공유하지 않는다. Admin 요청용 광고주 수집기만 전용 환경 파일·공유 작업 볼륨을 가진 별도 서비스로 슬롯 전환에 연동한다. 보조 도구 실행은 [별도 안내](../ptr_manage/README.md)를 따르고, 웹서비스 환경 파일이나 DB·배포 자격 증명을 재사용하지 않는다. 정기 실행을 추가할 때는 단일 실행 보장과 실패 관측을 별도로 검증한다.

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

배포 스크립트는 백업 파일을 검증하고 `COMPLETE` 표식을 만든다. 이미지와 작업 트리가 검증을 통과하지 못하거나 새 슬롯이 건강하지 않으면 기존 경로를 유지한다. 경로 전환 후 실패하면 호환되는 이전 경로와 worker를 복원한다. 광고주 전환 후 구 캠페인 코드로의 복귀는 차단한다.

## 광고주 중심 전환의 세 릴리스

캠페인 제거는 기본 `deploy`에서 한 번에 실행하지 않는다. `advertiser_schema`는 마이그레이션 단계와 계정·채널·단가·동의·분석의 건수·SHA256 지문을 출력한다. 원본 연락처나 인증 정보는 출력하지 않는다. 확장 전 활성 Django에서 해당 명령을 사용할 수 없다면 새 이미지의 일회성 컨테이너로 읽기 전용 기준을 기록한다. 운영의 기존 캠페인·상담·광고주 관계가 없는 제안·문의가 발견되면 전환은 중단된다. 이관 계획을 보완하고 기존 데이터를 보존한다.

1. 확장 릴리스의 병합된 `main` SHA에서 `scripts/production expand`를 실행한다. 검증된 백업 후 `matching.0038`까지만 적용하며 공개 경로는 바꾸지 않는다. 승인 광고주·채널·가격·동의·로고의 보존 기준과 백업 복원을 확인한다.
2. 호환 코드 릴리스의 병합된 SHA에서 `scripts/production deploy transition`을 실행한다. `0039`는 공통 광고주를 이관하고 구 테이블·컬럼을 남긴다. 첫 전환에서 구 코드가 실행 중이면 Caddy의 503 점검 응답과 구 Django·worker 정지로 동시 캠페인 쓰기를 막는다. 마이그레이션 후 준비된 새 슬롯으로 전환한다. 전환 스키마 적용 후 실패하면 구 코드로 돌아가지 않고 점검 상태를 유지한다. 호환 릴리스를 정방향으로 다시 배포한다.
3. 실제 운영 등록 → 역제안 → 연락 → 가입 인계 → 조건 승인 → 제작·검수 → 정산을 확인한다. `deploy transition`을 다시 실행해 두 슬롯과 해당 worker 이미지 모두 호환 코드로 확보하고 지원하는 이전 슬롯의 rollback을 확인한다. 접수 대기·미전달·연락 예정·알림 실패·인가 오류를 운영 대시보드에서 점검한다.
4. 제거 릴리스의 병합된 SHA에서 `scripts/production deploy contract`를 실행한다. 두 슬롯의 `advertiser-compatible-v1` 응답과 worker 이미지 일치를 확인한 후 `0040`을 적용한다. 남아 있는 legacy Django·worker 컨테이너는 퇴역한 뒤 제거해야 한다. 예전 캠페인·상담 데이터가 한 건이라도 있으면 삭제를 차단한다. 개별 협업 금액의 호환 트리거는 유지한다.

모든 단계에서 저장소 밖의 백업, 실제 복원 검사와 보존 지문 비교를 수행한다. 단계별 명령은 적용한 스키마의 `post_migrate` 신호도 실행해 새 Admin 권한과 운영 그룹을 동기화하며 기존 그룹 회원은 보존한다. 기본 `deploy`는 전환 단계까지 적용하며, 제거 완료 DB에서는 과거 단계를 역으로 실행하지 않는다. `rollback`은 전환 후 데이터를 읽을 수 있는 이전 슬롯만 허용한다. DB 마이그레이션을 자동으로 되돌리지 않는다. `scripts/test-production`은 세 단계의 백업 복원·운영 권한과 전환·제거 뒤 호환 슬롯 rollback을 임시 프로젝트에서 검사한다.

## 광고주 크레딧의 확장·테스트·운영 전환

기본값은 `ADVERTISER_MONETIZATION_ENABLED=false`, `PAYMENTS_WRITE_ENABLED=false`, `TOSS_MODE=off`다. 유형별 분석 색인과 billing 테이블은 확장 단계에 적용되며 billing의 초기 의존성은 matching 0038이다. 제거 마이그레이션 0040은 실제 운영 협업 확인 전까지 계속 유예한다. 기존 동의 discovery-v1은 유료 분석 동의로 전환하지 않는다. 인플루언서가 새로운 discovery-v2 문구에 동의한 채널만 유형별 색인을 수집한다.

샌드박스는 별도 DB·Redis·도메인에서 `ADVERTISER_AUDIENCE_ENABLED=true`, `ADVERTISER_MONETIZATION_ENABLED=true`, `PAYMENTS_WRITE_ENABLED=true`, `TOSS_MODE=test`와 같은 상점의 test 클라이언트·시크릿 키를 사용한다. `PAYMENT_TOKEN_ENCRYPTION_KEY`에는 YouTube 키와 별개인 Fernet 키를 설정하고 백업·복구 환경에도 동일하게 보존한다. 시크릿은 Django·worker에만 제공한다. Next.js 빌드 인자에는 결제 키를 넣지 않으며 공개 클라이언트 키는 인증된 지갑 응답에서 읽는다. 토스 결제위젯 DEFAULT 설정의 초기 결제수단은 국내 카드·간편결제만 활성화한다.

토스의 PAYMENT_STATUS_CHANGED 웹훅 URL은 `https://<광고주 도메인>/api/payments/toss/webhook/`이다. 웹훅은 알려진 주문의 재조회를 예약하며 본문으로 적립하지 않는다. matching-worker가 승인·취소 상태를 조회해 복구한다. 테스트 승인, 결제창 취소, 부분 환불과 새로고침·모바일 복귀를 확인한다. 운영자 Admin의 충전 주문·환불 복구 동작은 최근 MFA 인증과 처리 사유를 요구하며 지갑 원장 점검과 함께 감사 이력을 남긴다. 자동 점검은 원장 합계·주문별 미사용 잔량·환불 예약을 비교하며 불일치 지갑의 신규 금융 쓰기를 차단한다.

실제 과금 활성화 전 토스 계약·라이브 키, 인플루언서 재동의, YouTube 파생 지표 조건 수락 및 유료 분석·광고주 공유 허용 범위를 확인한다. 근거와 적용 범위를 운영에서 보관하고 `TOSS_CONTRACT_APPROVED`, `YOUTUBE_DERIVED_TERMS_ACCEPTED`, `YOUTUBE_PAID_SHARING_APPROVED`를 모두 true로 설정한 뒤에만 live 쓰기를 허용한다. 라이브/테스트 키 혼합은 시작 검사에서 거절한다. 신뢰 프록시 네트워크만 `DISCOVERY_TRUSTED_PROXY_CIDRS`에 지정하여 클라이언트가 전달한 IP를 임의로 신뢰하지 않도록 한다. 정밀 필터의 간접 추정은 완전히 제거할 수 없으며 보호 범위는 잠긴 원문 수치·캐시·권한 우회 차단이다.

긴급 중지는 monetization을 유지한 채 `PAYMENTS_WRITE_ENABLED=false`로 재배포한다. `TOSS_MODE`와 기존 시크릿·암호화 키도 유지하여 이미 시작한 승인 복구와 미사용 환불을 계속 처리한다. 신규 충전·해제는 차단하고 유효한 열람·기존 대화는 유지한다. 원장 또는 승인 대기 주문이 생긴 후에는 `advertiser_schema --billing-compatible`가 billing-compatible-v2를 반환하는 슬롯으로만 rollback한다. 현재 금융 상태 조회가 실패하면 rollback을 중단한다. 과금 이전 코드나 DB 역마이그레이션으로 돌아가지 않는다. DB 백업과 결제 키 암호화 키를 함께 복원하고 토스의 실제 상태를 재조회한다.

운영에서는 REVIEW 주문·지갑, 장시간 PENDING 환불, CONFIRMING 주문, 처리되지 않은 웹훅, 원장 불일치 감사 이력을 확인한다. 제공자 취소 결과가 불명확하면 예약을 유지한다. 확정 거절과 재조회에서 취소되지 않은 상태를 모두 검증한 환불은 FAILED로 기록하고 예약 크레딧을 복구한다. 외부 취소 불일치와 사용된 크레딧은 임의 적립·원장 수정으로 해결하지 않으며 원결제 상태와 사용 기록을 비교해 운영 검토한다. 제공자 조회·복구 및 원장 점검 외에 금융 상태를 직접 바꾸는 Admin 입력은 제공하지 않는다.

광고주 승인 상태를 보완 필요·확인 중으로 바꾸더라도 기존 충전 내역과 미사용 환불은 로그인한 소유자에게 제공한다. 확인 화면의 **기존 크레딧 내역·환불**에서 이용하며 신규 충전·채널 해제는 승인 전까지 차단한다.

공식 연동 근거: [토스 SDK v2](https://docs.tosspayments.com/guides/v2/payment-widget/integration), [YouTube 보고서](https://developers.google.com/youtube/analytics/channel_reports), [파생 지표 정책](https://developers.google.com/youtube/terms/derived-metrics-policy), [개발자 정책](https://developers.google.com/youtube/terms/developer-policies).

## 사업자 정보·동의·유료 출시 조건

공개 정보의 원본은 `ptr_django/compliance/content.json`이다. 상호 포투런, 대표 이학선, 등록번호 622-33-01831, 일반과세, 사업장 서울특별시 관악구 남부순환로 1921-1, 301-A9호, 공개 연락처 010-5375-3595 / leehaksun@porturun.com을 사용한다. 통신판매업 신고번호·사업자 확인 URL·호스팅 제공자와 실제 처리업체 목록은 확인 전까지 빈 값으로 둔다. 빈 값이나 확인되지 않은 근거가 있으면 실결제를 켜지 않는다. 등록증의 업태·종목은 아직 확인되지 않았다.

처음에는 결제 OFF 상태로 사업자 표시, `/terms`, `/privacy`, `/pricing`과 보완 화면을 배포한다. `/api/legal/`에는 공개 정보·현재 문서 버전과 지문만 제공하며 승인 근거 참조·계약 원본·비밀값은 포함하지 않는다. 운영 근거는 접근을 제한한 별도 보관소에 두고 Admin의 **출시 조건 확인**에 문서 참조·적용 범위·확인 결과·시각·재확인 기한을 기록한다. 기본 결과는 **미확인**이다. 근거가 없는 상태에서 **요건 충족**으로 선택하지 않는다.

| 출시 조건 | 보관할 실제 확인 내용 |
| --- | --- |
| 통신판매업 신고 | 실제 업태·종목, 관할 신고번호, 구매안전서비스 서류 또는 적용 제외 근거, 공개 사업자 확인 주소 |
| PG 계약 | 현재 크레딧·168시간 서비스 설명에 대한 Toss 계약·카드사 심사, 상점·키·결제수단, 취소 가능기간 |
| OAuth | 실제 프로젝트·앱 이름·도메인·리디렉션·권한, Google 검증 상태와 적용되는 검증 요건 |
| YouTube | CPV·타깃 CPV 파생 지표 조건 수락과 광고주에게 비공개 분석을 제공·과금하는 현재 모델의 허용 범위, 필요한 서면 승인 |
| 환불 제한 | 168시간 동안 갱신되는 서비스의 공급 방식·가분성·청약철회 제한 요건, 미공급 부분과 오류 등 법정 반환의 처리 |
| 개인정보 | 실제 인증·결제·호스팅·메일·오류 추적·분석·백업 업체, 처리 역할·국가·항목·목적·기간·근거·연락처·이전 시기/방법·거부 방법과 영향 |
| 세무·신고 적용 | 충전과 공급의 매출·부가세 귀속, 카드 전표·현금영수증·세금계산서의 적용과 중복 발급 방지, 부가통신사업 신고/면제, 자사 전용 크레딧의 전자금융업 적용/제외 근거 |

YouTube 파생 지표 정책의 조건 수락은 유료 접근과 비공개 데이터 공유 허용을 자동으로 대체하지 않는다. 심사 자료에는 실제 요청 권한, 채널별 데이터 흐름, 제공 대상·항목·기간 선택, 철회·연결 해제·삭제, 원본 지표와 포투런 추정치 구분, 상품 예시·과금 지점을 포함한다. 현재 CPV·타깃 CPV·상세 분석 범위를 유지한다. 168시간 상품의 환불 제한 요건이 성립하지 않으면 **요건 미충족**으로 남기고 실결제를 계속 차단한다. 체크박스만으로 법정 권리가 배제된다고 설명하지 않는다.

`processors`의 각 항목은 `name`, `role`, `country`, `items`, `purpose`, `retention`, `basis`, `contact`, `transfer_time`, `transfer_method`, `refusal`을 실제 계약에 맞는 문자열로 기재한다. 수탁자와 독립 처리자·제3자 제공을 구분하고 국내 처리에는 국내 처리 범위를 명시한다. 리전은 코드에 있는 예시로 추정하지 않고 실제 서비스 설정·계약으로 확인한다. 결제 키·계약 원문·수탁자 계정 자격 증명·신분증은 이 공개 파일에 넣지 않는다.

내용을 바꿀 때는 이미 공개한 문서의 버전을 새로 정한 뒤 `python3 scripts/sync-legal-content`를 실행한다. 개인정보 처리업체도 privacy/analytics 문서 지문에 포함된다. `just check`가 원본·지문·프런트엔드 사본의 일치를 확인한다. 배포 명령은 공개 원문과 당시 상품 표시를 보존하며, 같은 버전의 원문을 덮어쓰면 중단한다. 이전 원문은 `/api/legal/documents/<문서>/<버전>/`에서 확인한다. 중요한 불리한 변경은 약관의 사전 안내를 이행하고 기존 구매 조건을 소급 변경하지 않는다. 전체 정책 지문이 바뀌면 출시 근거도 새 범위로 다시 확인한다.

### 회원과 사업자 심사

만 14세 이상 확인과 약관 수락은 가입 전에 각각 선택하고 버전·내용 지문·시각을 서버에 기록한다. 개인정보처리방침 전체를 가입 필수 동의로 만들지 않는다. YouTube 연결에는 현재 읽기·수집 안내를 별도로 확인하고 비공개 분석의 광고주 제공은 별도 대상·항목·기간 동의를 받는다. 이전 문서의 수락이나 운영 승인만으로 새로운 동의를 생성하지 않는다.

기존 광고주 승인과 **사업자·대표자 검증**은 별개다. 기존 `representative`는 담당자 이름으로 유지한다. 상호·등록번호·등록상 대표자와 대표/위임 권한을 실제 등록증과 확인하고 비공개 근거 참조를 기록한다. 필요한 미성년 사업자 예외에는 영업 허락·계약 능력 근거를 함께 확인한다. 일반 인플루언서에 보호자 인증을 추가하지 않는다. 검증 액션은 권한·최근 MFA·처리 사유·2단계 확인을 요구한다. 등록 정보 변경이나 검증 철회는 신규 구매·새 협업 확정을 제한하고 기존 대화·조회·승인 복구·환불은 유지한다.

### 활성화와 중지

모든 조건을 실제로 확인한 뒤 필요한 기존 승인 환경 값과 live 키를 설정하고 준비된 릴리스 환경에서 다음을 검사한다. 검사를 위해 근거를 자동 생성하거나 빈 확인을 채우지 않는다.

```bash
python manage.py business_readiness_check --gate
python manage.py admin_security_check --gate
python manage.py billing_audit
```

`business_readiness_check --gate`는 미완료 시 실패한다. 실제 배포는 마이그레이션 이후·경로 전환 이전에 `--gate-if-live --record-advertising`을 실행한다. OFF 상태에서는 문서를 배포할 수 있고, live 신규 쓰기 상태에서는 실패 시 공개 경로를 전환하지 않는다. API도 새로운 주문·차감마다 출시 근거를 확인한다. 테스트 환경의 통과는 운영의 신고·계약·외부 승인이나 실제 결제 성공을 뜻하지 않는다.

병합한 `main` 전체 SHA로 배포한 뒤 운영자 소액 실결제에서 2크레딧 충전 → 채널 1개에 1크레딧 사용 → 남은 1크레딧 원화 환불을 확인한다. 사용한 이용권의 168시간 권한과 기존 대화는 유지되어야 한다. 같은 이용권 재선택·새로고침·복귀·중복 웹훅, 본인 영수증, PG 재조회와 원장 대사를 함께 확인한다. 이 실제 검증 전에는 유료 출시 완료로 기록하지 않는다. 신규 과금 중지는 `PAYMENTS_WRITE_ENABLED=false`로 하고 기존 provider 설정·암호화 키를 유지한다. 금융 데이터 이후 rollback은 `billing-compatible-v2` 릴리스만 허용한다.

### 환불·고객지원·대사

지원 이메일로 들어온 환불·권리 요청·분쟁을 Admin의 **고객지원·권리 요청**으로 접수한다. 요청자·유형·사유·법정 처리 기한·처리 결과를 관리하고 일별로 지연 건을 확인한다. 개인정보 요청은 일반 탈퇴 제한과 별도로 심사한다. 본인 확인은 필요한 범위로 한정하고 지급 계좌나 신분증을 공개 메모·분석·로그에 넣지 않는다.

일반 환불은 원주문의 미사용 크레딧이다. 법정 사유·미공급·중복 공급의 반환은 원공급 증빙을 해당 지원 건에 연결하고 검토 결과·비공개 외부 근거 참조를 기록한 뒤 **법정·미공급·중복 공급 반환 예약**을 실행한다. 원사용 분개를 고치지 않고 `COMPENSATION` 보상 분개와 환불 예약을 같은 트랜잭션으로 생성한다. 원공급의 반환은 한 번만 가능하고 원결제 금액을 넘을 수 없다. 이미 나중에 구매한 이용권은 취소하지 않는다. 부분 공급의 법정 금액을 산정할 때 현재 일반 환불 정책을 임의로 바꾸지 않으며, 필요한 경우 해당 이용권 전체 금액을 반환하는 보상 경로와 실제 근거를 확인한다.

장기 보유 크레딧은 PG 취소 가능기간 이후에도 환불 접수를 받는다. PG의 **확정 거절 코드와 재조회**에서 실제 취소가 없음을 확인한 뒤 같은 요청자·주문의 실패 환불을 **수동 지급 예약으로 이관**한다. 예약된 수량은 사용·다른 환불에 사용할 수 없고 worker는 PG 취소를 다시 보내지 않는다. 운영자는 원결제·기존 외부 취소·본인 지급 방법을 대사한 후 실제 반환을 실행하고 고유 지급 증빙 참조를 남겨 **실제 수동 지급 증빙 기록·완료**를 처리한다. 시스템은 송금하지 않는다. 모호한 타임아웃·조회 불가·외부 취소 불일치는 완료 처리하지 않고 예약과 지원 건을 유지해 PG와 확인한다. 같은 원환불의 수동 이관·중복 완료는 추가 분개를 만들지 않는다. 수동 반환에 따른 원거래 영수증·세무 조정도 확인한다.

카드 전표는 서버가 검증한 `receipt.url`, 현금영수증은 `cashReceipt.receiptUrl`로 본인 주문에 제공한다. 실제 결제수단별 발급·취소를 [Toss 증빙 안내](https://docs.tosspayments.com/guides/v2/learn/payment-results)와 상점 계약에 따라 확인한다. 테스트 링크는 실제 전표 검증을 대신하지 않는다. 정산 증빙은 Admin의 **PG·실입금 대사 자료**에 원주문·PG 참조·수수료·정산액·은행 입금을 연결한다. 다음 CSV는 회원 연락처·결제 키를 포함하지 않으며 정산 자료가 없는 값은 빈 값으로 남긴다.

```bash
python manage.py billing_reconciliation > /보호된-운영-경로/credits-reconciliation.csv
```

일별로 충전액·공급 수량·보상 수량·미사용 잔액·예약·PG 취소·별도 반환을 맞추고 실제 PG 정산표·은행 입금과 비교한다. PG 수수료·정산액을 총결제액에서 임의 추정하지 않는다. 보호된 지급 근거와 세무 증빙은 적용 보존기간 동안 유지한다.

### 동의 철회·파기·복구

`PRODUCT_ANALYTICS_ENABLED=false`가 기본값이다. PostHog 처리업체 목록과 현재 개인정보 근거를 확인한 상태에서 현재 선택 동의·만 14세 이상·약관을 충족한 요청만 브라우저·서버 수집을 허용한다. 처음에는 세션 재생·자동 입력/요소 수집을 끈다. 가명 식별자를 익명이라고 설명하지 않는다. 실제 PostHog 보존기간 90일·철회 사용자 처리 방법을 계정 설정과 계약에서 확인한다. 분석을 중지할 때는 플래그를 내려 신규 수집을 막고 수탁자 보관 자료의 삭제 요청도 처리한다.

비공개 분석은 연결 상태·Google의 실제 권한·현재 문서·제공 대상·항목·만료·검증 광고주·YouTube 허용 근거를 함께 만족해야 한다. 제공 동의를 교체·철회하면 이전 동의는 종료 기록으로 남고 다음 조회부터 차단한다. 연결 해제는 OAuth 토큰·보고서·영상·파생 색인과 캐시를 삭제한다. 이미 상대방이 확인한 자료의 회수까지 보장하지 않는다.

matching-worker의 housekeeping은 종료된 일반 대화·첨부 1년, 거래 조건 5년, 완료된 불만·분쟁 3년, 종료된 상품 표시 6개월을 구분한다. 현재 공개 중인 표시는 공개가 끝난 뒤 보존기간을 판단한다. 탈퇴 시 원장 자체와 최소 거래 신원을 분리하고 신원은 결제 키와 별도로 암호화한다. 잔액·진행 중 결제/환불·분쟁은 보존 종료 전에 확인한다. 법적 보존 대상은 사유와 종료 시점을 정하고 무기한 열린 지원 건으로 남기지 않는다. 임의 DB 삭제·원장 수정으로 처리하지 않는다.

삭제·철회 요청의 최소 감사 참조를 별도 보호된 보관소에 기록한다. 백업 복원 시 최신 삭제·철회 목록을 먼저 대조하고 접속을 재개하기 전에 파기를 재적용한다. 복원된 동의가 현재 동의를 대체하지 않도록 제공 동의와 OAuth 상태를 다시 확인한다. 운영 장애·개인정보 사고에는 접수·접근 차단·증빙 보전·법정 통지/신고 기한과 복구 책임자를 이학선으로 연결한다.

## 기업 수집·연락·가입 인계

`ptr_manage`에서 기록한 시트를 UTF-8 CSV로 내보내고 Admin의 **수집 영상 검수 → CSV 가져오기**에서 미리보기 후 가져온다. 영상URL/videoId, 영상제목, 채널명, 게시일, 수집일시, 추정광고주, 근거발췌 열을 사용한다. BOM·광고주 미상·복수 추정값도 후보로 보관한다. 같은 영상의 재가져오기는 검수 결과를 덮어쓰지 않는다. 공식 사이트와 실제 광고주를 수동 확인해 기존 기업에 연결하거나 기업 초안을 만들고, 로고·소개·제품·광고 근거를 검수한 뒤 별도로 공개한다. 후보 생성은 자동 공개나 외부 발송을 수행하지 않는다.

공통 기업 목록의 진행 중 역제안·미전달·다음 연락과 제안 담당자를 확인한다. 실제 메일·전화·문의 폼 연락 후 **기업 연락 기록**에 시각·회신·후속 연락을 기록한다. 공개 안내에는 연락처와 회신 원문을 넣지 않는다. 전달을 기록하기 전에는 접수 상태이며 검토 기한이 없다. 실제 전달부터 14일 검토 기한을 적용한다. 미가입 기업에 보내는 자료는 해당 제안에서 동의한 제안 정보와 공개 채널 정보로 제한한다. 비공개 분석 자료는 승인 계정과 기존 제안 공유 조건을 모두 충족한 콘솔에서만 조회한다.

기업 가입 시 광고주 인증 화면에서 공식 사이트·기업 실체를 확인하고 기존 공통 기업을 명시적으로 지정한다. 이름·이메일 도메인으로 자동 연결하지 않는다. 같은 기업 UUID와 제안·대화·첨부·읽음 위치를 유지하며 내부 연락 기록은 담당자 콘솔에 공개하지 않는다. 가입·인증 전 최종 조건 승인과 제작 시작은 서버가 거부한다. 운영은 기업 이름을 가장한 메시지 대신 포투런 명의의 진행 기록을 사용한다.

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

`ADVERTISER_AUDIENCE_ENABLED`는 기본 `false`다. 기존 탐색은 그대로 제공하고, 새 연령·성별 집계와 타깃 CPV, 인플루언서의 별도 동의 UI는 숨긴다. 새 기능을 켜기 전에 YouTube 승인 데이터의 제공 대상을 인증된 광고주 전체로 지정할 수 있는지, 타깃 CPV 파생 지표에 필요한 YouTube 정책 개정 동의·승인을 갖췄는지, 개인정보 처리방침과 동의 문구가 실제 제공 범위에 맞는지 확인한다. 그 결과를 배포 기록에 남긴 뒤 환경 파일에서 `ADVERTISER_AUDIENCE_ENABLED=true`로 설정해 배포한다. 문제가 생기면 `false`로 재배포하여 새 분석 노출을 즉시 끈다. 기존 채널은 켠 뒤에도 별도 동의 전까지 공개 채널 정보만 보인다.

## 배포 후

`scripts/production verify`로 Caddy, PostgreSQL, 활성 슬롯의 컨테이너·이미지 태그·완료된 DB 백업·세 공개 HTTPS 진입점·`/api/health/`를 확인한다. `/data/active-slot`과 `/data/previous-slot`은 Caddy 데이터 볼륨에 있다. 원격 Git HEAD도 배포한 `main`의 전체 SHA인지 확인한다. 배포 명령은 서비스 전환 과정에서 같은 검증을 실행한다. 주기적 확인은 아래 운영 백업·알림 구성으로 별도 설치한다.

앱 문제가 생기면 이전 앱과 현재 DB 스키마의 호환성을 확인한 뒤 `scripts/production rollback`을 실행한다. 이 명령은 이전 슬롯이 살아 있고 건강할 때 경로와 worker를 되돌린다. DB 마이그레이션은 자동으로 되돌리지 않는다. 이미 기록된 백업은 별도 복구 판단에 사용한다.

이전 앱 슬롯은 빠른 복귀를 위해 유지한다. 다음 배포 때 비활성 슬롯에 새 이미지를 올린다. 배포 및 백업 명령은 같은 환경 파일의 lock을 사용하므로 동시 실행하지 않는다.

## 단일 호스트 장애 범위

현재 운영은 서울 리전의 Lightsail 한 대와 그 안의 PostgreSQL 볼륨을 사용한다. blue/green은 앱 교체 중단을 줄이지만 호스트·디스크·가용 영역 장애를 흡수하지 못한다. 광고주 인증 자료와 협업 첨부도 데이터베이스에 저장된다. 백업 완료 여부와 복구 가능성을 배포 때마다 확인하고, 호스트 장애 시에는 백업으로 별도 복구가 필요하다.

## 운영 백업·알림 설치

`deploy/ops`는 웹서비스 및 `ptr_manage`와 분리된 호스트 운영 도구다. 코드를 저장소에 넣는 것만으로 AWS 리소스나 정기 실행이 생기지는 않는다. 아래 설치 후 실제 S3 객체·복원·이메일 수신까지 확인해야 운영 적용이 완료된다. 고정비가 큰 RDS, 로드밸런서, NAT Gateway는 이 구성에 포함하지 않는다.

CloudFormation 템플릿은 검증한 병합 SHA에서 생성한다. 템플릿에는 자격 증명·DB·운영 환경 값이 들어가지 않는다.

```bash
python3 deploy/ops/template.py /tmp/porturun-operations-template.json
```

서울 리전에서 `porturun-operations` 스택의 change set을 만들고 리소스·권한·요금 영향을 검토한다. `AlertEmail`에는 AWS 계정 소유자가 지정한 이메일을 넣는다. `MonthlyBudgetUSD` 기본값 55는 크레딧·환불 차감 전 **계정 전체** 비용의 알림 기준이며 지출을 차단하는 상한이 아니다. 실제 비용 80%·100%, 예상 비용 100%에서 알린다. 서버 축소 후에는 실제 청구와 다른 프로젝트 비용을 확인해 기준을 낮춘다.

스택은 비공개 S3, KMS RSA-3072 복구 키, S3 한 버킷의 `backups/`·`status/`에만 접근하는 콘솔 로그인 없는 IAM 사용자, SNS 이메일, 5분 주기의 Lambda·EventBridge, 14일 로그, 모니터 자체 오류 경보를 생성한다. 백업 사용자에게 객체 삭제, KMS 복호화, IAM 관리 권한을 주지 않는다. Lambda도 DB 백업을 읽거나 복호화하지 못한다. S3 공개 접근은 모두 차단하고 HTTPS만 허용한다. 스택을 삭제하거나 교체해도 백업 버킷과 복구 키는 보존한다. KMS 키를 비활성화·삭제하면 기존 백업을 복원할 수 없으므로 보존 대상에 포함한다.

새 스택을 처음 만들면 운영자의 인증된 AWS CLI에서 모니터 초기 상태를 한 번 생성한다. Lambda에는 버킷 목록 권한이 없으므로 상태 파일이 없으면 S3가 `404` 대신 `403`을 반환한다. 아래 조건부 생성은 기존 모니터 상태를 덮어쓰지 않는다. `PreconditionFailed`가 반환되면 파일이 이미 있으므로 다시 생성하지 않는다.

```bash
printf '{}\n' > /tmp/porturun-monitor-initial.json
aws s3api put-object --region ap-northeast-2 --bucket <BackupBucket-출력값> \
  --key monitor/state.json --body /tmp/porturun-monitor-initial.json \
  --content-type application/json --server-side-encryption AES256 --if-none-match '*'
```

복구 키의 공개 키만 호스트에 배포한다. `RecoveryKey` 출력의 전체 ARN을 사용한다. 아래 AWS CLI 명령은 복구 권한을 가진 운영자의 인증된 환경에서 실행하며 공개 키 파일에는 비밀값이 없다.

```bash
aws kms get-public-key --region ap-northeast-2 --key-id <RecoveryKey-ARN> \
  --query PublicKey --output text | base64 --decode > /tmp/porturun-recovery-public.der
openssl pkey -pubin -inform DER -in /tmp/porturun-recovery-public.der \
  -out /tmp/porturun-recovery-public.pem
```

IAM 백업 사용자에게 발급한 키는 `/etc/porturun/operations-aws.env`에만 넣고 `deploy/ops/aws.env.example`의 항목을 따른다. 화면·명령 출력·Git·웹서비스 환경·앱 이미지에는 넣지 않는다. 분실 또는 노출 시 새 키로 교체하고 기존 키를 폐기한다. KMS 개인 키와 복호화 권한은 호스트에 배포하지 않는다. 일상 운영은 MFA를 적용한 별도 운영자 역할과 임시 자격 증명을 사용하고 루트 계정은 복구·계정 관리에 한정한다. Lightsail 호스트의 백업 키는 이 제한된 S3 사용자와 별도로 관리한다.

`deploy/ops/operations.json.example`을 기준으로 `/etc/porturun/operations.json`을 만들고 버킷·복구 키 ARN을 스택 출력과 맞춘다. `/etc/porturun/recovery-public.pem`은 위 공개 키 파일을 사용한다. 두 운영 설정 파일은 root 소유·권한 600으로 둔다. 기존 `/etc/porturun/production.env` 값은 유지한다. 운영 저장소를 병합된 `main`의 전체 SHA로 갱신한 뒤 설치한다. 설치 중에는 기존 운영 백업 서비스가 실행 중이지 않은지 먼저 확인한다.

```bash
sudo OPERATIONS_RELEASE_SHA=<병합한-main-전체-SHA> scripts/install-operations
sudo systemctl list-timers 'porturun-*'
sudo journalctl -u porturun-backup.service -u porturun-heartbeat.service --since today
```

설치는 해시가 고정된 별도 Python 환경과 systemd timer를 사용한다. 첫 백업·DB 복원·원격 파일 검증·heartbeat가 성공한 뒤 정기 실행을 켠다. 시간마다 DB dump와 운영 환경을 함께 AES-256-GCM으로 암호화하고, 매번 새 데이터 키를 KMS 공개 키로 감싼다. 복구에는 별도 KMS 복호화 권한이 필요하다. 원격 객체를 다시 내려받아 SHA-256을 비교한 후에만 성공 상태를 갱신한다. 환경 파일의 공통 lock으로 배포와 중복 실행을 방지하며 배포 중에는 다음 정기 실행으로 미룬다. 실패하면 이전 성공 기록을 유지한다.

시간별 백업은 3일, 일별 백업은 14일, 주별 백업은 60일 보관한다. DB가 작은 동안에는 최소 보관 용량·기간이 없는 S3 Standard를 사용한다. 이미 생성한 로컬 배포 백업은 이 도구가 삭제하지 않는다. 기존 객체가 덮어써지더라도 백업의 이전 버전은 60일 보관하며, heartbeat와 모니터 상태의 이전 버전은 1일만 보관한다. 매일 실제 dump를 외부 네트워크·공개 포트가 없는 PostgreSQL 17에 복원해 마이그레이션 기록까지 확인한다. 임시 DB와 전용 볼륨은 검사 후 제거한다.

Lambda는 세 공개 진입점·API 건강 상태와 S3의 숫자 상태 정보를 검사한다. host heartbeat 15분, 백업 3시간, 복원 검사 48시간이 지나거나 컨테이너·메모리·디스크에 문제가 있으면 연속 두 번 실패 후 알리고, 복구 시에도 알린다. 장애가 지속되면 12시간마다 다시 알린다. 두 worker는 작업 주기를 실제로 끝낸 뒤에만 컨테이너 내부의 `/tmp/porturun-worker-progress.json`에 완료 시각을 원자적으로 기록한다. 작업이 없는 정상 대기 주기도 기록하며, 예외·DB 잠금·외부 호출 정체에서는 갱신되지 않는다. host는 활성 슬롯의 두 기록을 각각 5초 제한으로 읽는다. 완료 시각이 30분 넘게 갱신되지 않으면 `youtube_worker_stalled`·`matching_worker_stalled` 경보를 연속 두 번 확인한 뒤 SNS로 알린다. 실제 알림은 정체 시작 후 약 35~40분이며, 복구 알림과 12시간 재알림도 동일하게 적용한다. 새 컨테이너의 첫 주기는 생성 후 30분 유예하며 재시작은 유예를 갱신하지 않는다. 자동 재시작·작업 재발송·업무 데이터 변경은 하지 않는다. 주기가 계속 끝나지만 개별 작업이 실패하거나 큐가 늘어나는 문제는 이 경보의 검사 범위가 아니다. 로그·경보에는 URL 쿼리, 응답 본문, 고객 정보, DB 키, 비밀값을 기록하지 않는다.

worker 정체 경보를 처음 적용할 때는 worker 코드가 포함된 `main` 릴리스를 배포하고, host 운영 도구를 설치해 S3 `status/host.json`의 `worker_progress`에 두 완료 시각이 최신인지 확인한 뒤 CloudFormation의 Lambda 코드를 갱신한다. 기존 host 기록에 이 필드가 없으면 정체로 판단한다. 구형 worker 릴리스로 rollback할 때도 이 필드가 없는 상태를 정상으로 간주하지 않으므로 경보와 함께 운영자가 확인한다. 검증은 `scripts/test-production`의 격리된 worker 프로세스 정지 시험으로 수행하고, 운영 worker를 정지시켜 시험하지 않는다.

SNS 확인 이메일의 **Confirm subscription**을 계정 소유자가 눌러야 알림을 받을 수 있다. 설정 완료 후 SNS 테스트 경보 수신, Lambda 수동 호출 성공, S3 최신 백업과 heartbeat, 아래 복호화 후 별도 DB 복원을 확인한다. 백업 실패 테스트는 운영 데이터를 훼손하지 않는 별도 환경에서 수행한다. Lightsail 자동 스냅샷은 별도 비용과 보관 동작을 검토한 뒤 켜며, DB·설정 파일의 독립된 S3 백업을 대체하지 않는다.

확인 메일이 없으면 SNS 구독의 이메일 주소와 `PendingConfirmation` 여부부터 확인하고, 스팸·휴지통을 포함해 `AWS Notification - Subscription Confirmation`을 검색한다. 같은 구독의 확인 메일을 재요청한 API 성공은 수신 완료를 뜻하지 않는다. 실제 구독 확인과 테스트 메일 수신 전에는 알림 설치 완료로 기록하지 않는다. 구독 미확인 상태에서는 백업과 상태 점검이 실행되어도 이메일 경보가 전달되지 않는다.

## 사람의 운영 권한

루트 계정은 계정·권한 관리와 비상 복구에만 사용한다. 별도 `porturun-owner` 사용자는 자기 비밀번호·MFA 설정과 세 역할로의 전환만 허용하며 장기 액세스 키를 만들지 않는다. MFA 등록 전에 서비스 권한을 주지 않는다. 초기 비밀번호 입력과 MFA 등록은 계정 소유자가 직접 완료하고, 암호·QR·인증 코드를 채팅·로그·Git에 남기지 않는다. 인증 앱의 디바이스 이름은 `porturun-owner-phone`처럼 자기 사용자 이름으로 시작한다.

| 역할 | 허용 범위 | 최대 세션 |
| --- | --- | --- |
| `porturun-observe` | 서울 서버 현황·지표, 포투런 모니터·상태, 계정 비용·예산 조회 | 4시간 |
| `porturun-operate` | 위 조회와 명시한 포투런 서버의 시작·중지·재부팅, 모니터 실행·SNS 테스트 | 4시간 |
| `porturun-recover` | 복구 버킷의 백업 읽기와 해당 KMS 키 복호화 | 1시간 |

역할 전환은 해당 사용자와 최근 1시간 이내 MFA 인증을 모두 요구한다. 역할에는 IAM·조직 관리, 백업 삭제, KMS 키 비활성화·삭제, 서버 삭제를 허용하지 않는다. 조회·조작 역할은 DB 백업과 복호화에 접근하지 못하며, 복구 역할은 서버를 조작하지 못한다. Lightsail의 SSH 자격 증명을 반환하는 `GetInstanceAccessDetails`도 허용하지 않는다. 서버 SSH 키와 제한된 S3 백업 사용자 키는 이 사람의 콘솔 권한과 별도로 관리한다.

Lightsail 콘솔에 필요한 디스크·알림·키쌍 메타데이터·로드밸런서·버킷·인증서 목록 조회는 서울 리전으로 제한한다. `GetBuckets`는 버킷 설정 조회이며, 객체 읽기·액세스 키 조회(`GetBucketAccessKeys`) 권한은 추가하지 않는다. 콘솔이 함께 조회하는 CDN 배포 목록은 [AWS API의 리전 제약](https://docs.aws.amazon.com/lightsail/2016-11-28/api-reference/API_GetDistributions.html)에 따라 `GetDistributions` 한 개만 버지니아 북부(`us-east-1`) 조회도 허용한다. 서버 연결 화면이 함께 조회하는 도메인·DNS 레코드 목록은 [도메인 API의 리전 제약](https://docs.aws.amazon.com/lightsail/2016-11-28/api-reference/API_GetDomains.html)에 따라 `GetDomains` 한 개만 버지니아 북부에서 허용한다. 인증서·도메인 생성·수정·삭제 권한은 추가하지 않는다. 다른 리전의 서버 조회·조작, 개인 키 다운로드와 SSH 자격 증명 발급은 허용하지 않는다. 실제 역할 로그인 후 Lightsail 서버 상세 화면까지 열어 확인한다.

`deploy/ops/access.json.example`을 저장소 밖으로 복사해 실제 계정·리전·인스턴스 ARN·복구 버킷·KMS ARN을 지정한다. ARN은 AWS 조회 결과로 확인하며 다른 프로젝트나 와일드카드를 넣지 않는다. 다음 명령은 검토할 정책만 생성하고 AWS 리소스·암호·키를 만들지 않는다.

```sh
python3 deploy/ops/access.py /안전한/경로/access.json /안전한/새/경로/policies
```

관리자는 생성한 여섯 정책을 IAM Access Analyzer로 검증한다. 실제 IAM 정책 시뮬레이터에서 지정 서버 조작과 다른 서버 거절, 백업 읽기·복호화의 역할 분리, 삭제·IAM 관리 거절, MFA 없음·오래된 MFA의 역할 전환 거절까지 확인한다. 사용자에는 처음에 `initial-self-mfa`만 적용한다. 콘솔 암호와 MFA 등록, 액세스 키 0개를 확인한 뒤 `grant-roles-after-mfa`를 적용한다. 세 역할의 신뢰 정책은 `role-trust`, 권한은 각 역할 이름의 정책을 사용한다. 실제 정책을 다시 조회해 생성한 문서와 비교한다. 서버를 추가·정리하면 조작 역할의 명시적 ARN 목록도 함께 검토한다.

운영자는 별도 사용자로 MFA 로그인한 뒤 콘솔의 **역할 전환**에서 필요한 역할을 선택한다. MFA 인증이 오래됐으면 사용자로 다시 로그인한다. 서울 CloudShell도 선택한 역할의 제한된 임시 권한으로 사용하며, 루트 세션의 인증 파일을 복사하지 않는다. 계정 비용 조회가 필요한 경우에만 별도 승인으로 Billing의 IAM 콘솔 접근 설정을 확인한다.

AWS Organizations가 없는 계정은 Free Tier 적용 상태와 크레딧 영향을 확인한 뒤 조직용 IAM Identity Center 도입을 결정한다. 운영자 역할을 만들기 위해 새 조직을 자동 생성하지 않는다.

## 호스트 장애 복구와 서버 축소

복구 운영자는 S3 객체 읽기와 해당 KMS 키 복호화 권한을 가진 임시 자격 증명으로 암호화 백업을 내려받는다. SHA-256을 성공 상태 및 객체 메타데이터와 비교한다. 설치된 `deploy/ops`의 별도 Python 환경에서 다음 명령을 실행한다. 출력 폴더는 새 경로여야 한다.

```bash
python deploy/ops/recover.py decrypt /안전한/경로/recovery.sealed kms /안전한/경로/recovered
```

GCM 인증과 DB·환경 파일의 SHA-256 검증 후에만 `COMPLETE`를 만든다. 기존 DB를 자동 변경하지 않는다. 복원 대상은 별도 서버의 새 PostgreSQL 볼륨으로 지정하고, `pg_restore --exit-on-error`로 가져온 뒤 마이그레이션·데이터·세 HTTPS 진입점·인증·worker 단일 실행을 검증한다. 데이터 손실 범위는 마지막 성공 백업 이후의 기록이며, 정상 스케줄 기준 RPO 목표는 약 1시간이다. 자동 고가용성·확정된 RTO를 제공하는 구성은 아니다.

Lightsail은 큰 인스턴스의 스냅샷을 더 작은 번들로 복원할 수 없다. 축소할 때는 같은 리전에 새 서버를 만들고 복원한다. 새 서버에서는 worker와 외부 발송을 끈 상태로 이미지 빌드·DB 복원·HTTPS 사전 검사를 진행한다. 전환 시 쓰기를 일시 중지하고 마지막 DB 백업을 복원한 다음 기존 고정 IP를 옮기며 worker를 한 곳에서만 실행한다. 기존 서버·검증한 독립 백업·롤백 경로를 유지한 상태에서 공개 확인을 통과시킨다. 안정성을 확인한 뒤에만 기존 인스턴스를 정리한다. 서버 메모리·디스크 수치뿐 아니라 동시 앱 슬롯과 실제 빌드 중 최대 사용량을 확인하며 번들을 결정한다.

4GB 호스트의 빌드는 앱 실행 여유를 남기는 별도 BuildKit 컨테이너에서 진행한다. 배포하는 Linux 사용자로 다음 빌더를 한 번 구성하고, 실제 빈 캐시·기존 슬롯 실행 중 빌드에서 메모리와 OOM 여부를 확인한다. 2GB swap은 급격한 사용량 증가의 완충이며 RAM 부족 상태의 정상 운영을 대신하지 않는다.

```sh
docker buildx create --name porturun-build --driver docker-container \
  --driver-opt memory=2560m,memory-swap=4096m,cpu-quota=150000,cpu-period=100000,default-load=true --use
docker buildx inspect porturun-build --bootstrap
```

Lightsail 실행 스크립트는 서비스의 초기화 코드에 합쳐져 `sh`로 실행될 수 있으므로 Bash 전용 `set -o pipefail`을 넣지 않는다. 후보 서버에서 SSH 키·제한된 방화벽·Docker·보안 업데이트·재부팅을 먼저 검증한다. 읽기 전용 GitHub 배포 키의 개인 키는 해당 호스트에만 보관한다. DB·환경·Redis·Caddy 인증서는 암호화 SSH 스트림으로 전달하고 중간 컴퓨터의 일반 다운로드 폴더에 평문 사본을 남기지 않는다. 인증서 검증을 끄지 않는다.

전환 전에 기존 서버의 worker·앱·백업·heartbeat와 복귀할 IP 연결을 기록한다. 공개 요청을 유지보수 응답으로 제한한 뒤 기존 앱·worker의 쓰기를 멈추고 마지막 DB dump 및 Redis 상태를 확정한다. 새 서버의 앱도 중지한 상태에서 복원한다. 이전 호스트의 timer를 중지해 두 서버가 같은 S3 상태 파일을 덮어쓰지 않게 한다. 준비 중 생성한 시험 DB 변경은 마지막 복원에 포함하지 않는다.

새 서버의 세 도메인은 `CHECK_RESOLVE_IP`를 지정해 **새 원점**에 직접 연결하면서 HTTPS와 전체 릴리스 SHA를 검사한다. 일반 공개 DNS 검사만 하면 프록시 뒤의 기존 서버를 검사할 수 있으므로 충분하지 않다. Cloudflare 같은 프록시의 원점 A·AAAA 설정, 세션 서명·암호화 키, Caddy 인증서, Django Admin 로그인 경로도 확인한다. 고정 IP 전환 전에 새 호스트 키를 검증해 SSH 복귀 경로를 준비한다.

승인된 쓰기 중지 시간 안에 최종 복원·IP 전환·검증을 끝내지 못하면 새 서버에서 쓰기를 열지 않고 기존 서버로 복귀한다. 검증 후 worker와 운영 timer는 새 호스트 한 곳에서만 켜고 공개 쓰기를 재개한다. 새 서버에 기록이 발생한 뒤에는 이전 DB로 단순 복귀하지 않는다. 최신 데이터를 보존할 방법을 먼저 결정한다. 종료한 Lightsail 서버도 삭제 전까지 과금되므로, 복귀용 보존 기간·백업 복원 확인·서버 삭제 시점을 함께 정한다.

## 구버전 앱으로 롤백할 때

광고주 조사 테이블은 별도 `advertiser_research` 앱의 확장 마이그레이션으로 추가한다.
`matching.0038`에 의존하므로 기존 확장·전환·제거 단계와 함께 적용되며 `0040` 제거를 앞당기지 않는다.
수집기의 네이버·YouTube 인증값은 웹서비스 배포 환경에 추가하지 않는다.
조사 ZIP 가져오기·검수·공개는 Admin의 표준 운영 관리자 권한을 사용한다.
YouTube API 사본은 최소 일 단위 운영 점검에서 `python manage.py expire_advertiser_research`를 실행해 정리한다.
외부 요청은 하지 않으며 독립 기업 자료·사람이 확인한 근거와 기업 공개 상태를 유지한다.
수집기 작업 저장소·ZIP·보완 JSON의 만료 정리는 [수집기 운영 절차](../ptr_manage/advertiser/README.md)를 따른다.

`scripts/production rollback`은 앱 경로와 worker를 이전 슬롯으로 돌릴 뿐 데이터베이스 마이그레이션을 역으로 실행하지 않는다.

- 광고주 전환 후에는 `advertiser-compatible-v1`을 지원하는 이전 슬롯으로만 돌아갈 수 있다. 캠페인을 요구하는 버전으로의 롤백은 차단한다.
- 개별 제안 보수의 단일가·범위 호환 필드와 `matching_proposed_fee_bridge` 트리거는 유지한다. `0040`은 캠페인 전용 `matching_pitch_offer_guard`를 제거하며, 기업·채널별 진행 중 제안의 중복은 새 DB 제약과 서버 잠금으로 제한한다.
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

## 콘솔 성능 확인과 복구

앱 PostgreSQL 연결은 `DB_JIT=False`를 기본으로 짧은 조회의 JIT 컴파일 비용을 피한다. 기존 연결 옵션·statement timeout·풀 설정은 함께 유지한다. 복구가 필요하면 운영 환경 파일에 `DB_JIT=True`를 설정하고 정상 배포로 Django와 worker 연결을 교체한다. DB 전체의 JIT 설정이나 다른 클라이언트의 연결은 바꾸지 않는다.

API의 `Server-Timing`은 전체 처리(`app`), DB 실행(`db`), JSON 직렬화(`serialize`)를 밀리초로 구분한다. SSR 세션 확인은 HTML 응답의 `auth`로 확인한다. Sentry 트레이스에는 라우트 템플릿·시간·쿼리 수·상태·응답 크기만 남기며 SQL·바인딩·사용자·본문을 제거한다. 브라우저의 `console_panel_painted`, `console_panel_ready`, `web_vital`은 고정 화면명과 시간·LCP·INP·CLS·기기 구분만 익명 집계한다. URL 쿼리와 개인·채널 식별자는 성능 이벤트에 넣지 않는다. PostHog SDK는 첫 페인트 뒤에 준비하고 식별·리셋·초기 이벤트의 순서를 유지한다.

신규 `/api/{business|matching}/workspace/`는 요약·필터·커서 페이지를 제공한다. 구 목록 API와 파라미터 없는 대화방·대시보드 응답은 이전 클라이언트와 rollback을 위해 유지한다. 대화 목록은 가시적인 채팅 화면에서 30초마다, 활성 문의방은 5초마다 확인한다. 숨겨진 탭은 조회·SSE를 중단하고 복귀 시 증분 조회한다. 재사용 자료는 현재 세션의 메모리에만 두며 로그아웃·권한 오류·동의 철회·열람 만료 시 보호된 상태를 폐기한다.

대표 데이터 측정은 외부 자격 증명이 없는 별도 PostgreSQL 17 프로젝트와 Django 테스트 DB에서 `PERFORMANCE_BENCHMARK=1 python manage.py test matching.tests_workspace_benchmark.WorkspaceBenchmark.test_representative_data`로 실행한다. `PERFORMANCE_REPORT_PATH`를 지정하면 화면명·건수·처리 시간·SQL 수·메시지 객체 적재량·Python peak 메모리·응답 크기만 JSON으로 저장한다. 운영 DB에 테스트 자료를 넣지 않는다.

배포 직후와 24시간·72시간에 같은 라우트·기기·대표 표본으로 API p95, 오류율, DB 풀 대기, CPU·메모리, worker 처리 상태를 비교한다. 주요 조회 p95 200ms·탐색 300ms, 탭 피드백 100ms·재사용 목록 300ms, 모바일·PC p75 LCP 2.5초·INP 200ms·CLS 0.1을 기준으로 삼는다. 운영 표본이 적으면 실험실 결과와 구분한다. 권한·계약 회귀, 비교 가능한 p95의 20% 이상 악화 또는 오류율 증가가 확인되면 위의 호환 슬롯 rollback 절차를 따른다. 증설은 개선 후에도 지속되는 자원 포화와 지연의 상관관계가 확인될 때 판단한다.

## Admin 광고주 발굴 수집기

`ADVERTISER_RESEARCH_ENABLED=False` 상태로 확장 스키마·검수 화면·내부 API를 먼저 배포한다.
`ADVERTISER_RESEARCH_TOKEN`에는 새 수집 전용 무작위 인증값(32자 이상)을 설정한다. DB·관리자 비밀번호를 재사용하지 않는다.
`/etc/porturun/advertiser-collector.env`를 권한 600으로 만들고 별도의 YouTube 수집 키, 기존 정책 승인 옵션과
동일한 수집 전용 인증값 `RESEARCH_API_TOKEN`을 저장한다. 웹서비스 production.env를 수집기에 전달하지 않는다.
배포 환경의 `ADVERTISER_COLLECTOR_ENV_FILE`은 이 파일의 절대 경로로 지정한다. 토큰·API 키는 로그·Git·채팅에 출력하지 않는다.

검수 기능은 기존 관리자 MFA·운영 관리자 그룹을 사용한다. 기능 비활성 상태에서도 기존 후보 검수는 가능하다.
내부 API `/internal/advertiser-research/v1/`은 전용 토큰을 요구하고 모든 공개 Nginx 경로에서 404로 차단된다.
수집기는 해당 릴리스의 Django 내부 주소만 사용하며 기계 토큰으로 확정·제외·기업 공개를 실행할 수 없다.

격리 검사 후 병합된 main의 전체 SHA로 배포한다. 설정과 공식 API 승인 범위를 확인한 뒤 기능을 true로 설정하고 같은 배포 절차를 실행한다.
배포 스크립트는 이전 수집기를 중지한 후 새 슬롯의 전용 이미지와 내부 API 인증을 확인하고 시작한다.
rollback은 복귀 슬롯의 유료 PPL 판정 버전이 2일 때만 해당 수집기를 복원한다. 판정 기능이 없는 구버전으로 복귀하면 수집기를 중지한다.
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
