# 스키마와 복구 호환성

일상 릴리스는 [배포 안내](README.md)를 따른다. 이 문서는 DB 확장·제거, 이전 슬롯 지원과 제한 복구의 기준이다. 현재 활성 SHA·스키마·승인·슬롯은 실행 시 조회하며 과거 PR이나 문서의 검사 결과로 판단하지 않는다.

## 광고주 스키마 단계

`scripts/production`과 `advertiser_schema`가 단계별 적용 목표를 결정한다. 기본 `deploy`는 transition이며 이미 제거가 완료된 DB의 이력을 되돌리지 않는다. 세부 마이그레이션 목록은 명령과 마이그레이션 파일을 기준으로 확인한다.

| 단계 | 명령 | 보호 조건 |
| --- | --- | --- |
| 확장 | `scripts/production expand` | 백업·복원과 보존 지문 확인. 공개 경로 유지, `matching.0038` 기반 확장 적용 |
| 전환 | `scripts/production deploy transition` | 공통 기업 이관, 호환 필드·구 테이블 보존, 이후 기능의 확장 적용 |
| 제거 | `scripts/production deploy contract` | 두 슬롯·worker의 호환성, 실제 운영 흐름·백업 확인 후 구 캠페인 테이블 제거 |

확장 전에 `advertiser_schema`로 광고주·채널·가격·동의·로고의 보존 지문과 차단 사유를 확인한다. 구 캠페인·상담 또는 미이관 제안·문의가 남으면 전환·제거를 중단하고 이관 계획을 보완한다. 원본 자료를 삭제해 검사를 통과시키지 않는다.

구 캠페인 코드에서 전환할 때는 Caddy 점검 응답과 기존 Django·worker 정지로 동시 쓰기를 막는다. 전환 스키마 적용 후 실패하면 구 캠페인 앱을 재개하지 않고 호환 릴리스를 정방향으로 배포한다. 실제 등록·역제안·연락·가입 인계·조건 승인·제작·검수·지급 확인 후 두 슬롯을 호환 코드로 준비해야 contract를 실행할 수 있다.

단계 명령은 `post_migrate`로 Admin 권한·운영 그룹을 동기화하고 기존 그룹 회원을 보존한다. 과거 `0040` 제거 이력과 merge 마이그레이션은 수정하지 않는다. 개별 제안 금액의 호환 필드와 `matching_proposed_fee_bridge`는 이전 슬롯의 사용 여부를 확인한 뒤에만 제거한다.

## 보호된 슬롯 기준

배포·일반 rollback·worker 복원·verify·contract는 실행 중인 이미지와 실제 스키마를 확인한다. 기능 OFF 상태에서도 공식 자료와 자동 광고 근거 보호 검사는 생략하지 않는다.

| 경계 | 확인 |
| --- | --- |
| 광고주 전환 | `advertiser-compatible-v1` 코드 계약 |
| 공식 자료 검수 | `official_source_check --compatible` → `official-review-v5` |
| 공식 자료·로고 스키마 | `official_source_check --schema-compatible` → `official-review-schema-v3` |
| 로고 검증 키·제약 | `advertiser_logo_check --schema-compatible`, `--backfill-status` |
| 관리자·과금·통합 인증 | 해당 check 명령과 `scripts/production`의 현재 데이터·활성화 조건 |

코드 계약은 제공자·권리자 승인이나 후보 공개 허가를 뜻하지 않는다. `--compatible`은 실제 스키마 검사를 대신하지 않는다. backend·worker의 전체 이미지 SHA가 일치해야 하고, 존재하는 수집기 컨테이너도 해당 backend SHA의 수집기 이미지와 맞아야 한다. 비활성 수집기의 오래된 컨테이너는 새 슬롯 배포에서 퇴역하며 공유 연구 볼륨은 보존한다.

확장 필드는 이전 앱과 호환되더라도 새로운 공개·인증 정책을 이해하지 못하는 앱은 정상 rollback 대상이 아니다. 로고 관문의 `matching.0045/0046/0047`, 기업 삭제의 `matching.0048`·`advertiser_research.0005`와 이력 병합을 배포 계획에 포함한다. DB 역마이그레이션이나 계정·원장·동의 삭제로 호환성을 맞추지 않는다.

## 최초 보호 전환

기존 슬롯이 보호 기준을 충족하지 못하면 기본 deploy는 build·worker 중지 전에 거부된다. 운영자가 아래 서비스 제한과 실패 복구 부담을 승인한 경우에만 실행한다.

```bash
scripts/production deploy transition --bootstrap-restricted
```

슬롯·Docker·Caddy 상태를 조회하지 못하면 변경 전에 중단한다. 기록이 없다는 이유만으로 초기 구성을 추정하지 않는다. 제한 경로 설치는 이미지 build·사전 검사·백업 이후이며, 양 슬롯의 모든 worker 중지를 확인하고 기존 HTTP를 drain/restart한 뒤 마이그레이션·새 슬롯 전환을 진행한다.

첫 성공 뒤에도 비호환 이전 슬롯으로 정상 rollback할 수 없다. 검토된 병합 main을 다시 `deploy transition`하여 양 슬롯을 확보한 후 다음을 확인한다.

```bash
scripts/production official-baseline
scripts/production verify
```

`official-baseline`은 두 슬롯의 전체 SHA·backend/worker 이미지·코드/스키마·gateway 건강 상태와 `protected` 경로를 검사한다. 같은 SHA 두 슬롯 준비는 첫 복구 기준이며, 후속 호환 릴리스에서 서로 다른 보호 SHA로 복귀할 수 있는지도 검증한다.

## 제한 복구와 실패 대응

비호환 이전 슬롯의 제한된 조회만 복원하려면 명시적으로 실행한다.

```bash
scripts/production rollback --restricted
```

Caddy의 `/data/advertiser-route-mode`는 `protected`, `restricted`, `maintenance` 중 하나다. 제한 상태는 정상 복구 완료가 아니며 `verify`와 baseline은 통과하지 않는다. 기존 제한·점검 상태에서 재전환에 실패하면 코드 표식이 있어도 쓰기·worker를 재개하지 않는다.

제한 상태에서 페이지·정적 파일 조회와 명시된 health·법적 문서·로그인 상태·기업 목록/상세·로고 API만 허용한다. Admin·내부 API·protocol upgrade·그 밖의 업무 API 조회와 쓰기는 차단한다. 다음 정확한 경로만 기존 인증 검증을 거쳐 예외적으로 전달한다.

- GET/POST `/api/auth/kakao/unlink/`, `/api/webhooks/kakao/unlink/`: KakaoAK·app_id·subject 검증과 로컬 정리 유지.
- GET `/api/auth/kakao/callback/`, `/api/auth/google/callback/`: 기존 state·브라우저·사용자·만료·PKCE·권한 검증 유지.

이 예외는 계정 데이터를 변경할 수 있으므로 제한 모드를 DB 전체 쓰기 중지로 해석하지 않는다. 새 로그인·연결 시작, Google 연결 최종 확정, 광고주 이메일 인증, 결제 webhook과 승인·환불 복구는 제한된다. 만료·소비된 OAuth state/code는 재사용할 수 없다. 이메일 링크는 복구 후 유효할 때 재시도하고 만료됐으면 재발급한다.

`youtube-worker`, `matching-worker`, `advertiser-collector` 중지로 동기화·알림(보안 포함)·정리·제안 만료·결제 대사가 지연된다. Google token 철회 대기는 worker 복귀 후 재시도하며 provider webhook 재전달은 별도 확인한다. 저장된 절대 만료와 기존 168시간 상품·환불 조건은 멈추거나 연장되지 않는다.

제한 설치·backend 경로 확인이 실패하면 점검 503을 설치한다. worker 중지가 확인되지 않거나 점검 설치도 실패하면 Caddy·양 backend·worker를 중지하므로 연결 실패가 발생할 수 있다. Docker 제어 자체가 실패하면 즉시 운영자가 실제 프로세스·외부 접근 상태를 확인한다. Caddy만 차단해서 내부 수집기 쓰기를 막았다고 판단하지 않는다.

고정 제한 시간이나 자동 해제는 없다. backend 건강 검사와 슬롯 준비의 개별 대기 한도는 전체 중단 시간 보장이 아니다. 점검 경로·컨테이너 상태를 확인하고 검토한 병합 main을 정방향 배포한 뒤 verify 성공까지 제한을 유지한다. DB 복원은 [별도 복구 절차](recovery.md)에서 유실 범위를 판단한다.


자동 PPL 수집의 보호 기준은 자동 광고 근거의 활성·만료 처리와
`advertiser_research.0007_automatic_decision_audit` 및 자동화 테이블의 실제 컬럼을 포함한다.
자동 수집이 꺼져 있어도 이미 저장한 자동 근거의 보호 검사는 유지한다.
