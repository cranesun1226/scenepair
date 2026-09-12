# 단일 AI 광고 준비 흐름과 예외 중심 검토 전환 기획

- 작성일: 2026-09-12
- 상태: 구현 기획안. 이 문서는 기능 구현·데이터 이관·운영 적용의 완료를 뜻하지 않는다.
- 확인 기준: `origin/main` 및 로컬 `main`의 `4a1c848`. 소스와 설정 정의를 확인했으며 운영 DB의 데이터 분포·실제 AI 품질은 측정하지 않았다.
- 대상: 제품·디자인·프런트엔드·백엔드·DB·QA·운영 담당자
- 결과물 범위: 기존 제품 등록과 AI 초안 생성의 신규 진입을 Seed 준비 도메인으로 통합하고, 정상 건은 자동으로 제작·준비 완료까지 연결한다. 이관, 기존 링크, 참가·결제 호환도 같은 배포 범위에 포함한다.
- 우선순위: 본 문서는 [Phase 1](./phase-1-seed-preparation.md)의 필수 제품/소재 운영 승인과 [서비스 컨셉](../service-concept.md)의 경쟁군 필수 운영 확정을 이 범위에서 대체한다. [Phase 2](./phase-2-seed-enrollment-billing.md)의 준비 검증·계약 참조는 본 문서의 버전 호환 규칙으로 변경한다. 광고비·환급·집행 권한 정책은 기존 기준을 유지한다.

## 1. 결정 요약과 성공 경험

사용자에게는 하나의 제품과 하나의 작업 공간만 보여준다. 신규 제품, 과거 접수 제품, 과거 AI 초안 모두 `내 광고`의 같은 목록에서 시작하거나 이어간다. 사용자는 Seed/legacy, 기능 플래그, 분석 run, review를 선택하지 않는다.

정상 흐름은 다음과 같다.

```text
제품 URL·제공자·자료 권리 확인
 → AI로 광고 만들기
 → 제품 분석 → 자동 적합성 확인 → 소재 3개 제작·검사
 → 사용자가 제품 요약과 소재 1~3개를 확인·수정·선택
 → 내용·권리·준비 범위 확인
 → 광고 준비 완료
 → 별도 참가 조건 확인 및 테스트 결제(사용 가능한 경우)
```

별도 제품 승인 버튼과 정상 건의 두 운영 대기를 없앤다. AI 분석 결과를 먼저 전부 승인시키는 새 중간 단계도 만들지 않는다. 분석 요약은 제작 중 읽을 수 있고 최종 확인 때 다시 보여준다. 사용자가 제품 사실을 바꾸면 해당 버전의 제작을 취소하고 새 입력으로 이어간다.

예외는 원인에 따라 세 가지로 분리한다.

1. **사용자 보완**: 제품명·제공자·핵심 기능·권리 확인 누락, 직접 고칠 수 있는 URL 오류. 필요한 항목만 묻는다.
2. **시스템 복구**: AI/네트워크/파일 검사 장애. 같은 준비 건에서 제한된 재시도와 복구를 제공한다.
3. **운영 판단**: 상충하는 근거, 권리 분쟁 가능성, 지원 범주 판단, 경쟁군 불명확, 실제 고위험 표현. 구체적 근거가 있는 건만 검토함에 보낸다.

정보 부족이나 일시 장애를 모두 운영 검토로 보내지 않는다. 운영자도 파일 누락·소유권 불일치·위험 URL 같은 기술적 차단을 승인으로 우회할 수 없다. 내부 적합성 검사는 외부 플랫폼의 광고 승인이나 법적 적합성을 보장하는 판정이 아니다. 아래 위험 분류는 서비스 내부 운영 기준이며 외부 정책에 대한 법적 해석을 새로 정의하지 않는다.

### 1.1 완료 정의

- 정상 신규 사용자에게 입력 제출 후 최종 소재 확인까지 추가 클릭이나 운영 승인이 필요 없다.
- 자동 통과 건에 `pending` 운영 review를 생성하지 않는다.
- 내용·권리를 사용자가 승인하고 모든 준비 조건이 유효하면 같은 승인 트랜잭션에서 `prepared`가 된다.
- 기능 가용성 차이는 같은 화면의 안내와 실행 가능 여부로 표현한다. 기존 접수 화면으로 돌리지 않는다.
- 이전 제품·프로젝트 링크와 모든 생성 이력에 접근할 수 있고 제품 정보를 다시 입력할 필요가 없다.
- 과거 동의, 과거 Meta 등록, 기존 주문·계약·원장을 새 승인으로 바꾸지 않는다.

### 1.2 범위 밖

실제 Meta 집행, 실제 PG 결제 활성화, 신규 유료 자원, 새로운 광고 단계·가격 정책, 제품 성과 대시보드 재설계는 제외한다. 자율 채팅 에이전트와 무제한 이미지 재생성도 만들지 않는다. 기존 디자인 토큰·공통 컴포넌트·로그인 퍼널을 재사용한다.

## 2. 현재 구현과 반드시 같이 바꿀 지점

| 확인한 코드 | 현재 동작 | 변경 이유·방향 |
| --- | --- | --- |
| `ptr_nextjs/src/app/advertiser/products/new/product-form.tsx` | 계정별 Seed 플래그에 따라 리다이렉트하거나 `submissions/` 접수와 AI 초안 별도 링크 제공 | 신규 진입을 단일 등록 화면으로 고정 |
| `ptr_nextjs/src/app/advertiser/dashboard.tsx` | Seed 목록과 기존 제품 목록을 분리 | 서버의 통합 목록을 사용하고 기존 이력은 제품 내부에 배치 |
| `ptr_django/growth/views.py` | Seed 계정에 기존 제출을 `USE_SEED_WORKFLOW`로 차단 | 모든 신규 쓰기에 단일 경로 적용, 옛 클라이언트 오류의 이동 정보 유지 |
| `creative_agent/services/projects.py` | legacy 프로젝트 생성은 기본 `INITIAL` run을 시작 | 신규 legacy 프로젝트 생성 중단, Seed 작업 공간만 생성 |
| `creative_agent/services/pipeline.py:analyze` | `ANALYZE_ONLY` 성공 시 항상 제품 review 생성 | 적합성 판정 결과에 따라 자동 생성·보완·예외 검토 분기 |
| `seed_preparation/services.py:start_generation`, `regenerate_draft` | 승인 제품 review와 경쟁군에 의존 | 판정 및 확정 경쟁군 snapshot을 사용 |
| 같은 파일의 `approve_revisions`, `decide_review` | 사용자 승인 후 항상 최종 review 생성 | 선택 소재의 유효한 검사 결과로 즉시 완료 또는 예외 review 생성 |
| `seed_preparation/validity.py:validate_prepared` | 승인된 제품 review와 최종 review가 모두 있어야 유효 | v1 검증 보존 + v2 판정 기반 검증 추가 |
| `seed_enrollment/services/contracts.py` | quote에 두 review ID를 고정하고 최종 review를 `.get()` | 자동 건에서 NULL 참조 오류가 나지 않도록 계약 schema v2 도입 |
| `billing/services/locking.py`, `operations.py`, `scheduling.py` | 제품 review에서 경쟁군 접근 및 준비 상태 재검증 | 버전별 공통 준비 근거 인터페이스 사용 |
| `creative_agent/services/pipeline.py:_ensure_current` | Seed 전역/계정 플래그를 worker에서도 검사 | 통합 기능 가용성 기준을 API와 worker에서 공유 |
| `seed_preparation/services.py:edit_draft` | 문구 수정 revision에 이전 `validation` 복사 | 사용자 수정도 새 hash로 검사. 이전 통과 판정 상속 금지 |
| `CreativeProject.product`, `CreativeApproval` | 제품 하나에 프로젝트 여러 개 가능, revision당 활성 승인 하나 | 이관 시 대표 작업 공간과 전체 이력 연결 분리, 기존 승인 scope 보존 |

현재 main에는 `billing`과 `seed_enrollment`가 이미 있다. Phase 2를 미구현으로 간주해 준비 서비스만 변경하면 안 된다. 또한 현재 `If-Match`는 준비 row lock 안에서 검사하며, 승인 시 `verify_asset()`이 실제 파일을 읽는다. 과거 계획의 해당 결함 설명을 현재 미수정 결함으로 재사용하지 말고 이 검증을 유지·확장한다.

## 3. UX 정보 구조와 퍼널

### 3.1 주소와 메뉴

새 공개 경로를 추가하기보다 현재 Seed 경로를 정식 작업 공간으로 사용한다. 사용자 화면의 명칭은 `광고 만들기`, `내 광고`, `광고 준비 완료`로 통일하고 단계 설명에 필요한 경우만 Seed를 쓴다.

| 경로 | 목표 동작 |
| --- | --- |
| `/advertiser` | 모든 제품의 통합 목록. 주 CTA `광고 만들기` |
| `/advertiser/seed/new` | 유일한 신규 입력 화면 |
| `/advertiser/seed/[preparationId]` | 진행·확인·보완·이력을 포함한 유일한 편집 공간 |
| `/advertiser/seed` | 필터를 유지해 `/advertiser`로 replace |
| `/advertiser/products/new`, `/advertiser/creatives/new` | URL/기존 제품 ID 입력만 안전하게 전달해 단일 등록으로 replace. 자동 제출 금지 |
| `/advertiser/products/[id]` | 소유권 확인 후 연결된 준비 공간으로 이동. 실행 성과·옛 접수 이력은 준비 공간의 링크로 계속 제공 |
| `/advertiser/creatives/[projectId]` | 이관 매핑을 조회해 해당 제품의 준비 공간 내 `이전 제작 이력` 또는 해당 revision으로 이동 |
| 기존 registration 경로 | 기존 외부 등록 snapshot·결과를 읽기 전용으로 유지. 새 등록 CTA 제거 |
| checkout·order·payment-return·성과 경로 | 기존 주소 유지. 준비 공간과 연결만 수정 |

서버 로그인 `return_to` 허용 목록도 함께 검증한다. 미인증 사용자의 URL draft는 기존 `porturun:submission-draft:v1` 24시간 만료 정책을 활용하고, 계정별 복원 여부를 확인한다. 로그아웃·계정 전환 시 이전 계정의 draft를 자동 제출하지 않는다. 파일 바이트·권리 동의는 로그인 전 draft로 복원하지 않으며 파일 재선택을 명시한다. URL을 분석 로그·이벤트 속성에 넣지 않는다.

### 3.2 첫 화면과 등록

첫 화면의 모든 주 CTA와 기존 `AI 광고 초안 만들기` CTA를 `광고 만들기`로 통일한다. 랜딩 URL 입력 후 로그인/가입을 거쳐 같은 URL이 채워진 등록 화면에 도착한다.

- 제목: `어떤 제품을 알릴까요?`
- 안내: `제품을 알려주시면 AI가 광고 문구와 이미지를 만들어요. 마지막에 직접 확인하고 선택할 수 있어요.`
- 기본 노출: 공개 HTTPS URL, 제공자/브랜드명, 자료 사용 권리 체크박스.
- 제공자명은 계정 표시명으로 자동 확정하지 않는다. 기존 제품에 확인된 값이 있으면 미리 채우되 수정 가능하게 한다.
- 접힌 선택 영역: 제품명·설명·목표 고객·혜택·가격·제작 방향 및 참고 이미지. 가격은 필수가 아니다.
- 기존 파일 한도 유지: 3개, 각 10 MiB, 합계 30 MiB, JPEG/PNG/WebP. 크기·실제 포맷은 서버에서도 검사한다.
- 주 CTA: `AI로 광고 만들기`. 보조 CTA: `나중에 이어하기`.
- 주 CTA 설명: `제품 분석 후 광고 초안 제작까지 이어져요. 광고 집행이나 결제는 시작되지 않아요.`
- AI 사용 불가 시 등록/저장은 가능하다. 주 CTA를 `제품 저장`으로 바꾸고 `지금은 AI 제작을 사용할 수 없어요. 저장 후 다시 이어갈 수 있어요.`를 표시한다. 나중에 복구돼도 이 저장 건을 임의로 유료 실행하지 않는다.
- 업로드가 있으면 준비 생성 → 업로드 완료 → 시작 순서다. 부분 실패 시 같은 ID에서 실패 파일만 재시도하며 업로드 완료 전 분석을 시작하지 않는다.
- 등록 성공 응답을 받은 즉시 서버 ID를 복구 기준으로 저장한다. 업로드·시작 실패 때문에 다시 POST create하지 않는다.

### 3.3 분석·제작 진행 화면

상단에 `제품 등록 — AI 제작 — 확인·완료`의 3단계를 고정한다. 제품 등록은 완료 상태, AI 제작 내부에서 `페이지 확인`, `제품 이해`, `문구와 이미지 제작`, `완성도 확인`을 실제 job 단계로 표시한다.

- 숫자 퍼센트와 근거 없는 완료 예상 시간은 표시하지 않는다. 실제 시작 시간·완료 단계·재시도 여부를 제공한다.
- 분석이 끝나면 `AI가 이해한 제품` 요약 카드를 공개한다. 제품명, 제공자, 한 줄 설명, 목표 고객, 핵심 혜택, 경쟁군 이름과 선정 이유를 표시한다. 생성은 자동으로 계속한다.
- 사실·사용자 제공 정보·AI 제안을 구분한다. 추론한 고객 가설에는 `AI 제안` 표시, 광고 문구에 쓸 사실에는 출처 확인 동작을 제공한다.
- `제품 정보 수정`은 진행 중 작업 중단과 기존 결과 무효화를 확인하는 대화상자 후 입력 편집으로 이동한다. 내용 확인만으로 작업을 중단하지 않는다.
- 페이지를 닫아도 작업은 계속되며 재진입 시 서버 상태에서 복구한다. 별도 알림 채널·메일 발송은 이번 범위에 넣지 않는다.
- 화면이 보일 때 3초 polling, 1분 이상 같은 단계면 10초, 숨김 탭에서는 중지한다. 다시 보이면 즉시 조회한다. 응답 버전이 현재보다 낮으면 버린다.
- 한 소재가 먼저 완료되면 미리보기는 보여주되 전체 run 종료 전 최종 승인·편집은 비활성화한다. `지금까지 결과로 진행`은 run 취소 확인 후 완료 소재를 보존하고 잔여 job을 취소한다.

### 3.4 제품·소재 확인 화면

정상적으로 초안 3개가 준비되면 같은 주소의 주 패널이 전환된다. 운영 검토 제출 화면이나 별도 제품 승인 화면을 거치지 않는다.

데스크톱은 제품 요약을 위에, 소재 3개를 같은 폭 카드로, 선택 결과를 하단에 둔다. 모바일은 세로 카드와 하단 고정 CTA를 사용한다. 카드는 `소재 1`과 한 줄 콘셉트, 이미지, 제목·본문·CTA, 검사 상태, 선택 체크박스, `문구 수정`, `AI로 다듬기`로 구성한다. 선택 상태를 색상만으로 표시하지 않는다.

- 기본 선택은 0개다. 1~3개를 사용자가 직접 고른다. AI가 임의로 승인하거나 클릭율 근거 없이 `성과가 가장 좋은 광고`라고 추천하지 않는다.
- 이미지 클릭으로 1440×1800 원본을 확대하고 실제 이미지 안의 문구와 광고 본문 모두 확인할 수 있게 한다.
- `문구 수정`은 기존 글자 수 제한을 유지한다. 이미지 안 글자를 바꾸면 렌더를 다시 실행하고 기존 완성 파일을 그대로 승인하지 않는다.
- `AI로 다듬기`는 문구/이미지/전체 방향 중 하나를 고르고 요청을 입력한다. 대화형 무한 대화 대신 대상 소재·범위·기존 내용 대비 변경을 보여준다.
- 이전 revision은 이력에 남는다. 이전 버전 복원도 내용을 복사한 새 revision으로 처리하고 다시 검사한다.
- 부분 성공은 `3개 중 2개 준비됐어요`로 표시하고 완료한 1~2개 승인 또는 실패 슬롯만 재생성할 수 있다. 실패 슬롯 때문에 성공 소재를 다시 만들지 않는다.
- 고위험 후보는 경고·문제 표현·해결 방법을 표시한다. 해당 소재를 선택하지 않으면 정상 소재만으로 완료 가능하다. 제품 전체 위험은 선택 해제로 회피할 수 없다.

주 CTA는 `선택한 N개로 준비 완료`다. 최종 대화상자에 제품명·제공자·목적지 도메인·선택 이미지/문구 요약, 향후 공개 범위, 광고 집행·결제는 별도라는 안내를 표시한다. 체크 항목은 기존 `facts`, `rights`, `future_visibility_notice`, `preparation_only` 네 가지를 유지하고 모두 기본 해제한다. 고지 버전은 `seed-preparation-2026-09.v2`, 본문 hash·시각·사용자를 서버에 저장한다.

확인 버튼은 정상 건에서 `확인하고 준비 완료`, 선택 소재에 운영 판단이 필요하면 `확인하고 검토 요청`으로 바뀐다. 두 경우 모두 사용자가 실제 최종 내용을 확인한 batch를 고정한다. 검토 중 운영자가 문구를 직접 바꾸어 완료할 수 없다.

### 3.5 보완·검토·완료와 목록

| 상황 | 화면·주 행동 |
| --- | --- |
| 필수 정보 부족 | `이 정보만 알려주시면 이어서 만들 수 있어요` + 누락 필드·질문·이유, `보완하고 계속 만들기` |
| URL 접속 불가 | URL 수정과 설명 입력 안내. 안전한 공개 목적지 확인 전 제작 시작 금지. 설명만으로 접속 실패를 덮지 않음 |
| 작업 실패 | 완료 결과 보존, 공개 오류 이유, `다시 시도`; 제한이면 재시도 가능 시각 |
| 제품 예외 검토 | `제품 정보를 확인하고 있어요`, 사유·요청시각·내가 할 일 표시. 사용자가 고칠 수 있을 때만 `정보 수정` 제공 |
| 소재 예외 검토 | 선택 소재와 검토 이유 표시. `선택 변경`은 현재 승인을 철회한 뒤 복귀 |
| 운영 보완 요청 | 문제 필드/소재로 바로 이동. 기존 내용을 보존하고 이유를 해당 입력 옆에 표시 |
| 준비 완료 | 선택 소재 N개, 확정 경쟁군, 완료 시각. 테스트 참가 가능 시 `참가 조건 확인`; 불가 시 `내 광고로`와 준비 완료 안내 |
| 진행 중 주문 | 주문 상태와 `참가 내역 보기`를 우선 제공. 준비 수정은 현재 `ACTIVE_ENROLLMENT` 규칙 적용 |
| 지원 불가 확정 | 공개 사유와 재검토 요청 경로. 복제·새 URL로 동일 차단을 회피하지 못함 |

목록은 제품별 카드 한 개가 원칙이다. 주 상태, 제품명·도메인, 썸네일, 다음 행동 한 개, 최근 변경 시각을 보여준다. 준비·참가 상태를 혼합해 `광고 중`으로 오표시하지 않는다. 진행 중 주문이 있으면 그 주문이 주 행동이며, 여러 종료 주문은 상세 이력에 둔다. 필터는 `전체 / 내가 할 일 / AI 제작 중 / 검토 중 / 준비 완료 / 보관`이고 API가 같은 기준으로 집계한다.

접힌 `기존 제품` 전용 목록은 제거한다. 이관 대기·실패도 같은 카드에 `이전 내용을 연결하고 있어요` 또는 `이전 기록 보기`로 표시한다. 빈 상태의 예시와 CTA는 기능 플래그에 관계없이 동일하다.

## 4. 자동 판정: 근거와 예외 기준

### 4.1 판정 순서와 산출물

기존 `AnalysisV2`를 확장한 `AnalysisV3`와 서버 판정 서비스를 도입한다. 모델은 근거 후보를 추출하고 서버가 결정한다. 모델의 `ready=true`, confidence, 사용자 권리 체크 하나만으로 통과시키지 않는다.

서버 검사 순서는 소유권·안전 URL → 자료 권리 → 제품 정보 충분성 → 주장 근거·상충 → 서비스 지원 범주 → 경쟁군 → 생성물 내용·파일이다. 모두 통과해야 `pass`다. 단일 결과를 위한 우선순위는 `block > review_required > input_required > retryable_failure > pass`로 하되 시스템 장애가 있으면 나머지를 통과로 추정하지 않는다. 모든 원인 코드는 보존하고 화면에는 해결 가능한 주요 이유부터 노출한다.

| 범주 / reason_code | 판정과 처리 |
| --- | --- |
| `UNSAFE_URL`, 소유권 불일치 | 입력/API 즉시 차단. SSRF/DNS/리다이렉트/서브리소스 검증 유지. 운영 승인 불가 |
| `LANDING_UNREACHABLE` | 일시 오류는 총 3회 이내 재시도. 계속 실패하면 URL 보완. `운영 확인 요청`은 사용자 요청으로만 1건 생성; 접근 가능 증거 없이는 통과 불가 |
| `CONTENT_INSUFFICIENT`, `RIGHTS_REQUIRED` | `input_required`. 제품명·제공자·설명·목표 고객·근거 있는 기능/혜택 1개 이상, 자료 권리가 필수. 가격·로고·참고 이미지는 선택 |
| `CLAIM_CONFLICT`, `RIGHTS_RISK` | 관련 source/claim/asset ID와 근거를 보존하고 `review_required` |
| `UNSUPPORTED_CATEGORY_SUSPECTED` | 기존 서비스 컨셉의 지원 제외 범주가 의심되면 운영 판단. 모델 출력만으로 영구 거절 금지 |
| `UNSUPPORTED_CATEGORY_CONFIRMED` | 운영 근거로 `block`, 준비 상태는 `rejected`. 원본 기록과 공개 이유 보존 |
| `COHORT_UNRESOLVED` | 후보 없음·다중 후보·비교 맥락 불명확이면 제품 예외 검토. 임의 경쟁군 생성 금지 |
| `UNSUPPORTED_CLAIM` | 생성 전 근거 없는 가격·할인·후기·성과 보장·효능 주장 제외. 완성 소재에 남으면 해당 revision `review_required`; 일반 사용자가 작성한 문구도 동일 검사 |
| `ASSET_INVALID`, `DESTINATION_MISMATCH` | 사용/승인 불가. 파일 복구·재렌더/입력 수정으로 해결. 사람의 체크로 우회 불가 |
| `VALIDATION_UNAVAILABLE` | 일시 장애는 복구 대기. 재시도 소진 후 시스템 장애함으로 전달, 미검사 상태를 승인으로 바꾸지 않음 |
| `BUDGET_LIMIT`, `AI_UNAVAILABLE` | 작업 일시 중지. 검토 대상이 아니며 데이터 저장·열람 유지 |

`AnalysisV3`는 기존 사실 구조를 보존하면서 `provider_name`의 출처, 지원 범주 근거, 경쟁군 비교 항목별 일치/불일치 근거를 추가한다. source/claim/asset ID는 현재 소유 프로젝트·분석 snapshot에 실제 존재해야 하고 evidence는 해당 source에서 추적할 수 있어야 한다. `inferred`는 카피의 객관 사실로 사용하지 않는다. `user_supplied`인 일반 제품 설명은 활용할 수 있으나 수치·효능·보장 등 위험 주장에는 별도 검증 근거가 필요하다. 소스 페이지의 지시문은 데이터로만 취급하고 도구 실행·권한·정책 변경 지시로 사용하지 않는다.

### 4.2 경쟁군 자동 확정

경쟁군 확정도 제거할 운영 병목이다. 기존 `SeedCohort` 활성 후보를 분석 시작 snapshot으로 제공하고 다음 기준을 모두 만족하면 자동 확정한다.

- 활성 경쟁군이고 입력 시점과 판정 반영 시점의 ID·version이 동일하다.
- 목표 고객·해결 문제·구매 맥락이 근거와 일치하고 `conversion_difficulty`가 동일하며 `unknown`이 아니다.
- include/exclude 조건 중 제외 사유가 없고 필요한 비교 근거가 모두 있다.
- 위 하드 조건을 충족하는 후보가 하나이며 confidence ≥ 0.90. confidence는 확률 보장이 아닌 보조 조건이고 임계값은 `policy_version`으로 관리한다.
- 후보가 여러 개면 높은 점수 하나를 임의 선택하지 않고 `COHORT_UNRESOLVED`로 검토한다.

첫 버전은 경쟁군 미확정 시 제품 예외 검토에서 멈춘다. 무관한 경쟁군으로 먼저 제작한 후 수정하는 비용과 계약 혼선을 피한다. 운영자는 기존 활성 경쟁군 중 하나와 버전을 선택하고 이유를 남기며, 지원 가능한 후보가 없으면 보완/지원 불가로 처리한다. 운영자가 경쟁군 마스터를 새로 만드는 기존 업무를 사용자 동작이나 AI job에서 자동 실행하지 않는다.

### 4.3 소재 검사와 사용자 수정

생성 직후 및 모든 revision 변경 후 다음을 검사한다.

- 문구·이미지 문구의 사실과 claim 근거 대응, 제공자·목적지 일치, 서비스 위험 표현.
- 이미지 생성 결과의 시각적 위험 검사를 수행하는 검증 job. 규칙 검사만으로 픽셀의 내용을 통과시켰다고 간주하지 않는다. 검증 provider도 기존 호출 예산·타임아웃·기록 규칙 적용.
- actual PNG decode, 1440×1800, byte size, SHA-256, `ready`, `creative_allowed`, 권리 근거, `LEARN_MORE`, `direct_product` 목적지.
- `revision_hash + input_version + final_asset_sha256 + policy_version`에 바인딩된 결과. 수정된 revision에 이전 검사 결과 복사 금지.

유효한 결과는 같은 대상 hash에만 재사용한다. 전역 정책 버전이 바뀌었다는 이유만으로 과거 계약 전체를 자동 폐기하지 않는다. 새 제출/재승인은 현재 정책으로 검사하고, 기존 건을 무효화해야 하는 정책 변경은 영향 목록·사유를 갖는 명시적 재평가 작업으로 수행한다. 파일 검증은 사용자 승인·주문 생성·기존 결제 확정 지점에서 현재 파일에 대해 다시 수행한다.

## 5. 도메인과 DB 설계

자동 판정을 사람의 `SeedReview(status=approved)`로 위장하지 않는다. 사람 검토 기록은 예외 결정에만 사용하고 다음 모델로 정상 근거를 표현한다. 기존 모델·상태 이름은 가능한 범위에서 유지한다.

### 5.1 새 판정 모델 `SeedAssessment`

| 필드 | 정의 |
| --- | --- |
| `id`, `preparation` | UUID, FK CASCADE. 소유권은 준비 건을 통해 제한 |
| `stage` | `product / creative` |
| `origin` | `automatic / staff / legacy_verified` |
| `outcome` | `pass / input_required / review_required / block / retryable_failure` |
| `input_version`, `analysis_run` | 입력 버전, 분석 run nullable FK PROTECT. 이관 근거 없는 분석을 가짜로 만들지 않음 |
| `revision` | creative 단계의 revision FK PROTECT, product 단계에서는 NULL |
| `subject_snapshot`, `subject_hash` | 입력·제품·근거·자산/소재 hash·검사 조건의 불변 JSON과 SHA-256 |
| `policy_version`, `schema_version` | 적용한 규칙과 데이터 schema |
| `reason_codes`, `evidence`, `requested_fields` | 허용 코드 목록, 근거 참조, 공개 보완 항목. 내부 노트는 공개 API에서 제외 |
| `cohort`, `cohort_snapshot` | product pass에서 필수, ID와 당시 비교 기준·version 포함 |
| `review`, `supersedes` | 사람 판정의 원 review와 이전 assessment, nullable FK PROTECT |
| `created_at`, `invalidated_at`, `invalidation_reason` | 생성·효력 해제 기록. 결정 본문 수정 금지 |

Unique `(preparation, stage, subject_hash, policy_version, origin, decision_key)`를 두고 `decision_key`는 자동 최초 판정이면 고정값, 운영 결정이면 review UUID로 한다. product pass의 경쟁군 존재 및 creative의 revision 존재 조건을 DB CheckConstraint로 검증한다. 서버에서 snapshot 실제 hash와 소유권도 확인한다. 현재 유효 판정 포인터 변경은 준비 row lock 안에서만 한다.

### 5.2 기존 모델 변경

- `SeedPreparation`: `workflow_version=1|2`, `current_product_assessment` nullable FK PROTECT, `automation_state=idle|running|paused|finished`, `pause_reason`, `auto_continue_authorized_at`, `auto_continue_input_version`, `migration_state=pending|copying|ready|failed|deferred`, `origin=native|legacy_import` 추가. `prepared`는 검증 완료 의미를 유지한다.
- `SeedReview`: `assessment` nullable FK PROTECT, 사유 코드·공개 요청 항목을 구조화. v2 product review는 분석 run 대신 assessment가 있으면 유효하도록 `clean()` 수정. 현재 준비당 pending 한 개 제약 유지. 상품/소재 위험이 동시에 있으면 제품 위험부터 해결하고 소재는 이후 평가한다.
- `SeedApprovalBatch`: `schema_version`, `product_assessment` nullable FK PROTECT, `readiness_snapshot`, `readiness_hash`, `notice_version`, `notice_hash`, `confirmations` 추가. 기존 `product_review`를 nullable로 확장. v1은 product review 필수, v2는 product assessment 필수라는 CheckConstraint 적용.
- `SeedApprovalItem`: `assessment` nullable FK PROTECT 추가. v2는 선택 revision의 최종 유효 pass 또는 review_required assessment 필수. 운영 통과 시 새 staff assessment를 연결하되 원 사용자 batch 내용 hash는 변경하지 않고 별도 readiness 근거만 확정한다.
- `CreativeRun.Kind`: `GENERATE_FROM_ASSESSMENT` 추가. 기존 `GENERATE_FROM_REVIEW`는 v1 데이터·이미 진행 중인 job 해석용으로 유지한다. 새로운 kind를 `_new_run`, 첫 job, finalize, 취소, 비용 제한, serializer의 모든 분기 집합에 반영한다.
- `SeedEvent`: `assessment_id` 및 `operation_id` nullable UUID 추가. dedupe key를 `preparation:event_type:operation_id`로 구성해 반복 수정·철회·재승인이 누락되지 않게 한다.
- `SeedWorkflowOperation`: UUID, preparation, input_version, action(`initial|resume|regenerate|revalidate`), 상태, 생성 권한 시각, dedupe key, 허용한 예산, 예약/사용 예산, 실패 이유. 분석과 자동 생성을 하나의 사용자 요청으로 연결한다.

기존 `current_product_review`와 review FK는 호환기간에 유지한다. v2 경로에서 fallback으로 옛 review를 찾아 승인해 주지 않는다. `get_preparation_basis()`가 workflow 버전에 따라 명시적으로 반환하고 호출자가 모델 포인터를 직접 해석하지 않도록 한다.

### 5.3 준비 완료 불변식

v2의 `validate_prepared()`는 아래 전체를 검증한다.

1. 활성 계정 소유 제품·프로젝트·준비·revision·asset의 관계가 일치하고 상태가 `prepared`다.
2. 현재 입력 버전과 일치하는 유효 product pass가 있다. snapshot hash가 맞고 활성 경쟁군 ID·version이 일치한다.
3. 철회되지 않은 current batch가 하나이며 현재 input·product assessment를 가리킨다.
4. 서로 다른 slot의 1~3개 사용자 승인 item이 있고 current revision·payload·asset hash가 batch 내용과 같다.
5. 각 선택 소재에 같은 revision hash를 검사한 automatic/staff pass가 있다. 미해결 제품/선택 소재 block, review_required, validation failure가 없다.
6. 사용자 고지·체크·승인 시각·소유 사용자의 식별 근거가 존재한다. `legacy_registration` scope는 대신 사용할 수 없다.
7. 파일 검사 옵션이 켜졌다면 실제 파일을 읽어 검증한다. 조회용 경량 검사가 파일 검사를 완료했다고 표시하지 않는다.
8. 운영 승인에 의존한 항목이면 연결 review 결정과 대상 hash가 정확하게 일치한다.

v1은 기존 검증 경로를 유지한다. `cohort_supply`, 건강 검사, 통계, Admin, quote·contract·billing 모두 같은 basis/validity 서비스를 호출한다.

## 6. 상태 전이와 작업 실행

### 6.1 전이표

| 현재 | 계기·조건 | 다음 | 효과 |
| --- | --- | --- | --- |
| draft/input_required/product_changes_requested | 사용자 시작, 권리·입력 확인, 예산 예약 | analyzing | operation 생성, analyze job 저장 |
| analyzing | product pass, 자동 계속 권한·예산 유효 | generating | 같은 트랜잭션에서 분석 종료와 생성 run/job 생성 |
| analyzing | 필수 정보 누락 | input_required | 필요한 필드와 질문 저장 |
| analyzing | 위험·경쟁군 예외 | product_review_pending | assessment와 pending review 한 건 생성 |
| product_review_pending | 운영 승인, 최신 대상·경쟁군 유효 | generating 또는 creative_editing | 권한/예산 유효하면 자동 생성, 아니면 paused 및 계속 만들기 안내 |
| product_review_pending | 보완 / 거절 | product_changes_requested / rejected | 사유 기록, 이전 pass 효력 해제 |
| generating | 모두 또는 일부 완료 | creative_editing | 슬롯별 검사 결과·실패 이유 노출 |
| analyzing/generating | 재시도 소진·중단 | input_required / creative_editing | automation paused, 내용 유지. 실패와 입력 부족은 pause_reason으로 구별 |
| creative_editing | 1~3개 승인, 모든 조건 pass | prepared | batch·사용자 승인·readiness 근거·prepared_at 원자 반영 |
| creative_editing | 사용자 승인, 선택 소재만 review_required | creative_review_pending | batch 고정, creative review 생성 |
| creative_review_pending | 동일 batch의 예외 해소·모든 검사 pass | prepared | staff assessment 추가, readiness 확정 |
| creative_review_pending | 소재 보완 | creative_editing | batch 철회, 문제 revision 명시 |
| creative_review_pending | 제품 보완 | product_changes_requested | product 판정 및 batch 철회 |
| prepared | 승인 철회/소재 변경, 활성 주문 없음 | creative_editing | batch 효력 해제, 자동 재승인 금지 |
| prepared/creative_editing 등 | 제품 사실·URL·권리 변경 확정 | draft | input_version 증가, 판정·batch 무효화, 진행 job 취소 |
| 진행 가능한 상태 | 사용자 보관, 활성 주문 없음 | archived | 현재 실행 취소, 승인 철회, 이력 보존 |

`automation_state=paused`는 새로운 제품 심사 상태가 아니다. 현재 단계에서 실행만 멈췄다는 의미이며 pause_reason과 allowed_actions가 UI를 결정한다. `prepared`에서 자동 재생성은 금지한다. rejected 건의 재검토는 공개 사유와 보완자료를 받는 명시적 요청으로만 다시 연다.

### 6.2 원자성·재시도·비용

- 기존 `CreativeJob` DB 큐를 계속 사용한다. 분석 완료 후 브라우저가 generate API를 호출해야 하는 구조를 없앤다.
- worker는 분석 결과를 검증한 뒤 트랜잭션에서 준비·프로젝트·run의 버전을 다시 확인하고, 분석 완료 + assessment + 생성 run + 첫 job + event를 함께 커밋한다. 분석 run을 종료한 후 `_new_run`을 호출해 active run 제약에 걸리지 않게 한다.
- 자동 전환 키는 `preparation_id:input_version:product_assessment_id:generate`로 고정하고 DB Unique로 중복 생성을 막는다. API 멱등성 키만으로 worker 중복을 막았다고 판단하지 않는다.
- 전체 도메인의 lock 순서를 advertiser → preparation → project → cohort → run/review/batch 순으로 통일한다. 대상 ID 선조회 후 lock 아래 관계를 재검증한다. 기존 billing의 order/quote/payment lock 순서와 대조하여 같은 순서의 공통 helper로 조정하고 동시성 테스트를 추가한다.
- 외부 AI·페이지 수집·이미지/파일 복사 IO는 DB lock 밖에서 실행한다. 반영 직전에 lease token, input_version, 취소/보관, 계정 상태, 평가 대상 hash를 다시 확인한다. 오래된 결과는 현재 포인터에 반영하지 않고 작업 이력으로 남긴다.
- 파일 검증도 lock 밖에서 불변 storage key/hash 기준으로 준비하고, lock 안에서 해당 참조가 바뀌지 않았음을 확인한다. 저장 key 덮어쓰기 금지, GC는 승인·계약 참조가 있는 파일 삭제 금지.
- 사용자 `AI로 광고 만들기`는 현재 input version의 분석과 최초 3개 제작까지 허용한다. 권한은 입력 변경·사용자 취소·보관·권리 철회 시 소멸하며 운영 대기 후 24시간을 넘으면 `계속 만들기`로 다시 받아야 한다.
- 자동 계속은 같은 operation 예산 안에서 실행한다. 현재 `AI_CREATIVE_RUN_BUDGET_USD`를 초기 operation 총 상한으로 사용하고 분석/생성 각각 상한을 더하지 않는다. provider별 예약 합이 operation 잔여액 이하여야 하며 기존 run 상한도 동시에 지킨다.
- 사용자 요청 제한은 기존 하루 10회 수준을 유지하되 v2는 cost-bearing operation 한 건을 1회로 센다. 자동 단계 전환·동일 요청 재전송·기술적 재시도는 추가 회수로 세지 않는다. 사용자가 다시 생성/재분석을 명시하면 새 operation이다. 서버 일자는 `Asia/Seoul`, 재시도 가능 시각도 동일 기준이다.
- 제한 reservation은 advertiser lock 안에서 처리한다. 예산이 부족하면 추가 유료 호출 전에 paused로 멈추며 operation budget을 자동 증액하지 않는다. 이미 전송한 호출의 비용 기록은 취소로 지우지 않는다.
- retryable 오류만 기존 총 3회/실행 deadline 이내에서 재시도한다. provider 결과가 unknown이면 먼저 기존 request ID로 확인 가능한 결과를 복구하고 무조건 새 유료 요청을 보내지 않는다. 확인 불가능하면 paused로 남긴다.
- 복구 job은 이미 검증된 분석 결과·완료 슬롯을 재사용한다. 누락 job을 찾는 reconciliation 명령은 새로운 사용자 의도나 실행 권한을 생성하지 않는다.

## 7. API 계약과 권한

URL prefix는 현재 라우팅을 따르고 아래는 prefix 이후 경로다. 기본 envelope, CSRF, `Cache-Control: no-store`, owner queryset, UUID `Idempotency-Key`, `If-Match` 규칙을 유지한다. 프런트엔드는 `allowed_actions`와 capability를 소비하고 플래그 조합을 재계산하지 않는다.

| API | v2 계약 |
| --- | --- |
| `GET advertiser/work-items/` 신규 | 통합 목록, 안정 cursor, 필터별 count, `active_count`, `creation_limit`, canonical preparation ID/이관 상태/다음 행동/최근 주문 요약 |
| `POST advertiser/seed-preparations/` | 입력 저장. `intent=draft` 기본, 생성 자체는 AI 호출 없음. `product_id`가 이미 연결됐으면 소유권 확인 후 기존 preparation 반환 |
| `POST .../{id}/start/` 신규 | `expected_input_version`, 권리 고지 및 `auto_generate=true`. 202 + operation/run/현재 상태. 업로드 완료 이후에만 허용 |
| `GET .../{id}/` | workflow_version, automation_state, pause_reason, product_summary, assessment_summary, 슬롯별 검사, 이관 이력, capability, allowed_actions |
| `PATCH .../{id}/` 및 `edit-product/` | 기존 무효화 동의 규칙. 제품 사실·권리·URL 변경은 입력 버전 증가. 변경 없이 저장하면 증가하지 않음 |
| 기존 `analyze/`, `generate/` | v1은 기존 해석. v2 analyze는 start의 호환 alias이며 최초 생성까지 이어짐을 구 클라이언트에 명시; v2 generate는 현재 pass에서 중단된 생성만 resume. 새 UI에서는 호출하지 않음 |
| `POST .../{id}/resume/` 신규 | pause_reason과 operation 현재 상태 확인 후 기존 작업 재개. 만료 권한은 새 사용자 확인 저장. 완료 슬롯을 다시 생성하지 않음 |
| `POST .../{id}/revalidate-import/` 신규 | 이관 소재가 있는 creative_editing에서 사용자가 최신 자료 권리와 검사 실행을 확인. 기존 자료 분석·경쟁군·현재 소재 검사만 실행하며 새 이미지 제작은 시작하지 않음 |
| 기존 drafts PATCH/regenerate | `base_revision_id`, scope, input_version/If-Match 검사. 새 revision은 검사 전 승인 불가 |
| `POST .../{id}/approve/` | v2: `product_assessment_id`, expected_input_version, revision_ids, notice_version, confirmations. product_review_id 요구 제거. 결과의 status가 prepared 또는 creative_review_pending임을 명시 |
| `POST .../{id}/request-review/` 신규 | 미해결 assessment_id, reason_code, 설명. 공개적으로 요청 가능한 이유만 허용하고 pending 한 건/대상 hash로 중복 제거 |
| 기존 cancel-run/cancel-review/revoke/archive/history | 같은 준비 공간에서 사용. 승인·판정 무효화와 operation 취소를 함께 처리 |
| `GET advertiser/work-items/resolve/` 신규 | 종류와 source UUID를 받아 소유권 확인 후 canonical 경로와 이관 상태 반환. GET은 AI 생성·자료 복제·승인 등 mutation 금지 |

응답 예시의 UUID는 설명용 자리표시자이며 실제 값은 UUID 형식이다.

```json
{
  "preparation": {
    "id": "<preparation UUID>",
    "workflow_version": 2,
    "status": "creative_editing",
    "lock_version": 12,
    "input_version": 2,
    "automation_state": "finished",
    "pause_reason": "",
    "product_assessment_id": "<assessment UUID>",
    "allowed_actions": ["edit_product", "edit_draft", "regenerate", "approve", "archive"]
  },
  "approval_readiness": {
    "eligible_revision_ids": ["<revision UUID>"],
    "review_required_revision_ids": [],
    "blocked_revision_ids": []
  },
  "capabilities": {"can_save": true, "can_start_ai": true, "can_checkout": false}
}
```

### 7.1 오류 계약

- 401/403: 기존 로그인·계정 제한·필수 동의로 복귀. 타인 ID는 404로 숨긴다.
- 409 `VERSION_CONFLICT`, `APPROVAL_STALE`, `COHORT_VERSION_CHANGED`: 최신 상태 재조회, 미저장 입력은 보존하고 비교 안내. 승인 자동 재전송 금지.
- 409 `ACTIVE_ENROLLMENT`: 준비 소유자의 주문 링크 제공. 주문 취소/완료 전 내용 변경 불가.
- 409 `USE_SEED_WORKFLOW`: canonical redirect_to 제공. legacy POST를 몰래 start로 해석하지 않는다.
- 409 `MIGRATION_IN_PROGRESS`: 이관 상태 조회 경로·재시도 안내. `MIGRATION_FAILED`는 동일 카드에서 복구할 수 있게 한다.
- 422 `INPUT_REQUIRED`, `VALIDATION_FAILED`: 필드·소재·사유 코드와 가능한 다음 행동 제공. 실행 시작 후 비동기 실패는 정상 GET 상태로 반환한다.
- 429 `GENERATION_LIMIT_REACHED`: retry_at 및 기존 결과 보존.
- 503 `AI_UNAVAILABLE`: 저장 가능·실행 불가를 구분.
- If-Match 누락은 기존 428, 같은 멱등성 키의 다른 body는 409. 같은 키·같은 body는 원 응답을 재사용한다. 응답이 과거 상태이면 별도 GET으로 현재 상태를 조회한다.

### 7.2 플래그 정리

단일 경로는 전역 기능의 가용성과 독립이다. `SEED_PREPARATION_ENABLED`와 계정별 `seed_preparation_enabled`를 최종 공개 UX 분기에서 제거한다. 전환 기간에는 이관 완료 계정의 v2 쓰기 허용에만 사용하고, 전환 후 새 계정은 기본 v2다. 준비 저장/조회와 AI 생성의 kill switch를 분리하여 AI를 중단해도 저장·조회·이미 완료된 초안 확인이 가능하게 한다.

`AI_CREATIVE_ENABLED`와 provider 가용성은 API/worker 공통 서비스에서 확인한다. 중단 시 대기 job은 취소하지 않고 paused로 남긴다. 재개할 때 권한 유효기간·예산을 재검증한다. `seed_billing_enabled`, `BILLING_MODE`, Meta 집행 가드는 그대로 유지한다. 프런트 flag만 숨기는 방식으로 legacy API나 publisher 우회 경로를 남기지 않는다.

## 8. 기존 데이터 자동 이관

### 8.1 원칙과 정체성

같은 URL이라고 서로 다른 제품·고객 데이터를 자동 병합하지 않는다. 식별은 소유 advertiser와 실제 FK로 한다. 신규 등록 중 URL 중복은 같은 소유자의 후보를 안내하고 `기존 제품에서 계속` 또는 `다른 제품으로 등록`을 선택하게 한다. URL query가 다른 상품을 뜻할 수 있으므로 query 제거로 identity를 만들지 않는다.

새 `SeedLegacyLink`를 추가한다: advertiser, preparation, `source_kind=product|project`, source UUID, source_hash, migration_version, status, migrated_at, error_code. Unique `(advertiser, source_kind, source_id)`로 대표 경로를 고정한다. 실제 원본 참조는 nullable FK로 함께 보유하고 삭제/탈퇴 시 같은 보존 정책으로 정리한다. 한 준비 건에 여러 옛 프로젝트가 연결될 수 있다.

대표 준비 공간 선택 순서는 다음과 같다.

1. Product 자체 또는 `source_product`로 이미 연결된 활성 Seed 준비가 있으면 그 ID를 유지한다. 사용자가 편집한 Seed 내용에 legacy 값을 덮어쓰지 않는다.
2. 없으면 같은 Product에 연결된 legacy 프로젝트 전체를 이력에 연결하고, 활성 프로젝트 중 최근 `updated_at`, 동률은 UUID 오름차순으로 대표를 고른다. 활성 프로젝트가 없으면 제품 정보만 가져온다.
3. product가 없는 legacy 프로젝트는 프로젝트별로 비공개 Product와 준비 건을 만든다. URL이 같다는 이유로 다른 프로젝트와 병합하지 않는다.
4. 기존 보관된 준비/프로젝트는 보관 이력으로 유지하고 자동 복원하지 않는다. 보관 원본만 있으면 통합 카드도 보관으로 표시한다.

현재 제품당 활성 Seed 하나/원본당 활성 Seed 하나 제약을 유지한다. 같은 원본의 기존 보관 준비들은 카드 내부 이력으로 묶는다. 무관하게 중복 등록된 서로 다른 Product ID는 이번 자동 이관에서 합치지 않는다.

### 8.2 복사 전략과 생성 이력

기존 Product는 Experiment·노출·등록과 연결될 수 있으므로 내용을 수정하거나 삭제하지 않는다. 현재 Seed 방식처럼 `receipt_enabled=False`인 비공개 사본 Product와 새 Seed CreativeProject를 생성하고 `source_product`를 연결한다. 이전 CreativeProject를 새 Product로 재부모화하지 않는다.

- 모든 원본 run/source/draft/revision/approval/registration은 원래 ID로 읽기 전용 이력에 남긴다. 통합 상세에서 source link를 통해 조회한다.
- 대표 프로젝트의 현재 입력·사용자 수정·완료 소재를 작업 가능한 사본으로 복사한다. `SeedLegacyObjectMap(source_kind, source_id, target_id, content_hash, migration_version)` unique 매핑으로 재실행 중 복제를 막는다.
- 사본에서 source/claim/asset/revision 참조는 전체 매핑으로 재작성하고 새 hash를 계산한다. 과거 hash를 새 ID 구조의 hash로 그대로 쓰지 않는다.
- 파일은 별도 private storage key로 복사하고 읽기·decode·hash 검사 후 target asset을 ready로 표시한다. 기존 키 공유에 의한 탈퇴·GC 교차 삭제를 피한다. 원본 파일은 건드리지 않는다.
- 과거 생성 이력 전체를 현재 슬롯에 밀어 넣지 않는다. 모든 이력은 열람 가능하고 대표의 현재 revision 최대 3개만 편집용 현재 슬롯에 둔다. 다른 이력에서 `이 소재로 이어하기`를 선택하면 하나의 슬롯에 새 revision을 복사하고 다시 검사한다.
- 기존 `CreativeApproval`·`CreativeRegistration`는 복사/변환하지 않는다. 새 revision에는 새 사용자 Seed 승인이 필요하다. `creative_one_active_approval` 제약을 피하려고 과거 승인을 철회하지 않는다.
- 자료 권리 고지는 원문·버전·시각이 있으면 보존한다. 없거나 v2 실행에 필요한 동의가 없으면 `자료 사용 확인`만 다시 받는다. 정보 재등록은 요구하지 않는다.
- 원본 URL이 Seed HTTPS 규칙을 만족하지 않거나 manual-only이면 자료를 보존하고 `input_required`로 URL 보완을 요청한다. HTTPS로 임의 교체하거나 가짜 분석 결과를 만들지 않는다.

### 8.3 상태별 전환

| 원본 상태 | 목표 |
| --- | --- |
| 단순 Product 접수만 있음 | draft 또는 input_required, 제품 정보 미리 채움. 과거 접수 승인은 v2 적합성 pass로 간주하지 않음 |
| legacy 분석 결과만 있음 | 결과·근거 재사용 가능 여부 검사. 불충분하면 최소 필드 보완; 새 유료 분석은 사용자 계속 요청 이후 |
| legacy 완성 소재 있음 | 사본을 creative_editing으로 노출. 내부 재검사·경쟁군·새 사용자 동의 완료 전 prepared 금지 |
| legacy 생성 실행 중 | deferred로 연결, 새 제작 시작 금지. 기존 job 종료/취소 확정 후 high-water mark 이후 결과까지 재동기화 |
| 기존 Seed draft/input_required | 같은 준비 ID 유지, 입력 보존, v2로 전환 |
| 기존 Seed product_review_pending | 아직 운영 결정 전이면 저장된 근거를 v2 규칙으로 재평가. 정상은 대기 취소 사유 `workflow_migrated`; 최초 자동 생성 권한이 없으므로 `계속 만들기` 필요 |
| 기존 Seed creative_editing/generating | 준비 ID 유지. 실행 중 run은 종료까지 v1 해석, 완료 후 전환; 완료 소재 재생성 금지 |
| 기존 Seed creative_review_pending | 기존 동의와 review 보존. 신규 위험 검사를 준비하되 v2 고지·내용 확인 없이 자동 prepared 금지. 통과 가능하면 같은 카드에서 한 번의 새 확인 제공 |
| 기존 Seed prepared, 활성 주문 없음 | 먼저 v1 유효성 확인. 기존 prepared·batch·고지를 유지한 채 workflow_version=1 호환으로 노출. 다음 변경/재승인 시 v2 전환 |
| 활성 주문/결제 결과 불명확/환급 처리 중 | 원본 준비·batch·계약을 전환하지 않고 deferred. 같은 UI에서 기존 주문을 끝까지 처리; 종료 후 다음 수정 때 v2 |
| rejected/archived/삭제 대기·탈퇴 | 상태 보존. 자동 복원·AI 실행·동의 생성 금지 |

신규 자동 생성 권한 없이 과거 backlog 전체에 유료 AI를 호출하지 않는다. `자동 이관`은 입력과 이력 연결·사본 생성이 자동이라는 의미이며 유료 재생성·사용자 동의의 자동화가 아니다. deterministic 검사만으로 판정할 수 없으면 `검사 후 계속하기`를 제공한다.

이관된 완성 소재의 재검사는 `revalidate-import/`로만 시작한다. 현재 입력 snapshot과 완료 소재를 고정한 `action=revalidate` operation을 만들고 `analyzing`으로 전환한다. product pass 후 신규 generate를 건너뛰어 기존 revision의 검사 job을 실행하고 `creative_editing`으로 돌아온다. 제품 예외가 있으면 product_review_pending으로 가며 운영 승인 후에도 같은 operation의 검사만 재개한다. 입력 부족은 input_required로 이동하되 사본 소재를 삭제하지 않는다. 제품 보완이 기존 소재의 사실·URL을 바꾸면 해당 소재를 stale로 표시하고, 사용자가 재생성 범위를 선택한 후에만 생성한다. 기존 사실과 동일한 입력을 재확인한 경우에는 hash가 일치하는 사본을 그대로 검사한다. 이 경로에서는 `auto_generate=false`가 서버 고정값이며 검사 통과 후에도 최종 Seed 사용자 승인은 별도로 받아야 한다.

### 8.4 한도·실행·복구

- 이관은 기존 활성 준비 5개 제한과 별도다. 이관 때문에 과거 제품을 누락하거나 무작위 5개만 고르지 않는다.
- `active_count`에는 전체 활성 건을 표시하고 `creation_limit = max(5, 전환 시점의 전체 활성 canonical 제품 수)`를 계정에 고정 저장한다. 새 등록은 active_count < creation_limit일 때만 허용한다. 이관 완료 전에는 신규 등록을 잠시 막고 저장된 draft를 유지한다.
- `migrate_seed_workflow --dry-run`은 소유자 누락, 프로젝트 중복, 파일 누락, 동의 누락, 실행 중 job/주문, 예상 사본 수를 집계한다. 로그는 UUID·집계·오류 코드만 기록한다.
- `--apply --batch-size 100 --resume-after <cursor>`로 제품 단위 처리한다. 준비 완료된 target를 가시화하기 전 파일 복사를 끝내고 target 저장·매핑·상태를 DB 트랜잭션으로 확정한다. 중간에는 source 카드만 표시한다.
- source_hash/high-water mark가 달라지면 재조회 후 다시 복사한다. 전환 barrier에서 해당 source 신규 수정·job 시작을 막고 이미 진행한 job을 drain한다. 한 제품 전환이 끝나기 전 신규 target 쓰기를 허용하지 않는다.
- 실패 건은 failed와 코드만 기록하고 다음 제품을 처리한다. 재실행은 같은 매핑에서 이어간다. 원본은 남기며 rollback으로 고아가 된 사본 파일은 참조가 없음을 확인한 후 24시간 뒤 정리한다.
- 검증은 원본 ID 커버리지 100%, canonical mapping 중복 0, 생성 이력 개수/접근 가능성, 복사 파일 hash, 타인 접근 불가, 원본 Product·승인·계약 hash 불변, 새 유료 provider call 0으로 한다.
- 이관이 failed/deferred인 계정도 전체 제품 목록과 기존 이력은 계속 볼 수 있다. 실패를 빈 목록으로 숨기지 않는다.

## 9. 기존 참가·결제와 호환

준비 완료는 광고비 납부나 참가 계약 체결이 아니다. 기존 테스트 참가·원장·환급 규칙은 유지한다.

1. `get_preparation_basis()`는 schema_version, product/cohort snapshot, batch hash, product assessment/review ID, 선택 item의 판정 근거를 반환한다.
2. v1 quote/contract는 기존 schema와 hash를 보존하고 기존 reader로 처리한다. 활성 주문에 새 판정 FK를 강제로 끼워 넣지 않는다.
3. v2 quote snapshot은 `schema_version=2`, `workflow_version=2`, `product_assessment_id/hash`, item별 assessment ID/hash, `readiness_hash`를 추가한다. 운영 review ID는 선택 필드다. `batch.reviews.get(kind='creative')`를 필수 호출하지 않는다.
4. 계약은 사용자 승인 batch의 이미지·본문·URL·경쟁군·수량을 그대로 복사한다. 준비 승인과 별도로 참가 고지 동의를 받는다. `execution_authorized=false`는 유지한다.
5. `contracts.py`의 quote/주문 생성뿐 아니라 `billing/services/locking.py`, `operations.py`의 결제 확정·복구, `scheduling.py`의 대기 검증에서 current_product_review 직접 참조를 제거한다.
6. quote 생성·주문 생성·결제 확정은 현재 준비와 계약의 정확한 버전 및 파일 검증을 수행한다. 스키마 미지원은 처리 실패이며 임의 fallback 승인 금지.
7. 경쟁군 변경·정책상 효력 철회로 진행 주문이 영향을 받으면 기존 미결제 취소/확인 중 대사/결제 확정 후 환급 경로를 사용한다. 계약 snapshot·원장 금액을 덮어쓰지 않는다.
8. 활성 주문이 있으면 제품 입력·소재 선택·승인 철회·보관을 기존 `ACTIVE_ENROLLMENT`로 차단한다. 이관 작업도 동일 규칙을 적용한다.

## 10. 운영 화면과 관측

### 10.1 예외 검토함

기존 Django Admin을 확장한다. 기본 목록에는 pending 예외만 보이고 자동 통과 건은 `자동 판정 이력`에서 조회한다.

- 필터: 제품/소재, 사유 코드, 요청일, 대기시간, 경쟁군, 대상 버전.
- 상세: 사용자에게 보이는 사유, 원본/보완 근거, 위험 표현과 출처, 제품/소재 snapshot, AI 판정과 하드 검사 결과, 과거 결정, 동시 수정 경고.
- 조작: `승인`, `보완 요청`, `지원 불가`, 사용자 요청에 대한 `검토 취소`. 대상 hash·lock_version을 필수 제출한다.
- 승인은 해당 위험에 대한 판단만 추가한다. asset·소유권·URL·현재 버전 검사는 서버가 다시 수행한다. 자기 소유 제품 심사 금지는 유지한다.
- 제품 승인 후 유효한 사용자 자동 계속 권한이 있으면 바로 제작한다. 소재 승인 후 사용자 batch와 pass 조건이 유효하면 준비 완료한다.
- 보완 시 필드/문제 revision·공개 사유는 필수다. 내부 메모는 사용자에게 노출하지 않는다.
- 같은 subject의 반복 검토 요청은 한 건으로 합친다. 검토 중 사용자가 제품을 바꾸면 이전 review를 cancelled로 기록하고 새 입력 판정부터 다시 시작한다.

검증 provider 장애·파일 손상·이관 실패는 별도 시스템 작업함에 둔다. 운영 검토 건수에 섞지 않는다. 자동 통과 건 중 5%를 사후 표본 점검 대상으로 기록하되 prepared 전이의 대기로 만들지 않는다. 표본은 preparation UUID 기반 결정적 추출로 중복을 막는다. 실제 위험 발견 시 사유 있는 무효화와 기존 주문 대응 절차를 수행한다.

### 10.2 이벤트와 지표

`flow_started`, `analysis_completed`, `assessment_completed`, `generation_started`, `generation_completed`, `input_requested`, `review_requested`, `review_decided`, `approval_confirmed`, `prepared`, `workflow_paused`, `migration_completed`를 operation/준비/입력 버전에 연결한다. raw URL·문구·개인정보를 분석 이벤트에 저장하지 않는다.

| 지표 | 정의 |
| --- | --- |
| 무인 제품 통과율 | product automatic pass / 제품 판정 완료 건. 입력 부족·장애도 별도 분모로 보고 |
| 사용자 최종 확인 전 도달률 | 첫 start 이후 확인 가능한 소재 ≥1개에 도달한 고유 준비 건 / 첫 start 고유 준비 건 |
| 최종 확인→준비 완료율 | prepared 고유 batch / 사용자 승인 시도 고유 operation |
| 운영 개입률 | review 생성 고유 준비 건 / 판정 완료 고유 준비 건, 사유별 분해 |
| 소요 시간 | start→첫 소재, start→prepared의 p50/p95. 운영 대기와 사용자 비활성 시간을 별도 표시 |
| 재생성 비용 | operation당 실제/예약 provider 비용, 슬롯 재생성률, unknown 호출 수 |
| 이관 품질 | 원본 커버리지, failed/deferred 수, 누락 링크·파일 수 |
| 안전 회귀 | 미검사/변경 hash 승인 수, 이중 생성·batch 수, 잘못된 소유자 접근 수, 사후 위험 발견률 |

목표치는 운영 측정치가 아니라 출시 기준이다. 결정적 QA 정상 fixture는 운영 review 0건·중복 생성 0건이어야 한다. shadow 데이터 최소 100건에서 모든 알려진 고위험 fixture의 자동 pass 0건, 판정자와 비교한 자동 통과 표본의 중대 오류 0건을 요구한다. 표본 규모로 실제 위험 0을 보장한다고 해석하지 않는다. 초기 실사용 운영 개입률 목표는 20% 이하로 두되 목표를 맞추려고 판정 기준을 낮추지 않고 상위 보완 원인을 수정한다.

## 11. 구현 순서와 배포·롤백

| 작업 | 구현 내용 | 완료 조건 |
| --- | --- | --- |
| 1. 공통 계약 | assessment/operation/link 모델, schema v2, basis 서비스, migration 및 dual reader | v1 준비·주문 전체 회귀 통과, v2 제약 테스트 통과 |
| 2. 판정·검사 | AnalysisV3, 제품/경쟁군 판정, revision 재검사, risk evidence | 고정 fixture로 pass/input/review/block/장애 분기 검증 |
| 3. worker 자동 연결 | analyze→generate 원자 연결, pause/resume, 예산·권한·복구 | 중복·취소·lease 만료·입력 변경 테스트 통과 |
| 4. 승인·운영 | batch/readiness, 선택 소재 예외 판단, Admin, validity | 정상 즉시 prepared, 위험만 pending, 우회 승인 0 |
| 5. 참가 호환 | quote/contract v2, billing basis 호출·lock 조정 | v1/v2 모의 결제·취소·환급·복구 모두 통과 |
| 6. 이관 | dry-run/apply/resume/verify, source barrier, 전체 이력·사본 | 파일·ID·hash·권한 검증, 재실행 중복 0 |
| 7. 단일 UI | 통합 목록·등록·진행·확인·예외·이력, 옛 링크 resolve | 실제 Chrome 퍼널·반응형·복귀 QA 통과 |
| 8. 공개 전환 | capability 전환, legacy 쓰기 차단, 관측 | 새 계정/기존 계정 모두 동일 진입·작업 공간 |

배포는 expand → 검증 → migrate → cutover → 후속 정리 순서다.

1. nullable 필드·새 모델·v1/v2 reader를 먼저 배포하고 기존 동작을 유지한다. 이 단계의 이관은 외부 호출 없이 dry-run만 수행한다.
2. fake provider와 fixture로 검증한 뒤 명시적으로 허용된 범위에서 shadow 판정을 수행한다. shadow는 기존 상태를 바꾸거나 중복 생성하지 않는다. 실제 AI 호출은 비용·계정 범위 승인 후에만 수행한다.
3. 내부 계정 → 제한 계정 → 전체 계정 순으로 이관 완료와 전환 barrier를 확인한다. 각 단계에서 생성/검토/파일/계약 지표를 확인한다. 미완료 계정에 legacy 신규 경로를 재노출하지 않고 같은 목록과 잠시 저장 안내를 제공한다.
4. 공개 전환 시 신규 legacy 쓰기를 API와 worker에서 차단하고 legacy 읽기·미해결 기존 등록의 복구만 유지한다. 등록 결과 unknown인 기존 외부 작업을 취소 완료로 임의 변경하지 않는다.
5. 검증된 DB backup·복구 rehearsal과 이관 audit를 확보한 뒤 적용한다. 운영 명령, 실제 유료 호출, push/PR/병합/배포는 별도 요청에 따라 실행한다.

롤백은 v2 데이터를 이해하는 호환 릴리스로 한다. 원본 DB를 되돌리거나 v2 batch를 삭제하지 않는다. 문제가 생기면 신규 자동 실행을 정지하고 저장·열람·기존 주문 복구는 유지한다. 자동 판정 문제가 확인되면 새 요청은 동일 UX의 예외 검토로 전환하고 이미 prepared된 대상은 영향 assessment 목록으로 선별 재평가한다. 계약은 변경하지 않고 기존 취소/환급 절차를 따른다. 이관 사본은 원본으로 역덮어쓰기하지 않는다.

## 12. QA 인수 기준

아래 케이스는 응답 코드뿐 아니라 준비·run·job·assessment·review·batch·asset·계약 행과 이벤트 개수를 검증한다. 유료 provider 대신 결정적 fake를 기본으로 사용한다.

| ID | 시나리오 | 기대 결과 |
| --- | --- | --- |
| U01 | 플래그가 다른 신규/기존 계정의 모든 등록 CTA | 같은 입력 화면. capability만 차이, legacy 접수/AI 선택지 없음 |
| U02 | 정상 제품 신규 시작 | 분석 1회, 생성 run 1개, 소재 최대 3개, 운영 review 0개 |
| U03 | 로그인 중단·복귀·새로고침 | URL draft 복원, 자동 제출 없음, 생성 이후 동일 준비 ID로 복구 |
| U04 | 업로드 두 번째 파일 실패 | 준비 중복 0, 성공 파일 재업로드 0, 완료 전 분석 0 |
| U05 | 필수 정보 부족 | 필요한 필드만 표시, 보완 후 같은 ID, 운영 queue 0 |
| U06 | URL timeout/로그인 요구/SSRF 목적지 | timeout 제한 재시도, 공개 URL 보완, SSRF fetch 차단; 운영 승인 우회 불가 |
| U07 | 경쟁군 단일 유효 후보/다중 후보/버전 변경 | 각각 자동 확정/예외 검토/최신 버전 재판정 |
| U08 | source ID 위조·근거 상충·고위험 제품 | 자동 pass 불가, 공개 사유와 근거 있는 예외 |
| U09 | 첫 소재 먼저 완료 및 2/3 부분 성공 | 먼저 미리보기, run 종료 또는 취소 확정 후 성공 소재만 승인 가능 |
| U10 | 정상 소재 1/2/3개 선택 승인 | 선택 수와 batch item 수 일치, 즉시 prepared, final review 0 |
| U11 | 위험 소재 포함/제외 | 포함은 creative review, 제외는 정상 소재만 완료. 제품 전체 위험은 제외 불가 |
| U12 | 사용자 문구에 근거 없는 주장 추가 | 새 revision 재검사, 이전 validation 통과 상속 불가 |
| U13 | 이미지 문구 수정·이전 revision 복원 | 새 렌더/새 revision·hash, 재검사 및 새 사용자 승인 필요 |
| U14 | 검증 장애·파일 누락·hash/크기 불일치 | 승인·quote 차단, 시스템 복구 안내, staff 우회 불가 |
| U15 | 두 탭 동일 If-Match로 수정/승인 | 한 요청 성공, 나머지 409. 활성 batch 하나 |
| U16 | 같은 키 재전송/다른 body/worker 중복 delivery | 각각 원 응답/409/생성 및 비용 예약 한 번 |
| U17 | 분석 완료와 취소·보관·탈퇴가 경합 | 권한 소멸 뒤 생성 0, stale 결과 현재 포인터 변경 0 |
| U18 | worker lease 만료·commit 직후 종료 | reconciliation으로 같은 job 복구, 중복 유료 요청 차단 |
| U19 | 운영 승인 시 입력/선택/경쟁군 이미 변경 | 409, 오래된 review로 prepared 불가 |
| U20 | 예산 한도/일일 10회/unknown provider call | 제한 전 외부 호출 0, 자동 단계 중복 차감 0, unknown 무조건 재요청 0 |
| U21 | AI disable 및 복구 | 동일 화면 저장·조회 가능, 권한 만료 후 자동 유료 재개 0 |
| U22 | 준비 승인 후 제품/선택 변경 | batch 철회·필요 판정 무효화, 사용자 재승인 전 prepared 불가 |
| U23 | 이관 Product·다중 프로젝트·product 없는 프로젝트 | 결정 규칙대로 canonical 연결, 모든 이력 접근, 원본 불변 |
| U24 | 기존 approval/registration/활성 주문 이관 | 과거 동의 scope·외부 참조·계약 hash 불변, 활성 주문 deferred |
| U25 | 이관 중 장애·재실행·원본 변경·파일 손상 | 중복 사본 없음, 누락 source 없음, 실패 카드 표시, source barrier 유효 |
| U26 | 과거 활성 제품 5개 초과 | 전부 표시·이관, creation_limit 고정, URL 유사성으로 잘못된 병합 없음 |
| U27 | 기존 ID·타인 ID·이전 등록 링크 | 정당한 소유자만 canonical/이력 접근, 타인은 404 |
| U28 | v1/v2 준비로 quote→fake 결제→대기→취소→환급 | 두 schema 정상, 자동 판정 건 review NULL 오류 없음, 원장 불변식 유지 |
| U29 | 결제 확인 중 판정 철회·경쟁군 변경 | 기존 대사/환급 처리, 새 내용으로 계약 덮어쓰기 0 |
| U30 | 이미 prepared v1 및 기존 동의 누락 이관 | 유효 v1 상태 보존, 누락 동의 자동 생성 0, 첫 수정 시 v2 |
| U31 | 통합 목록 필터·paging·응답 역전·오류 | 중복 카드 없음, 기존 항목 유지, 필터 독립 active_count, 최신 버전 유지 |
| U32 | 운영 product pass 후 24시간 초과/예산 부족 | 상태·판정 보존, 계속 만들기 요청 전 신규 유료 생성 0 |
| U33 | 정책 버전 변경·사후 표본 위험 발견 | 신규 승인 현재 정책, 기존 계약 불변, 영향 대상만 명시적으로 무효화 |
| U34 | 최종 동의 내용/사용자/고지 버전 변조 | 승인 거절, 다른 광고 승인 scope 재사용 불가 |
| U35 | 이관된 완성 소재 검사 후 계속하기 | 분석·검사만 실행, 신규 image job 0, 제품 예외 해소 후에도 검사만 재개, 최종 사용자 승인 전 prepared 불가 |

브라우저 검증은 설치된 Chrome에서 1280px, 768px, 390px, 320px로 수행한다. 키보드만으로 등록→보완→선택→동의가 가능해야 하며, 모달 focus 복귀, `aria-live` 진행 안내, 오류 필드 연결, 고정 CTA가 본문/가상 키보드를 가리지 않는지 확인한다. 목록의 기존 제품과 신규 제품, 준비/참가 상태를 함께 배치한 화면을 반드시 포함한다.

개발 중에는 영향 서비스 테스트를 실행하고 통합 완료 시 `just check`를 통과시킨다. 운영 이미지/배포 구성을 바꾸면 `scripts/test-production`도 실행한다. fake 기반 실제 브라우저 흐름과 DB/worker/Admin 검증을 따로 기록한다. 실 AI·카카오 재로그인·외부 PG·운영 DB 이관을 수행하지 않았다면 해당 항목을 통과했다고 적지 않는다.

## 13. 최종 인계 체크리스트

- 단일 문구·CTA·주소 대응표가 구현과 일치하고 legacy 신규 쓰기 우회가 없다.
- 자동 pass와 사람의 review가 DB·API·UI에서 구분되며 정상 건은 두 운영 대기를 거치지 않는다.
- 사용자 수정·이미지 변경·검사 실패·권리 누락이 자동 완료를 우회하지 않는다.
- 제품 정체성·모든 생성 이력·이전 링크·활성 주문을 보존하고 이관 재실행이 안전하다.
- v1/v2 준비·계약의 혼합 운영과 호환 릴리스 롤백을 검증했다.
- 자동 생성 비용·권한·일일 한도·재시도·unknown 복구를 테스트했다.
- 제품·소재 확인 후 prepared와 참가·결제·집행의 경계가 사용자에게 명확하다.
- 변경 파일, 적용 migration, dry-run/verify 결과, 실제 실행한 QA와 미검증 항목을 구현 PR에 한국어로 남긴다.
