# 운영

단일 호스트의 PostgreSQL·Redis·Caddy와 blue/green 앱 슬롯을 사용한다. 두 슬롯은 같은 DB를 쓰며 호스트 장애에는 별도 백업 복원이 필요하다. 명령·관문의 기준은 [production](../scripts/production), [production.env.example](production.env.example), [Compose](../compose.production.yml)다.

## 배포

1. 실제 활성 SHA·슬롯·설정과 백업을 확인한다. 컨테이너의 `com.docker.compose.project.working_dir`로 현재 릴리스 위치를 찾는다. 원격 호스트는 `porturun-production`, 설정은 `/etc/porturun/production.env`다.
2. [변경별 검사](../README.md#검증)를 직전 운영 SHA 기준으로 실행한다. 승인된 PR은 검사한 head를 지정해 `gh pr merge <번호> --merge --match-head-commit <전체 SHA>`로 병합한다.
3. 병합된 `main`의 전체 SHA와 깨끗한 작업 트리로 릴리스를 준비하고 실행한다.

```sh
export DEPLOY_ENV_FILE=/etc/porturun/production.env
export BACKUP_DIR=/var/backups/porturun
export RELEASE_TAG="$(git rev-parse HEAD)"
scripts/production deploy
```

배포는 이미지 빌드·사전 검사·온라인 백업·마이그레이션·HTTPS 확인·경로 전환·worker 교체를 수행한다. 배포마다 공개 응답·실제 이미지 SHA·worker 단일 실행과 백업 완료를 확인한다. 수집기는 컨테이너 건강 상태 외에 작업 인수·체크포인트 갱신도 확인한다. `deploy`가 이 검사를 수행하므로 성공 직후 `check`·`verify`를 반복하지 않는다. `verify`는 상태를 다시 확인할 때 사용한다.

CPU가 부족할 때 PostgreSQL·웹이 수집·백그라운드 worker보다 먼저 실행되도록 CPU 가중치를 둔다. Lightsail의 가중치는 버스트 잔량 소진을 막지 못하므로 `RESEARCH_COLLECTOR_CPU_LIMIT`로 수집기 CPU 상한도 지정한다. 2 vCPU·8GB 운영 호스트는 0.15으로 설정한다. 내부 API·DB가 소비하는 CPU도 함께 측정하고, 5분 평균 사용률이 지속 기준 30% 아래에서 버스트 잔량을 회복하는지 확인한다. 수집 처리량은 줄어들지만 기존 체크포인트·호출 예산은 유지한다. 긴급 조정은 `docker update --cpus 0.15 <활성 수집기 컨테이너>`로 재생성 없이 반영하고, 같은 값을 운영 환경 파일에 보관해 다음 배포에도 적용한다. 가중치는 CPU 예약이나 호출 예산 변경이 아니며, 여유 CPU는 기존 한도 안에서 worker가 사용할 수 있다. 느린 초기 탐색 계산도 캐시에 게시할 수 있도록 채우기 잠금은 60초, 동시 요청 대기는 최대 30초로 제한한다. 공개 상태 변경과 실제 자료 만료 시각의 검증은 유지한다.

환경 파일은 기존 비밀값을 유지하며 필요한 키만 갱신하고 권한 600으로 보관한다. 공개 URL은 `PUBLIC_SITE_URL=INFLUENCER_SITE_URL=https://porturun.com`, `ADVERTISER_SITE_URL=https://advertiser.porturun.com`이다. 환경 변경은 정상 재배포로 반영한다. 암호화·서명 키 교체는 저장된 데이터와 별도로 계획한다.

`PUBLIC_BETA_ENABLED=true`는 홈·PPL 영상·광고주 탐색을 비로그인으로 공개하고 로그인·가입·채팅·제안·채널 등 계정 기능을 서버에서도 차단한다. 기존 회원도 같은 공개 응답을 받으며 개인별 제안·대화 상태는 포함하지 않는다. 광고주 진입점은 메인 베타로 이동한다. 운영자·수집기 내부 API, 로그아웃·탈퇴·고객지원, 기존 결제 복구·provider 웹훅은 원래 권한 검사를 유지한다. 베타 해제는 이 값을 false로 바꾼 정상 배포로 진행한다.

검수는 로그인과 분리된 서명된 HttpOnly 브라우저 쿠키로 소유권을 확인한다. 기존 회원 검수는 공개하지 않으며 파일·결과는 7일 후 삭제한다. 브라우저당 24시간 3건·동시 3건, IP당 24시간 5건, 전체 24시간 30건(`VIDEO_REVIEW_GUEST_SERVICE_DAY`)으로 신규 AI 작업을 제한한다. 쿠키 삭제·만료 시 기존 결과에 접근할 수 없으며 ID만으로 복구하지 않는다. 제출 버튼으로 분석을 시작하며 별도 동의 체크박스는 두지 않는다.

출시 알림 신청은 운영 센터의 **베타 출시 알림 신청**에서 확인한다. 이메일과 신청 안내 버전·시각을 저장하며 자동 메일을 발송하거나 계정을 만들지 않는다. 같은 이메일의 재신청은 보관 기간을 연장하지 않는다. 신청일로부터 1년 뒤 기존 개인정보 보관 정리 작업이 삭제한다. 철회 요청은 등록 이메일의 요청자 확인 후 해당 신청만 삭제하며, 실제 출시 안내 발송은 별도의 승인된 운영 작업으로 진행한다. 베타 브라우저 회귀 검사는 `QA_PUBLIC_BETA=True scripts/test-e2e public-beta.spec.ts --project=desktop --project=mobile-390`으로 실행한다.

운영 환경 파일은 Compose 치환 입력이며 컨테이너에 통째로 주입하지 않는다. Django·worker는 [릴리스 Compose](../compose.release.yml)에 명시한 설정만 받으며 수집기 전용 `RESEARCH_OPENAI_API_KEY`·`YOUTUBE_API_KEY`는 수집기에만 전달한다. 검수에는 별도 `VIDEO_REVIEW_OPENAI_API_KEY`를 등록하고 `VIDEO_REVIEW_ENABLED=True`를 설정한다. 검수 볼륨에는 `VIDEO_REVIEW_STORAGE_LIMIT_BYTES`(기본 20GiB)를 넘는 신규 제출을 거절하는 상한을 두며, 볼륨이 놓인 디스크의 여유가 이 값보다 충분히 커야 한다. `matching-worker`는 FFmpeg 때문에 CPU 1.5개·메모리 1.5GiB·프로세스 192개로 제한하고, SIGTERM에서 진행 중인 검수를 즉시 풀어 90초 종료 유예 안에 끝낸다. `NEXT_PUBLIC_*`는 브라우저 공개 값이며 서버 비밀키를 넣지 않는다. 개발 `.env` 동기화 도구는 운영 환경 파일에 적용하지 않는다.

## 복구

홈·탐색의 숫자는 `matching_discoverysummary`의 숫자 전용 읽기 모델에서 가져온다. `matching-worker`가 기존 작업에 앞서 약 30초 주기로 갱신하고, 배포는 트래픽 전환 전에 `refresh_discovery_summary`로 준비한다. 첫 세션 응답에 포함해 목록·순위 요청 전부터 표시하며, 원문·순위·권한 판단은 이 모델을 사용하지 않는다. 집계 시각은 홈 숫자 카드에서 확인할 수 있다. 5분 넘게 갱신되지 않은 값은 폐기하고 기존 집계 경로를 사용한다. 운영자가 필요할 때 `python manage.py refresh_discovery_summary`로 다시 준비할 수 있다. Redis를 비우거나 이전 앱 슬롯으로 돌아가도 숫자 행과 기존 수집 결과는 보존된다.

운영 Lightsail 8GB 플랜은 2 vCPU이며 웹·DB 프로필은 [환경 예시](production.env.example)의 `WEB_CONCURRENCY`·`DB_POOL_*`·`POSTGRES_*`로 지정한다. 기본 웹 프로세스 수는 2개로 유지한다. DB 풀은 프로세스별이므로 두 슬롯과 worker의 최대 연결 합계를 PostgreSQL `max_connections`보다 낮게 둔다. DB 메모리와 공유 메모리 변경은 DB 컨테이너를 재시작한다. 최신 백업을 확인하고 작업자를 정지한 점검 시간에 DB 설정을 적용한 뒤 정상 배포한다. 공개 집계의 단일·동시 조회 시간과 요청 실패, 메모리 여유를 전후에 확인한다. DB 설정은 앱 슬롯 rollback과 별도로 원복해야 한다. 수집기는 SQLite 파일 캐시도 컨테이너 메모리 한도에 포함된다. `RESEARCH_COLLECTOR_MEMORY_LIMIT`로 상한을 조절하고 호스트 가용 메모리·파일 캐시 재읽기·실제 처리량을 함께 확인한다.

앱 문제는 `scripts/production status`로 상태를 확인한 뒤 호환되는 이전 슬롯에 `scripts/production rollback`한다. DB는 자동으로 되돌리지 않는다. 인증·금융·공식 검수·로고·수집기 호환성은 배포 스크립트의 검사 결과를 따른다.

DB·배포 호환성을 변경하면 `just verify --compatibility --base <실제 직전 운영 SHA>`로 이전 코드의 배포·현재 마이그레이션·왕복 롤백·백업 복원을 확인한다. 일반 기능 변경은 관련 테스트를 사용한다.

DB 확장·전환·제거는 `expand`, `deploy transition`, `deploy contract`와 [advertiser_schema.py](../ptr_django/matching/management/commands/advertiser_schema.py)가 관리한다. 이전 슬롯의 읽기·쓰기가 호환되게 확장부터 적용한다. contract는 실제 이관·복원·양 슬롯 호환성을 확인한 뒤 실행한다.

비호환 이전 슬롯만 있는 최초 전환은 `deploy transition --bootstrap-restricted`로 쓰기와 worker가 제한될 수 있다. 이후 양 슬롯을 보호 버전으로 준비하고 `scripts/production official-baseline`·`verify`를 확인한다. `rollback --restricted`는 제한 조회 복구이며 정상 복구 완료가 아니다. 제한 중 만료·결제 대사·알림이 지연되므로 정방향 수정 후 다시 확인한다.

호스트·DB 장애는 마지막 성공 백업의 시각·SHA-256을 확인하고 별도 새 PostgreSQL 볼륨으로 복원한다. 설치된 운영 Python 환경에서 다음 명령으로 복호화한다.

```sh
python deploy/ops/recover.py decrypt /보호된/경로/recovery.sealed kms /보호된/새/경로/recovered
```

`COMPLETE`와 무결성을 확인한 뒤 `pg_restore --exit-on-error`로 복원한다. DB와 당시 환경·암호화 키를 함께 복구하고 최신 삭제·철회 요청을 재적용한다. 인증·공개 HTTPS·worker 단일 실행을 확인한 뒤 쓰기를 재개한다. 손실 범위는 마지막 성공 백업 이후다.

서버 이전은 새 호스트의 외부 발송·worker를 끈 채 준비하고, 쓰기 중지 후 마지막 백업을 복원한다. `CHECK_RESOLVE_IP`로 새 원점의 HTTPS·SHA를 확인하고 IP를 전환한다. 운영 timer와 worker는 한 호스트에서만 실행한다. 새 DB에 쓰기가 시작된 뒤 이전 DB로 단순 복귀하지 않는다.

## 백업과 알림

[ops/template.py](ops/template.py)로 CloudFormation 템플릿을 생성한다. [operations.json.example](ops/operations.json.example), [aws.env.example](ops/aws.env.example)을 기준으로 `/etc/porturun/`에 보호된 설정과 KMS 공개 키를 준비한다. 백업 호스트에는 KMS 복호화 권한을 주지 않는다.

초기 스택의 `monitor/state.json`은 조건부 `aws s3api put-object --if-none-match '*'`로 빈 JSON을 생성한다. KMS 공개 키는 `aws kms get-public-key`의 DER를 PEM으로 변환해 `recovery-public.pem`에 저장한다. 기존 모니터 상태와 복구 키는 보존한다.

```sh
sudo OPERATIONS_RELEASE_SHA=<병합한-main-전체-SHA> scripts/install-operations
sudo systemctl list-timers 'porturun-*'
sudo journalctl -u porturun-backup.service -u porturun-heartbeat.service --since today
```

S3 백업·별도 DB 복원·heartbeat·SNS 구독 확인과 테스트 수신을 확인한다. 설치 명령 성공만으로 알림 수신이 완료되지는 않는다. 상태 필드를 추가할 때는 앱 → host 도구 → Lambda 순서로 반영한다. `operations_health_check`는 보안·결제 집계를 한 프로세스에서 읽고, host는 컨테이너 안에서 55초 후 종료시켜 점검 프로세스가 누적되지 않게 한다. 점검 지연(15초 초과), CPU 부하·사용률·성능 배정 대기는 기존 SNS로 두 번 연속 확인 후 알린다. CPU 과부하는 5분 부하가 CPU당 1 이상이고 같은 구간의 사용률·성능 배정 대기 합계가 85% 이상일 때 판단한다. 사용률 85%·성능 배정 대기 20%의 독립 경보는 유지하며, 사용률 자료가 없는 이전 host는 부하만으로 판단한다. 경보·복구 메일에는 부하·사용률·성능 배정 대기의 숫자만 추가한다. 시간당 덤프는 운영 DB와 분리된 0.10 CPU·256MiB 클라이언트에서 LZ4 압축으로 생성하며 압축된 덤프 스트림을 최대 1MiB/s로 읽어 DB 서버의 COPY 부하도 제한한다. 복원 검사 컨테이너는 0.10 CPU, 호스트 백업 서비스는 0.10 CPU로 제한한다. 낮은 CPU 상한에서도 큰 DB의 인덱스·제약 검사를 끝낼 수 있도록 복원은 최대 45분, 전체 백업 서비스는 최대 60분으로 제한한다. 백업 중에는 활성 수집기 상한을 최대 0.01 CPU로 낮추고 성공·실패·정상 종료 시 원래 값으로 되돌린다. 수집기는 재시작하지 않아 작업 임대·체크포인트를 이어 간다. 생성된 백업은 암호화되며 복구 키와 별도로 보관한다. 구현은 [host.py](ops/host.py), [monitor.py](ops/monitor.py), [recover.py](ops/recover.py)다.

## 업무 운영

| 작업 | 시작점 |
| --- | --- |
| 운영자 생성·MFA 분실·세션 철회 | [admin_operator.py](../ptr_django/accounts/management/commands/admin_operator.py)의 도움말; 별도 본인 확인 후 복구 |
| 관리자 준비 | `scripts/production manage admin_security_check --gate`; MFA 암호화 키는 DB 백업과 별도로 복구 가능하게 보관 |
| 유료 출시 | Admin 출시 근거와 실제 계약·동의·live 키 확인 후 `scripts/production manage business_readiness_check --gate` |
| 신규 금융 쓰기 중지 | `PAYMENTS_WRITE_ENABLED=false`로 재배포; 기존 provider 설정·키를 유지해 승인 복구·환불 계속 처리 |
| 금융 확인 | `scripts/production manage billing_health_check`, `billing_audit`, `billing_reconciliation`; PG·원장·실입금 대조 |
| 기업 공개·로고·가입 인계 | Admin의 후보 검수 → 초안 → 로고 승인·적용 → 공개. 광고명만으로 가입 계정을 연결하지 않고 기존 기업 UUID·대화를 유지 |
| 미가입 기업 제안 | Admin 기업 전달 대기·연락 기록. 접수와 실제 전달을 구분; Slack 설정은 [manifest](slack-app-manifest.yml)와 운영 환경 예시 참고 |
| 실제 외부 인증 QA | 격리 스테이징 계정·DB로 [check-staging-integrations](../scripts/check-staging-integrations)와 메일·Kakao·YouTube 실제 흐름 확인 |

결제·환불 결과가 불명확하면 제공자 상태를 조회하고 재승인·재환불 여부를 판단한다. 고객지원의 수동 반환은 실제 지급 증빙을 기록하며 시스템이 송금하지 않는다. 공개 상품·약관·처리업체 원본은 [content.json](../ptr_django/compliance/content.json)이다.

기업 영구 삭제는 전용 Admin 확인 흐름을 사용한다. 앱 undo는 없으며 백업은 별도 DB에서 복원한다. 과거 감사·거래·검수 기록을 지워 조건을 맞추지 않는다. 상세 입력 계약은 [공식 자료 검수](../ptr_django/automation/official_sources.py)와 [합성 사례](../ptr_django/automation/test_official_sources.py)를 참고한다.

## 검증 증거 보관

출시·복구에 사용한 결과는 민감정보를 제외해 접근 제한된 운영 기록에 남긴다. 검증한 코드·환경·결과·미확인 범위를 식별할 수 있게 한다. DB 백업·키·금융·동의·감사는 각 보존 정책을 적용한다.
