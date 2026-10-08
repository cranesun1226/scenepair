# 운영자 보안과 접근 권한

[배포 안내](README.md)에서 해당 작업에 필요한 절차로 들어온다. 아래 내용은 운영 절차이며 실제 설치·승인·활성화가 완료되었다는 기록은 아니다. 명령은 별도 표시가 없으면 저장소 루트에서 실행한다.

## 운영 센터 보안 초기 설정과 복구

관리자 로그인은 비밀번호와 인증 앱(TOTP) 또는 일회용 복구 코드를 모두 요구한다. 모든 관리자 URL과 직접 POST에 동일하게 적용되며 일반 포털 세션으로 우회할 수 없다. 전용 host-only 쿠키는 관리자 경로로 제한되고 유휴 30분·절대 8시간에 만료된다. 위험 작업도 유효한 최초 MFA 로그인 세션을 사용하며 별도 비밀번호·MFA 재입력을 요구하지 않는다. 업무 권한·명시적 확인·처리 사유·감사는 유지한다. 미정산 강제 탈퇴 권한은 일반 운영 관리자 그룹에 포함되지 않는다. 조회자는 변경 액션을 직접 POST해도 실행할 수 없다.

권한 변경·환불·민감 신원 기록·탈퇴 등에도 추가 인증을 요구하지 않는다. 유효한 관리자 세션을 탈취하거나 열린 업무 기기를 사용하는 공격자는 해당 역할의 민감 작업을 추가 인증 없이 실행할 수 있다. 이전 재인증 링크는 유효한 MFA 세션에서 안전한 관리자 화면으로 복귀하며 세션 시작 시각이나 MFA 사용 이력을 갱신하지 않는다. 기업 영구 삭제의 대상 확인 서명은 인증과 별개로 5분에 만료된다.

검수된 로고 적용은 유효한 기존 MFA 로그인으로 처리하며 추가 비밀번호·인증 코드와 별도의 5분 확인 만료를 요구하지 않는다. 확인한 후보·검수 지문·사유는 동일 운영자·동일 로그인 세션·자격 증명 세대에 서명으로 묶고, 업무 권한·CSRF·후보 변경 검사·중복 제출 방지·잠금·감사를 유지한다. 세션 유휴 30분·절대 8시간 만료와 철회는 적용 시점에도 검사하며, 확인 서명 자체는 인증 권한을 부여하지 않는다. 광고주 검수·기업 초안 등록·공개도 기존 MFA 세션과 업무별 검증으로 처리한다. 작업별 보호 조건은 아래 [관리자 작업 인증](#관리자-작업-인증)을 따른다.

1. 새 릴리스 전에 `/etc/porturun/production.env`에 별도의 `ADMIN_MFA_ENCRYPTION_KEY`를 추가한다. Fernet 키는 `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`로 안전한 관리 환경에서 생성하고 비밀 저장소에 보관한다. 개발용 키나 Django/YouTube 키를 재사용하지 않는다. 이 값은 백엔드 런타임에만 전달하며 프론트 빌드 인자로 넣지 않는다. Docker의 정적 파일 빌드에서는 일회용 키를 생성한다.
2. `ADMIN_SECURITY_ALERTS_ENABLED=True`, `SLACK_SECURITY_CHANNEL_ID`, `SLACK_BOT_TOKEN`을 설정한다. 채널은 보안 담당자만 열람하도록 하고 봇의 메시지 권한을 준비한다. 기존 가입 알림 채널과 별도다. 운영자 생성·MFA 복구·역할 부여 명령은 운영에서 이 설정 없이 실행되지 않는다. 실제 전달 여부는 운영 준비 과정에서 채널 수신과 감사 상태 `SENT`를 함께 확인한다.
3. accounts `0007`은 인증·시도 제한·감사 테이블을 추가하는 확장 마이그레이션이다. 기존 회원과 권한 데이터를 삭제하지 않는다. 기존 staff도 서버의 `enroll` 절차를 거쳐야 하며 MFA를 생략할 수 없다.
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

`recover`는 MFA 비밀·복구 코드·기존 세션을 폐기하고 새 등록 코드를 발급한다. 비밀번호를 생략하거나 계정을 자동으로 활성화하지 않는다. 비밀번호도 유출·분실했다면 같은 본인 확인 절차에서 Django의 대화형 `changepassword` 명령으로 함께 재설정한다. 비활성화된 계정 재활성화는 다른 최고 관리자가 유효한 MFA 로그인·사유와 함께 수행한다. 비상 계정 접근도 보안 경보와 감사에 남는다.

인증 시도는 계정 10회·IP 50회/15분 예산을 사용하며 최초 비밀번호·MFA 확인이 함께 소비한다. 성공하면 계정 예산만 초기화한다. IP는 신뢰된 Caddy가 설정한 주소만 사용하고 IPv6는 /64로 묶는다. 원본 앱·gateway 포트를 공개하면 이 전제가 깨지므로 게시하지 않는다. Redis 장애에서도 DB 제한과 MFA 사용 이력 잠금은 유지된다.

보안 감사에는 이벤트 코드·선택 사유·운영자 참조·HMAC 식별자만 보관하고 URL 쿼리·실제 IP·인증 코드·자유 입력을 기록하지 않는다. 최고 관리자는 운영 센터의 보안 감사를 조회할 수 있다. 보관 기간은 365일이며 matching-worker가 정리하고 보안 경보를 발송한다. 발송은 UUID 기반 중복 억제와 최대 5회 재시도를 사용한다. Slack의 전달 보장 특성상 타임아웃 뒤 중복 수신 가능성은 있으며, 감사 UUID로 같은 사건을 구분한다. 실패·15분 이상 지연은 기존 host heartbeat/SNS 모니터에도 표시된다. 채널·자격 증명 장애를 복구한 뒤 `python manage.py admin_security_alerts <감사-UUID> --actor ops-owner --reason incident`로 실패한 경보 하나를 재시도한다. 같은 UUID를 유지하며 이미 성공한 경보는 재발송하지 않는다. 보안 경보를 도입하거나 관련 호환성을 바꾸는 릴리스에서는 [host 운영 도구와 Lambda 모니터](recovery.md#운영-백업알림-설치)도 함께 갱신한다. 갱신 전후 `admin_security_check`와 host 상태의 `admin_security` 필드를 확인한다.

DB 백업에는 암호화된 MFA 정보가 포함된다. 복원에는 당시의 `ADMIN_MFA_ENCRYPTION_KEY`와 HMAC용 `DJANGO_SECRET_KEY`가 필요하므로 키는 DB 백업과 다른 접근 경계의 비밀 저장소에서 별도 복구 가능하게 보관한다. MFA 키를 임의 변경하면 기존 인증 앱을 사용할 수 없다. 키 교체·유실 시 점검 시간에 새 키를 준비하고 개인별 `recover`와 재등록을 수행한다. 복원 후 `admin_operator revoke`로 계정별 세션을 폐기하고 등록/복구 코드 사용 이력이 복원 시점으로 돌아갔는지 검토한다. 오래된 백업의 복구 코드·TOTP 사용 이력을 그대로 신뢰하지 말고 `recover`로 재등록한다.

`admin_security_check --compatible`은 `admin-security-v1`을 반환한다. 배포 스크립트는 이 보호를 제공하지 않는 이전 슬롯으로의 수동 rollback을 차단한다. 최초 보안 릴리스 전환 후에는 계정 개통 전에 두 슬롯을 모두 보호 버전으로 준비해 안전한 rollback 대상을 확보한다. 문제 발생 시 관리자 경계를 닫고 전진 수정하며 인증을 끄는 우회 설정을 만들지 않는다. 자동 배포 실패 복귀는 계정 개통 전 초기 전환에만 구형 슬롯을 사용할 수 있으므로, 준비되지 않은 초기 전환 중에는 운영 계정을 발급하지 않는다.

로컬 브라우저 검사는 `scripts/test-e2e`가 외부 자격 증명이 없는 격리 DB와 매 실행 무작위 MFA 시드를 사용한다. `seed_local_qa`의 기존 DEBUG·계정 소유권 검사 뒤에만 테스트용 인증 기기를 만들며 운영에서 실행할 수 없다. 운영 모드의 별도 스모크 DB에서는 `deploy/smoke_admin.py`로 Secure 쿠키·CSRF·비밀번호 단독 접근 거부·MFA·복구를 확인한다.

## 관리자 작업 인증

모든 관리자 화면과 직접 POST는 비밀번호와 MFA로 완료한 최초 관리자 로그인, 역할별 권한과 CSRF 검증을 요구한다. 유휴 30분·최대 8시간 만료와 자격 증명 세대 철회는 유지한다. 유효한 세션 안에서는 작업 종류나 로그인 후 5분 경과 여부에 따라 비밀번호·MFA를 다시 입력하지 않는다.

| 작업 | 유지하는 경계 |
| --- | --- |
| 로고 후보 검토·승인·적용 | 업무 권한·명시적 확인·서명된 대상/검수 지문·처리 사유·잠금·감사 |
| 광고주 검수·기업 초안 등록·공개·비공개·계정 연결 | 업무 권한·검수 근거·확인·감사 |
| 결제/환불 복구·법정/수동 반환·정산 증빙 | 금융 업무 권한·처리 사유·확인·서비스 검증·감사 |
| 사업자/대표자 검증·철회·민감 기록 저장 | 업무 권한·확인/근거·감사 |
| 운영자 권한·활성 상태·비밀번호 변경 | 별도 권한·처리 사유·세션 철회·감사. 본인 비밀번호 변경 폼의 현재 비밀번호 검증 유지 |
| 강제 로그아웃·탈퇴·카카오/채널 연결 해제·제안 종료 | 업무 권한·처리 사유·명시적 확인·서비스 보호·감사 |
| 미가입·무로고 기업 영구 삭제 | 관리자 권한·정확한 대상 확인·5분 확인 서명·관계/지문 재검증·잠금·삭제 증빙·감사 |
| 비공개 개인정보 조회/내보내기 | 화면별 조회 권한·MFA 세션·감사 |

### 세션과 호환성

`ptr_django/accounts/admin_security.py`의 `require_admin_session`은 인증 완료 상태, 활성 staff, 등록된 MFA, 자격 증명 세대와 유휴/최대 시간을 검사한다. 민감 작업은 이 경계를 사용하며 인증을 무조건 허용하는 분기는 없다. 최초 MFA 시 세션 키 회전·코드 재사용 방지·계정/IP 시도 제한을 유지한다. 로그인 세션 시작 시각은 작업이나 이전 재인증 링크로 갱신하지 않는다.

이전 `security/reauth/` 링크는 유효한 MFA 세션에서 안전한 관리자 경로로 복귀하는 호환 경로만 남긴다. 입력 폼·코드 소비·재인증 시각 갱신은 제거한다. 기존 `reauth` 세션 필드와 감사 이벤트 이름은 이전 슬롯의 세션 형식 및 과거 감사 이력을 위해 보존하되 새 코드의 추가 인증 조건으로 사용하지 않는다. 기업 삭제의 5분 서명은 로그인 인증 만료와 다른 대상 확인 보호이므로 유지한다.

### 보안 영향과 검증

유효한 관리자 세션을 탈취하거나 열린 업무 기기를 사용하는 공격자는 그 역할의 민감 작업을 추가 비밀번호·MFA 없이 실행할 수 있다. 최초 MFA·권한·CSRF·확인·감사·세션 철회와 만료는 이 위험을 없애지 않으며 그대로 적용된다.

HTTP 회귀 검사는 5분보다 오래된 유효 세션의 민감 액션·권한 변경·환불 복구·신원 검증·기업 삭제를 확인한다. MFA 미완료·유휴/최대 만료·철회·조회자 쓰기·CSRF 실패는 계속 거부해야 한다. 본인 비밀번호 변경의 현재 비밀번호 검사, 기업 삭제 확인 서명의 만료와 삭제 중 세션 만료 롤백도 별도로 검증한다.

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
