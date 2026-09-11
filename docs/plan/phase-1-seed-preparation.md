# Phase 1 — Seed 광고 준비와 운영 검토

- 작성일: 2026-09-12
- 문서 성격: 구현 기준 기획·기능 명세
- 상위 방향: [포투런 서비스 컨셉](../service-concept.md)
- 대상: 프론트엔드·백엔드 개발자, 디자이너, QA, 운영 담당자
- 완료 단위: **제품 URL 접수부터 운영 검토를 통과한 1~3개 승인 소재의 Seed 준비 완료까지**

## 1. 이번 단계의 목표와 경계

### 1.1 제공하는 가치

사용자는 공개 제품 URL로 광고 준비를 시작하고, AI의 제품 분석을 보완한 뒤 운영팀의 제품 적합성·경쟁군 검토를 받는다. 적합한 제품은 서로 다른 방향의 광고 소재 3개를 만들고 수정하며, 그중 1~3개를 승인해 최종 검토를 요청한다. 운영팀이 실제 승인 이미지와 문구를 확인하면 `Seed 준비 완료`가 된다.

이 단계만으로 사용자는 검토된 제품 설명, 경쟁군, 광고 가설, 문구와 이미지, 승인 이력을 얻는다. 운영팀은 실제 신청 수요와 경쟁군별 공급을 확인하고, 다음 단계에서 결제와 공동 집행을 붙일 수 있는 변경 불가능한 준비 결과를 확보한다.

**Phase 1은 전체 MVP의 첫 번째 개발 묶음이다. 광고 성과를 검증하는 전체 MVP 출시와 동일하지 않다.** 결제, 집행, 광고 참가 대기열은 아직 제공하지 않는다. 화면에서 이를 숨기거나 집행되는 것처럼 표현하지 않는다.

### 1.2 이 범위를 선택한 이유

현재 저장소에는 카카오 로그인, 광고주 작업 공간, 제품, AI 소재 생성·수정·승인, Meta 연동과 성과 화면이 있다. 반면 새 컨셉의 운영 검토, 경쟁군 확정, 제품당 복수 소재 승인과 공동 집행용 준비 계약은 없다. 특히 기존 Meta 등록은 사용자 광고 계정을 전제로 한다.

첫 단계에서 결제까지 열면 원장·환급·공동 예산·보고 지연·집행 중지까지 함께 완성해야 한다. 이번에는 실제 돈을 받기 직전의 전체 준비 과정을 완결한다. 기존 소재 생성 화면의 문구만 바꾸는 수준이 아니라, 운영 업무와 승인 무효화까지 연결하는 기능 묶음이다.

### 1.3 포함·제외 범위

| 구분 | 이번 단계에서 구현 | 완료 후의 의미 |
| --- | --- | --- |
| 사용자 진입 | 기존 로그인·약관 재사용, 새 준비 목록·등록·상세 화면 | 자기 제품만 준비·열람 |
| 제품 입력 | 공개 URL 필수, 보충 정보, 권리 확인, 이미지 업로드 | 분석 가능한 자료 확보 |
| AI 분석 | 제품·고객·근거·정책 위험·경쟁군 후보 | 운영 판단을 보조하는 제안 |
| 1차 운영 검토 | 제품 적합성, 근거, 최종 경쟁군, 보완·거절 | 소재 제작 허용 여부 확정 |
| 소재 | 최대 3개 초안, 문구 수정, 이미지·방향 재생성 | 실제 확인 가능한 광고 초안 |
| 사용자 승인 | 1~3개 일괄 승인, 금액·공개 범위 고지, 스냅샷 | 광고 준비 내용에 대한 확인 |
| 2차 운영 검토 | 승인된 소재 전체의 정책·권리·표현 검토 | Seed 준비 완료 또는 보완 |
| 운영 도구 | Django Admin 검토 대기함·경쟁군 관리·이력·준비 수량 | 수동 운영 가능한 베타 |
| 안정성 | 권한, 중복 요청, 작업 복구, 승인 무효화, 탈퇴 정리 | 상태와 자료가 어긋나지 않음 |

다음은 구현하지 않는다: PG·광고 잔액·예약 원장·환급, 실제 Meta 객체 생성·활성화·동기화, 참가 단위와 공동 캠페인 편성, 추적 URL 발급, 방문·성과 대시보드 신규 개발, 14일 종료, 승급, 경쟁 제품/소재 열람, 이메일·카카오 알림, 영상·다중 노출 위치 변형, 팀 초대, 자동 업종 판정·자동 운영 승인.

Phase 1의 `준비 건`은 결제되지 않은 신청이다. `준비 완료 소재 수`는 실제 참가자 수가 아니다. 3개가 모여도 캠페인을 시작하지 않으며, 대기 순번·집행 예정일·성과 수치를 생성하지 않는다.

## 2. 공통 제품 규칙

1. 대상은 한국어로 설명할 수 있는 SaaS, 앱, 웹 서비스, 디지털 콘텐츠다. 공개 HTTPS 제품 소개 URL이 필수다. 앱 스토어 소개 URL도 허용한다.
2. 의료·금융·정치·주택·고용·성인·불법 상품·과장 효능은 받지 않는다. 이 목록은 이번 제품의 접수 기준이며 Meta 정책 전체를 구현한 자동 판정 체계가 아니다.
3. 광고주의 기존 `AdvertiserAccount`를 소유권 단위로 쓴다. 신규 회원 체계나 조직 권한을 만들지 않는다.
4. 제품 하나당 보관되지 않은 준비 건은 최대 1개, 계정당 최대 5개다. `rejected`도 보관 전에는 개수에 포함한다. 한 준비 건의 소재 슬롯은 1~3이며 사용자는 최소 1개를 선택한다.
5. 단계는 `seed`, 안내 단가는 소재당 `10000` KRW로 고정한다. 1·2·3개 선택 시 `향후 광고비 안내 10,000·20,000·30,000원`, `현재 결제액 0원`으로 표시한다. 이 값은 청구·잔액·예약이 아니다.
6. 목적지는 제품의 정규화된 URL 하나다. 소재마다 다른 목적지, `포투런 찾기` 중간 화면, 사용자 지정 추적 링크는 지원하지 않는다.
7. 모든 신규 결과는 소유자와 권한 있는 운영자에게만 공개한다. 경쟁군 이름만 사용자에게 보이고 다른 제품이나 신청 수는 보이지 않는다.
8. 서버 시간은 UTC로 저장하고 사용자·운영 화면은 `Asia/Seoul`로 표시한다. 금액은 정수 원, 시간은 API에서 ISO 8601 UTC, ID는 UUID를 사용한다.
9. 새 기능은 `SEED_PREPARATION_ENABLED`로 제어한다. 기본값은 false다. 운영 베타에서는 계정의 `seed_preparation_enabled`도 true여야 생성·수정할 수 있다. 읽기는 해당 계정의 기존 준비 건에 계속 허용한다. 기능 플래그가 꺼져도 본인의 작업 취소·승인 철회·보관과 탈퇴 정리는 허용한다. 이미 큐에 들어간 비용 작업은 다음 외부 호출 전에 플래그를 검사해 취소한다.
10. `준비 승인`은 집행 동의가 아니다. 후속 단계에서 실제 이미지·문구·목적지·가격·공개 조건을 다시 보여주고 집행 승인을 받아야 한다.

## 3. 대표 사용자 여정

1. 홈에서 `Seed 광고 준비하기`를 누른다. 미로그인은 기존 카카오 로그인과 필수 약관 동의 후 새 준비 화면으로 돌아온다. URL을 로그인 쿼리나 외부 OAuth state에 넣지 않는다.
2. 제품 URL, 선택적인 제품 설명·이미지를 입력하고 자료 사용 권리를 확인한다. `저장하고 제품 분석하기`로 초안을 저장한 뒤 분석을 시작한다.
3. AI가 제품을 분석한다. 필수 정보가 부족하면 사용자가 보충해 다시 분석한다. 분석에 성공하면 자동으로 제품 검토 대기 상태가 된다.
4. 운영자가 제품 적합성과 경쟁군을 검토한다. 보완 요청은 사용자에게 항목별로 보이고, 승인되면 소재 제작 버튼이 열린다.
5. 사용자가 `광고 초안 3개 만들기`를 누른다. 생성된 소재를 비교하고 문구 수정·재생성한다. 실패한 슬롯은 다시 생성할 수 있다.
6. 1~3개를 고르고 승인 확인 화면에서 실제 이미지, 문구, 제품 제공자, 이동 도메인, 향후 단가와 공개 고지를 확인한다. 필수 체크 4개 후 `선택한 소재 승인하고 검토 요청`을 누른다.
7. 운영자가 승인 스냅샷을 최종 검토한다. 통과하면 `Seed 준비 완료`, 보완이 필요하면 사유와 함께 소재 편집으로 돌아간다.
8. 완료 화면에서 승인한 소재, 경쟁군, 이력을 다시 확인한다. `아직 광고비를 받거나 광고를 집행하지 않습니다. 결제·집행 기능이 열리면 별도 승인이 필요합니다.`를 항상 표시한다.

예: 제품 A의 소재 1·3을 승인하면 한 준비 건에 승인 2개가 생긴다. 안내 광고비는 20,000원이고 현재 결제액은 0원이다. 운영 검토 통과 후 경쟁군별 준비 집계에는 제품 1개·소재 2개가 추가된다. 소재 3을 수정하면 기존 준비 승인을 모두 무효화하고 두 소재를 다시 선택·승인해야 한다.

## 4. 화면 명세

### 4.1 진입·목록 `/advertiser/seed`

- 기존 `/advertiser`의 첫 번째 주요 CTA와 새 준비 관련 카드는 이 목록으로 연결한다. 홈 대표 CTA도 새 준비 등록으로 연결한다.
- 제목 `내 Seed 광고 준비`, 설명 `제품을 검토하고 첫 광고 소재를 준비하세요.`를 표시한다. 상단 공통 안내는 `현재는 광고 준비 단계입니다. 결제와 집행은 아직 시작되지 않습니다.`다.
- 목록 필드: 제품명(없으면 도메인), 도메인, 상태, 경쟁군(미정이면 `검토 후 확정`), 사용 가능한 초안 수, 선택 소재 수, 마지막 변경 시각, 다음 행동 버튼.
- 기본은 보관 제외, 정렬은 `updated_at DESC, id DESC`, 20개씩 더 보기. 상태 필터와 `보관함 보기`를 제공한다. 데이터 0개면 설명과 `첫 제품 준비하기`를 표시한다.
- 활성 건이 5개면 신규 버튼을 비활성화하고 `진행 중인 준비 건을 보관하면 새로 만들 수 있어요.`를 표시한다. 서버도 동일하게 검사한다.
- 오류는 재시도 버튼, 로딩은 카드 스켈레톤, 권한 없음은 기존 계정 상태 화면을 사용한다. 데이터 로딩 실패를 빈 목록으로 표시하지 않는다.

### 4.2 신규 입력 `/advertiser/seed/new`

| 필드 | 필수·제약 | 동작 |
| --- | --- | --- |
| 제품 URL `url` | 필수, 최대 1000자, HTTPS | 5장의 URL 규칙 적용 |
| 제품명 `product_name` | 선택, 최대 120자 | 분석 후 확정 가능 |
| 제품 제공자 `provider_name` | 선택 입력, 검토 제출 전 필수, 최대 120자 | 제조·판매·제공 주체로 미리보기에 표시 |
| 제품 설명 `description` | 선택, 최대 3000자 | 크롤링 실패 시 보충 필수 |
| 주요 고객 `target_audience` | 선택, 최대 500자 | AI 가설과 원문을 구분 |
| 가격 설명 `price_text` | 선택, 최대 200자 | 무료·구독·일회성 등의 근거 |
| 핵심 혜택 `benefits` | 선택, 최대 5개, 각 200자 | 빈 줄 제거, 순서 유지 |
| 제작 방향 `desired_direction` | 선택, 최대 1000자 | 사실 근거로 사용하지 않음 |
| 참고 이미지 | 선택, 최대 3개, 총 원본 30 MiB | JPEG·PNG·WebP, 각 최대 10 MiB |
| 자료 사용 권리 확인 | 필수, 기본 미선택 | 제품·사이트·제공 이미지에 대한 권리 확인 시각·고지 버전 저장 |

폼은 `초안 저장`과 `저장하고 제품 분석하기`를 제공한다. 둘 다 URL·권리 확인이 필요하다. 저장은 비용을 발생시키지 않는다. 분석 버튼만 AI 작업을 시작한다. 필드 유효성 오류는 해당 필드 아래에 표시하고 첫 오류로 포커스를 이동한다.

새 제품과 준비 건·소재 프로젝트를 먼저 원자적으로 저장하고, 이미지 업로드를 순차 처리한다. 업로드가 실패하면 이미 생성한 ID를 유지하고 실패 파일만 재시도한다. 이미지가 모두 저장된 후 응답의 최신 버전으로 분석을 요청한다. 프론트에서 버전을 `+1`로 추정하지 않는다.

저장되지 않은 입력으로 페이지를 벗어나면 이탈 확인을 제공한다. 개인정보가 섞일 수 있는 폼을 localStorage에 자동 보존하지 않는다. 서버에 저장된 초안은 목록에서 이어서 편집한다.

### 4.3 상세 `/advertiser/seed/[preparationId]`

공통 상단에 제품명·도메인·상태 배지와 `제품 정보 → 제품 검토 → 소재 준비 → 최종 검토 → 준비 완료` 단계 표시를 둔다. 본문 탭은 `현재 작업`, `제품·경쟁군`, `검토 이력`이다. 단계 표시는 실제 완료 상태만 채우고 가짜 진행률을 쓰지 않는다.

| 상태 | 현재 작업 영역 | 주요 행동 |
| --- | --- | --- |
| `draft` | 저장된 입력 폼 | 제품 분석하기 |
| `analyzing` | 페이지 확인/제품 분석의 현재 단계·시작 시각 | 분석 취소 |
| `input_required` | 부족한 필드·실패 사유·저장된 입력 | 보완 후 다시 분석 |
| `product_review_pending` | AI 요약·검토 요청 시각 | 요청 취소 후 수정 |
| `product_changes_requested` | 운영 보완 사유·필드 목록 | 수정 후 다시 분석 |
| `rejected` | 접수 불가 사유 | 보관하기 |
| `creative_editing` | 소재 3슬롯·생성/편집·체크 선택 | 초안 만들기 / 선택 소재 승인 |
| `generating` | 슬롯별 준비·실패 상태와 처리 단계 | 생성 취소 |
| `creative_review_pending` | 승인 소재 읽기 전용·검토 요청 시각 | 승인 취소 후 수정 |
| `prepared` | 확정 경쟁군·승인 소재·안내 금액·완료 시각 | 준비 내용 수정 / 보관하기 |
| `archived` | 보관 시각과 과거 이력 | 목록으로 돌아가기 |

제품 분석 결과는 제품 설명, 제공자, 주요 고객, 해결 문제, 구매 맥락, 전환 난이도, 가격 설명, 출처와 경고를 표시한다. AI의 추정은 `AI 가설`, 직접 입력은 `사용자 제공`, 페이지 확인은 `페이지에서 확인`으로 구분한다. 운영 승인 후에는 확정 경쟁군과 선택 이유를 강조한다.

제품·최종 검토 대기는 실시간 심사가 아니다. `운영팀이 순서대로 확인합니다.`와 경과 시간을 표시한다. 확정되지 않은 처리 기한이나 예상 집행일은 표시하지 않는다.

### 4.4 소재 비교·편집

- 데스크톱 3열, 768px 미만 1열 카드. 슬롯 번호, 가설 제목, 예상 고객·핵심 메시지, 실제 PNG, 제목·본문·설명·CTA, 검토 필요 사항을 표시한다.
- 결과 이미지는 기존 1440×1800 PNG(4:5)와 360×450 미리보기를 사용한다. 모바일에서 원본 확대가 가능해야 한다. Phase 1의 미리보기 형식이며 모든 Meta 노출 위치 적합성을 보장하지 않는다.
- 문구 제한: 본문 500자, 제목 60자, 설명 100자. 이미지 내 제목 30자, 보조 문구 60자, 배지 12자(선택), CTA 문구 12자. 길이는 Python `len`과 같은 유니코드 코드 포인트 수로 검사한다.
- CTA는 `LEARN_MORE` 하나, 표시명 `자세히 알아보기`다. 브랜드를 포투런이 제조·판매하는 것처럼 표시하지 않도록 미리보기에 `포투런 셀렉트 · 제품 소개`, 제품명·제공자·목적지 도메인을 함께 표시한다.
- `문구 수정`은 새 revision을 만든다. 이미지 안의 문구 수정은 재합성이 끝나야 선택할 수 있다. 내용이 같은 저장은 revision을 늘리지 않는다.
- 재생성 선택지는 `문구`, `이미지`, `새 방향`이며 추가 지시문은 최대 1000자다. 재생성 전 기존 결과를 읽을 수 있고, 새 결과가 실패하면 이전 성공 revision을 유지한다.
- 실패한 슬롯은 선택할 수 없다. 3개 중 1개만 성공해도 그 1개로 최종 검토를 요청할 수 있다. 실패한 슬롯을 채우려고 성공 슬롯을 재생성하지 않는다.
- 사용자는 가격·효능·리뷰를 임의로 추가할 수 있으나 근거 없는 주장은 검토 경고가 되고 운영자가 최종 확인한다. 이미지 누락·렌더링 실패·사용권 미확인은 서버에서 승인 자체를 막는다.

### 4.5 사용자 승인 화면과 완료 화면

선택한 1~3개의 현재 revision만 모아 읽기 전용 확인 패널을 연다. 하단에는 소재당 10,000원, 총 안내 금액, 현재 결제액 0원, 다음의 필수 체크 4개를 표시한다. 기본값은 모두 false다.

1. `제품 설명과 광고 문구가 사실이며 표시된 제품 제공자가 맞는지 확인했습니다.`
2. `이미지·브랜드·사이트 자료를 광고 소재로 사용할 권리가 있습니다.`
3. `향후 경쟁 풀에 참가하면 같은 경쟁군 참가자에게 제품명·URL·집행 소재가 공개된다는 안내를 확인했습니다. 이번 단계에서는 공개되지 않습니다.`
4. `지금은 소재 준비 승인만 하며 결제·광고 집행은 진행되지 않습니다. 실제 참가 시 조건을 다시 확인하고 승인합니다.`

버튼은 `선택한 소재 승인하고 검토 요청`이다. 금액을 입력·조정하는 기능은 없다. 검토 대기 중에는 선택·내용을 잠그고 취소 후에만 수정한다. 완료 화면에는 승인 소재 수, 경쟁군, 검토 완료 일시와 `준비 내용 수정`을 제공한다. 수정 버튼을 누르면 준비 완료가 해제되고 재승인이 필요하다는 확인을 먼저 받는다.

상태 배지는 색과 텍스트를 함께 사용한다. 에러에는 `role=alert`, 진행에는 `role=status`를 사용한다. 키보드로 이미지 확대·소재 선택·확인 패널을 조작할 수 있어야 하며, 패널 종료 후 호출 버튼으로 포커스를 복귀한다. 기존 Pretendard·브랜드 로고·잉크/라임 색과 공통 버튼을 재사용한다.

## 5. 제품 입력·분석 계약

### 5.1 URL과 자료 처리

- URL 앞뒤 공백과 fragment를 제거하고 scheme·host는 소문자로 정규화한다. 기본 포트 443은 제거한다. path·query의 의미를 바꾸거나 query를 임의 삭제하지 않는다.
- HTTPS, 공개 도메인, 443 포트만 허용한다. 사용자명/비밀번호가 들어간 URL, IP literal, localhost, 내부망·loopback·link-local·예약 주소로 해석되는 호스트는 거절한다. DNS 결과 중 하나라도 차단 주소면 거절한다.
- 기존 `url_safety.py`·egress proxy를 재사용하되 최초 요청뿐 아니라 모든 리다이렉트와 브라우저 하위 요청에도 같은 정책을 적용한다. 크롤링 중 최대 리다이렉트는 5회, HTML 응답 최대 2 MiB, 요청당 timeout 15초다. 제한 초과는 보완 가능한 오류로 기록한다.
- 크롤러가 차단되거나 로그인 벽을 만나도 수동 제품 설명과 제공자·고객·혜택을 보충할 수 있다. 이 경우 운영자가 공개 제품 랜딩을 직접 확인해야 제품 검토를 승인할 수 있다. URL이 없는 수동 접수는 허용하지 않는다.
- 업로드는 기존 이미지 정제 경로를 이용한다. 확장자 대신 실제 형식을 검사하고 EXIF를 제거한다. 최대 한 변 8192px·2500만 픽셀, 정제 후 파일도 10 MiB 이하. SVG·애니메이션은 거절한다. 동일 준비 건에서 같은 정제 SHA-256은 기존 자산을 반환한다.
- URL의 query, 업로드 파일명, 수집 원문·이미지·프롬프트를 일반 애플리케이션 로그에 남기지 않는다. 오류 메시지에 원격 응답 원문이나 인증 정보를 포함하지 않는다.

### 5.2 분석과 소재 제작 분리

현재 `analyze()` 성공 직후 `plan` job을 enqueue하는 흐름을 Seed 준비 건에서는 중단한다. 신규 `CreativeRun.kind=analyze_only`는 `collect → analyze`만 실행하고 성공 시 종료한다. 운영 제품 승인 전에는 `plan/image/render` 비용 작업을 만들 수 없다.

제품 검토 통과 후 사용자 요청으로 `CreativeRun.kind=generate_from_review`를 생성한다. 이 실행은 승인된 분석·제품 입력·경쟁군 스냅샷으로 `plan → image → render → validate → finalize`를 수행한다. URL 재분석을 암묵적으로 실행하지 않는다. 기존 유형 `initial/reanalyze`를 Seed 프로젝트에 직접 호출해 검토를 우회할 수 없어야 한다.

분석 원문을 덮어쓰지 않고 `CreativeRun.analysis`에 보존한다. 기존 `AnalysisV1`은 레거시에 유지하고 Seed에는 이를 확장한 `AnalysisV2`를 사용한다. 새 필드는 다음과 같다.

| 필드 | 타입·제약 | 의미 |
| --- | --- | --- |
| `schema_version` | 정수 2 | 스키마 판별 |
| `provider_name` | string ≤120 또는 null | 제품 제공자, 추측이면 null |
| `competitive_profile` | 아래 4개 필드의 object | 추천에 사용한 가설 |
| `target_customer` | string ≤500 | 누가 사용하는가 |
| `problem` | string ≤500 | 해결할 고객 문제 |
| `purchase_context` | string ≤500 | 어떤 상황에서 도입하는가 |
| `conversion_difficulty` | `low/medium/high/unknown` | 즉시 사용/가입·시험/상담·심사/불명 |
| `cohort_candidates` | 최대 3개 배열 | `{cohort_id: UUID, reason: string≤500, confidence: number 0..1}` |
| `policy_flags` | 최대 10개 배열 | `{code, severity: warning/block, reason: string≤500, source_ids: UUID[]}` |

`competitive_profile` 내부에 위의 4개 비교 필드를 둔다. 기존 identity·claims·sources·sufficiency의 근거 구조를 유지한다. 모든 필드에서 모델의 미정의 키를 거절하고 source/claim ID의 존재를 검증한다.

경쟁군 후보는 실행 시작 시점의 활성 경쟁군 목록(최대 100개)을 AI에 제공하고 그 ID 안에서만 선택하게 한다. 존재하지 않는 ID·중복 ID는 검증 실패다. 목록이 없거나 적합하지 않으면 빈 배열을 허용한다. AI가 새 경쟁군을 DB에 만들거나 자동 확정하지 않는다. 신뢰도는 사용자 순위·성과 점수로 표시하지 않는다.

분석 성공 조건은 제품명·제공자·설명·주요 고객·최소 1개 근거 있는 혜택이 존재하는 것이다. 미충족이면 `input_required`; 충족이면 제품 검토 요청을 자동 생성한다. `policy_flags`가 있어도 자동 거절하지 않고 운영자에게 보인다. 잘못된 스키마를 정상 결과로 저장하거나 소재 생성으로 넘기지 않는다.

분석 결과에서 `resolved_product={name,provider_name,url,description,target_audience,benefits,price_text}`를 만든다. 각 값은 비어 있지 않은 사용자 입력을 우선하고, 없으면 근거 있는 분석 값으로 채운다. url은 입력 URL로 고정하며 제공자·가격을 AI 추측으로 채우지 않는다. 이 객체와 분석·입력 스냅샷을 제품 review의 subject_snapshot에 저장한다. 입력 폼 원문을 AI가 덮어쓰지 않는다. 제품 검토 승인 후 사용자 표시·생성·준비 승인에 쓰는 제품 정보는 이 resolved_product이며, 사용자가 수정하려면 제품 편집 흐름을 따른다. API 상세에 `resolved_product`를 추가하고 분석 전에는 null로 반환한다. 슬롯을 생성할 때 원문 project가 아니라 검토된 run.input_snapshot을 읽도록 기존 pipeline의 참조도 변경한다.

제품 review의 subject_snapshot은 `{input_version,input_snapshot,analysis_run_id,analysis,resolved_product}`다. 소재 review의 subject_snapshot은 해당 batch.snapshot의 복사본이다. 제품의 cohort_snapshot은 운영 결정 시 별도로 고정하므로 심사 대상 subject_hash를 덮어쓰지 않는다. 심사 결과 checklist는 제품에서 `{landing,category,evidence,comparability}`, 소재에서 revision ID별 `{facts,rights,destination,provider_identity}`이며 값은 pass/fail이다.

### 5.3 생성 비용·작업 제한

- 모델·가격표·기본 이미지 품질은 현재 설정을 재사용하고 호출마다 run에 설정 버전을 저장한다. 이 문서는 외부 공급자 가격·가용성을 보장하지 않는다.
- 실행당 상한은 현재 `AI_CREATIVE_RUN_BUDGET_USD=1.50`, 최대 처리 시간 600초를 적용한다. 실행 전 비용을 예약하고 상한을 넘는 다음 공급자 호출을 막는다. 분석 전용 실행도 같은 상한 안에서 끝낸다.
- 계정당 UTC 날짜 기준 비용 실행 최대 10회, 동시에 처리 중인 실행 최대 1개다. 분석·재생성·최초 생성 모두 횟수에 포함한다. 사용자 취소·실패도 포함하며 동일 run 내부 재시도는 추가 횟수로 세지 않는다. 직접 문구 편집과 로컬 재합성은 일일 비용 횟수에서 제외하되 동시 작업 잠금은 적용한다.
- 운영자도 사용자 대신 무제한 재생성을 실행하지 못한다. AI_CREATIVE_ENABLED=false 또는 공급자 설정 누락이면 `503 AI_UNAVAILABLE`을 반환하며 초안 저장은 허용한다. 횟수 초과 시 `429 GENERATION_LIMIT_REACHED`, 다음 UTC 자정의 `retry_at`과 초 단위 `Retry-After`를 반환한다.
- 429·timeout·공급자 5xx는 최초 포함 최대 3회, 30초·120초 간격으로 재시도한다. 안전 URL 차단·스키마 불일치·비용 상한·입력 오류는 자동 재시도하지 않는다. 600초 deadline에 도달하면 종료한다.
- 기존 DB job·lease worker를 확장한다. 외부 호출 중 DB 트랜잭션을 유지하지 않는다. 결과 반영 때 run ID, input version, lease token, 준비 상태가 모두 최신인지 검사한다. 취소·탈퇴·수정 이전 결과는 반영하지 않는다.

## 6. 운영 검토 명세

### 6.1 경쟁군

`SeedCohort`는 단계 `seed`와 목표 고객·해결 문제·구매 맥락·전환 난이도를 묶는 운영 기준이다. 업종명만으로 묶지 않는다. 필수 필드는 이름(80자), 위의 비교 필드, 포함 예시·제외 예시(각 1000자), 상태 `active/inactive`, 버전이다.

예시 개발 데이터는 `1인 사업자의 반복 콘텐츠 제작`(콘텐츠 초안 자동화, 가입·시험 필요)과 `개인 창작자의 온라인 포트폴리오 제작`(공개 작품 소개 페이지, 가입·시험 필요) 두 군이다. 실제 운영 초기값은 운영자가 등록하며 예시 데이터가 운영 DB에 자동 생성되어서는 안 된다.

운영자는 후보와 다른 군을 선택할 수 있으나 이유를 적어야 한다. 맞는 군이 없으면 군을 만들고 선택한다. 비교 기준을 변경하면 버전을 증가시키며 기존 제품 검토·승인 스냅샷은 바꾸지 않는다. 준비 집계는 `(cohort_id, cohort_version)`별로 구분한다. 활성 군은 최대 100개이며 101번째 활성화는 거절한다. unknown 전환 난이도의 군은 초안 관리만 가능하고 active로 만들 수 없다. 비활성화한 군은 신규 검토 승인·소재 승인에 사용할 수 없고, 기존 준비 완료 건에는 재검토 안내를 표시한다. 이름과 비교 기준이 달라진 기존 건을 새 버전으로 자동 이동하지 않는다. 군의 이름·비교 기준·상태 변경은 모두 version을 증가시킨다. 이후 생성·사용자 승인·최종 운영 승인에서는 제품 review의 군 버전과 현재 마스터 버전이 같아야 한다. 다르면 재검토가 필요하며 신규 완료 집계에서 제외한다. 기존 prepared 상태와 과거 완료 시각은 기록으로 유지하되 cohort_needs_review=true를 표시한다.

### 6.2 권한과 운영 UI

운영 도구는 기존 `/admin/`에 추가한다. 새 운영용 Next.js 앱은 만들지 않는다. Django 직원 세션·CSRF를 사용한다.

- `seed_reviewer` 그룹: 준비 건·원본 분석·승인 이미지 열람, 제품·소재 검토 결정, 공개 사유·내부 메모 입력.
- `seed_manager` 그룹: reviewer 권한 + 경쟁군 생성/변경/비활성화, 베타 계정 활성화.
- 광고주 계정 소유자가 직원이더라도 자기 준비 건은 심사할 수 없다. 다른 reviewer가 필요하다.
- 모델 기본 change form에서 상태·스냅샷·검토 결과를 직접 수정하지 못한다. 검토 전용 폼이 서비스 계층을 호출한다. bulk approve는 제공하지 않는다.

검토 대기함은 검토 종류, 요청 시각, 경과 시간, 제품명, 경쟁군 후보, 경고 수, 상태를 보여준다. 기본 정렬은 `requested_at ASC, id ASC`, 페이지 크기 25, 필터는 종류·경쟁군·상태다. 이메일·전화번호는 기본 목록에 노출하지 않는다.

### 6.3 제품 검토

검토 상세에는 사용자 입력, 실제 제품 URL, 수집 원문 근거, AI 가설·정책 경고, 경쟁군 후보가 보인다. 운영자는 다음 4개를 각각 `pass/fail`로 기록한다.

1. 공개 랜딩에 접근 가능하고 제품·제공자가 확인된다.
2. 지원하는 디지털 제품이며 제한 범주가 아니다.
3. 주요 기능·가격·혜택의 근거가 있고 권리 확인이 있다.
4. 선택 경쟁군의 고객·문제·구매 맥락과 비교 가능하다.

결정은 `approve / request_changes / reject`다. approve는 4개 모두 pass, 활성 경쟁군, 선택 이유(10~1000자)가 필수다. request_changes는 공개 사유(10~1500자), 수정 필드 목록(허용 입력 필드 중 1~10개)이 필수다. reject는 공개 사유와 코드 `unsupported_category / prohibited_product / unverifiable_product / rights_unresolved` 중 하나가 필수다.

운영자는 제품 정보 자체를 몰래 수정하지 않는다. 사용자 수정이 필요하면 보완을 요청한다. `rejected`는 해당 준비 건에서 재제출할 수 없다. 안내문은 `이 준비 건은 접수가 어렵습니다. 제품 내용을 변경했다면 이 건을 보관한 뒤 새로 준비해주세요.`다. 내부 메모(최대 3000자)는 사용자 API에 포함하지 않는다.

### 6.4 최종 소재 검토

사용자가 승인한 스냅샷 전체를 검토한다. 운영자는 선택 소재별로 사실·표현, 이미지 권리, 랜딩과 일치, 제공자 표시를 `pass/fail`로 기록한다. 모든 선택 소재가 통과해야 전체 approve가 가능하다.

request_changes에는 `return_to=creative` 또는 `return_to=product`와 공개 사유, 문제 소재 ID 목록(creative일 때 1개 이상)을 적는다. creative는 소재 수정 단계로, product는 제품 보완 단계로 돌린다. 어느 경우든 기존 사용자 승인은 전부 무효화한다. 일부만 조용히 제외하거나 운영자가 대체 소재를 승인하지 않는다. reject는 제한 제품·권리 문제로만 사용하고 제품 검토의 거절 코드·사유 규칙을 따른다.

최종 approve는 광고 정책 통과나 실제 게재를 보장하지 않는다. 문구는 `포투런 준비 검토 완료`로 표시한다. 수정이 없으면 이 검토를 위해 AI를 다시 호출하지 않는다.

### 6.5 운영 집계

Admin의 경쟁군 상세에 준비 완료 제품 수·승인 소재 수, 제품 검토 대기 수, 최종 검토 대기 수를 표시한다. 준비 완료 집계는 `prepared`이며 현재 입력/승인 버전이 유효한 건만 포함한다. 최소 캠페인 구성 조건을 충족했다는 배지나 자동 실행 버튼은 만들지 않는다.

## 7. 상태·버전·동시성 규칙

### 7.1 상태 전이표

다음에 없는 전이는 `409 INVALID_STATE`로 거절한다. AI 실행의 queued/running/retry 등 세부 상태는 `CreativeRun`에 유지하며 준비 상태와 구분한다.

| 현재 상태 | 사건·조건 | 다음 상태 | 부수 효과 |
| --- | --- | --- | --- |
| 없음 | 초안 저장 | `draft` | 제품·프로젝트·준비 건 원자 생성 |
| `draft/input_required/product_changes_requested` | 분석 요청 | `analyzing` | 입력 버전 스냅샷·분석 run 생성 |
| `analyzing` | 성공·필수 정보 충족 | `product_review_pending` | 제품 review 생성 |
| `analyzing` | 정보 부족·실패·취소 | `input_required` | 구체적 보완/재시도 사유 |
| `product_review_pending` | 운영 approve | `creative_editing` | 확정 경쟁군·승인 제품 review 참조 |
| `product_review_pending` | 운영 request_changes | `product_changes_requested` | 공개 보완 사유 저장 |
| `product_review_pending` | 사용자 요청 취소 | `draft` | pending review를 cancelled 처리 |
| `product_review_pending/creative_review_pending` | 운영 reject | `rejected` | 승인 무효화·거절 이력 |
| `creative_editing` | 생성·재생성·재합성 | `generating` | run/job 생성 |
| `generating` | 완료·일부 완료·실패·취소 | `creative_editing` | 성공 revision만 반영 |
| `creative_editing` | 1~3개 일괄 승인 | `creative_review_pending` | 승인 batch·스냅샷·최종 review 생성 |
| `creative_review_pending` | 운영 approve | `prepared` | 준비 완료 시각 저장 |
| `creative_review_pending` | 운영 보완 `creative` | `creative_editing` | batch 전체 취소 |
| `creative_review_pending` | 운영 보완 `product` | `product_changes_requested` | batch·제품 검토 효력 취소 |
| `creative_review_pending/prepared` | 사용자 승인 취소 | `creative_editing` | batch 전체 취소·완료 집계 제외 |
| `creative_editing/prepared` | 제품 정보 수정 시작 | `draft` | 제품 검토·모든 승인 무효화 |
| `creative_editing/prepared` | 운영 제품 재검토 요청 | `product_review_pending` | 기존 검토 효력·batch 취소, 새 제품 review 생성 |
| 모든 보관 전 상태 | 사용자 보관·탈퇴 시작 | `archived` | 작업 취소·pending review 취소·승인 철회 |

`generating/analyzing` 중 입력 편집은 막는다. 취소가 서버에 반영된 후 편집한다. 검토 대기 중 편집도 요청 취소가 선행되어야 한다. `rejected`는 보관만 가능하고 `archived`는 읽기 전용이다. 입력 저장은 허용된 입력 상태를 유지하며, 문구 무변경 저장도 상태를 바꾸지 않는다. 보관 복원은 이번 범위에서 제외한다.

### 7.2 무효화 기준

- 제품명·URL·제공자·제품 설명·고객·가격·혜택·제작 방향·참고 이미지 변경은 `input_version += 1`이다. 같은 값 저장은 버전을 증가시키지 않는다. 제품 검토 효력, 선택한 모든 준비 승인, 준비 완료를 무효화한다. 과거 기록은 남긴다. current_product_review/current_batch 포인터는 null로 해제하고 prepared_at은 null로 되돌린다. 과거 완료 시각은 SeedEvent에 남는다. 이전 입력 버전의 revision은 stale로 표시해 선택·승인을 막고, 재검토 후 generate는 새 입력 버전의 슬롯을 생성할 수 있다. 승인된 review의 과거 status를 cancelled로 덮어쓰지 않는다.
- 소재 문구·이미지·가설 변경은 새 `CreativeRevision`이며 입력 버전은 유지한다. 소재 검토 대기/준비 완료에서 먼저 batch를 취소해야 변경할 수 있다. 새 선택 집합은 항상 다시 승인한다. batch 철회는 모든 CreativeApproval의 revoked_at/revoke_reason도 함께 갱신하고 current_batch/prepared_at을 비운다. 제품 review가 유효하면 그 포인터는 유지한다.
- 경쟁군 변경이 필요하면 운영자가 사용자 공개 사유와 함께 `reopen_product_review`를 실행한다. 기존 승인·제품 검토를 무효화하고 현재 분석으로 새 제품 review를 만든다. 단순 cohort 마스터 수정으로 기존 결정을 덮어쓰지 않는다.
- 신규 준비 승인은 `scope=seed_preparation`, `expires_at=null`이다. 기존 집행 등록용 승인의 7일 만료 정책과 구별한다. 후속 집행 승인은 별도로 받아야 하므로 준비 승인의 시간 경과만으로 광고 실행 권한이 생기지 않는다.
- 계정 정지·재동의 필요 상태에서는 작업 실행·승인을 막고 사용자에게 기존 계정 복구 흐름을 제공한다. 이미 큐에 있는 작업도 공급자 호출 전 재확인한다. 읽기 허용 범위는 기존 계정 정책을 따른다.

### 7.3 충돌과 멱등성

모든 Seed 변경 API는 `Idempotency-Key: UUID`, 생성 외에는 `If-Match: "<lock_version>"`가 필수다. 성공하는 실질 변경마다 준비 건의 lock version을 1 증가시킨다. 신규 성공 응답은 최신 version과 ETag를 포함한다. 멱등 재전송은 최초 응답의 version/ETag를 재현하므로 클라이언트는 성공 후 상세를 다시 조회한다. worker의 최종 결과·운영 검토처럼 표시 내용이 바뀌는 작업도 같은 준비 lock version을 증가시킨다. 단순 job heartbeat는 증가시키지 않는다.

멱등 키 범위는 광고주·HTTP method·정규화된 경로·키다. 정규화 JSON 본문과 If-Match를 요청 해시로 저장한다. 같은 요청 재전송은 권한을 다시 확인한 뒤 최초 성공 status/body를 반환하며 작업·승인을 더 만들지 않는다. 같은 키로 다른 내용을 보내면 `409 IDEMPOTENCY_CONFLICT`, 처리 중이면 `409 REQUEST_IN_PROGRESS`와 2초 Retry-After다. 성공 기록은 24시간 보관한다. 기존 accounts.IdempotencyRecord를 확장·재사용하고 멱등 응답 조회는 If-Match 충돌 판정보다 먼저 수행한다. 이미지 multipart 요청은 정제 파일 hash·usage·권리 확인·If-Match를 해시 대상으로 사용한다. 입력 검증 실패는 성공 응답으로 캐시하지 않는다.

검토 결정은 준비 건과 pending review를 잠그고 상태·입력 버전·batch hash를 다시 확인한 트랜잭션 안에서 수행한다. 두 운영자가 동시에 승인하면 한 명만 성공하고 다른 쪽은 `409 REVIEW_ALREADY_DECIDED`다. 사용자의 취소가 먼저 반영되면 과거 탭의 운영 승인은 실패한다. 잠금 순서는 계정 → 준비 건 → 프로젝트 → review → 소재 ID 오름차순으로 통일한다.

## 8. 데이터 모델

기존 `accounts`, `growth`, `creative_agent`를 유지하고 준비·운영 도메인은 신규 Django 앱 `seed_preparation`에 둔다. 모든 신규 테이블은 UUID PK, `created_at/updated_at` UTC 필드를 기본으로 한다. 아래 JSON은 스키마 검증하며 사용자가 보낸 owner/status/hash를 신뢰하지 않는다.

| 모델 | 필드와 제약 |
| --- | --- |
| `SeedPreparation` | `advertiser` FK PROTECT, `product` FK PROTECT, `source_product` nullable FK PROTECT(10장 복사 원본), `project` OneToOne PROTECT, `status` enum(7장), `lock_version` positive int=1, `current_product_review` nullable FK SET_NULL, `current_batch` nullable FK SET_NULL, `last_error_code` varchar64, `prepared_at/archived_at/content_purged_at` nullable datetime |
| `SeedCohort` | `slug` varchar80 unique(생성 후 고정), `name` varchar80, `stage=seed`, `target_customer/problem/purchase_context` varchar500, `conversion_difficulty` enum, `include_examples/exclude_examples` varchar1000, `status`, `version` positive int=1 |
| `SeedReview` | `preparation` FK CASCADE, `kind=product/creative`, `status=pending/approved/changes_requested/rejected/cancelled`, `input_version`, `analysis_run` nullable FK PROTECT, `batch` nullable FK PROTECT, `subject_snapshot` JSON, `subject_hash` char64, `checklist` JSON, `cohort` nullable FK PROTECT, `cohort_snapshot` JSON, `reason_code` varchar64, `public_reason` varchar1500, `internal_note` varchar3000, `requested_fields` JSON array, `return_to` blank/product/creative, `problem_revision_ids` JSON array, `requested_at`, `decided_at` nullable, `decided_by` nullable user FK SET_NULL |
| `SeedApprovalBatch` | `preparation` FK CASCADE, `sequence` positive int, `input_version`, `product_review` FK PROTECT, `snapshot` JSON, `snapshot_hash` char64, `approved_by` user FK SET_NULL nullable, `approved_at`, `revoked_at` nullable, `revoke_reason` varchar64 |
| `SeedApprovalItem` | `batch` FK CASCADE, `approval` OneToOne FK PROTECT, `slot` int1..3 |
| `SeedEvent` | `preparation` FK CASCADE, `actor_kind=user/staff/system`, `actor` nullable user FK SET_NULL, `event_type` varchar64, `from_status/to_status`, `input_version`, `batch_id/run_id/review_id` nullable UUID, `reason_code` varchar64, `dedupe_key` varchar160 unique, `occurred_at` UTC. URL·원문·이미지는 저장하지 않음 |

추가 필드는 `AdvertiserAccount.seed_preparation_enabled` bool=false, `CreativeApproval.scope` enum=`legacy_registration/seed_preparation`(기존 행은 전자), `CreativeProject.manual_input.provider_name`이다. SeedPreparation 역참조로 프로젝트 용도를 구분하고 별도 중복 플래그는 만들지 않는다.

DB 제약:

- product마다 status != archived인 SeedPreparation은 유일하다. project/product/advertiser의 소유자가 일치하는지도 서비스 계층에서 검증한다.
- preparation마다 pending SeedReview는 최대 1개다. product review는 analysis_run 필수·batch 없음, creative review는 batch 필수다.
- preparation마다 revoked_at이 null인 batch는 최대 1개다. `(preparation, sequence)`, `(batch, slot)`은 유일하다.
- 같은 batch에서 같은 revision을 중복 선택할 수 없다. 선택 수 1~3, slot 1~3, 입력 버전 일치를 트랜잭션 안에서 검사한다.
- prepared 전이에는 유효한 제품 review, 유효 batch, 해당 batch를 approved한 creative review가 모두 필요하다. prepared_at만으로 완료를 판정하지 않는다.
- 주요 인덱스는 preparation `(advertiser, status, updated_at)`, review `(status, kind, requested_at)`, event `(preparation, occurred_at)`이다.

제품 입력의 정본은 CreativeProject.source_url/manual_input이다. growth.Product의 name/url/description은 같은 트랜잭션에서 동기화한다. 신규 Seed 제품은 receipt_enabled=false이며 공개 선정 상태를 selected로 바꾸지 않는다. Seed 준비가 연결된 제품의 수정은 보관 여부와 관계없이 준비 경로로만 처리한다. 기존 growth 제품 수정 API는 `409 USE_SEED_WORKFLOW`를 반환한다. `/matches`, 공개 접수 링크 등 모든 공개 조회에서 Seed 전용 신규 제품을 제외한다.

### 8.1 준비 승인 스냅샷

SeedApprovalBatch.snapshot에 아래 값을 저장한다. items는 slot 오름차순이며 기존 canonical_json()과 SHA-256으로 hash를 계산한다. URL이나 이미지를 나중에 조회해 승인 내용을 다시 구성하지 않는다.

```json
{
  "schema_version": 1,
  "scope": "seed_preparation",
  "preparation_id": "UUID",
  "product_id": "UUID",
  "input_version": 3,
  "product": {
    "name": "예시 제품",
    "provider_name": "예시 제공자",
    "url": "https://example.com/product"
  },
  "product_review_id": "UUID",
  "cohort": {
    "id": "UUID", "version": 1, "name": "1인 사업자의 반복 콘텐츠 제작",
    "stage": "seed", "target_customer": "1인 사업자",
    "problem": "콘텐츠 제작 시간 부족", "purchase_context": "홍보 문구 준비",
    "conversion_difficulty": "medium"
  },
  "stage": "seed",
  "budget_notice": {
    "version": "seed-preparation-v1", "currency": "KRW",
    "unit_amount": 10000, "selected_count": 1, "total_amount": 10000,
    "charged_amount": 0, "is_payment_authorization": false
  },
  "notice_version": "seed-preparation-2026-09.v1",
  "confirmations": {
    "facts": true, "rights": true,
    "future_visibility_notice": true, "preparation_only": true
  },
  "items": [{
    "slot": 1, "revision_id": "UUID", "revision_hash": "SHA256",
    "payload": {}, "asset_id": "UUID", "asset_sha256": "SHA256",
    "asset_width": 1440, "asset_height": 1800,
    "destination_url": "https://example.com/product"
  }]
}
```

예시의 UUID/SHA256은 자리표시자다. payload는 예시에서만 생략했으며 실제 저장 시 CreativePayload 전체를 넣는다. 각 CreativeApproval에는 해당 item과 공통 제품·경쟁군·고지를 포함하는 snapshot을 저장한다. batch는 전체 선택 집합을 고정한다.

기존 approve_draft의 프로젝트 내 다른 승인을 모두 취소하는 처리를 그대로 사용하지 않는다. Seed 전용 서비스로 최대 3개 승인을 일괄 생성하고 1개라도 검증에 실패하면 모두 rollback한다. 승인 파일은 유효 참조가 있는 동안 purge에서 보호하고, 변경 이미지는 별도 asset으로 저장한다.

## 9. API 계약

### 9.1 공통 응답과 권한

아래 접두 경로는 `/api/advertiser/seed-preparations/`다. 기존 AdvertiserSessionAuthentication·CSRF·필수 동의 검사를 재사용한다. 본인의 advertiser로 queryset을 좁힌 뒤 ID를 찾는다. 타인 ID와 없는 ID는 같은 404다. 직원이어도 사용자 API에서 소유권을 우회하지 못한다.

목록·이력 외 성공 응답은 `{preparation: PreparationDetail, run: RunSummary|null}`다. PreparationDetail은 아래 필드를 반환한다. private 데이터 응답은 모두 `Cache-Control: private, no-store`다.

| 필드 | 타입·내용 |
| --- | --- |
| `id/product_id/project_id` | UUID 문자열 |
| `status` | 7장의 상태 enum |
| `lock_version/input_version` | 1 이상의 정수 |
| `product_input` | 4.2의 url·manual_input 및 권리 확인 버전/시각 |
| `current_run` | `{id,kind,status,stage,missing_fields,warnings,error_code,ready_count,started_at,completed_at,next_poll_after_ms}` 또는 null |
| `cohort` | 제품 검토 시점 경쟁군 snapshot 또는 null |
| `cohort_needs_review` | 비활성화 또는 현재 마스터 버전과 불일치하면 true |
| `drafts` | 최대 3개 `{id,slot,current_revision,selectable,unselectable_reason}` |
| `current_revision` | `{id,number,input_version,payload,status,content_hash,validation,final_asset}` 또는 null |
| `final_asset` | `{id,sha256,width,height,status,content_url}` 또는 null |
| `active_batch` | `{id,snapshot_hash,approved_at,items,budget_notice}` 또는 null |
| `current_review` | `{id,kind,status,requested_at,decided_at,public_reason,requested_fields,problem_revision_ids,return_to}` 또는 null |
| `public_history` | `{id,event_type,occurred_at,public_reason}` 최근 50개 |
| `allowed_actions` | 현재 허용된 API 동작 이름 배열 |
| `updated_at/prepared_at/archived_at` | ISO 8601 UTC, 미발생 시 null(단 updated_at 필수) |

allowed_actions는 `update/analyze/cancel_run/cancel_review/generate/edit_draft/regenerate/approve/revoke_approval/edit_product/archive` 중 서버가 계산한다. 프론트는 이를 사용하되 서버도 요청 시 다시 검사한다. current_review와 public_history에는 내부 메모나 운영자 식별자를 포함하지 않는다. run의 missing_fields/warnings는 5장의 구조화 object 배열이며 기존 TypeScript의 string[] 정의를 사용하지 않는다.

### 9.2 사용자 엔드포인트

| Method·상대 경로 | 입력 | 성공·검증 |
| --- | --- | --- |
| GET 기본 경로 | `status` 선택, `include_archived=false`, `cursor` 선택 | 200 `{items,next_cursor}`, 20개, 4.1의 목록 필드만 반환 |
| POST 기본 경로 | `{product_id?:UUID,url,manual_input,rights_attested:true,rights_notice_version}` | 201 draft. 제품·프로젝트·준비 건 저장, AI 실행 없음 |
| GET `{id}/` | 없음 | 200 상세 공통 응답, ETag |
| PATCH `{id}/` | `{url?,manual_input?,rights_attested?,rights_notice_version?}` | 200. draft/input_required/product_changes_requested만. manual_input은 지정 키만 갱신, 미정의 키 거절 |
| POST `{id}/analyze/` | `{expected_input_version}` | 202 analyzing와 run. 5장의 실행 조건 검사 |
| POST `{id}/cancel-run/` | `{run_id}` | 200. 즉시 DB cancel, 늦게 온 결과 무효 |
| POST `{id}/cancel-review/` | `{review_id}` | 200. 제품 검토는 draft, 소재 검토는 batch 취소 후 creative_editing |
| POST `{id}/generate/` | `{expected_input_version}` | 202. 제품 검토 유효 필수. 현재 input_version에서 성공한 소재가 하나라도 있으면 409, 개별 재생성 사용 |
| PATCH `{id}/drafts/{draft_id}/` | `{base_revision_id,copy?,image_copy?}` | 202 재합성 run, 무변경은 200. 최신 revision 일치 필수 |
| POST `{id}/drafts/{draft_id}/regenerate/` | `{base_revision_id:UUID|null,scope,instruction?}` | 202. revision이 없는 실패 slot만 null 허용. scope는 copy/image/concept |
| POST `{id}/approve/` | 아래 예시 | 201. batch와 최종 review 원자 생성 |
| POST `{id}/revoke-approval/` | `{batch_id,reason:string(1..300)}` | 200. creative_review_pending/prepared만, 전체 item 철회 |
| POST `{id}/edit-product/` | `{confirm_invalidation:true}` | 200 draft. creative_editing/prepared에서 제품 편집으로 복귀 |
| POST `{id}/archive/` | `{confirm:true}` | 200 archived. 이미 보관이면 동일 결과 |
| GET `{id}/history/` | `cursor` 선택 | 200 `{items,next_cursor}`, 공개 이력 50개씩 |

입력 본문의 manual_input 키는 4.2의 필드에 한정하고 url은 최상위에 둔다. 권리 고지 버전은 `creative-assets-2026-09.v1`을 사용한다. 현재 버전과 다르면 409로 재확인한다. 제품 입력/이미지 변경 후 다음 analyze 요청 전에는 권리 체크를 다시 받아 최신 입력에 귀속한다.

목록 cursor는 마지막 updated_at/id, 이력 cursor는 occurred_at/id를 담는 서버 서명 불투명 문자열이다. 잘못된 cursor는 400이다. 목록은 정렬 값 변경으로 재조회 시 중복될 수 있으므로 클라이언트는 ID로 합치고, 화면 복귀 시 첫 페이지를 새로 받는다.

업로드·삭제·이미지 조회는 기존 `/api/advertiser/creative-projects/{project_id}/assets/`, `.../assets/{asset_id}/`, `.../assets/{asset_id}/content/`를 재사용한다. Seed에서는 입력 편집 상태·소유권·If-Match·3개 제한을 추가 검사한다. 업로드/삭제도 준비 lock version을 갱신하고 응답에 최신 preparation을 추가한다. 입력 편집 상태는 draft/input_required/product_changes_requested다. 소재 편집 단계에서 참고 이미지를 바꾸려면 먼저 edit-product를 호출해야 한다. Admin에는 전용 직원 권한 이미지 view를 제공한다.

승인 요청 예시(UUID 문자열은 자리표시자):

```http
POST /api/advertiser/seed-preparations/{id}/approve/
If-Match: "12"
Idempotency-Key: 54f4237d-c132-43cc-9e34-087c31c76273
Content-Type: application/json
```

```json
{
  "expected_input_version": 3,
  "revision_ids": ["UUID-1", "UUID-3"],
  "product_review_id": "UUID",
  "notice_version": "seed-preparation-2026-09.v1",
  "confirmations": {
    "facts": true, "rights": true,
    "future_visibility_notice": true, "preparation_only": true
  }
}
```

서버는 revision을 slot순으로 정렬하고 최신 revision·입력 버전·권리·asset 실제 존재/hash·유효한 제품 review·활성 경쟁군과 버전 일치를 검사한다. 금액·owner·scope·hash·시각은 서버에서 결정한다. 구버전 고지는 409, 미완료 체크는 400이다. 클라이언트가 금액 등 미정의 키를 보내면 400으로 거절한다.

### 9.3 운영 조작 계약

Admin의 POST 폼은 `review_id/expected_lock_version/subject_hash/decision/checklist/cohort_id/cohort_version/public_reason/internal_note/requested_fields/return_to/problem_revision_ids`를 받는다. decision별 필수 항목은 6장과 같다. 성공 시 상세로 303, 입력 오류는 400, 충돌은 409의 폼 오류로 표시한다. CSRF는 필수이며 GET으로 상태를 바꾸지 않는다.

제품 재검토 조작은 `preparation_id/expected_lock_version/public_reason`을 받고 creative_editing/prepared에서만 허용한다. 제품 review를 새로 만들고 현재 분석·입력을 고정한다. worker 처리 중·검토 대기·거절·보관은 409다.

### 9.4 오류와 폴링

오류는 기존 api_error와 동일한 `{error:{code,message,fields,request_id}}`다. message는 한국어, fields는 필드별 오류 또는 충돌의 최신 버전 등 안전한 정보다.

| HTTP | code | 프론트 처리 |
| --- | --- | --- |
| 400 | `INVALID_REQUEST/UNSAFE_URL/RIGHTS_REQUIRED` | 해당 입력 수정 안내 |
| 401 | `AUTH_REQUIRED` | 현재 경로의 return_to를 유지해 로그인 |
| 403 | `SEED_NOT_ENABLED/ACCOUNT_NOT_ACTIVE` | 이용 조건·기존 계정 복구 화면 |
| 404 | `NOT_FOUND` | 찾을 수 없음 화면 |
| 409 | `VERSION_CONFLICT/APPROVAL_STALE/REVIEW_ALREADY_DECIDED/NOTICE_STALE` | 최신 상세 조회 후 재확인. 자동 재승인 금지 |
| 409 | `ACTIVE_RUN_EXISTS/INVALID_STATE/COHORT_INACTIVE/COHORT_VERSION_CHANGED/PREPARATION_EXISTS/LIMIT_REACHED` | 현황과 다음 행동 안내 |
| 409 | `IDEMPOTENCY_CONFLICT/REQUEST_IN_PROGRESS` | 다른 내용이면 새 요청, 처리 중이면 잠시 후 조회 |
| 428 | `PRECONDITION_REQUIRED` | 헤더 누락. 다시 불러오기 안내 |
| 413/415 | `FILE_TOO_LARGE/UNSUPPORTED_MEDIA_TYPE` | 파일 다시 선택 |
| 429 | `GENERATION_LIMIT_REACHED` | fields.retry_at과 Retry-After로 재시도 시점 표시 |
| 503 | `AI_UNAVAILABLE` | 입력 저장 유지, 나중에 생성 재시도 |

analyzing/generating은 처음 30초까지 3초, 2분까지 5초, 이후 10초 간격으로 상세를 조회한다. 검토 대기는 30초 간격이다. 탭이 숨겨지면 멈추고 복귀 시 즉시 조회한다. 완료·입력 대기·거절·보관에서는 자동 조회를 멈춘다. 네트워크 오류가 나도 기존 데이터를 유지하고 3회 연속 실패 시 연결 오류와 수동 재시도를 표시한다. WebSocket·SSE는 추가하지 않는다.

## 10. 기존 기능 연결과 마이그레이션

| 현재 구현 | Phase 1 처리 |
| --- | --- |
| accounts 인증·동의·탈퇴 worker | 재사용, 준비 데이터 권한 검사와 삭제 연결 |
| growth.Product/Experiment/Visit | Product만 연결, Experiment/Visit을 준비 상태나 가상 성과로 사용하지 않음 |
| creative_agent source/run/job/asset/draft/revision | 재사용, 분석 전용·검토 후 생성·실행 입력 스냅샷 참조 추가 |
| 기존 approve_draft | 레거시 유지, Seed는 일괄 승인 서비스 사용 |
| CreativeRegistration·Meta publisher | Seed에서는 호출하지 않음. 준비 승인을 넘기면 403 PREPARATION_ONLY_APPROVAL |
| 기존 creative 화면 | 공통 컴포넌트 재사용, Seed project의 구 상세 URL은 새 상세로 이동 |
| 사용자 Meta 연결·등록 UI | Seed 내비게이션에서 제거, 새 사용자에게 연결을 요구하지 않음 |
| 기존 Meta 보고·연결 해제·삭제 callback | 기존 데이터 유지용으로 보존, Seed 목록과 분리 |
| /find·익명 submissions | 기존 용도 유지, Seed 진입에 사용하지 않음 |

마이그레이션은 테이블·필드 추가 방식이다. 과거 Product.status나 CreativeApproval을 준비 완료로 자동 변환하지 않는다. 기존 제품에서 준비를 시작할 때는 제품 입력을 복사하고 권리 확인·분석·검토·승인을 새로 한다. 기존 소재·승인을 자동 이관하지 않는다.

기존 제품은 과거 공개 상태·실험과 충돌할 수 있으므로 원래 Product를 Seed 전용으로 바꾸지 않는다. POST의 product_id는 **복사 원본**이다. 소유권을 검증한 뒤 새로운 비공개 Product를 만들고 새 준비 건에 연결한다. 같은 원본의 중복 복사는 `SeedPreparation.source_product` nullable FK PROTECT로 추적하고 보관 전 `(advertiser, source_product)` 조건부 unique를 추가한다. API 응답의 product_id는 새 제품 ID다. 원본 데이터는 수정하지 않는다.

Seed에 연결된 project의 구 runs/edit/regenerate/approve/archive/update API는 `409 USE_SEED_WORKFLOW`로 막는다. 허용된 기존 asset 조작도 공통 Seed 서비스를 사용한다. 구 registration 생성/export/publish/retry는 Seed project/approval이면 서버와 worker 양쪽에서 거절한다. 화면을 숨기는 것만으로 검토 우회를 방지했다고 판단하지 않는다.

이번 단계에서 기존 Meta 광고를 중지·삭제하지 않는다. 레거시 중단이나 포투런 공용 계정으로 이전하는 운영 작업은 후속 단계에서 다룬다.

## 11. 보관·삭제·운영 관측

- 보관은 즉시 삭제가 아니다. 미처리 job/review를 cancel하고 batch를 revoke한다. 보관 후 30일이 지나면 소재·수집 원문·분석·입력·snapshot을 삭제 대상으로 만든다. 화면에 보관 시점부터 삭제 예정일을 표시한다.
- 탈퇴는 기존 계정 정리 시점에 맞춘다. purge_for_user와 같은 경로에서 Seed 입력, review 공개·내부 메모, snapshot, 경쟁군 snapshot을 비우고 승인과 작업을 무효화한다. 파일은 기존 삭제 job에 넣는다. 탈퇴 사용자에게 삭제 전까지 자료 접근을 계속 허용하지 않는다.
- 통상 유효한 준비 건은 보관한다. 무효화된 승인도 검토 이력에 필요한 이미지는 해당 준비 건의 보관/탈퇴 삭제 시점까지 유지한다. 유효한 준비 건의 참조 파일이 일반 creative purge로 먼저 지워지지 않도록 보호한다.
- PROTECT로 연결된 구조 행은 필요하면 상태·시각·무의미한 ID만 남기고 JSON·자산·개인정보를 삭제한다. Product/Project에 복사된 입력도 함께 정리하되 source_product인 기존 원본은 보관 정리에 포함하지 않는다. 탈퇴 시 원본은 기존 계정 정리 정책을 따른다.
- 삭제는 재실행 가능하게 만든다. DB 참조만 지우고 파일이 남는 경우를 기록한다. 삭제 후 화면에는 상태·시각만 남기고 URL·메모·이미지는 반환하지 않는다. SeedPreparation에 `content_purged_at` nullable datetime을 추가한다.
- `seed_preparation_health` 관리 명령을 추가한다. worker 마지막 처리 시각, 가장 오래된 pending job의 경과 시간, 오류 코드별 run 수, 검토 대기 시간, 준비 완료 건수를 출력한다. 30분 넘은 pending job이 있으면 종료 코드 1, 정상이면 0이다. 외부 모니터링 서비스는 추가하지 않는다.
- queued가 2분을 넘으면 화면에 `처리가 지연되고 있어요. 잠시 후 다시 확인해주세요.`를 표시한다. 검토 대기 24시간 초과는 Admin에서 강조하되 자동 승인하지 않는다.
- SeedEvent는 성공 트랜잭션에서 기록한다. event_type은 `created/analysis_started/analysis_finished/product_review_requested/product_review_decided/generation_started/generation_finished/approval_submitted/approval_revoked/creative_review_decided/prepared/archived`다. dedupe_key는 `preparation_id:event_type:run_id 또는 review_id 또는 batch_id`로 만들며 단발 created/archived는 preparation_id:event_type만 사용한다.

## 12. 구현 순서와 검증

### 12.1 구현 순서

아래는 같은 Phase 1 내부의 작업 순서다. 한 항목만 끝난 상태를 첫 단계 출시 완료로 보지 않는다.

1. **도메인과 계약**: 모델·마이그레이션·상태 전이·소유권·입력 검증·스냅샷·구 API 우회 방지.
2. **분석과 제품 검토**: analysis-only run, AnalysisV2, 경쟁군 추천, Admin 경쟁군·제품 검토, 입력 보완·재검토.
3. **소재와 일괄 승인**: 검토 결과로 생성, revision 수정·재생성, 1~3개 승인, 최종 검토, 무효화·파일 보호.
4. **사용자 흐름 연결**: 목록·입력·상세·비교·승인·이력, 기존 진입 변경, 반응형과 오류 복구.
5. **운영과 마무리**: 삭제·관측·예시 데이터·전체 사용자 여정 확인, 기능 플래그를 통한 제한 공개 준비.

### 12.2 필수 수용 시나리오

| ID | 조건·행동 | 합격 기준 |
| --- | --- | --- |
| A01 | 미로그인 준비 시작→로그인→입력 | 신규 준비 화면 복귀, 본인 소유로 저장 |
| A02 | URL→분석→제품 검토 통과→3개 생성→1·3 승인→최종 통과 | prepared, 승인 2개, 안내 20,000원, 결제 0, Meta 쓰기 0 |
| A03 | 3개 모두 선택 | 3개 승인이 동시에 유효, 뒤의 승인이 앞의 승인을 취소하지 않음 |
| A04 | 2개 생성 실패·1개 성공 | 성공한 1개만으로 승인 가능, 실패 슬롯 재시도가 성공 슬롯을 바꾸지 않음 |
| A05 | URL 수집 실패·설명 부족 | input_required, 입력 유지, 보완 후 새 버전 검토 요청 |
| A06 | 제품 보완/거절 | 공개 사유 표시, 보완은 재분석 가능, 거절은 재제출 불가 |
| A07 | 최종 검토 creative/product 보완 | 각각 올바른 단계로 이동, 승인 전체 무효, product 보완은 제품 검토도 무효 |
| A08 | prepared에서 URL 수정 시작→저장 | 완료 해제, 검토·승인 무효, 과거 snapshot 불변, 재분석 필요 |
| A09 | prepared 승인 취소→문구 수정→재승인 | 새 revision/batch, 과거 승인·이미지 이력 식별 가능 |
| A10 | 승인 응답 유실→같은 키 재요청 | batch/review 각 1개, 최초와 같은 성공 결과 |
| A11 | 두 탭 수정·운영 동시 승인·취소와 승인 경쟁 | 한 요청만 성공, 나머지 409, 오래된 버전으로 완료 불가 |
| A12 | 타인 준비/asset/revision ID 접근 | 404, 타인 정보 미노출 |
| A13 | 구 제품/creative/registration API 직접 호출 | 검토 우회·개별 승인·Meta 등록 불가 |
| A14 | 제품 승인 전 generate·미체크 승인·구 고지 제출 | 409/400 거절, 작업·승인 생성 없음 |
| A15 | 내부 URL·내부 주소로 redirect·거대/위장/움직이는 이미지 | 안전하게 거절, 내부 자원 접근 없음 |
| A16 | worker 재시작·취소 후 늦은 결과 | lease 복구, 중복 반영 없음, 구 결과로 상태 복원 없음 |
| A17 | 하루 10회 초과·동시 실행·AI 비활성 | 429/409/503, 저장 입력 유지, 비용 상한 유지 |
| A18 | 경쟁군 비활성/버전 변경 | 신규 승인 차단, 기존 snapshot 불변, 버전별 집계·재검토 안내 |
| A19 | 처리 중 보관·탈퇴·기한 purge | 작업 취소, 승인 무효, 정책에 맞춰 파일·입력 삭제 |
| A20 | 375/768/1440px와 키보드만으로 전체 조작 | 가로 넘침·문구 잘림 없이 선택·오류·이미지 확인 가능 |
| A21 | 외부 AI·Meta 키 없이 예시·테스트 실행 | 유료 외부 호출 없이 검토·소재·모든 주요 상태 재현 |
| A22 | 플래그 비활성·기존 Meta/계정 기능 회귀 확인 | Seed 생성 중지·기존 조회 가능, 기존 기능·데이터 유지 |
| A23 | 기존 공개 제품을 원본으로 준비 시작 | 비공개 제품 복제, 원본 공개 상태·실험 불변, 중복 원본 신청 차단 |

### 12.3 테스트와 실행 기준

- Django 테스트: 상태 전이, 스냅샷 hash, 소유권 분리, DB 제약, 동시성, 일괄 rollback, 승인 무효화, purge 보호, worker 복구를 검증한다. 실제 잠금 경쟁은 PostgreSQL의 TransactionTestCase로 확인한다.
- AI는 fake provider로 정상/정보 부족/정책 경고/timeout/이미지 일부 실패를 재현한다. 크롤링은 HTTP·DNS fixture를 사용한다. 유료 API나 실제 Meta 쓰기로 CI를 수행하지 않는다.
- 프론트는 typecheck/build와 브라우저 확인을 병행한다. A02·A05·A07·A08·A10·A20을 끝까지 확인하고, 구조화 오류·경고가 정상 표시되는지 검사한다.
- `seed_preparation_demo` 관리 명령을 추가한다. 로컬에서만 주요 상태와 슬롯 3개의 이미지를 만들고 DEBUG=false에서는 거절한다. 외부 키, 실존 기업, 개인정보를 fixture에 넣지 않는다. 결정적 fixture를 사용해 운영 검토는 실제 서비스 계층으로 재현한다.
- 최초 환경은 `just setup`, 일반 실행은 `just up`이다. 구현 중 영향 범위 테스트, 구현 완료 시 `just check`를 실행한다. 운영 이미지·배포 구성이 바뀌면 `scripts/test-production`도 실행한다. 기획 문서만 작성하는 작업에는 유료 호출이나 운영 작업이 필요 없다.

## 13. 완료 판정과 후속 단계 인계

Phase 1 출시 조건은 A01~A23 충족, 일반 사용자와 별도의 운영자가 A02 완주, 전체 검증 통과다. 화면·API·worker 어디에서도 Seed 준비 승인만으로 결제나 Meta 쓰기가 발생하면 미완료다.

제품 검증 지표는 다음과 같이 고정한다. 기간은 준비 건 created_at의 UTC 반개구간 `[from,to)`, 기본 최근 30일이다. 예시 데이터 계정 ID는 제외하며 보관·거절 건도 분모에 포함한다. 데모 명령은 예시 계정 ID를 출력하며 지표 명령의 `--exclude-advertiser` 반복 인자로 제외한다. 기간 내 건에 속한 run/review/event를 조회 실행 시점까지 집계한다. 삭제된 원문은 지표 복원을 위해 다시 저장하지 않는다.

| 지표 | 계산 |
| --- | --- |
| 첫 승인 소요 시간 | 최초 approval_submitted - created, 완료 표본의 중앙값·표본 수 |
| 제품/최종 검토 대기 시간 | 결정된 각 review의 decided_at - requested_at, 종류별 중앙값·표본 수 |
| 분석 부족률 | CONTENT_INSUFFICIENT로 끝난 analyze_only run / cancelled를 제외한 종료 analyze_only run |
| 소재 생성 성공률 | ready 또는 partial인 생성 run / cancelled를 제외한 종료 생성 run. generate_from_review/copy/image/concept 대상, render 제외 |
| 준비 완료율 | 한 번이라도 prepared 이벤트가 있는 준비 건 / 기간 내 만들어진 준비 건 |
| 경쟁군별 현재 공급 | 현재 prepared이며 유효한 승인·검토를 가진 제품/소재 수, cohort_id/version별 |

위 지표는 `seed_preparation_metrics --from ... --to ...` 관리 명령에서 JSON으로 출력한다. 비율은 분자·분모를 함께 반환하고 분모 0이면 값 null이다. 별도 분석 대시보드나 외부 분석 SDK는 추가하지 않는다. 적은 표본에 임의 성공 기준이나 광고 성과 판정을 붙이지 않는다.

다음 단계는 `결제·광고 잔액 원장 → 포투런 공용 Meta 계정의 Seed 공동 집행·중지·정산 → 방문 추적·성과 평가`의 의존 순서로 별도 명세한다. 이번 단계에서는 소유자·제품 ID, 입력 버전, 경쟁군 ID/버전, 승인 batch와 소재 스냅샷, 권리 확인·공개 고지 이력, 운영 검토 결과를 인계한다.

후속 단계는 실제 집행 소재와 새 참가 조건을 다시 보여주고 승인받아야 한다. 결제 성공·잔액 예약 후에만 참가 단위를 만든다. 준비 건·안내 금액·준비 승인 ID를 주문이나 결제 승인으로 취급하지 않으며 준비 완료를 근거로 자동 결제·자동 집행하지 않는다.
