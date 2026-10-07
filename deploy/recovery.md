# 백업·관측·호스트 복구

[배포 안내](README.md)에서 해당 작업에 필요한 절차로 들어온다. 아래 내용은 운영 절차이며 실제 설치·승인·활성화가 완료되었다는 기록은 아니다. 명령은 별도 표시가 없으면 저장소 루트에서 실행한다.

## 장애 첫 대응

아래 표는 처음 확인할 순서다. 운영 변경은 승인된 권한 범위에서 수행하며 관측만으로 실제 환불·데이터 삭제·DB 복원을 실행하지 않는다. 변경 직전의 활성 SHA·슬롯·경로 모드·worker 상태·마지막 성공 백업을 비밀값 없이 기록한다.

| 상황 | 먼저 확인 | 피해 확대 방지와 복구 선택 | 재개 조건 |
| --- | --- | --- | --- |
| 공개 접속 장애·배포 직후 오류 | 공개 HTTPS, `scripts/production status`, 활성 슬롯·gateway·DB 상태 | 추가 배포를 멈추고 [호환성 기준](compatibility.md)에 맞는 앱 복귀 또는 전진 수정 선택. 호스트·DB 손상이면 아래 별도 복원 절차 | 공개 핵심 흐름·health·worker 단일 실행·`verify` 확인 |
| 신규 주문·차감 오류 또는 원장 불일치 | `billing_health_check`, `billing_audit`, 실패 범위·기존 주문 상태 | 신규 금융 쓰기를 중지할지 판단하고 [과금 중지·대사](commerce.md#활성화와-중지) 절차 적용. 기존 승인 복구·환불을 일괄 차단하거나 원장을 고치지 않음 | 원주문·PG·원장 대사와 불일치 해소, 신규 쓰기 조건 재검사 |
| 백업·복원 검사 실패 | 마지막 성공 객체·시각·해시, timer·디스크·백업 오류 코드 | 파괴적 변경·contract·호스트 정리를 보류. 원본 DB·기존 성공 백업을 보존하고 백업 경로 복구 | 새 백업 무결성과 별도 DB의 실제 복원 성공 |
| 운영 계정 침해 의심 | 비공개 보안 감사·계정·세션 상태 | [운영자 비활성화·세션 철회](security.md#운영-센터-보안-초기-설정과-복구), 필요 시 변경 작업 중지. 감사 보전 후 인증 복구 | 접근 경로·자격 증명·세션·보안 알림 재검증과 명시적 재개 판단 |

실제 피해 범위와 복구 선택은 이학선 또는 사전에 지정한 복구 담당자가 결정한다. 담당자 부재 시 연락할 사람, 비상 계정·SSH·복구 키의 접근 절차는 보호된 운영 기록에 지정한다. 지정되지 않았다면 대체 담당자나 접근 수단이 있는 것으로 가정하지 않는다. 1인 운영에서 계정·기기 분실 시 복구가 가능한지도 정기 복원 확인과 함께 점검한다.

사고 기록에는 발생·확인 시각, 영향 기능, 관측한 증거, 수행 조치, 남은 위험과 다음 확인 시각을 남긴다. 외부 공지는 승인된 채널에서 확인된 영향·현재 상태·다음 안내 시각을 전달한다. 결제 결과가 불명확하면 상태를 재조회하기 전 재승인·재환불하지 않는다. 해결 후에는 재발 원인·누락된 관측·회귀 검사를 짧게 기록하고 [증거 보관 기준](README.md#검증-증거-보관)을 따른다.

## 단일 호스트 장애 범위

현재 운영은 서울 리전의 Lightsail 한 대와 그 안의 PostgreSQL 볼륨을 사용한다. blue/green은 앱 교체 중단을 줄이지만 호스트·디스크·가용 영역 장애를 흡수하지 못한다. 광고주 인증 자료와 협업 첨부도 데이터베이스에 저장된다. 백업 완료 여부와 복구 가능성을 배포 때마다 확인하고, 호스트 장애 시에는 백업으로 별도 복구가 필요하다.

## 운영 백업·알림 설치

`deploy/ops`는 웹서비스 및 `automation.collector`와 분리된 호스트 운영 도구다. 코드를 저장소에 넣는 것만으로 AWS 리소스나 정기 실행이 생기지는 않는다. 아래 설치 후 실제 S3 객체·복원·이메일 수신까지 확인해야 운영 적용이 완료된다. 고정비가 큰 RDS, 로드밸런서, NAT Gateway는 이 구성에 포함하지 않는다.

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

### 금융 상태 경보

워커 완료 시각이 정상이어도 개별 승인·환불이 지연될 수 있다. host는 활성 Django 슬롯에서 읽기 전용 `billing_health_check`를 10초 제한으로 실행하고, `billing-health-v1`의 고정된 음수가 아닌 정수 건수만 `status/host.json`의 `billing_health`로 전달한다. 사용자·주문 식별자, 금액, 결제 키, 오류 원문은 포함하지 않는다. 시간 기준과 제외 상태는 [과금 운영](commerce.md#광고주-크레딧의-확장테스트운영-전환)을 따른다.

검토 필요, 승인 지연, 자동/수동 환불 지연, 예정된 재조회 지연, 웹훅 처리 지연은 각각 `billing_review_required`, `billing_confirmation_delayed`, `billing_refund_delayed`, `billing_manual_refund_delayed`, `billing_reconciliation_delayed`, `billing_webhook_delayed`로 구분한다. 조회 실패·시간 초과·누락·잘못된 버전/형식은 0건으로 바꾸지 않고 `billing_status_missing`으로 알린다. 기존 5분 모니터의 연속 두 표본 확인·복구 알림·12시간 재알림과 기존 SNS 수신자를 사용하며, 금융 상태를 자동 변경하거나 제공자 요청·재발송을 하지 않는다. 이는 운영자가 확인할 경보이며 새로운 출시 차단 조건은 아니다. 과금 OFF이고 확인할 금융 기록도 없으면 모든 건수가 0으로 유지된다. 남은 승인·환불은 과금을 중지했더라도 감시한다.

처음 적용할 때는 명령이 포함된 앱 릴리스, host 운영 도구, Lambda 순서로 갱신한다. Lambda를 먼저 갱신하면 구형 host의 누락된 `billing_health`가 경보가 된다. host 갱신 후 명령의 정상 JSON과 heartbeat 필드를 확인하고 Lambda를 갱신한다. 앱을 해당 명령이 없는 구버전으로 rollback하면 상태 조회 불가 경보가 유지되므로 원결제·환불을 사람이 확인한다. 격리 환경의 합성 지연·잘못된 집계·조회 실패·복구 테스트를 사용하며, 운영 결제를 만들거나 환불을 지연시켜 시험하지 않는다.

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
