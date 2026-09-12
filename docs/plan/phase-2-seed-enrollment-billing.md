# Phase 2 — Seed 참가 계약·테스트 결제·광고비 원장

- 작성일: 2026-09-12
- 문서 성격: 프론트엔드·백엔드·운영·QA 공통 구현 명세
- 상위 방향: [서비스 컨셉](../service-concept.md)
- 선행 단계: [Phase 1 — Seed 광고 준비](phase-1-seed-preparation.md)
- 검토 기준: `main`의 `155851b`, 병합된 `feat/phase-1-seed-preparation`의 `9a62cfc` 포함
- 완료 단위: **준비 완료 소재 재확인 → 참가 계약 → 테스트 결제 확정 → 소재별 광고비 예약·대기 → 취소·원결제 환급**
- 공개 수준: 제한된 테스트 베타. **실결제·실제 Meta 집행은 이번 단계에서 활성화하지 않는다.**

## 1. Phase 1 확인 결과와 이번 단계의 출발점

### 1.1 확인한 구현

Phase 1 브랜치는 PR #20으로 main에 병합되어 있다. 이번 검토에서는 최신 원격 브랜치와 병합 포함 관계를 확인하고, Django·Next.js 코드와 테스트를 읽고 `just check`를 다시 실행했다. Django 시스템 검사·마이그레이션 검사·Ruff·백엔드 테스트·Next.js 타입 검사·프로덕션 빌드는 통과했다. 이번 확인에서 유료 AI 호출, 실제 Meta 등록, 운영 배포는 하지 않았다. 브라우저 전체 수용 시나리오를 다시 수행한 것은 아니므로 자동 검사 통과를 전체 사용자 경험 무결함으로 해석하지 않는다.

구현된 기반은 다음과 같다.

| 영역 | 확인한 코드 | Phase 2에서의 활용 |
| --- | --- | --- |
| 준비 건·검토·경쟁군·승인 묶음 | `ptr_django/seed_preparation/models.py` | 준비 완료 여부와 원본 근거 |
| 분석/생성 분리·복수 소재 승인 | `seed_preparation/services.py`, `creative_agent/services/pipeline.py` | 주문 전에 검토된 소재를 가져옴 |
| 사용자 화면 | `ptr_nextjs/src/app/advertiser/seed/` | 준비 완료 이후 참가 진입 추가 |
| 사용자·직원 권한과 검토 Admin | `accounts/`, `seed_preparation/admin.py` | 동일 계정·운영 인증 재사용 |
| 준비 범위의 게시 차단 | `creative_agent/views.py`, `meta_ads/services/publishing.py` | 새 참가 계약도 Meta 실행 권한으로 사용하지 않음 |
| 정리·관측 | `purge_seed_preparations`, `seed_preparation_health`, `seed_preparation_metrics` | 금융 참조 보호와 신규 운영 관측 연결 |

### 1.2 다음 단계 전에 보완할 문제

기본 흐름은 구현되어 있지만, 다음 세 항목은 결제 연결 전에 보완해야 한다. 이 문서 작성에서는 코드 수정 대신 Phase 2의 첫 작업과 회귀 테스트로 명시한다.

| ID·우선순위 | 확인 내용·재현 | 필요한 조치 |
| --- | --- | --- |
| G01 · P1 | [views.py:143](../../ptr_django/seed_preparation/views.py#L143)의 If-Match 확인은 준비 건 row lock 획득 전에 실행된다. 격리 PostgreSQL 테스트에서 서로 다른 멱등 키로 같은 If-Match=1의 PATCH 두 개를 동시에 진행하자 **둘 다 200, 최종 버전 3**이 되었다. 사용자가 본 구버전 요청이 나중 변경을 덮을 수 있다. | 같은 row lock 안에서 현재 버전 비교와 변경을 수행한다. 사용자 변경·운영 결정·worker의 잠금 순서도 통일한다. 동일 버전 경쟁은 성공 1개와 409 1개여야 한다. |
| G02 · P1 | [services.py:491](../../ptr_django/seed_preparation/services.py#L491)의 승인 검사는 asset DB 상태·크기·권리를 확인하지만 실제 파일 읽기와 SHA-256 대조를 하지 않는다. 파일 읽기가 실패하도록 설정한 격리 테스트에서도 저장소 읽기 0회로 creative_review_pending 승인이 만들어졌다. | 준비 승인과 주문 확정 전 실제 승인 파일의 존재·hash·디코딩 결과를 검증한다. 파일 누락/불일치면 승인·결제를 막고 재생성을 안내한다. |
| G03 · P2 | [admin.py:42](../../ptr_django/seed_preparation/admin.py#L42)의 준비 집계는 cohort ID 중심이며 현재 cohort 버전·활성 상태를 확인하지 않는다. `seed_preparation_metrics.py`의 공급 집계도 현재 마스터와 일치 여부가 빠져 있다. 예전 기준의 prepared가 대기 공급으로 과대 계산될 수 있다. | 검토·batch·cohort 버전의 유효성을 공통 서비스로 계산한다. 준비 수량과 결제된 참가 수량은 별도 집계하며 이번 대기 편성은 준비 집계를 입력으로 사용하지 않는다. |

G01은 테스트용 동시 요청의 실제 결과, G02는 파일 접근 실패 조건의 실제 결과, G03은 코드 경로 확인 결과다. 임시 재현 코드는 저장소 변경물에 포함하지 않는다. 기존 테스트가 통과해도 위 조건을 덮는 테스트가 충분하다는 뜻은 아니다.

추가 연결 작업: cohort 변경 시 재검토를 여는 운영 조작을 보완한다. creative_editing/prepared에서 공개 사유와 버전을 받아 제품 review를 새로 만들고 기존 승인 효력을 해제한다. 최종 검토 대기 중 cohort가 바뀌면 사용자는 승인을 철회할 수 있어야 하고, 운영자는 `검토 취소 후 제품 재검토` 조작을 수행할 수 있어야 한다. 새 상태를 임의로 DB에서 직접 변경하지 않는다.

## 2. Phase 2 목표와 범위

### 2.1 범위 선택

Phase 1의 준비 승인은 광고비 결제·참가 계약이 아니다. 다음으로 필요한 기반은 사용자가 무엇에 얼마를 배정했는지, 외부 결제가 실제로 확정됐는지, 참가를 취소하면 얼마를 되돌려야 하는지를 일관되게 관리하는 것이다.

이번 단계는 PG 테스트 상점까지 연결한 실제 구현을 만든다. 단순 가짜 성공 화면이나 잔액 숫자 변경으로 끝내지 않는다. 브라우저가 닫혀도 결제 결과를 복구하고, 요청이 중복돼도 한 번만 원장에 반영하며, 참가 취소 후 원결제 취소까지 검증한다.

반면 Meta 캠페인 생성·소재별 집행액 동기화·과소/초과 집행·성과 측정까지 한 번에 붙이지 않는다. 실제 집행이 불가능한 상태에서 사용자의 돈을 먼저 받지 않도록, 이번 릴리스의 운영 모드는 disabled/test만 지원한다. 실결제 허용 여부는 Phase 3의 집행·정산 준비와 함께 결정한다.

### 2.2 포함·제외

| 포함 | 이번 단계의 완료 결과 |
| --- | --- |
| G01~G03 보완 | 결제 전 준비 상태·파일·버전의 신뢰성 확보 |
| 참가용 스냅샷과 새 동의 | 준비 승인과 구분된 독립 계약 |
| 주문서·테스트 PG 결제 | 서버 금액 검증·멱등 승인·결과 복구 |
| 사용자별 광고비 원장 | 결제 귀속·사용 가능·소재별 예약·환급 중·환급 완료 구분 |
| 제품 × 승인 소재 참가 단위 | 1~3개의 독립 예약, 경쟁군·조건 버전 보존 |
| 참가 대기 화면·운영 집계 | 실제 테스트 결제 확정 단위만 대기 목록에 포함 |
| 주문 전체 참가 취소·전액 환급 | 원결제까지 연결되는 보상 처리 |
| 정합성 검사·운영 복구 | 불명확한 결과와 PG 외부 취소를 해결 |
| 보관·탈퇴 연동 | 정리로 결제 식별자·미해결 환급이 사라지지 않음 |

제외: 실제 결제, Meta 쓰기/캠페인 생성, 광고 활성화, 실제 집행액 차감, 추적 리다이렉트, 성과/승급, 공개 경쟁 소재 갤러리, 일반 충전·잔액 이체·잔액 혼합 결제, 재사용 잔액으로 재참가, 부분 환급, 결제수단 복수 분할, 쿠폰·지원금·자동결제, 외부 알림, 운영자 임의 잔액 증감.

**취소 단위는 주문 전체다.** 소재 2개를 20,000원으로 주문했다면 이번에는 두 참가를 함께 취소하고 20,000원을 원결제에 환급한다. 소재 하나만 취소하거나 일부 집행 후 잔액을 환급하는 기능은 실제 집행을 다루는 후속 단계에 포함한다. 원장은 참가 단위별 예약을 지금부터 보존해 후속 확장을 가능하게 한다.

## 3. 고정 사업 규칙

1. 사용자와 광고주는 기존 AccountProfile/AdvertiserAccount를 사용한다. 통화는 KRW, 금액은 양의 정수 원이다. 계산에 float를 쓰지 않는다.
2. 단계는 seed, 소재당 10,000원, 주문당 1~3개다. 최솟값 10,000원·최댓값 30,000원, 서비스 수수료 0원이다. PG 취소 수수료를 테스트 사용자 잔액에서 차감하지 않는다.
3. 한 주문은 준비 건 하나의 **현재 승인 batch 전체**를 대상으로 한다. 일부만 참가하려면 Phase 1에서 선택을 바꾸고 최종 검토를 다시 받는다. 주문 화면에서 이미지·문구·URL을 수정하지 않는다.
4. 같은 준비 건은 미완료 주문이 최대 1개다. 주문의 결제 대기·확인 중·참가 대기·환급 중·확인 필요가 하나라도 남으면 새 주문을 만들지 못한다. 계정당 동시 비종결 주문은 5개까지다.
5. Phase 1 prepared와 유효한 제품/최종 검토, 현재 batch, 활성 cohort/동일 버전, 현재 파일 hash가 모두 맞아야 주문서를 만든다. 과거 prepared_at만 검사하지 않는다.
6. 견적은 10분간 유효하다. 주문은 생성 후 30분간 새 결제 인증 접수를 허용한다. 이는 포투런 내부 제한이며 공급자의 인증 유효 시간과 동일하다고 가정하지 않는다.
7. 참가 대기는 서버가 결제를 확정하고 원장 예약을 commit한 시각부터 시작한다. 대기 만료는 그 시각부터 정확히 7×24시간이다. 만료 시 주문 전체 취소·환급을 시작한다. 이번 단계에서 실제 집행이 시작되는 경우는 없다.
8. 경쟁군 표시 키는 cohort ID/version, 단계, 통화, 계약 버전이다. 다른 버전의 참가를 하나로 묶지 않는다. 다른 사용자 제품명·이미지·정확한 참가 수는 아직 공개하지 않는다.
9. 모든 테스트 화면은 `테스트 결제 · 실제 청구 없음`을 표시한다. 참가 대기에는 `광고는 집행되지 않습니다`를 병기한다. 금액은 `테스트 광고비`라고 부르며 실제 예치금처럼 표시하지 않는다.
10. 사용자가 승인할 때 7일 자동 취소, 주문 전체 취소, 결제 단위, 소재 공개 예정 범위, 자동 집행 없음에 대해 확인받는다. 동의 버전은 `seed-enrollment-test-2026-09.v1`로 고정한다.
11. 미래 실제 집행용 동의는 따로 받아야 한다. 이번 계약의 `execution_authorized=false`는 모든 경우 false이며, 일반 CreativeApproval.scope를 집행 승인으로 변경하지 않는다.
12. 결제 상태, 참가 상태, 환급 상태, 준비 상태를 독립적으로 관리한다. 준비 건을 archived로 만들었다는 사실만으로 결제 취소가 완료됐다고 표시하지 않는다.

## 4. 사용자 흐름과 화면

### 4.1 진입과 참가 조건 `/advertiser/seed/[preparationId]/checkout`

준비 완료 상세에 `테스트 참가 신청` CTA를 추가한다. 서버가 Phase 2 이용 가능·준비 유효성을 판정해 내려주는 `can_enroll`과 불가 사유로 표시한다. prepared이지만 cohort가 오래됐거나 파일이 없으면 재검토/소재 복구를 안내한다.

페이지 진입 시 견적을 생성한다. 상단에는 제품·제공자·목적지 도메인과 테스트 안내, 본문에는 모든 승인 소재의 이미지·문구·CTA, 확정 경쟁군·단계·버전, 하단에는 금액과 조건을 표시한다. 1440×1800 PNG를 확대해 볼 수 있어야 한다. Phase 1 스타일·폰트·모달 접근성을 재사용한다.

| 항목 | 표시·입력 |
| --- | --- |
| 참가 소재 | 승인 batch 전체, 1~3개, 읽기 전용 |
| 테스트 광고비 | 개수 × 10,000원 |
| 서비스 수수료 | 0원 |
| 테스트 결제 합계 | 서버 견적 금액 |
| 실제 청구 | 없음 |
| 대기 조건 | 테스트 참가 대기 최대 7일, 자동 집행 없음 |
| 취소 조건 | 주문 전체를 취소해 원결제 테스트 취소, 부분 취소 미지원 |
| 준비 내용 변경 | 주문 생성 전만 Phase 1로 돌아가기 가능 |

필수 체크 5개는 기본 미선택이다: `소재·제품 정보가 맞습니다`, `자료 사용 권리가 있습니다`, `소재당 금액과 주문 전체 취소 조건을 확인했습니다`, `향후 실제 참가 시 경쟁군에 제품·집행 소재가 공개될 수 있음을 확인했습니다`, `실제 청구·광고 집행 없는 테스트이며 7일 후 자동 취소될 수 있음을 확인했습니다`.

`동의하고 주문 만들기`는 quote ID/hash, preparation version, 동의값만 전송한다. 서버는 다시 검증하고 EnrollmentContract와 Order를 원자적으로 저장한다. 만료/변경 충돌이면 최신 견적을 표시하고 모든 체크를 초기화한다. 사용자의 동의를 자동 재사용하지 않는다.

### 4.2 결제 주문서 `/advertiser/seed/orders/[orderId]/pay`

주문을 먼저 생성한 뒤 PG UI를 보여준다. 토스페이먼츠 V2 주문서형 UI를 사용하고 테스트 상점에서 카드 결제만 노출하도록 구성한다. 포투런의 참가 조건 확인과 PG 필수 결제 동의는 각각 받는다. 카드번호·유효기간·CVC를 포투런 폼으로 받지 않는다.

버튼 문구는 `20,000원 테스트 결제` 형식이다. 금액/대상/조건은 읽기 전용이며 변경하려면 주문 취소 후 새 견적을 만든다. 결제 버튼은 SDK 준비, PG 동의, 서버 주문 유효성 검사가 끝나야 활성화한다. 더블 클릭을 막되 서버의 중복 방지가 최종 기준이다.

SDK가 실패하면 주문은 유지하고 `결제 화면 다시 불러오기`를 제공한다. 키가 없거나 disabled면 결제 UI를 가짜 성공 화면으로 대체하지 않는다. 로컬 fake provider 화면에는 `개발용 결제 모의 화면` 배너를 별도로 표시한다.

### 4.3 인증 결과와 결제 확인

- 성공 경로: `/advertiser/seed/orders/[orderId]/payment-return`. query의 paymentKey/orderId/amount는 신뢰하지 않고 서버 confirm API에 전달한다. GET 요청만으로 결제를 승인하지 않는다.
- 실패 경로: 같은 주문의 `/payment-fail`. SDK의 code/message는 허용한 한국어 메시지로 변환한다. 리다이렉트 실패 메시지만으로 DB 주문을 payment_failed로 확정하지 않는다.
- 서버 수신 확인 후 history.replaceState로 민감한 query를 제거한다. 해당 페이지는 no-store·Referrer-Policy:no-referrer·noindex, 외부 분석 스크립트와 query 포함 접근 로그를 사용하지 않는다.
- 세션이 만료되면 키를 로그인 return_to에 넣지 않는다. 깨끗한 주문 상세 경로로 재로그인한 다음 서버의 orderId 조회로 결과를 복구한다. 인증만 끝났고 승인이 확인되지 않은 주문은 자동 성공 처리하지 않는다.
- 확인 중 문구: `결제 결과를 확인하고 있어요. 다시 결제하지 않아도 됩니다.`. confirmed이면서 참가 예약까지 반영되었을 때만 `테스트 참가 접수 완료`로 이동한다.
- 2초 간격 30초, 이후 5초 간격 2분까지 상세 조회한다. 그 뒤 자동 폴링을 멈추고 `나중에 확인`과 `상태 다시 확인`을 제공한다. 페이지를 닫아도 서버 worker는 계속 처리한다.

### 4.4 참가 목록·상세

`/advertiser/seed/enrollments`에 주문 단위 목록을 추가한다. 상태 필터, 20개씩 cursor 페이지네이션, 최신 생성 순 정렬이다. 필드: 제품명, 소재 수, 테스트 결제금액, 예약금, 표시 상태, 신청 시각, 대기 만료 시각, 상세 버튼.

`/advertiser/seed/orders/[orderId]`에는 다음을 순서대로 표시한다.

1. 현재 상태와 다음 행동, 실제 집행 없음 안내.
2. 결제 합계/소재별 예약액/환급 중/환급 완료. 실제 집행액은 `0원 · 집행 기능 미제공`.
3. 참가 1~3개: 소재 이미지와 참가 ID, 경쟁군, 10,000원 예약, 상태.
4. 결제·예약·취소·환급 이력과 마지막 확인 시각.
5. `주문 전체 참가 취소` 또는 처리 중 안내. cancellation 요청을 보냈다는 이유로 `환급 완료`를 즉시 표시하지 않는다.

빈 목록은 `아직 테스트 참가 내역이 없어요`와 준비 목록 링크, 실패는 오류·재시도, 로딩은 스켈레톤이다. 375/768/1440px, 키보드 접근, 포커스 복귀, 색상 외 상태 텍스트를 검증한다.

### 4.5 광고비 내역 `/advertiser/billing`

제목 `테스트 광고비 내역`, 요약은 사용 가능·참가 예약·환급 처리 중·누적 테스트 결제·누적 환급이다. 이번 단계에서 사용 가능 잔액은 정상적으로 거의 항상 0이며, 환급 대기액을 사용 가능한 돈으로 표시하지 않는다. 임의 충전·송금·인출 버튼은 없다.

거래 목록은 날짜, 종류, 주문, 참가 ID(해당 시), 금액, 원장 transaction ID를 표시한다. `결제 확인`, `참가 예약`, `예약 해제`, `환급 요청`, `환급 완료`를 구분한다. 한 거래에 사용 가능→예약 이동이 있어도 결제액이 두 배로 합산되지 않도록 구분한다.

## 5. 참가 계약과 주문

### 5.1 견적

EnrollmentQuote는 생성 시 현재 batch의 모든 item과 제품/경쟁군을 복사한다. 금액·통화·고지 버전은 서버만 결정한다. quote hash는 canonical_json 기반 SHA-256이며 입력 JSON 순서와 무관하다. 읽기 상태 조회는 견적을 만들지 않고 명시 POST로 생성한다.

같은 준비 건/동일 batch hash/동일 조건의 미사용 유효 견적이 있으면 재사용할 수 있다. 만료되면 새 견적을 만든다. 견적은 결제 예약이나 준비 수정 잠금을 발생시키지 않는다. 주문 생성 시 quote의 사용 여부와 현재 준비 상태를 lock 안에서 검증한다.

### 5.2 계약 스냅샷

EnrollmentContract는 다음 구조를 그대로 보존한다. UUID/HASH는 예시 자리표시자다. items.payload는 생략된 예시이며 실제 값은 승인 소재 전체 payload다.

```json
{
  "schema_version": 1,
  "mode": "test",
  "execution_authorized": false,
  "advertiser_id": "UUID",
  "preparation_id": "UUID",
  "input_version": 3,
  "preparation_lock_version": 12,
  "batch_id": "UUID",
  "batch_hash": "HASH",
  "product_review_id": "UUID",
  "creative_review_id": "UUID",
  "product": {"name": "예시 제품", "provider_name": "예시 제공자", "url": "https://example.com"},
  "cohort": {"id": "UUID", "version": 1, "name": "1인 사업자의 반복 콘텐츠 제작"},
  "stage": "seed",
  "currency": "KRW",
  "unit_amount": 10000,
  "item_count": 2,
  "total_amount": 20000,
  "service_fee": 0,
  "waiting_limit_seconds": 604800,
  "cancellation_scope": "whole_order",
  "notice_version": "seed-enrollment-test-2026-09.v1",
  "confirmations": {"facts": true, "rights": true, "amount_and_cancel": true, "future_visibility": true, "test_only": true},
  "items": [
    {"slot": 1, "revision_id": "UUID", "revision_hash": "HASH", "asset_sha256": "HASH", "asset_id": "UUID", "amount": 10000, "payload": {}},
    {"slot": 3, "revision_id": "UUID", "revision_hash": "HASH", "asset_sha256": "HASH", "asset_id": "UUID", "amount": 10000, "payload": {}}
  ]
}
```

실제 cohort에는 Phase 1의 비교 기준 필드도 모두 복사한다. 계약은 승인 시각·사용자·고지 본문 hash를 함께 저장한다. 파일은 계약별 private 경로로 검증 후 복사하고 저장 key/hash를 ContractAsset으로 연결한다. 임시 복사가 실패하면 주문을 생성하지 않는다. DB rollback으로 고아가 된 복사 파일은 24시간 후 정리한다.

새 계약은 `CreativeApproval`을 새로 만드는 것이 아니다. Phase 1 승인은 준비 승인으로 유지하고 EnrollmentContract가 테스트 참가 조건에 대한 동의를 표현한다. Meta publisher에 계약 ID를 보내도 실행할 수 없어야 한다.

### 5.3 준비 건과의 잠금 관계

Order가 awaiting_payment/confirming/payment_unknown/queued/cancelling/refund_pending/manual_review이면 준비의 입력 수정·소재 재승인·승인 철회·보관을 `409 ACTIVE_ENROLLMENT`로 막는다. UI는 주문 상세의 취소 동작으로 안내한다. 사용자 탈퇴와 정책상 강제 종료는 별도 시스템 취소를 수행한다.

미결제 주문이 취소·만료·확정 실패했거나 결제된 주문이 완전히 환급되면 준비 수정 잠금을 해제한다. 실제 결제 가능성을 확인하지 못한 unknown 상태는 단순 시간 경과로 잠금을 풀지 않는다. 영구 order FK가 존재하는지만으로 수정 금지를 판단하지 않는다. 정상 종결 시 intake_lock_active=false로 해제한다. 종결 후 외부의 늦은 결제가 확인되면 기존 주문의 intake_lock_active는 false인 채 환급을 복구한다. 이미 새 주문이 있더라도 unique 충돌로 환급 반영이 실패하면 안 된다. 새 신청은 모든 미해결 환급을 검사해 추가 차단하고, 이미 유효하게 생성된 다른 주문의 원장을 임의 변경하지 않는다.

운영자가 경쟁군을 바꾸면 계약 자체는 변경하지 않는다. 미결제는 새 승인 차단, 결제 확인 중이면 확인 후 환급, queued는 대기 제외 후 전액 환급을 시작한다. 같은 의미의 군 이름 수정도 버전 변경으로 처리한다. 새로운 기준에 참가하려면 새 준비 검토와 계약을 받아야 한다.

## 6. PG 어댑터와 결제 처리

### 6.1 공급자와 실행 모드

PG는 토스페이먼츠 V2 주문서형 테스트 연동으로 선택한다. 현재 공식 흐름은 SDK widgets 초기화, 금액 설정, 결제수단/동의 UI 렌더, requestPayment, 서버 승인으로 구성된다. 이 공급자 동작과 내부 주문 상태는 분리한다. [주문서형 공식 연동](https://docs.tosspayments.com/guides/v2/payment-widget/integration)

구성은 `BILLING_MODE=disabled|test`, `BILLING_PROVIDER=fake|toss`, 서버 전용 시크릿·테스트 MID·서버 고정 반환 origin·웹훅 설정이다. 기본 disabled/fake. fake는 DEBUG=true 또는 테스트 runner에서만 허용한다. toss는 테스트 키 조합과 테스트 상점 설정이 필수이며 live 설정/키가 감지되면 Django system check에서 시작을 거절한다. 클라이언트에는 테스트 공개 키와 모드만 반환한다.

계정의 `seed_billing_enabled=false`가 기본이다. 전역 test와 계정 true를 모두 만족해야 견적·주문·신규 결제를 시작한다. disabled라도 기존 결제 조회·대사·취소·환급·탈퇴 정리는 계속 동작해야 한다. 시크릿을 제거한 상태에서 환급 완료를 가장하지 않는다.

어댑터 인터페이스는 `confirm(payment_key, provider_order_id, amount, idempotency_key)`, `lookup_by_order(provider_order_id)`, `lookup_by_payment(payment_key)`, `cancel_full(payment_key, reason, idempotency_key)`다. 결과는 provider 상태·금액·취소 내역을 담은 엄격한 내부 객체로 정규화한다. 네트워크 실패는 사업상 결제 거절과 다른 예외다.

추가 환경 변수는 `TOSS_TEST_CLIENT_KEY`, `TOSS_TEST_SECRET_KEY`, `TOSS_TEST_MID`, `TOSS_TEST_VARIANT_KEY`, `BILLING_RETURN_ORIGIN`, `BILLING_ENCRYPTION_KEY`다. key 값은 .env.example에 비워 두고 실제 값은 환경에서만 받는다. 반환 origin은 개발 시 http://localhost:3100, 공유 테스트 환경에서는 설정된 HTTPS origin 하나만 허용한다. 웹훅 URL은 고정 서버 경로를 테스트 상점에 등록한다. 프론트는 GET billing/config에서 client key와 variant key를 받아 SDK를 초기화하며 secret은 응답하지 않는다.

### 6.2 주문과 승인

외부 주문번호는 `seed_test_<UUID hex>`로 서버 생성한다. 주문당 PaymentAttempt는 하나이며, 인증 실패 후 새 결제 시도는 기존 주문 종결 후 새 주문번호로 만든다. 애매한 결과에 새 paymentKey를 덮어쓰지 않는다.

1. 서버가 유효 quote를 소비하고 계약·order·payment attempt를 생성한다. PG 호출은 아직 없다.
2. 프론트가 서버 금액·orderId로 PG 인증을 시작한다. 서버가 생성한 고정 success/fail URL만 사용한다.
3. confirm POST는 로그인·CSRF·소유자·orderId·정수 amount·계약 유효성을 확인한다. paymentKey는 해당 주문에 최초 한 번 결합한다.
4. DB 트랜잭션에서 attempt를 confirming으로 만들고 고유 BillingOperation과 job을 생성해 commit한다. API는 202다.
5. worker가 먼저 PG 조회로 인증된 주문·지원 결제수단을 확인하고 테스트 PG에 승인 요청을 보낸다. 조회 결과가 이미 DONE이면 승인 POST 없이 확정 단계로 진행한다. DB lock을 잡은 상태로 외부 HTTP를 기다리지 않는다.
6. 서버 응답/조회에서 orderId·MID·통화·totalAmount·paymentKey·카드 방식과 성공 상태를 검증한다. 준비 승인/주문 생성에 이어 이 시점에도 계약 사본의 존재와 hash를 재확인한다. 검증 실패는 manual_review이며 예약하지 않는다.
7. 성공과 현재 계약 유효성이 모두 확인되면 같은 DB 트랜잭션에서 결제 원장·FundLot·참가 1~3개·예약 원장을 만들고 queued로 전이한다. 하나라도 실패하면 전부 rollback하고 worker가 재조회로 복구한다.
8. 성공했지만 취소 요청·만료·cohort 변경·탈퇴가 먼저 발생했다면 결제 원장만 반영한 뒤 자동 전액 환급을 예약한다. 참가 대기를 만들지 않는다.

공급자 확인은 서버에서 수행한다. successUrl은 인증 결과 전달일 뿐 결제 확정 증거가 아니다. paymentKey/orderId/amount 검증과 승인·조회·취소는 공식 API를 사용한다. [코어 API](https://docs.tosspayments.com/reference)

### 6.3 결과 불명확·재시도

승인 timeout, 연결 중단, 5xx, 중복 처리 오류는 payment_unknown으로 두고 먼저 조회한다. `실패`로 확정하거나 사용자가 다시 결제하게 하지 않는다. 조회가 DONE이면 원장 반영, 확정 ABORTED/EXPIRED이고 청구 없음이 확인되면 종결한다. NOT_FOUND 한 번으로 미청구를 단정하지 않는다.

네트워크 요청 timeout 10초, 확인 재시도는 10초·30초·2분·10분·30분·2시간 간격이며 이후 6시간마다 조회한다. 24시간 미해결이면 manual_review로 운영 대기함에 올리고 자동 변경 요청은 멈추되 하루 한 번 read-only 조회한다. 앱 내부 재시도 횟수와 PG 멱등 유효 기간을 혼동하지 않는다.

PG POST에는 BillingOperation에 저장한 UUID 멱등 키를 항상 재사용한다. 공급자 멱등 키는 현재 공식 문서상 15일간 유효하므로 15일을 넘긴 미해결 작업은 새 키로 자동 POST하지 않고 운영 확인으로 남긴다. 앱의 경제적 중복 방지는 영구 unique 원장 키로 별도 보장한다. [인증·멱등 헤더](https://docs.tosspayments.com/reference/using-api/authorization)

### 6.4 웹훅·대사

웹훅은 `/api/billing/webhooks/toss/`에서 받아 durable inbox에 저장하고 즉시 200을 반환한다. 대상 이벤트는 PAYMENT_STATUS_CHANGED와 CANCEL_STATUS_CHANGED다. 웹훅은 재전송될 수 있으므로 비동기 재처리 가능하게 만든다. [공식 웹훅 가이드](https://docs.tosspayments.com/guides/v2/webhook)

웹훅 본문은 **재조회 계기**다. 본문만으로 금액을 더하거나 환급 완료로 바꾸지 않는다. 상점 인증으로 PG의 현재 상태를 조회해 주문번호·상점·금액을 확인한다. 제공 이벤트 종류에 없는 공통 HMAC 헤더를 임의로 가정하지 않는다. body가 알려주는 외부 URL로 접속하지 않는다.

- 요청 본문 최대 64 KiB, 허용 event type·최소 식별 필드 검사. 미정의 event type과 우리 DB에 없는 주문은 200으로 무시하고 제한된 카운터만 기록한다.
- inbox dedupe는 `mode/MID/eventType/paymentKey/status/transactionKey`의 canonical hash다. 공급자 고유 이벤트 ID가 있으면 함께 저장한다. 최종 금전 중복 방지는 취소 거래 ID/원장 unique 제약이 담당한다.
- 웹훅 원문 전체 대신 허용된 식별 필드·상태·수신 시각·body hash만 보존한다. 카드/구매자 정보를 별도 저장하지 않는다.
- 공개 수신 endpoint만 CSRF 예외다. 개인 결제 API는 계속 CSRF·로그인이 필요하다. rate limit 60회/분/IP, body 중복은 작업을 추가하지 않는다. 제한으로 유실된 이벤트는 정기 대사가 복구한다.
- worker는 진행 중 결제를 1분마다, queued 결제를 1시간마다, 최근 7일의 종결 결제를 매일 조회해 DB와 비교한다. 서버 재시작 시 미처리 inbox와 operation을 다시 claim한다.

브라우저가 성공 화면에 도달하지 못해도 이미 DONE인 결제는 복구한다. PG 인증만 완료되고 서버 승인 의도가 저장되지 않은 주문을 웹훅만 보고 새로 승인하지 않는다. 사용자 confirm이 이미 저장된 경우에만 기존 operation을 계속한다.

## 7. 광고비 원장

### 7.1 원장 구조와 불변식

원장은 광고비의 이동을 설명하는 내부 보조 원장이다. 재무제표·법정 회계 장부를 대체하지 않는다. 모든 transaction은 금액 증감 entry 2개 이상이고 같은 통화·모드 안에서 delta 합이 0이어야 한다.

계정 종류는 `pg_clearing`, `available`, `reserved`, `refund_pending`이다. pg_clearing은 테스트 상점 공용 대응 계정이며 음수 잔액을 허용한다. 나머지는 광고주 소유 계정이고 음수 금지다. reserved는 참가별로 구분한다. 사용자 사이 잔액 이동은 지원하지 않는다.

같은 실제 결제에 귀속되는 자금은 FundLot으로 식별한다. 모든 사용자 entry에 lot_id가 필수다. 결제 내역이 삭제되거나 원장 잔액만 합쳐져 어떤 결제에서 왔는지 사라지는 구조를 만들지 않는다.

불변식:

```text
각 transaction의 Σ entry.delta = 0
사용자 available ≥ 0, 각 enrollment reserved ≥ 0, refund_pending ≥ 0
각 lot: confirmed_amount = available + reserved + refund_pending + refunded_amount
각 queued enrollment: reserved = contract item amount = 10,000원
각 order: total_amount = Σ contract item amount
같은 provider 승인 또는 취소 거래는 원장에 최대 한 번 반영
Phase 2: spent_amount = 0 (차감 API 자체 미구현)
```

available/reserved/refund_pending 잔액은 확정 entry 합계가 정본이다. 계정별 balance 캐시는 같은 트랜잭션에서 갱신하고 대사로 검증한다. 프론트나 운영 Admin에서 숫자를 직접 수정할 수 없다.

### 7.2 20,000원 주문 예시

| transaction | entry 변화 | 결과 |
| --- | --- | --- |
| payment_capture | pg_clearing -20,000 / 사용자 available +20,000 | 확인된 결제 귀속 |
| reserve | available -20,000 / 참가 1 reserved +10,000 / 참가 3 reserved +10,000 | 소재별 예약, 대기 시작 |
| release | 참가 1 reserved -10,000 / 참가 3 reserved -10,000 / available +20,000 | 대기 취소·예약 해제 |
| refund_hold | available -20,000 / refund_pending +20,000 | 환급 처리 금액 잠금 |
| refund_settle | refund_pending -20,000 / pg_clearing +20,000 | 원결제 취소 확인 후 환급 완료 |

payment_capture와 reserve는 정상 결제 반영의 같은 DB commit 안에서, release와 refund_hold는 취소 요청의 같은 commit 안에서 저장한다. 조회 사이에 사용 가능 잔액이 잠깐 노출되어 다른 주문에 소비되지 않는다. 결제 성공 직후 참가가 무효면 capture+refund_hold만 하고 reserve를 생략한다.

거래 키는 `capture:<payment_attempt_id>`, `reserve:<order_id>`, `release:<order_id>`, `refund-hold:<refund_id>`, `refund-settle:<provider_cancel_transaction_id>`다. 같은 키·같은 내용은 기존 결과, 같은 키·다른 내용은 정합성 오류다. 멱등 HTTP 응답의 24시간 보존과 별개로 원장 키는 거래 보존 기간 내내 유일해야 한다.

### 7.3 데이터 보호와 검증

LedgerTransaction/Entry는 확정 후 UPDATE/DELETE 금지다. 수정은 반대 방향의 새 transaction으로 처리하되 이번 단계에는 일반 수동 정정 API를 노출하지 않는다. PostgreSQL의 지연 제약 트리거로 commit 시 transaction 합계 0, 빈 transaction 금지, 동일 mode/currency를 검사한다. 확정 행 변경을 DB 트리거로 막고 서비스에서도 거절한다. 단순 Model.clean만으로 DB 불변식을 보장했다고 보지 않는다.

계정 잔액 변경은 소유자·자금 lot·ledger account를 lock하고 계산한다. 비음수 캐시 CHECK 제약과 합계 대사를 병행한다. 하나의 lot가 다른 advertiser/order/환경의 entry에 연결되면 거절한다. 환급 중 금액은 새 예약·중복 환급에 사용할 수 없다.

새 원장은 이미 있는 Experiment.budget, MetaCampaign 집행액, Phase 1 budget_notice.charged_amount와 독립적이다. 기존 데이터를 잔액으로 이관하지 않는다. 테스트 mode의 원장을 이후 live mode로 승격하거나 재사용하지 않는다.

## 8. 참가 대기와 취소·환급

### 8.1 참가 단위

결제 확정 시 Enrollment를 승인 item당 하나 만든다. 정체성은 `제품 × 계약에 고정된 소재 revision × 이번 참가 시도`다. 동일 제품의 소재 1과 3은 별도 ID와 10,000원 예약을 갖는다. 주문 전체 재시도 시 새로운 계약/주문/참가 ID를 발급하고 이전 것은 보존한다.

상태는 queued/cancelled만 사용한다. 정책·결제 불명확으로 조사할 때는 queued를 유지하지 않고 cancelled로 빼며 order.manual_review와 사유를 표시한다. running/finished/promoted 등 실제 집행을 암시하는 상태는 만들지 않는다.

운영 대기 목록의 후보 조건은 `queued + 예약액 전액 + 결제 confirmed + 유효 계약 + 현행 cohort + active 광고주`다. 정렬은 queued_at ASC/id ASC다. 그룹 키는 `(cohort_id, cohort_version, stage, currency, notice_version, mode)`다.

그룹당 3~10개를 집행 후보로 볼 수 있도록 집계하되, 이번에는 후보 수만 표시한다. 같은 제품의 복수 소재가 3개를 채울 수 있으므로 제품 수도 별도로 표시한다. 다른 제품이 섞였는지와 실제 캠페인 편성 기준은 Phase 3에서 결정한다. 최소 수량 충족은 `테스트 후보 3개 이상`이고 `집행 시작`이 아니다. Meta ID·추적 token을 발급하지 않는다.

### 8.2 사용자 취소

주문 상세에서 `전체 참가 취소`를 누르면 대상 소재·전체 금액·되돌릴 원결제를 확인한다. reason은 user_cancelled 고정 코드와 선택 메모 최대 300자다. 메모에 개인정보를 넣지 않도록 안내한다.

- 미결제 awaiting_payment: confirm intent와 외부 승인 흔적이 없으면 cancelled로 종결한다. 이후 늦게 도착한 DONE이 발견되면 capture 후 환급으로 다시 복구한다.
- confirming/payment_unknown: cancel_requested_at을 저장하고 cancelling으로 표시한다. 결제의 실제 결과 확인 전 돈을 되돌렸다고 표시하지 않는다. 단순 30분 경과로 confirming/unknown 주문을 expired로 바꾸지 않는다.
- queued: 같은 트랜잭션에서 참가 전부 cancelled, reserved 해제, refund_pending 잠금, RefundRequest·job 생성.
- refund_pending/manual_review: 기존 요청 상태를 반환한다. 새 RefundRequest나 새로운 취소 멱등 키를 생성하지 않는다.
- refunded/cancelled/expired/payment_failed: 기존 종결 결과를 반환한다. 새 외부 호출은 없다.

### 8.3 PG 취소와 환급 확정

환급 worker는 먼저 현재 PG 결제와 취소 누적액을 조회한다. 전액 미집행/동일 order/MID가 확인되면 전액 취소 API를 호출한다. 금전 요청의 멱등 키는 RefundRequest의 operation 키로 고정한다. 조회·취소 response에 있는 confirmed cancel 거래를 반영한 뒤에만 refund_settle을 기록한다.

PG가 취소했다고 응답했지만 DB commit이 실패하면 다음 조회가 같은 취소 transaction을 찾아 원장을 한 번만 반영한다. 취소 timeout은 pending/unknown 상태로 보존한다. user message는 `원결제 취소 결과 확인 중`이다.

외부 PG 관리자에서 전액 취소한 경우도 정기 조회/웹훅으로 감지한다. 대기 중인 참가를 모두 빼고 release→refund_hold→refund_settle을 한 commit에서 기록한다. 이미 처리한 취소 거래는 중복 반영하지 않는다.

**예상하지 못한 부분 취소**: 사용자용 부분 환급을 제공하지 않지만 외부 사건은 유실하지 않는다. 모든 참가를 대기에서 제외하고 전체 잔액을 refund_pending으로 옮긴 뒤, PG에서 확인한 부분 취소액만 settle한다. 나머지 금액은 refund_pending으로 남기고 manual_review로 전환한다. 운영자가 최신 balanceAmount와 취소 거래를 재조회한 후 `잔여액 전체 환급` 전용 복구 조작으로 나머지를 취소할 수 있다. 이때 기존 operation의 결과를 먼저 확정한 뒤 별도 잔여액 operation을 만든다. 사용자가 일부 참가를 유지하는 흐름으로 바꾸지 않는다.

PG 응답 금액/상점/키가 잘못됐거나 서로 모순이면 guessed amount로 ledger를 맞추지 않는다. 검증된 경제적 거래만 반영하고 주문·해당 lot를 manual_review로 고정한다. 확인된 예약이 남아 있으면 release+refund_hold로 격리하고, 금액 자체가 불일치해 안전한 이동이 불가능하면 lot.frozen=true로 남겨 어느 경로에서도 소비·추가 환급하지 못하게 한다. 다른 주문의 자금으로 메우지 않는다.

### 8.4 자동 취소·계정 종료

worker는 1분마다 queued_at+604800초를 넘긴 주문을 취소한다. cohort 무효화, 계정 정지, 탈퇴 요청도 같은 취소 서비스로 들어간다. 자동 취소와 사용자 취소가 겹쳐도 refund 하나만 생성한다.

탈퇴는 로그인 차단·개인정보 정리를 기존 정책대로 진행하되, 금융 worker가 필요한 최소 내부 식별자로 환급을 계속할 수 있어야 한다. 사용자 토큰 삭제 때문에 원결제 조회가 중단되지 않도록 PG 자격은 플랫폼 소유로 둔다. 준비 이미지·원문은 계약별 보호 사본과 정리 기준을 적용한다. 미해결 환급이 있다는 이유로 광고를 계속 집행할 수 있는 권한을 만들지 않는다.

## 9. 상태 전이와 동시성

### 9.1 Order 상태

| 현재 | 사건 | 다음 | 원장/작업 |
| --- | --- | --- | --- |
| 없음 | 유효 quote와 동의 | awaiting_payment | 계약·attempt 생성, 잔액 없음 |
| awaiting_payment | 검증한 confirm intent 저장 | confirming | confirm operation enqueue |
| awaiting_payment | 미결제 취소/내부 만료 | cancelled/expired | 신규 confirm 금지 |
| confirming | 검증된 DONE·계약 유효 | queued | capture+reserve+참가 생성 |
| confirming | 확정 미청구 실패 | payment_failed | 잔액 없음 |
| confirming | 통신 불명확 | payment_unknown | 조회 enqueue |
| payment_unknown | 검증된 DONE·계약 유효 | queued | capture+reserve |
| payment_unknown | 미청구 종결 확인 | payment_failed | 원장 없음 |
| confirming/payment_unknown | 취소 요청 | cancelling | 취소 의도 저장, 승인 결과 조회 |
| cancelling | 미청구 확정 | cancelled | 원장 없음 |
| cancelling | 검증된 DONE | refund_pending | capture+refund_hold |
| queued | 사용자/만료/정책 취소 | refund_pending | release+refund_hold·참가 취소 |
| refund_pending | PG 전액 취소 확인 | refunded | refund_settle |
| 모든 미해결 | 24시간 경과/응답 불일치 | manual_review | 기존 예약을 재사용 불가로 유지, 대기 제외 |
| manual_review | 검증된 미청구 종결 | cancelled | 원장 0 조건 확인 |
| manual_review | 검증된 결제 존재 | refund_pending | 필요한 capture/hold만 보충, 대기 자동 복귀 금지 |
| manual_review | 전액 환급 확인 | refunded | 미반영 취소 transaction만 settle |
| cancelled/expired/payment_failed | 늦은 DONE 확인 | refund_pending | 예외 복구 capture+hold, 참가 생성 금지 |

전액 환급은 verified refunded_amount=total_amount 및 reserved=available=refund_pending=0일 때만 성립한다. UI의 표시 상태는 이 서버 상태에서 계산한다. 사용자의 결제 실패 query는 상태 전이가 아니다.

PaymentAttempt는 created/confirming/unknown/confirmed/failed로 관리한다. 환급은 PaymentAttempt.confirmed를 실패로 되돌리지 않고 RefundRequest로 표현한다. RefundRequest는 pending/processing/unknown/succeeded/manual_review다. Enrollment는 queued/cancelled다.

### 9.2 잠금·멱등성

잠금 순서는 광고주 → 준비 건 → cohort → 주문 → attempt/contract → 참가 ID순 → lot → ledger account ID순 → refund/operation이다. 운영 review도 G01 보완 과정에서 동일 상위 자원 순서를 따르고 review를 준비 건보다 먼저 잠그지 않는다. ledger 거래를 쓰는 동안 외부 호출은 금지한다.

사용자 mutation은 Idempotency-Key UUID 필수다. 기존 리소스 변경은 해당 리소스 version의 If-Match도 필요하다. 멱등 응답 조회 후 row lock을 잡고 version을 비교한 뒤 작업을 수행한다. 재전송에는 최초 key/body/If-Match를 유지한다. 다른 payload의 같은 키는 409다. 견적 생성처럼 대상 수정이 없는 POST는 If-Match를 요구하지 않으며 주문 생성은 preparation version을 body에 받는다.

HTTP 멱등 기록은 24시간, 원장·payment key·order number·refund 경제적 unique는 영구 거래 보존 범위다. 24시간 지난 confirm 재전송도 두 번째 결제를 만들 수 없어야 한다.

PG job은 lease token으로 claim하며 60초 lease·10초 HTTP timeout을 사용한다. lease가 만료된 worker 결과는 일반 상태 덮어쓰기 대신 동일 operation의 검증 결과로 다시 대사한다. 공급자에서 실제 발생한 승인을 단순히 stale이라는 이유로 버리지 않는다. 반영은 DB unique로 한 번만, 참가 여부는 최신 취소·정책 상태로 결정한다.

## 10. 데이터 모델과 저장 계약

새 앱은 `billing`과 `seed_enrollment`다. 금액/PG/환급/원장은 billing, 참가 계약/대기는 seed_enrollment에 둔다. 기존 prepared 상태는 유지한다. 모든 신규 주요 모델은 UUID PK와 UTC created_at/updated_at을 사용한다. version은 positive integer=1이다.

| 모델 | 필수 필드·연결 |
| --- | --- |
| EnrollmentQuote | advertiser FK PROTECT, preparation FK PROTECT, batch FK PROTECT, preparation_version, snapshot JSON, hash char64, expires_at, consumed_at nullable |
| EnrollmentContract | advertiser/preparation/batch/quote FK PROTECT, snapshot JSON, hash char64, accepted_by user FK SET_NULL, accepted_at, notice_version varchar64, notice_hash char64, execution_authorized=false |
| ContractAsset | contract FK PROTECT, slot smallint1..3, source_asset FK PROTECT, private_storage_key varchar500 unique, sha256 char64, mime_type, byte_size bigint, width/height int, verified_at |
| Order | advertiser FK PROTECT, preparation FK PROTECT, contract OneToOne PROTECT, mode=test, currency=KRW, total_amount bigint, status varchar32, intake_lock_active bool=true, version, expires_at, queued_at/cancel_requested_at/terminal_at nullable, cancellation_reason varchar64, last_checked_at nullable, last_error_code varchar64 |
| PaymentAttempt | order OneToOne PROTECT, provider=fake/toss, provider_order_id varchar64 unique, payment_key_ciphertext text nullable, payment_key_hash char64 nullable unique, status, version, confirmed_amount bigint=0, refunded_amount bigint=0, provider_status varchar32, provider_mid varchar64, approved_at/last_verified_at nullable |
| Enrollment | order FK PROTECT, contract FK PROTECT, slot int1..3, product/revision FK PROTECT, cohort FK PROTECT, cohort_version, status=queued/cancelled, amount bigint=10000, queued_at, expires_at, cancelled_at nullable, cancel_reason varchar64 |
| FundLot | payment_attempt OneToOne PROTECT, advertiser FK PROTECT, mode, currency, confirmed_amount bigint, refunded_amount bigint=0, frozen bool=false |
| LedgerAccount | advertiser nullable FK PROTECT(pg_clearing만 null), enrollment nullable FK PROTECT(reserved만 필수), mode, currency, kind, balance bigint=0, version |
| LedgerTransaction | business_key varchar160 unique, kind=capture/reserve/release/refund_hold/refund_settle, order FK PROTECT, mode, currency, posted_at |
| LedgerEntry | transaction/account FK PROTECT, lot nullable FK PROTECT(pg_clearing만 null), delta bigint(0 금지), created_at |
| RefundRequest | order OneToOne PROTECT, lot FK PROTECT, requested_amount bigint, settled_amount bigint=0, status, reason varchar64, requested_by nullable user FK SET_NULL, requested_at, completed_at nullable |
| BillingOperation | payment_attempt FK PROTECT, refund nullable FK PROTECT, kind=confirm/cancel/reconcile, sequence int, idempotency_key UUID unique, request_hash char64, intended_amount bigint nullable, state=queued/running/retry/succeeded/manual_review, attempts int, next_run_at, lease_token UUID nullable, lease_expires_at nullable, last_error_code varchar64 |
| ProviderCancel | payment_attempt FK PROTECT, provider, mode, provider_transaction_id varchar200, amount bigint, canceled_at, verified_at, ledger_transaction OneToOne PROTECT |
| BillingWebhookInbox | dedupe_hash char64 unique, provider/mode, event_type varchar64, payment_key_hash/order_id 문자열, body_hash char64, received_at, processed_at nullable, operation FK SET_NULL nullable |
| BillingEvent | order FK PROTECT, type varchar64, actor_kind=user/staff/system, actor nullable user FK SET_NULL, reason_code varchar64, safe_summary JSON, dedupe_key varchar160 unique, occurred_at |

추가 계정 필드는 `AdvertiserAccount.seed_billing_enabled` bool=false와 PG customerKey용 무작위 UUID다. 이메일·전화번호를 customerKey로 사용하지 않는다. 환경 모드는 모든 자금 객체와 외부 요청에 고정한다. 결제 key는 기존 암호화 유틸의 패턴을 재사용하되 billing 전용 목적을 구분하고 조회용 hash를 별도 둔다. secret/key/plaintext는 API·로그에 노출하지 않는다.

주요 제약:

- quote 하나는 contract 하나에서만 소비한다. order 하나의 모든 Enrollment.slot, ContractAsset.slot은 각각 unique다.
- 현재 신청을 잠그는 intake_lock_active=true order는 preparation마다 최대 1개인 조건부 unique다. 신규 주문 생성 전에는 별도로 같은 준비의 모든 미해결 금융 상태를 검사한다. 같은 advertiser의 5개 상한은 advertiser row lock 안에서 계산한다.
- payment_key_hash와 provider_order_id는 환경·공급자 범위를 포함해 유일해야 한다. 같은 공급자 결제를 다른 주문으로 귀속하지 않는다.
- `(provider,mode,provider_transaction_id)`는 ProviderCancel에서 unique다. pg_clearing 대응 entry는 lot가 null이어도 transaction.order를 통해 해당 결제를 추적할 수 있어야 한다. 같은 amount의 서로 다른 실제 취소는 별도 거래로 기록한다.
- LedgerAccount는 `(advertiser,mode,currency,kind,enrollment)`의 논리 키가 유일하도록 null 조건별 unique 제약을 둔다.
- refunded_amount와 RefundRequest.settled_amount는 0 이상·확정 금액 이하, 사용자 account.balance는 0 이상이다. order.total_amount는 10000/20000/30000 중 하나다.
- Order↔계약↔준비↔advertiser 소유자 일치, Enrollment.slot↔계약 item↔reserved 일치를 공통 서비스에서 검사한다.
- snapshot/hash와 금액은 확정 후 일반 수정 금지다. 외부 결과·운영 상태는 이벤트로 추적하면서 지정 필드만 갱신한다.
- 외부 원문 response를 JSONField에 통째로 저장하지 않는다. 필요한 상태·거래 ID·시각·금액·오류 code만 허용 목록으로 저장한다.

인덱스는 Order(advertiser,created_at/id), Order(status,expires_at), Enrollment(status,cohort,cohort_version,queued_at), BillingOperation(state,next_run_at), LedgerEntry(account,created_at), BillingWebhookInbox(processed_at,received_at)다.

## 11. API 명세

### 11.1 공통 규칙

모든 사용자 API는 기존 광고주 세션·필수 동의·CSRF를 사용한다. active 계정만 신규 결제가 가능하다. suspended/withdrawal_pending의 기존 자금 정리는 사용자 신규 요청 대신 시스템 worker로 이어진다. GET은 소유권 범위를 적용하고 타인 ID는 404다.

오류는 `{error:{code,message,fields,request_id}}`로 통일한다. 날짜는 ISO 8601 UTC, 금액은 정수, 비동기 요청은 202, 생성은 201, 재조회/멱등 응답은 원래 성공 상태를 재현한다. 금전 처리 API는 Cache-Control:private,no-store다.

목록은 20개, cursor는 created_at/id를 담은 서명 문자열, 내림차순이다. order version이 바뀌면 ETag도 바뀐다. allowed_actions는 서버에서 계산하며 프론트만 믿고 상태를 변경하지 않는다.

### 11.2 사용자 API 목록

| Method·경로(`/api/` 이하) | 요청 | 응답·핵심 검증 |
| --- | --- | --- |
| GET `billing/config/` | 없음 | mode, provider, enabled, 공개 테스트 key/variantKey/customerKey, 지원수단, notice version. secret 제외 |
| POST `seed-enrollment-quotes/` | `{preparation_id,batch_id}` | 201 `{quote_id,hash,expires_at,preparation_version,snapshot}`. G01~G03 검증 |
| POST `seed-orders/` | `{quote_id,quote_hash,preparation_version,notice_version,confirmations}` | 201 OrderDetail. 같은 quote 재사용은 기존 order 반환, 다른 내용은409 |
| GET `seed-orders/` | status/cursor 선택 | 200 `{items,next_cursor}` |
| GET `seed-orders/{id}/` | 없음 | 200 OrderDetail·ETag |
| POST `seed-orders/{id}/confirm/` | `{payment_key,provider_order_id,amount}` | 202. 금액·키·소유권 검증 후 기존/신규 operation ID 반환 |
| POST `seed-orders/{id}/refresh-payment/` | `{}` | 202 read-only PG 조회 enqueue. order당 30초에1회, 기존 실행 재사용 |
| POST `seed-orders/{id}/cancel/` | `{confirm_whole_order:true,reason:"user_cancelled",note?:string≤300}` | 202 또는 이미 종결이면200. 외부 확인 전 환급 완료 금지 |
| GET `seed-enrollments/` | status/cursor 선택 | 200 본인 참가 item 목록. 주문 참조 포함 |
| GET `billing/balance/` | 없음 | 200 `{mode,currency,available,reserved,refund_pending,total_paid,total_refunded,as_of}` |
| GET `billing/transactions/` | order_id/cursor 선택 | 200 사용자 관련 ledger 거래를 종류별 요약, 다른 소유자의 entry 제외 |
| POST `billing/webhooks/toss/` | 공급자 이벤트 | 인증형 사용자 API가 아닌 inbox 수신,6.4 적용 |

OrderDetail 최소 필드:

```json
{
  "id": "UUID",
  "version": 2,
  "status": "queued",
  "status_label": "테스트 참가 대기",
  "mode": "test",
  "preparation_id": "UUID",
  "contract_id": "UUID",
  "contract_hash": "HASH",
  "currency": "KRW",
  "total_amount": 20000,
  "reserved_amount": 20000,
  "refund_pending_amount": 0,
  "refunded_amount": 0,
  "spent_amount": 0,
  "payment": {"status": "confirmed", "provider_order_id": "seed_test_UUID", "last_checked_at": "2026-09-12T00:00:00Z"},
  "enrollments": [
    {"id": "UUID", "slot": 1, "amount": 10000, "status": "queued", "asset_url": "/api/seed-orders/UUID/assets/1/"},
    {"id": "UUID", "slot": 3, "amount": 10000, "status": "queued", "asset_url": "/api/seed-orders/UUID/assets/3/"}
  ],
  "queued_at": "2026-09-12T00:00:00Z",
  "waiting_expires_at": "2026-09-19T00:00:00Z",
  "allowed_actions": ["cancel", "refresh_payment"]
}
```

상세에는 위 구조에 `contract.snapshot`과 안전한 이벤트 최근 50개, 환급 상태·공개 사유를 추가한다. payment_key·원문 PG 정보는 포함하지 않는다. `/api/seed-orders/{id}/assets/{slot}/` GET은 본인과 별도 운영 권한만 허용하고 계약 사본을 private/no-store로 전달한다. 원본 asset API 권한을 URL 추측으로 우회하지 않는다.

주문 생성 전에는 준비 version, 주문 생성 후 confirm/cancel/refresh에는 Order If-Match를 사용한다. 결제 성공 return 시 최신 order를 먼저 조회해 version을 얻는다. 409 후 자동으로 결제를 다시 승인하지 않고 서버가 저장한 payment attempt/operation을 조회한다.

### 11.3 오류 코드

| HTTP | 코드 | 사용자 행동 |
| --- | --- | --- |
| 400 | INVALID_REQUEST / AMOUNT_MISMATCH / UNSUPPORTED_PAYMENT_METHOD | 입력·결제수단 확인, 금액 불일치는 새 결제 금지 |
| 401/403 | AUTH_REQUIRED / BILLING_DISABLED / ACCOUNT_NOT_ACTIVE | 로그인·이용 조건 확인 |
| 404 | NOT_FOUND | 존재하지 않음 화면 |
| 409 | VERSION_CONFLICT / QUOTE_EXPIRED / QUOTE_STALE / NOTICE_STALE | 새 견적·동의 재확인 |
| 409 | ACTIVE_ENROLLMENT / PAYMENT_KEY_CONFLICT / IDEMPOTENCY_CONFLICT | 기존 주문 상태 확인 |
| 409 | ASSET_INVALID / COHORT_VERSION_CHANGED / PREPARATION_NOT_READY | Phase 1 복구·재검토 |
| 428 | PRECONDITION_REQUIRED | 페이지 재조회 |
| 429 | RATE_LIMITED | Retry-After 후 재조회 |
| 503 | PAYMENT_PROVIDER_UNAVAILABLE | 주문 유지·나중에 상태 확인 |

네트워크 timeout은 서버 operation 상태로 설명하며 브라우저가 받은 503만으로 결제 실패로 종결하지 않는다. 수신한 PG 오류 원문은 허용한 code에만 매핑하고 사용자에게 원문 trace를 노출하지 않는다.

## 12. 운영 도구·복구·자료 정리

### 12.1 Django Admin

새 `billing_operator` 그룹은 주문·참가·원장·환급·대사 상태 조회, `상태 재조회`, `전체 취소`, `확인된 잔여액 환급`을 사용할 수 있다. `seed_manager`만으로 금전 조작 권한을 주지 않는다. 직원의 자기 주문 취소는 일반 사용자 API를 사용하고 임의 원장 수정은 제공하지 않는다.

운영 화면은 다음 네 가지다.

- 주문/결제 목록: mode, 공개 주문번호, 상태, 금액, 마지막 PG 확인 시각, 미해결 경과, 오류 code.
- 경쟁군별 참가 대기: 그룹 키, 결제 확정 제품 수·참가 수·예약 합계·가장 오래된 대기 시각. Phase 1 준비 수량은 별도 열에 표시한다.
- 환급/확인 필요 대기함: 예정액·확인된 환급액·원장 잔액·마지막 operation·재시도 시각·불일치 이유.
- 원장 상세: 수정 불가 거래와 entry, 원본 PG 주문/취소 거래 연결. 마스킹된 식별자만 기본 표시한다.

모든 운영 조작은 POST·CSRF·If-Match와 사유 10~500자, BillingEvent가 필요하다. `결제 완료로 강제 변경`, `잔액 더하기`, `환급 완료 수동 체크`는 없다. 조회한 PG 상태와 원장의 대응을 전용 서비스로 반영한다. 재조회가 기존 결과와 다르면 최신 근거를 보여주고 조작을 다시 확인받는다.

### 12.2 worker와 명령

기존 DB worker 패턴으로 `billing-worker`를 Docker Compose에 추가하고 `process_billing_jobs --loop`를 실행한다. 공급자 호출과 원장 반영을 동일 메서드 안의 장기 DB transaction으로 묶지 않는다. job 생성은 업무 상태 변경과 같은 commit에서 이루어지는 outbox 역할을 한다.

명령을 제공한다.

- `billing_health`: 오래된 operation, worker heartbeat, 24시간 미해결, lot/계정 합계 위반 개수 출력. 오류면 exit1.
- `reconcile_billing --order <uuid>`: 해당 주문의 PG 조회와 멱등 원장 반영. 기본 read-only 결과 출력, 실제 반영은 `--apply`로 구분한다. 모두 test mode만 허용한다.
- `expire_seed_enrollments`: 미결제 내부 만료와 7일 대기 만료를 공통 서비스로 처리한다.
- `seed_billing_demo`: DEBUG에서만 주요 상태의 fake 주문·원장·참가 생성, 실존 개인정보/키 없음.

신규 just recipe는 `billing-health`, `seed-billing`, `test-billing`이다. test-billing은 `billing`·`seed_enrollment`·연결 회귀 테스트를 격리 PostgreSQL에서 실행한다. CI와 just check에는 fake provider만 사용한다.

### 12.3 보관과 탈퇴

미완료 주문·원장 예약·환급 job이 있는 계약 사본은 Phase 1의 30일 보관 purge에서 제외한다. 준비 원본이 나중 변경되더라도 결제 당시 사본과 금액은 유지한다. 탈퇴 사용자에게는 접근을 막고 worker에는 최소 주문·PG 식별자만 남겨 정리를 마친다.

이번 test 데이터 정책은 주문 종결 후 90일 보관이다. 미해결 주문/환급은 완료 전까지 purge하지 않는다. 종결·전액 환급 또는 미청구가 확인되고 lot의 available/reserved/refund_pending이 모두0인 주문만 정리할 수 있다. 90일 후 계약 사본·PG 식별자·메모·로그의 개인 식별 정보를 제거한다. 원장에는 개인 입력 없이 내부 익명 ID·금액·시각·거래 관계만 보존한다. 암호화 key를 제거하기 전 대사 종료 조건을 확인한다.

일반 API/관리 화면에서는 원장 수정·삭제를 계속 금지한다. 실제 결제 개시 시 필요한 법정 거래 보존, 환급 약관, 세금 문서는 이 테스트 보존 규칙을 그대로 적용하지 않고 별도로 확정한다. 이번 문서의 테스트 정책을 실제 금융·법률 정책 확정으로 해석하지 않는다.

## 13. 구현 순서와 검증 기준

### 13.1 구현 순서

1. **준비 계약 신뢰성 보완**: G01~G03, 파일 실제 검증, 동일 잠금 순서, cohort 재검토와 공통 유효성 함수.
2. **원장과 참가 모델**: 균형·비음수·중복 방지, contract/quote/order/lot/enrollment, fake provider로 정상 예약·전액 환급 완주.
3. **PG 테스트 어댑터**: 주문서형 SDK, 승인·조회·취소·inbox, unknown/retry/외부 취소 복구.
4. **사용자 화면**: 참가 동의·주문서·결과 확인·대기 상세·광고비 내역·취소.
5. **운영·수명 주기**: Admin·worker·대사·7일 만료·보관/탈퇴 연동·실결제 금지 검사.
6. **통합 검증**: 아래 수용 시나리오, just check, Compose worker 구성이 바뀌므로 scripts/test-production.

G01~G03을 보완하기 전에 PG 연동 화면만 먼저 켜지 않는다. 실결제 활성화 코드는 이 작업에 포함하지 않는다.

### 13.2 필수 수용 시나리오

| ID | 시나리오 | 통과 조건 |
| --- | --- | --- |
| B01 | G01 동일 If-Match로 동시 수정 | 200 하나·409 하나, 기존 준비 흐름 회귀 없음 |
| B02 | 파일 누락·hash 불일치로 준비 승인/견적 생성 | ASSET_INVALID, 승인/주문/PG 호출 없음 |
| B03 | prepared지만 cohort 구버전·비활성 | 새 주문 거절, 준비와 참가 집계에서 유효성 정확히 구분 |
| B04 | 2소재 준비 완료→동의→테스트 결제 | 계약2item·참가2개·원장20,000예약·Meta쓰기0 |
| B05 | 같은 quote 주문 생성·같은 confirm 반복 | 주문/attempt/capture/reserve 각각1회 |
| B06 | 브라우저 amount·orderId·paymentKey 변조 | 서버 거절, 다른 사용자 주문/원장 변화 없음 |
| B07 | PG 성공 후 브라우저 종료·DB commit 실패 | 서버 재조회로 예약 정확히1회 복구 |
| B08 | 승인 timeout→나중 DONE | 재결제 유도 없이 unknown→queued, 중복 청구 없음 |
| B09 | 승인 timeout 중 사용자 취소→나중 DONE | queued를 만들지 않고 capture→환급 |
| B10 | 주문 취소 후 늦은 DONE | 종결 주문을 예외 환급으로 복구, 돈 유실 없음 |
| B11 | 2소재 주문 전체 취소 | 예약0·refund_pending20,000, PG 확인 후 refunded20,000 |
| B12 | 환급 timeout·동일 job 재시작·응답 유실 | 중복 취소/원장 없이 조회 복구 |
| B13 | PG 관리자에서 전액/부분 취소 | 대기 제거·확인액만 반영, 부분은 잔여 잠금·운영 복구 |
| B14 | 같은 취소 웹훅 반복·순서 역전·가짜 DONE | 조회 기반으로 한 번 반영, 가짜 body만으로 결제 생성 없음 |
| B15 | PG 없는 주문 ID 웹훅·거대 body | 안전하게 무시/크기 제한, 무제한 작업 생성 없음 |
| B16 | 여러 주문이 같은 계정에 동시 예약/취소 | 사용자/lot 불변식·트랜잭션 합계0 유지 |
| B17 | SQL로 불균형 거래·음수 잔액·확정 entry 수정 | DB 제약/트리거 거절, 부분 commit 없음 |
| B18 | 7일 대기 만료와 사용자 취소 동시 실행 | 환급1개, 모든 참가 취소 |
| B19 | 결제 도중 cohort 변경·계정 정지 | 신규 승인 차단, 이미 결제됐으면 전액 환급 |
| B20 | queued 상태에서 준비 보관/승인 철회 | ACTIVE_ENROLLMENT, 주문 취소 경로 안내 |
| B21 | 환급 중 탈퇴·30일 준비 purge | 접근 차단, 금융 worker·필요한 사본 유지, 환급 완료 가능 |
| B22 | global disabled 또는 계정 비활성 | 신규 주문 차단, 기존 조회·정리·환급 유지 |
| B23 | live 키/모드·fake의 운영 실행 | system check/서버에서 거절, 실제 결제 호출0 |
| B24 | 다른 사용자 주문/원장/계약 이미지 접근 | 동일404, 민감정보·paymentKey 노출 없음 |
| B25 | 모바일 앱 전환·세션 만료·새로고침 | 같은 주문 조회로 복구, 로그인 URL에 paymentKey 없음 |
| B26 | 375/768/1440px·키보드·오류 상태 | 결제 동의·금액·취소 확인·이미지 확대 가능 |
| B27 | 기존 Phase 1·레거시 Meta·계정 회귀 | 기존 동작 유지, test 계약으로 Meta publish 불가 |
| B28 | 24시간 미해결·15일 지난 멱등 작업 | manual_review, 새 키로 자동금전요청 없음 |

### 13.3 검증 계층과 완료 조건

- 단위 테스트: 금액·스냅샷·상태 전이·원장 분개·어댑터 응답 정규화.
- PostgreSQL TransactionTestCase: 동시 confirm/cancel/webhook·잠금·DB 불변식·rollback 후 복구. SQLite 대체 금지.
- fake provider 계약 테스트: DONE/ABORTED/EXPIRED/timeout/5xx/외부 전액·부분 취소/중복 응답을 결정적으로 재현한다. 실제 secret 없이 just check 통과가 가능해야 한다.
- 브라우저: B04·B11·B25·B26을 실제 화면에서 확인하고, 주요 동작은 재현 가능한 브라우저 테스트로 남긴다. 결제 완료 문구만 확인하지 말고 DB 원장·참가 수와 대조한다.
- 실제 토스 테스트 상점: 자기 상점의 테스트 키가 제공된 환경에서 성공·취소·웹훅을 각1회 확인한다. 문서 공용 테스트 키만으로 운영 웹훅 확인을 완료했다고 주장하지 않는다. 키가 없으면 fake 검증과 미확인 공급자 항목을 분리 기록하며 PG 연동 완료로 판정하지 않는다.
- 실행 기준: 최초 just setup, 일반 just up, 대상 test-billing, 전체 just check, scripts/test-production. scripts/production 또는 유료 API 호출은 이번 기획·검증에 필요 없다.

Phase 2 완료는 B01~B28과 위 검증을 통과하고, 준비 완료에서 테스트 결제·소재별 예약·전체 취소·원결제 테스트 환급까지 사용자와 운영자가 끝까지 재현할 수 있는 상태다. 테스트 상점·공개 테스트 웹훅 URL 같은 외부 준비가 부족하면 해당 통합 검증은 미완료로 남기되 독립적인 로컬 구현을 중단할 이유로 삼지 않는다.

## 14. 다음 단계로 넘길 계약

Phase 3은 포투런 소유 Meta 계정·공용 Page·공동 캠페인 편성, 소재별 중지와 실제 집행액 동기화, 잔액 초과 보호, 추적·정산을 구현한다. 그때 다음 사항을 별도 명세하고 충족한 뒤에만 실결제를 논의한다.

- test 계약/원장/참가를 live로 바꾸지 않고 새 live 계약과 결제를 받는다.
- 참가 reserved에서 실제 집행액을 차감하는 spend 분개와 공급자 재보고·초과분 플랫폼 부담 규칙을 추가한다.
- 여러 결제 lot의 미집행 잔액, 부분 취소·환급·재도전 재사용 규칙을 추가한다.
- 대기 단위에서 campaign에 원자적으로 편성하고 취소와 집행 시작이 경쟁할 때의 우선순위를 정한다.
- 실제 공개 범위·집행 승인·환급 약관·사업자/PG 운영 조건·거래 보존을 확정한다.

이번 단계의 결과물은 준비 승인에서 이어지는 테스트 참가 계약, 확인된 결제와 원결제 귀속, 소재별 예약액, 취소·환급 상태, PG 대사 기반 복구 절차다. 캠페인 ID나 실제 집행 승인은 포함하지 않는다.

## 15. 참고 자료와 적용 범위

외부 API는 2026-09-12에 공식 자료를 확인했다. 문서의 서비스 금액·7일 대기·주문 전체 취소·테스트 전용 공개 정책은 포투런의 이번 개발 결정이며 공급자 기본 정책이 아니다.

- [토스페이먼츠 주문서형 연동](https://docs.tosspayments.com/guides/v2/payment-widget/integration): SDK와 서버 승인 연결.
- [코어 API](https://docs.tosspayments.com/reference): Payment·취소 거래·서버 조회.
- [인증·멱등 헤더](https://docs.tosspayments.com/reference/using-api/authorization): 인증과 공급자 중복 요청 처리.
- [웹훅 연결](https://docs.tosspayments.com/guides/v2/webhook): 비동기 이벤트 수신.

구현 시 선택한 SDK 패치 버전과 테스트 상점 API 버전을 lockfile/어댑터 fixture에 기록한다. 공급자 UI에서 카드만 허용되도록 설정하고, 설정이 바뀌어 다른 수단이 들어오면 서버 조회 단계에서 승인하지 않는다. 이미 승인된 미지원 수단이면 참가 예약 없이 확인 가능한 원결제 취소 경로로 정리하고 manual_review로 기록한다.
