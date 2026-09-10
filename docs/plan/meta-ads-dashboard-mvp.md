# Meta 광고 연결·성장 실험 대시보드 MVP 구현 명세

- 작성일·자료 확인일: 2026-09-10
- 코드 기준: `main`의 `a86549b`, Django 5.2/DRF + PostgreSQL 17 + Next.js 16/React 19
- 목적: 광고주가 **얼마를 썼는지, 관심이 제품 이동까지 이어졌는지, 다음에 무엇을 점검할지** 이해하도록 만든다.
- 문서 상태: 구현 계획. 현재 Meta 연결은 구현되어 있지 않다. 아래 P0가 첫 배포 범위이며 P1/P2는 구현하지 않는다.
- 기본 원칙: 카카오 서비스 로그인 유지, Meta는 광고 데이터 접근 동의로만 연결, 조회 전용, 제품·실험 단위 권한, 출처·기간·집계 완전성 표시.
- 이 문서의 상태값·보유기간·동기화 주기·판단 임계값은 포투런의 설계 결정이다. Meta가 보장하는 정책이나 성과 기준으로 해석하지 않는다.

## 1. 조사 결론과 제품 방향

### 1.1 API가 있는가

**있다. Meta Marketing API로 광고 계정·캠페인 등을 조회하고, Insights API로 광고 통계를 가져올 수 있다.** Meta가 배포하는 Postman 컬렉션과 공식 Python Business SDK에서 해당 인터페이스를 확인했다. 광고주가 포투런에 접근 권한을 부여한 자산을 대상으로 사용한다. 공개 광고 검색 API를 광고주 실적 수집에 사용하는 구조가 아니다. [S1][S2][S3][S4]

첫 버전은 필요한 광고 읽기 권한 `ads_read`를 기준으로 구성한다. 광고 생성·예산 변경·중지 권한 `ads_management`, Page 통계용 권한 등을 편의상 함께 요구하지 않는다. 다른 광고주의 자산을 서비스에서 읽기 위한 권한 접근 수준 심사는 개발자 자신의 계정을 읽는 테스트와 다르다. [S1]

2026년 공식 공지는 기존 `Ads Management Standard Access` 기능을 `Marketing API Access Tier`로 부르도록 안내한다. **권한별 심사와 API 사용량 등급을 별개로 관리**한다. 최신 App Dashboard에 표시되는 자격·심사 조건을 출시 전에 확인하며, 예전 튜토리얼의 명칭이나 호출 한도를 하드코딩하지 않는다. [S7]

### 1.2 광고주에게 전달할 핵심 가치

| 광고주의 질문 | 첫 화면의 답 | 다음 행동 |
| --- | --- | --- |
| 얼마를 썼나요? | 선택 기간 Meta 집행액, 출처·최종 반영 시각 | Meta 광고 관리자에서 집행 확인 |
| 관심을 끌었나요? | 링크 클릭 수와 링크 CTR/CPC | 소재·메시지 점검 |
| 제품을 보러 갔나요? | 포투런 실험 링크 방문→질문 완료→추천→제품 이동 | 질문·타깃 적합성·추천 문구 점검 |
| 목표에 가까운가요? | 참고용 제품 이동당 비용과 운영자가 정한 목표 | 목표 초과 근거 확인 |
| 믿을 수 있는 수치인가요? | 집계 범위·누락·최근 갱신·측정 시작일 | 재연결·동기화 재시도·링크 점검 |

가장 먼저 구현할 결과 지표는 **포투런 제품 이동 수 및 참고용 제품 이동당 비용**이다. 실제 외부 제품의 가입·구매를 측정하는 기능은 현재 없으므로 제품 이동을 가입/구매 전환이라 부르지 않는다. Meta 클릭과 포투런 방문도 서로 다른 측정값이다.

### 1.3 P0의 명시적 제한

1. 작업 공간당 Meta 사용자 연결 1개, 선택 광고 계정 1개. 광고 계정은 포투런 작업 공간 하나에만 귀속한다.
2. 최초 지원 계정은 `currency=KRW`, `timezone_name=Asia/Seoul`. 다른 통화·시간대는 선택 단계에서 지원 예정 안내. 기존 원화 예산과 일 경계를 안전하게 맞추기 위한 제한이다.
3. 실험 1개 ↔ Meta 캠페인 1개. 캠페인은 한 제품 전용으로 사용하고 다른 실험으로 재사용하지 않는다. 캠페인의 모든 광고가 같은 포투런 실험 링크를 사용해야 한다.
4. 광고주가 자신의 작업 공간에 사용할 권한이 있는 광고 계정을 직접 연결한다. 운영 대행도 **고객별로 분리된 광고 계정**을 이 방식으로 연결할 수 있을 때만 P0를 사용한다.
5. 포투런 운영자의 공용 광고 계정으로 여러 고객을 집행하는 방식은 P0 자동 연결 대상이 아니다. 계정 전체 캠페인 목록을 고객에게 보여주면 다른 고객 정보가 노출되므로 기존 수동 실적 운영을 유지한다. P1에 운영자 자격 증명과 고객별 캠페인 허용 목록을 별도로 만든다.
6. 과거 90일 Meta 실적을 가져오고, 화면 조회는 한 번에 최대 90일. 과거 포투런 데이터는 실제 존재하는 구간만 표시한다.
7. P0에는 캠페인 단위 집계만 있다. 광고 세트·소재·성별·연령별 분석, Meta 전환/매출, ROAS, 자동 집행, 자동 예산 조절, 알림 발송, CSV 내보내기를 넣지 않는다.

위 제한은 화면에 안내한다. 연결할 광고 계정이 없는 광고주에게 계정 생성을 가입 필수 단계로 강제하지 않는다. 제품 제출과 기존 운영팀 검토 흐름은 그대로 이용할 수 있다.

## 2. 현재 코드와 변경 접점

| 실제 코드 | 확인된 현재 동작 | 이번 구현 방향 |
| --- | --- | --- |
| `ptr_django/accounts/models.py::AdvertiserAccount` | User당 작업 공간 하나 | Meta 연결의 소유 범위로 재사용 |
| `accounts/authentication.py`, `permissions.py`, `growth/views.py::active_advertiser` | 세션·ACTIVE·필수 약관 검사 | 신규 비공개 API에 같은 판정 적용 |
| `growth/models.py::Product` | advertiser FK, 선정 상태 | 소유권 기준 유지 |
| `growth/models.py::Experiment` | product FK, 정수 PK, slug, 가설·예산·매체·상태 | Meta 연결과 목표 지표 추가, 기존 상태 변경 권한 유지 |
| `Experiment.spend`, `reported_conversions`, `report_as_of` | 수동 누적 원화 실적 | 덮어쓰지 않고 별도 수동 참고 영역 유지 |
| `Experiment.metrics()` | 전체 기간 방문·추천 및 수동 spend 기반 비용 계산 | 새 대시보드에서 호출하지 않고 기간별 report service 신규 작성 |
| `Visit`, `Recommendation` | 방문·응답 시각, visit/experiment unique, 최초 clicked_at | 실험 링크 유입 구분과 일별 집계 추가 |
| `growth/views.py::match` | 지정 campaign이면 해당 실험만 추천, organic은 최대 3개 | 추천 알고리즘 유지, 집계만 분리 |
| `growth/views.py::go` | 조건부 update로 최초 클릭만 기록, 제품 URL에 porturun UTM | 제품 이동 의미 유지. Meta 추적용 개인정보 전달 없음 |
| `growth/management/commands/purge_visits.py` | 90일 전 Visit과 Recommendation 삭제 | 삭제 전에 집계 보존·완전성 검증 추가 |
| `growth/serializers.py::AdvertiserProductSerializer` | 접수 정보만 노출 | 기존 계약 유지, 실험·성과 API를 별도 추가 |
| `accounts/services/jobs.py` | PostgreSQL lease 기반 계정 작업 | 구조 참고, 광고 수집은 별도 큐로 분리 |
| `accounts/services/withdrawal.py`, `jobs.py::_process_purge` | 제한·탈퇴·카카오 unlink 및 제품 정리 | Meta 수집 즉시 차단·자격 증명 및 데이터 삭제 연계 |
| `ptr_nextjs/src/app/advertiser/products/[id]/product-detail.tsx` | 검토 상태·공개 안내만 표시 | 아래에 성장 실험 목록과 성과 진입 추가 |
| `src/app/find/finder.tsx` | campaign 값으로 visits POST, 방문 상태는 컴포넌트 내 관리 | tracking 파라미터와 재시도 멱등 키 전달 |
| `src/lib/api.ts` | CSRF, GET/POST/PATCH/DELETE, no-store, ApiError | 그대로 활용, Meta 오류를 서비스 오류 코드로 번역 |
| `docker-compose.yml` | django/next/postgres/account-worker | 독립 meta-worker 추가, Redis/Celery 신규 도입 없음 |

주의: `Experiment.id`는 UUID가 아니라 현재 기본 정수 PK다. 신규 URL의 `{experiment_id}`는 양의 정수, `{product_id}`와 신규 연결 ID는 UUID다. 기존 카카오용 `SocialIdentity.Provider`에 Meta를 추가하지 않는다.

## 3. 연결과 운영 플로우

```mermaid
flowchart TD
    A[카카오 로그인 · 기존 내 광고] --> B[제품 상세 · 성장 실험]
    B --> C[Meta 광고 성과 연결]
    C --> D[Meta에서 읽기 권한 동의]
    D --> E[광고 계정 선택 · 통화와 시간대 확인]
    E --> F[기존 캠페인 선택 · 전용 캠페인 확인]
    F --> G[Meta 과거 실적 수집]
    F --> H[실험 링크 복사 · Meta 광고에 수동 적용]
    H --> I[운영자 링크 확인 · 다음 날부터 비교 활성화]
    G --> J[광고 성과 표시]
    I --> K[포투런 행동 · 참고용 이동당 비용 표시]
    J --> L[기간별 결과와 점검 안내]
    K --> L
```

### 3.1 Meta 연결은 서비스 로그인이 아니다

- `/advertiser/integrations/meta`에서 「Meta 광고 성과 연결」. 안내: 「광고 성과를 읽어와요. 광고 생성·예산 변경·중지는 Meta 광고 관리자에서 진행해주세요」.
- Facebook Login for Business를 이용하는 서버 인가 코드 흐름을 기본 설계로 한다. User access token 구성을 선택하고 system user 자동 발급/영구 토큰을 전제하지 않는다. Meta 공식 소개는 비즈니스 데이터 권한 부여 용도를 설명한다. 실제 앱 구성과 코드 교환 계약은 §14의 선행 검증 대상이다. [S6]
- 기존 카카오 세션으로 접근한 사용자·작업 공간에만 연결한다. Meta 사용자 ID나 이메일로 포투런 계정을 찾거나 합치지 않는다.
- Meta 화면에서 취소하면 기존 연결은 유지, 새 연결은 생성하지 않는다. 오류 후 재시도하면 새 OAuthAttempt를 발급한다.
- 연결 성공 후 광고 계정을 서버에서 페이지 단위로 조회한다. 사용자가 선택한 ID를 서버가 다시 접근 검증한다. 브라우저에서 보낸 이름·통화·소유자 정보는 신뢰하지 않는다.
- 계정이 없으면 「읽을 수 있는 광고 계정이 없어요. Meta에서 광고 계정 접근 권한을 확인해주세요」와 재시도. 비활성 계정도 접근 가능하면 과거 성과 조회는 허용하고 Meta 상태를 표시한다.
- 선택된 계정을 다른 작업 공간이 이미 사용 중이면 `AD_ACCOUNT_ALREADY_LINKED` 409. 상대 작업 공간명·소유자는 공개하지 않는다.

### 3.2 캠페인과 실험 연결

- 제품 상세의 운영자가 만든 실험을 고른다. 광고주는 실험의 예산·가설·선정·running 상태를 변경할 수 없다.
- 선택 계정의 캠페인 이름, 끝 4자리 ID, Meta 상태, objective를 보여준다. 목록 페이지당 20개, 로컬 메타데이터 기준 검색·정렬.
- 연결 확인에 「이 캠페인은 이 제품 전용이며 모든 광고가 안내된 실험 링크로 이동합니다」 체크를 요구한다. 연결 자체로 `Experiment.status`를 running으로 전환하지 않는다.
- 서버 검증: 본인 제품, `channel=meta`, Product selected, 실험 상태 draft/running/paused, 이미 다른 캠페인과 연결되지 않음, 선택 계정에 속하는 캠페인. completed에 신규 연결은 금지한다.
- 과거 Meta 실적은 연결 후 바로 조회 가능하다. 과거 내부 방문을 Meta 방문으로 소급 변경하지 않는다.
- 잘못 연결한 경우 첫 동기화/추적 방문 전에만 삭제·다시 선택 가능. 그 이후에는 운영자 지원으로 보고서 사용을 중지하고 새 실험을 만든다. 기존 실적의 소유 실험을 자동 변경하지 않는다.
- 첫 비교 기준일은 운영자가 Meta 광고의 실제 랜딩 URL을 확인한 날의 **다음 날 KST 00:00**. 당일 일부 시간만 비교하는 오류를 피한다. 실험 시작시각보다 이르면 시작 이후 첫 완전한 날짜로 올린다.
- 운영자는 전용 권한 `meta_ads.verify_tracking`으로 확인하고 시각·담당자·확인한 캠페인 ID를 감사 기록에 남긴다. URL 문자열만 보고 자동 확인 완료로 표시하지 않는다.
- 링크 변경/다른 제품 혼합이 발견되면 `measurement_status=invalid`로 전환, 결합 비용/판단 안내를 숨긴다. 이미 공개된 숫자도 오류 구간 경고를 함께 표시한다.

### 3.3 연결 수명과 제한 상태

`MetaConnection.status`: `connected`, `reauth_required`, `disconnected`. 최초 미연결은 레코드 없음이다. 수집 진행/실패는 SyncJob과 별도로 표현한다.

| 사건 | 처리 |
| --- | --- |
| 토큰 만료·권한 철회·검증 실패 | reauth_required, 새 호출 중지, 과거 데이터는 마지막 성공 시각과 함께 표시 |
| Meta 재연결 | 같은 Meta subject·같은 광고 계정만 허용, 검증 후 token과 generation 원자 교체 |
| 다른 Meta 사용자로 콜백 | 409 `META_IDENTITY_MISMATCH`, 기존 연결 보존. P0에서 묵시적 계정 교체 금지 |
| 서비스 로그아웃 | 수집 유지. 사용자 명시 동의에 의한 백그라운드 수집이며 세션 만료와 독립 |
| 카카오 계정 제한/정지/재연결 필요/탈퇴 | 신규 Meta 작업 중지. worker도 AccountProfile 상태를 재검사 |
| 사용자가 「연결 해제」 | 확인 후 generation 증가·token 삭제·예약 작업 취소. 과거 보고서 30일만 보존 후 삭제 |
| 30일 이내 동일 자산 재연결 | 기존 권한·보유 데이터 복구 가능, 빠진 구간 재수집. 다른 작업 공간으로 이전 금지 |
| 포투런 탈퇴 또는 Meta 데이터 삭제 요청 | Meta token 즉시 폐기, Meta 데이터 24시간 내 삭제 작업. 카카오 unlink 성공을 기다리지 않음 |

연결 해제 모달에는 「성과 수집이 중단돼요. Meta에서 집행 중인 광고는 계속될 수 있어요」, 영향받는 실험 수, 30일 보유 안내, 취소/연결 해제 버튼을 둔다. **Meta 연결 해제는 카카오 로그아웃·탈퇴나 광고 중지가 아니다.**

## 4. 지표와 집계 계약

### 4.1 기간과 출처

- 기본 기간: 어제까지 최근 7일. 선택: 어제/최근 7일/최근 30일/직접 선택. 양끝 날짜 포함, 최대 90일, 미래 날짜 금지.
- 비교: 바로 직전 같은 일수. 예: 9월 3~9일 ↔ 8월 27일~9월 2일. 비교 구간도 데이터 보유 범위 내에서 검증한다.
- 오늘 포함은 명시 토글로 제공하고 「오늘은 집계 중」을 표시한다. 오늘 포함 시 증감률과 규칙 기반 성과 판단은 비활성화한다.
- 일 경계는 광고 계정 `Asia/Seoul`. 내부 시각은 UTC 저장, 조회 시 `[start KST 00:00, end+1 KST 00:00)`를 UTC로 변환한다.
- Meta 일자는 Insights `date_start` 기준. 내부 퍼널은 **Visit.created_at의 날짜로 묶은 방문 코호트**다. 다음 날 발생한 응답·이동도 최초 방문일에 귀속한다.
- 기존 API는 방문 후 24시간까지 응답/이동을 허용하므로 내부 집계는 방문일 종료+24시간이 지나야 안정화된다. 그 이전 날짜는 「집계 중」. 이는 Meta 전환 어트리뷰션과 관계없는 포투런 규칙이다.
- Meta 비용과 내부 행동을 함께 계산할 수 있는 날짜는 측정 확인 기준일 이후이며 두 출처 모두 수집·집계 레코드가 있는 날짜다. 내부 코호트가 아직 열려 있다면 비용도 `provisional`로 계산하고 「집계 중 · 이동이 추가되면 비용이 달라져요」를 표시한다. 누락과 잠정 집계를 구분한다. 부분 구간을 조용히 잘라 전체 기간 결과처럼 표시하지 않는다.

### 4.2 P0 지표 사전

`S=Meta spend 합`, `I=impressions 합`, `L=inline_link_clicks 합`, `V=유효 추적 링크 Visit 수`, `Q=그 Visit 중 answered_at 존재`, `M=그 Visit 중 동일 실험 Recommendation 존재`, `O=그 Recommendation 중 clicked_at 존재`.

| API key | 사용자 문구 | 계산·해석 |
| --- | --- | --- |
| `meta_spend` | Meta 집행액 | S. 청구서·세금·포투런 수수료 포함 총결제액으로 표현하지 않음 |
| `meta_impressions` | 광고 노출 | I. 순 사용자 수 아님 |
| `meta_link_clicks` | 광고 링크 클릭 | L. 전체 클릭 `clicks`와 구분; 제품 이동 수 아님 |
| `meta_link_ctr` | 링크 클릭률 | 100 × L/I, I=0이면 null |
| `meta_link_cpc` | 링크 클릭당 비용 | S/L, L=0이면 null |
| `meta_cpm` | 1천 회 노출당 비용 | 1000 × S/I, I=0이면 null. 상세 영역만 |
| `tracked_visits` | 실험 링크 방문 | V. 사람 수가 아니라 생성된 방문 단위 |
| `questionnaire_rate` | 질문 완료율 | 100 × Q/V |
| `match_rate` | 추천 도달률 | 100 × M/Q |
| `outbound_rate` | 추천 후 제품 이동률 | 100 × O/M |
| `outbound_visits` | 제품 이동 | O. 같은 visit/experiment 반복 클릭은 한 번 |
| `cost_per_outbound` | 제품 이동당 비용 · 참고 | S/O. 두 출처의 기간·캠페인·측정 완전성 조건 충족 시만 제공 |

- 모든 비율은 **분자·분모를 합산한 후 계산**한다. 일별 CTR/CPC 평균을 사용하지 않는다.
- 금액은 Decimal로 계산하고 JSON 문자열로 반환한다. 집행액은 소수 2자리까지 보존, 비율과 파생 비용은 소수 4자리까지 계산·반환, UI는 원화 0자리/비율 1자리 반올림. float 연산 금지.
- 분모 0은 `null` + `reason=zero_denominator`; 화면은 「—」와 설명. 미수집도 null이지만 `reason=not_synced`, 권한 문제는 `access_lost`, 누락은 `incomplete_coverage`로 구분한다.
- 유효하게 완료한 요청에서 활동 없는 날짜만 0으로 보완한다. 실패/부분 페이지/지원하지 않는 필드를 0으로 채우지 않는다.
- 모든 지표에 `source`, `numerator`, `denominator`(해당 시), `availability`, `reason`을 둔다. 사용자가 지표명 버튼을 누르면 정의와 출처를 볼 수 있게 한다.
- Meta 도달(reach)과 frequency는 P0 요청·화면에서 제외한다. 이후 추가하더라도 일별 reach 합산은 금지하고 해당 전체 기간을 별도로 요청한다.
- 광고 링크 클릭→포투런 방문은 하나의 사람을 추적한 퍼널이 아니다. 두 블록 사이에 점선과 「측정 방식이 달라 수치가 다를 수 있어요」를 표시하고 해당 단계 전환율은 계산하지 않는다.
- 내부 V/Q/M/O에는 추천 없는 organic 방문·다른 실험 추천·기존 무표식 방문을 포함하지 않는다. 별도 「기존/일반 유입」 참고 숫자로만 표시한다.
- `inline_link_clicks`에는 Meta 내부 목적지 클릭도 포함될 수 있으므로 광고 목적지 전체가 포투런 링크라는 운영 확인이 필요하다. 실제 유료 유입의 완전한 증명으로 해석하지 않는다.

### 4.3 비교와 수동 실적

- 절대값 증감률: `(현재-이전)/이전×100`. 이전=0이면 null과 「이전 기간 기준 없음」. CTR 등 비율의 변화는 퍼센트포인트(pp)로 표시한다.
- 비용은 감소가 긍정적일 수 있지만 클릭·집행액 증가는 무조건 좋은 성과로 채색하지 않는다. 값·방향·해석 문구를 분리한다.
- 둘 중 한 기간에 누락/측정 시작 전 날짜/집계 중이 있으면 해당 지표의 비교 숨김. 서버가 `comparison_available=false`와 사유를 내려준다. 어제까지 최근 7일의 내부 지표·이동당 비용은 잠정값일 수 있지만 값 자체는 보여준다.
- 기존 `Experiment.spend`, `reported_conversions`는 「운영자 수동 누적 실적 · 기준일 YYYY-MM-DD」에 그대로 표시한다. 기간 선택과 무관하다는 안내를 둔다. API 집행액에 더하지 않는다.
- 수동 전환을 일별로 나누거나 API 매출과 섞어 ROAS를 만들지 않는다. 기존 `learnings`는 내부 검토 문구 가능성이 있으므로 직접 노출하지 않고 아래 신규 `public_summary`만 보여준다.

### 4.4 계산 예시·고정 fixture

완전한 7일에서 S=70,000원, I=10,000, L=200, V=150, Q=120, M=90, O=30이면 링크 CTR=2%, 링크 CPC=350원, 질문 완료율=80%, 추천 도달률=75%, 추천 후 이동률=33.3%, 제품 이동당 비용=약 2,333원이다. 매출/구매전환/ROAS는 제공하지 않는다.

가중 검증: 하루 I=100/L=10, 다음 날 I=9,900/L=90이면 전체 CTR은 1%이며 두 날 CTR의 단순 평균이 아니다. O=0이면 이동당 비용은 0원이나 무한대가 아니라 null이다.

## 5. DB 설계

신규 Django app `meta_ads`. 명시한 식별자 외 PK는 UUID, 시각은 timezone-aware DateTime, 상태는 TextChoices, provider ID는 `CharField(max_length=64)`로 저장한다. 외부 ID는 숫자 형식 검증 후 문자열 유지. DB migration에는 아래 unique/check/index를 포함한다.

| 모델 | 주요 필드 | 제약·용도 |
| --- | --- | --- |
| `MetaConnection` | advertiser OneToOne(PROTECT), meta_subject 암호문, subject_hmac, access_token 암호문, encryption_key_version, granted_scopes JSON, expires_at?, data_access_expires_at?, status, generation UUID, connected_at, disconnected_at?, delete_after?, last_validated_at | subject_hmac 활성 연결 unique. 재연결 generation으로 오래된 worker 결과 차단. 기한 null은 무기한 보장이 아님 |
| `MetaOAuthAttempt` | advertiser FK, user FK, session_hash, state_hash, intent(connect/reconnect), expected_generation?, expires_at, consumed_at?, created_at | state_hash unique, TTL 10분, 한번만 소비. 기존 카카오 OAuthAttempt와 분리 |
| `MetaAdAccount` | connection OneToOne(PROTECT), external_id unique, name, currency, timezone_name, account_status 원문 코드, discovered_at, last_success_at? | 저장하는 계정은 사용자가 선택한 1개뿐. 통화 KRW·시간대 Asia/Seoul 검증 |
| `MetaCampaign` | ad_account FK(CASCADE), external_id unique, name, objective, effective_status, provider_updated_at?, last_seen_at, inaccessible_at? | 목록/연결 대상. 계정과 external_id 인덱스, 접근 실패 시 행 삭제 안 함 |
| `ExperimentMetaBinding` | experiment OneToOne(PROTECT), campaign OneToOne(PROTECT), tracking_key UUID unique, bound_at, measurement_status(pending/verified/invalid), comparable_from?, verified_by FK?, verified_at?, invalidated_at? | experiment.product.advertiser와 connection.advertiser 일치 검사. 연결 및 검증은 서비스 계층+트랜잭션 사용 |
| `MetaCampaignDaily` | campaign FK(CASCADE), date, definition_version, spend Decimal(20,6), impressions BigInteger, link_clicks BigInteger?, field_availability JSON, fetched_at, sync_job FK(SET_NULL), revision UUID | unique(campaign,date,definition_version), index(campaign,date). 비음수 check. spend/impressions 필수, link_clicks 미지원은 null |
| `MetaSyncJob` | connection FK(CASCADE), campaign FK?(CASCADE), kind(metadata/daily), since?, until?, status(queued/running/retry/succeeded/failed/cancelled), dedupe_key unique, connection_generation, attempts, next_run_at, lease_token UUID?, lease_expires_at?, report_run_id?, error_code, provider_trace_id?, created_at, completed_at? | index(status,next_run_at), 캠페인·기간별 작업. metadata일 때만 날짜 null 허용 |
| `MetaSyncCoverage` | campaign FK(CASCADE), date, definition_version, status(complete), fetched_at, revision UUID | unique(campaign,date,definition_version). 전체 페이지 검증 성공한 날짜만 존재; 값 없는 정상 날짜도 명시 |
| `ExperimentVisitDaily` | experiment FK(PROTECT), date, traffic_source(meta_link/legacy_or_other), visits, questionnaires, matches, outbound_visits BigInteger, is_final, computed_at | unique(experiment,date,traffic_source), index(experiment,date). V≥Q≥M≥O≥0 check |
| `MetaDeletionRequest` | confirmation_code_hash unique, subject_hmac, status(pending/completed/failed), requested_at, completed_at?, error_code | 서명 검증된 삭제 요청의 멱등 처리, 공개 상태에는 개인정보 미포함 |

기존 모델 변경:

- `Experiment`: `target_cost_per_outbound` nullable Decimal(12,0), 양수만 허용; `public_summary` blank Text 최대 1500자. 운영자만 편집. 목표 미설정이면 목표 판단 없음.
- `Visit`: `traffic_source` default `legacy_or_other`, `meta_binding` nullable FK(PROTECT), `client_event_id` nullable UUID unique, `client_request_hash` blank CharField(64). 새 필드는 소급 추정하지 않는다. meta_link이면 binding 존재, binding.experiment=Visit.experiment 검증. client_request_hash는 정규화한 campaign/tracking 조합의 SHA-256이며 같은 방문 키의 본문 변경 검증에 사용한다.
- `MetaCampaignDaily`의 `definition_version` P0 값은 `meta_campaign_traffic_v1`. 요청 API 버전·필드·파라미터의 canonical hash는 SyncJob의 추가 `request_fingerprint`에 저장한다. 서로 다른 정의를 한 보고서에 합치지 않는다.
- FK만으로 tenant 간 일치를 보장할 수 없으므로 binding service에서 AdvertiserAccount→Experiment→Campaign 순서로 잠그고 관계를 확인한다. Django admin도 service를 호출하며 FK 직접 편집 화면을 제공하지 않는다.
- MetaSyncCoverage와 Daily는 같은 transaction/revision으로 교체한다. 부분 작업 결과를 이 테이블에 쓰지 않고 메모리(페이지 최대치 아래) 또는 임시 staging에 보관한다.
- 원문 API JSON 장기 저장은 하지 않는다. 광고 소재/개인 프로필/카드/결제정보 필드는 요청하지 않는다. SDK의 객체 전체를 serializer로 반환하지 않는다.

```mermaid
erDiagram
    AdvertiserAccount ||--o| MetaConnection : owns
    MetaConnection ||--o| MetaAdAccount : selects
    MetaAdAccount ||--o{ MetaCampaign : contains
    Product ||--o{ Experiment : runs
    Experiment ||--o| ExperimentMetaBinding : binds
    MetaCampaign ||--o| ExperimentMetaBinding : exclusive
    MetaCampaign ||--o{ MetaCampaignDaily : measures
    Experiment ||--o{ ExperimentVisitDaily : aggregates
    ExperimentMetaBinding ||--o{ Visit : labels
```

## 6. Meta API 어댑터와 동기화

### 6.1 외부 요청 계약

`meta_ads/services/client.py::MetaClient`에서만 외부 호출한다. 기존 프로젝트에 HTTP client가 없다면 표준 라이브러리 또는 명시적으로 선택·고정한 httpx를 사용한다. SDK 전체 도입은 필수가 아니다. REST 응답을 dataclass/명시 parser로 변환해 worker에 전달한다.

| 목적 | 경로·필드 |
| --- | --- |
| 접근 가능한 광고 계정 | `GET /v{version}/me/adaccounts?fields=id,name,currency,timezone_name,account_status` [S5] |
| 선택 계정 재검증 | `GET /v{version}/act_{id}?fields=id,name,currency,timezone_name,account_status` |
| 캠페인 메타데이터 | `GET /v{version}/act_{id}/campaigns?fields=id,name,objective,effective_status,updated_time` |
| 일별 성과 | `GET /v{version}/act_{id}/insights`에 아래 인자 [S3][S4] |

```json
{
  "level": "campaign",
  "fields": "account_id,campaign_id,date_start,date_stop,spend,impressions,inline_link_clicks",
  "time_range": {"since": "2026-09-03", "until": "2026-09-09"},
  "time_increment": 1,
  "filtering": [{"field": "campaign.id", "operator": "IN", "value": ["123456789"]}],
  "limit": 100
}
```

실제 HTTP에서는 JSON 파라미터를 올바르게 encode한다. 위 날짜·ID는 예시다. API 버전은 환경변수 `META_GRAPH_API_VERSION`으로 필수 지정하고 최신 버전 자동 추종은 금지한다. 출시 전 실제 테스트 계정으로 지원 필드·filtering·기본값·응답 타입을 검증해 고정한다. P0에는 breakdowns/actions/reach/attribution 파라미터를 추가하지 않는다.

ID는 DB에 `act_` 없는 숫자 문자열로 정규화하고 경로 생성 시만 접두사를 붙인다. 응답 account_id/campaign_id가 요청한 자산과 다르거나 날짜가 요청 범위를 벗어나면 전체 작업 실패다. 필수 spend/impressions 또는 날짜 누락, 중복 캠페인·일자 행, 음수/비숫자/overflow도 실패 처리한다. link_clicks 누락은 해당 지표 unavailable로 남기며 전체 클릭으로 대체하지 않는다.

### 6.2 수집 스케줄

- 계정 선택 시 metadata 작업, binding 생성 시 최근 90일 일별 실적 작업. 최근 7일을 먼저 가져와 화면을 열고 나머지는 7일 단위 청크로 처리한다.
- 1시간마다 오늘과 최근 7일을 재수집, 매일 03:00 KST 최근 28일 재수집, 매주 일요일 04:00 KST 최근 90일 재수집. 이는 정정 반영을 위한 서비스 정책이며 Meta 데이터 확정 시점을 보장하지 않는다.
- 활성 수집은 binding 존재·connected·광고주 ACTIVE·최신 동의 충족 시만. 실험 paused/completed도 과거 실적 정정을 위해 같은 재수집 정책을 적용한다. 사용자 탈퇴/해제가 우선이다.
- Meta 캠페인 effective_status와 내부 Experiment.status를 서로 덮어쓰지 않는다. 둘이 다르면 상태를 나란히 표시하고 확인 안내한다.
- 수동 갱신은 계정당 5분 1회, 같은 대상 진행 중이면 기존 job 반환. 브라우저는 우리 DB만 읽고 직접 Meta를 호출하지 않는다.
- `MetaSyncJob.dedupe_key`는 generation+kind+campaign+range+예약 슬롯으로 만든다. 재시도는 동일 job, 후속 정기 재수집은 새 슬롯이다. 수동 요청은 진행 중 동일 범위 job에 합친다.

### 6.3 일관성·장애·호출 한도

1. `process_meta_jobs --loop`가 15초마다 due 작업 하나를 `select_for_update(skip_locked=True)`로 획득. lease 120초, 30초마다 갱신, 무작위 lease_token으로 소유 worker를 식별한다.
2. 외부 요청 전에 transaction 종료. timeout은 연결 5초/읽기 30초. 계정당 동시 수집 1개, 초기 전역 2개로 제한한다.
3. cursor pagination을 마지막까지 읽는다. next URL 전체를 신뢰해 호출하지 않고 고정 `graph.facebook.com` 호스트·버전·경로에 추출한 cursor만 넣는다. 반복 cursor나 1,000페이지 초과는 실패 처리한다.
4. 요청 범위 모든 페이지를 검증한 후 connection과 job을 잠그고 ACTIVE/동의/generation/lease_token을 다시 확인한다. 달라졌으면 결과 폐기.
5. 날짜별 MetaCampaignDaily를 **대체 upsert**한다. 기존 값에 더하지 않는다. 완전한 요청에서 반환되지 않은 날짜만 0행을 생성한다. 기존 행이 0이 되도록 정정된 경우도 갱신한다. Coverage도 같은 revision으로 교체한 후 성공 처리한다.
6. 일부 페이지가 실패하면 기존 공개 실적과 Coverage 유지. failed job에 코드만 기록하고 조회 화면에는 지연 배지. 수집 실패를 실적 0원으로 표현하지 않는다.
7. 429 또는 provider rate-limit 신호는 usage 헤더와 Retry-After를 활용하고, 1분/5분/30분/2시간/6시간 backoff+jitter 후 최대 5회 재시도한다. HTTP 200의 Graph error도 실패로 분류한다. 5xx/일시 네트워크 오류도 같은 정책.
8. token 무효/권한 철회는 자동 무한 재시도 없이 reauth_required. 자산 하나 접근 상실은 해당 캠페인 inaccessible로 표시하고 다른 자산 권한까지 임의 변경하지 않는다. 앱 설정·필드 오류는 failed + 운영자 조치 대상으로 분류한다.
9. 큰 요청은 공식 Insights 비동기 보고서를 사용할 수 있다. [S2] P0는 1캠페인×7일 청크로 먼저 구현하고, 반복 timeout 시 1일 청크로 분할한다. 최소 청크도 실패하면 오류를 공개한다. async 구현은 P1이며 P0에서 성공할 때까지 무제한 폴링하지 않는다.
10. 조회 시 한 DB repeatable-read snapshot 또는 동일 revision 묶음을 이용해 KPI·시계열·Coverage가 중간 갱신값과 섞이지 않게 한다. 동일 응답에 `report_revision`을 부여한다.

`last_success_at`만으로 90일 전체 수집 완료를 판단하지 않는다. 요청 날짜별 Coverage를 조회한다. 6시간 이상 갱신 없음은 stale 안내, 24시간 이상은 운영 경보. 성공적으로 수집했어도 오늘과 최근 정정 대상은 「추후 변경될 수 있음」으로 표현한다.

## 7. 포투런 측정과 집계 보존

### 7.1 전용 실험 링크

형식: `${PUBLIC_SITE_URL}/find?campaign={slug}&tracking={tracking_key}`. tracking_key는 추측 어려운 공개 유입 태그이며 **인증 토큰이 아니다**. 복사된 링크의 방문도 집계되므로 UI는 「Meta 전용 실험 링크 기준, 공유 유입 포함 가능」을 안내한다.

- finder가 기존 campaign과 tracking을 visits POST에 전달한다. 서버가 binding.tracking_key와 experiment를 대조한 경우에만 traffic_source=meta_link. 외부 UTM의 `meta` 문자열만으로 판정하지 않는다.
- tracking 없는 기존 campaign 방문은 legacy_or_other. 유효한 campaign에서 잘못된 tracking이면 추천은 계속 제공하되 legacy_or_other로 기록한다. 없는/종료 campaign은 기존 오류 정책 유지.
- 방문 재시도는 같은 `client_event_id` UUID를 보낸다. finder의 같은 방문 준비 요청·네트워크 재시도·Strict Mode 중복에 동일 키 사용. 서버 unique와 canonical campaign/tracking 비교로 동일 요청은 기존 Visit 반환, 다른 내용은 409.
- 키는 해당 페이지 진입 수명 동안 유지하고 사용자의 「다시 시작」에는 새 키를 생성한다. 페이지 새로고침/다른 탭은 새 방문으로 센다. 고유 사람 수로 표시하지 않는 이유다.
- 공개 key가 누출되어도 비공개 보고서 접근은 불가능해야 한다. IP/UA·fbclid·Meta 개인 ID는 이 기능을 위해 추가 저장하지 않는다.
- 기존 `go`의 원자적인 최초 clicked_at 저장을 유지한다. 늦은 클릭은 24시간 제한대로 처리하고 최초 클릭을 재시도로 덮어쓰지 않는다.

### 7.2 일별 코호트 집계

`rebuild_experiment_visit_daily`가 1시간마다 최근 3일을 재집계한다. Visit과 Recommendation을 join할 때 행 곱셈을 방지하도록 EXISTS/조건부 count distinct Visit.id를 사용한다. meta_link 집계는 `visit.meta_binding.experiment=visit.experiment=recommendation.experiment`가 성립하는 행만 대상으로 한다.

- 날짜 종료+24시간이 지난 행만 is_final=True. 새 날짜는 값 0이어도 집계 완료 레코드를 쓴다. 트래픽 없는 실험도 예정 날짜가 포함되어야 한다.
- 최초 migration 이후 남아 있는 90일 Visit은 legacy_or_other로 backfill한다. 이미 삭제된 과거 데이터는 복원하거나 0으로 만들지 않는다.
- purge 실행 시 삭제 후보 날짜의 집계가 최신·final인지 확인하고 먼저 재집계한다. 검증 실패 시 해당 후보는 삭제하지 않고 경보. 익명 원본의 90일 보유 목표를 놓치지 않도록 운영자가 재처리한다.
- 일별 익명 집계는 기본 13개월, Meta 일별 실적도 연결 유지 중 기본 13개월 보유 후 정리. 화면 조회 한 번의 최대 폭은 여전히 90일이다. 삭제 요청 시에는 연결 데이터 보유기간보다 삭제 요청이 우선한다.
- 새 대시보드는 집계 테이블만 사용한다. 원본 purge 뒤에도 과거 합계가 줄지 않아야 한다. 현재 `Experiment.metrics()`가 원본 count로 줄어드는 기존 동작을 새 보고서에 상속하지 않는다.

## 8. 내부 API 계약

모든 아래 비공개 API는 AdvertiserSessionAuthentication 및 기존 active_advertiser와 동등한 ACTIVE/동의 검증, `Cache-Control: private, no-store`를 적용한다. 변경 요청은 CSRF 검사. 모든 queryset을 `request.user.advertiser_account`로 먼저 제한하고 타인/없는 ID는 같은 404다. account_id/owner_id를 요청 본문으로 받아 권한을 정하지 않는다.

| Method·경로 (`/api/` 기준) | 요청 → 응답 |
| --- | --- |
| `GET advertiser/integrations/meta/` | 연결 상태·선택 계정·최근 수집·기능 플래그 → 200, 미연결도 200 |
| `POST advertiser/integrations/meta/connect/` | `{intent:"connect" 또는 "reconnect"}` → 200 `{authorization_url}`; return 경로는 서버 고정 |
| `GET integrations/meta/callback/` | code/state 또는 provider error → 검증 후 내부 연결 화면으로 303, code/token 없는 URL |
| `GET advertiser/integrations/meta/ad-accounts/?cursor=...` | 계정 후보 20개·next_cursor → 200; 서버 캐시 TTL 5분 |
| `POST advertiser/integrations/meta/ad-account/` | `{external_id}` + Idempotency-Key → 201 선택 계정·metadata job. 이미 동일 선택은 200 |
| `GET advertiser/integrations/meta/campaigns/?page=1&search=...` | 로컬 후보 20개와 metadata 갱신 상태. 아직 미수집이면 results 빈 배열과 loading=true |
| `DELETE advertiser/integrations/meta/` | `{confirm:true}` → 204; 반복 해제도 204 |
| `POST advertiser/integrations/meta/sync/` | `{experiment_id}` → 202 `{job_id,status,next_allowed_at}`. 범위는 서버 정책대로 결정 |
| `GET advertiser/integrations/meta/jobs/{uuid}/` | 본인 job 상태·에러 코드·갱신 시각. token/원문/trace id 미노출 |
| `GET advertiser/products/{uuid}/experiments/` | id/name/status/기간/budget/공개 요약/연결 상태, 페이지 20개 |
| `POST advertiser/experiments/{int}/meta-binding/` | `{campaign_id:로컬UUID,confirm_exclusive:true}` + Idempotency-Key → 201 binding·추적 링크·최초 job |
| `DELETE advertiser/experiments/{int}/meta-binding/` | 첫 실적/추적 방문 전만 204, 이후 409 `BINDING_LOCKED` |
| `GET advertiser/experiments/{int}/report/?since=YYYY-MM-DD&until=YYYY-MM-DD&compare=previous` | 서버 집계 응답 200. 최초 미수집도 200 + availability 값. 잘못된 범위 400 |

IdempotencyRecord는 기존 모델을 사용하되 operation을 meta_account_select/meta_binding으로 분리한다. 같은 키+다른 본문은 409, 동시 요청은 advertiser 행 잠금과 unique 제약으로 중복 생성 방지. 외부 네트워크 호출은 DB 잠금 밖에서 검증하고 저장 직전에 generation과 계정 상태를 재검사한다.

신규 API 오류는 기존 `{error:{code,message,fields?}}`에 맞춘다. `META_REAUTH_REQUIRED`는 카카오 `REAUTH_REQUIRED`와 구분해서 Meta 연결 화면으로 안내한다. 기타 주요 코드: `META_NOT_ENABLED`(404), `META_PERMISSION_MISSING`(403), `UNSUPPORTED_AD_ACCOUNT`(422), `INVALID_DATE_RANGE`(400), `BINDING_CONFLICT`(409), `SYNC_COOLDOWN`(429+Retry-After), `META_TEMPORARILY_UNAVAILABLE`(503). 공개 보고서 GET은 데이터 지연만으로 500을 반환하지 않는다.

### 8.1 보고서 응답 형태

아래는 형태를 설명하는 축약 예시다. 실제 응답에는 §4의 모든 지표, 비교와 날짜별 배열이 같은 schema로 들어간다.

```json
{
  "experiment_id": 12,
  "report_revision": "uuid",
  "period": {"since": "2026-09-03", "until": "2026-09-09", "timezone": "Asia/Seoul", "currency": "KRW"},
  "comparison": {"since": "2026-08-27", "until": "2026-09-02", "available": false, "reason": "before_measurement_start"},
  "freshness": {"last_success_at": "2026-09-10T01:00:00Z", "stale": false},
  "coverage": {"meta_complete_days": 7, "requested_days": 7, "internal_complete_days": 6, "missing_dates": [], "provisional_dates": ["2026-09-09"]},
  "metrics": {
    "meta_spend": {"value": "70000.00", "source": "meta", "availability": "available", "reason": null},
    "outbound_visits": {"value": 30, "source": "porturun_meta_link", "availability": "provisional", "reason": "cohort_open"},
    "cost_per_outbound": {"value": "2333.3333", "source": "combined", "availability": "provisional", "reason": "cohort_open", "numerator": "70000.00", "denominator": 30}
  },
  "series": [],
  "insights": [],
  "manual_reference": {"spend": "0", "reported_conversions": 0, "report_as_of": null, "conversion_definition": ""}
}
```

`series`는 선택 구간 모든 날짜를 포함하는 `{date,meta_spend,meta_link_clicks,tracked_visits,questionnaires,matches,outbound_visits,availability_by_source}` 배열이다. 누락 날짜의 해당 출처 값은 null. 서버가 KST 날짜 키를 만들고 프론트에서 UTC Date 변환으로 전날 표시하지 않는다. `insights`는 아래 규칙 ID·제목·근거·행동·severity·evidence 객체다. 동기화 상태는 처음 5초 간격 최대 2분 폴링 후 중지하고 「수집을 계속 진행 중이에요」 및 수동 갱신을 제공한다.

## 9. UI·UX와 시각화 상세

### 9.1 경로와 정보 배치

- 기존 `/advertiser`: 내 제품 목록 유지. 제품별 마지막 실험의 「성과 보기」를 보조 링크로 추가한다. 서로 다른 제품 수치를 합산한 총합 대시보드는 P0에 없다.
- `/advertiser/products/{id}`: 접수·선정 영역 아래 「성장 실험」 카드. 실험명, 운영 상태, 매체 연결 상태, Meta 상태, 성과 보기. 실험 없으면 「선정 후 운영팀이 성장 실험을 준비해요」.
- `/advertiser/integrations/meta`: 연결 설정·계정 선택·해제. 연결 후 기존 실험 목적지로 돌아가는 내부 경로만 저장한다.
- `/advertiser/experiments/{int}`: 성과 전용 화면. 데스크톱 최대 너비 1200px, 모바일 단일 열. 현재 narrow-account-page 폭을 대시보드에 그대로 적용하지 않는다.

```text
내 광고 > 제품명 > 실험명                         [Meta 연결 설정]
실험명                포투런 진행 중 | Meta 활성
최근 7일 (9/3~9/9) [기간 선택] [오늘 포함]    KST · KRW
마지막 반영 10:00 · 일부 날짜 집계 중            [새로고침]

[Meta 집행액] [광고 링크 클릭] [제품 이동] [이동당 비용·참고]
 금액/개수      비용·CTR 보조    관측 횟수      — / 확인 사유

지금 확인할 내용 (최대 2개)
제목 → 관측 근거와 기간 → 확인할 화면 링크

일별 변화     [집행액] [링크 클릭] [제품 이동]   [표로 보기]
하나의 지표·단위씩 표시하는 차트

Meta: 노출 / 링크 클릭   ···   포투런: 방문→질문→추천→제품 이동
                                   단계별 분모·분자·이탈 수

[운영팀 공개 요약] [수동 누적 실적 · 별도 기준일]
집계 정의 · 출처 · 측정 시작일 · 누락 날짜
```

### 9.2 차트·색·접근성

- 기존 잉크 `#19231d`, 라임 `#d4f884`, Pretendard를 사용한다. 라임색 위 흰색 작은 글자는 사용하지 않는다. 상태는 텍스트+아이콘을 함께 사용한다.
- KPI 카드는 데스크톱 4열/모바일 2열. 320px에서는 1열 허용. 값과 상태 영역 높이를 유지해 loading→성공 전환 시 흔들림을 줄인다.
- 일별 집행액은 막대, 클릭/제품 이동은 선으로 표현하되 토글로 한 지표만 활성화한다. 비용과 건수를 이중 축으로 겹치지 않는다. 0 기준 축, 날짜 순 정렬.
- 누락은 빈 구간, 잠정값은 점선/해칭과 문구, 실제 0은 0 기준 점. 누락을 선으로 연결하거나 0으로 그리지 않는다.
- 내부 퍼널은 같은 Visit 코호트에 대한 가로 단계 막대. 모바일은 세로 카드, `120/150 · 80%`처럼 모수와 비율 동시 표기. Meta 노출을 내부 퍼널 분모로 삼지 않는다.
- 첫 버전은 작은 SVG 차트 컴포넌트와 HTML 표로 구현할 수 있다. 외부 차트 라이브러리는 필요가 확인될 때만 도입. 마우스 hover 없이 키보드/표에서 모든 값 확인 가능해야 한다.
- 차트는 제목·설명·단위와 표 대체 제공. 기간 선택 필드 label, 로딩 aria-live=polite, 오류 role=alert, 키보드 포커스, 최소 44px 터치 대상. 자동 동기화가 포커스를 빼앗지 않는다.
- 320/390/768/1280px 검증. 표만 자체 가로 스크롤을 허용하며 전체 페이지가 넘치지 않도록 한다.

### 9.3 필수 상태와 문구

| 상태 | 화면 및 행동 |
| --- | --- |
| 미연결 | 연결 설명과 「Meta 광고 성과 연결」, 기존 수동 참고 실적 유지 |
| 광고 계정 선택 전 | 후보 목록, 통화/시간대, 읽기 범위, 선택 CTA |
| 미지원 계정 | 「현재 원화·한국 시간대 계정부터 지원해요」, 다른 계정 선택 |
| 캠페인 없음 | 「연결할 캠페인이 없어요」, Meta에서 생성 후 목록 갱신. 자동 생성 CTA 없음 |
| 캠페인 미연결 | 실험에 연결할 캠페인 선택 CTA |
| 최초 수집 중 | skeleton과 「최근 성과부터 가져오고 있어요」. 근거 없는 완료 예상 시간 없음 |
| 측정 링크 미확인 | Meta KPI는 표시, 내부 비교 영역에 링크 적용·운영 확인 안내 |
| 정상 0 | 「선택한 기간에 집행/제품 이동이 없어요」, 0과 비용 계산 불가 구분 |
| 일부 구간 실패 | 정상 차트 구간 유지, 「일부 날짜를 가져오지 못했어요」, 합계·비교는 unavailable |
| 토큰 만료 | 기존 실적과 마지막 시각, 「Meta 접근 권한을 다시 확인해주세요」, Meta 재연결 |
| 오래된 실적 | 「갱신이 지연되고 있어요」, 마지막 성공 시각과 재시도 |
| 다른 사용자/없는 실험 | 동일한 404, 제품명이나 계정 존재 노출 없음 |

## 10. 설명 가능한 점검 로직

LLM으로 매번 조언을 생성하지 않는다. `meta_ads/services/insights.py`에 규칙 버전 `traffic_rules_v1`을 고정하고 같은 입력이면 같은 근거·문구를 생성한다. 아래 숫자는 통계적 유의성이나 업종 평균이 아니라 MVP의 과도한 해석 방지용 기본값이다.

우선순위는 데이터 문제 → 측정 문제 → 운영 목표 → 퍼널 점검이다. 최대 2개만 표시하고 숨긴 규칙은 「집계 기준」에서 사유 확인 가능하게 한다. UI CTA는 항상 포투런 화면 또는 Meta 광고 관리자 링크이며 자동 집행을 수행하지 않는다.

상단 카드·차트는 사용자가 고른 전체 기간을 유지한다. 성과 규칙은 그 기간 중 **끝에 연속해서 붙은 잠정 날짜만 제외한 안정화 구간**으로 평가한다. 최소 3일이 남고 그 구간에 누락이 없어야 한다. 평가 구간을 `evidence.since/until`로 응답하고 카드 제목 아래 「집계가 완료된 9/3~9/8 기준」처럼 항상 표시한다. 중간 누락을 건너뛰어 이어 붙이거나 선택 기간 밖 날짜를 끌어오지 않는다. 오늘 포함 토글이 켜져 있으면 이 축약 평가도 하지 않는다. 이렇게 어제까지의 화면에서도 최근 완료 구간을 근거로 점검할 수 있다.

| 규칙 ID | 정확한 조건 | 안내 |
| --- | --- | --- |
| `reconnect_required` | 연결 reauth_required | Meta 재연결, 성과 평가 중단 |
| `data_incomplete` | 기간 중 누락 또는 24시간 초과 stale | 먼저 데이터 갱신 안내. 다른 성과 규칙 억제 |
| `tracking_check` | 링크 확인 완료·완전한 내부 날짜·Meta L≥30, V=0 | 「링크 클릭은 있지만 실험 링크 방문이 잡히지 않았어요」, 실제 랜딩·tracking 적용 점검 |
| `goal_exceeded` | 오늘 미포함, 완전·안정화 구간, verified, O≥20, 목표 존재, S/O > 목표×1.2 | 기간·실제 이동당 비용·목표 제시, 소재/타깃/추천 흐름을 점검하도록 안내 |
| `question_drop` | 같은 완전·안정화 조건, V≥100, Q/V<0.5 | 「방문 후 질문 완료 전에 많이 이탈했어요」, 모바일 랜딩·질문 설명 점검 |
| `match_drop` | 같은 조건, Q≥50, M/Q<0.5 | 역할/니즈와 제품 타깃 설정 확인 |
| `outbound_drop` | 같은 조건, M≥50, O/M<0.2 | 추천 카드의 핵심 가치·CTA 확인 |

측정 시작 전 또는 안정화 구간이 3일 미만인 기간에는 관측 숫자만 보여주고 「판단에 필요한 데이터가 더 쌓이고 있어요」. 광고비가 증가했다는 이유만으로 예산을 올리거나 내리라고 추천하지 않는다. CTR 하락을 소재 피로도로 단정하지 않는다. P0에는 소재·frequency 근거가 없기 때문이다.

## 11. 보안·삭제·운영 계약

### 11.1 인증과 자격 증명

- OAuth state는 CSPRNG 32바이트 이상, DB에는 hash만 저장. 사용자·작업 공간·세션 hash·generation·TTL에 결합하고 callback에서 row lock으로 한 번 소비한다. callback 도중 카카오 세션 만료/사용자 변경이면 연결 저장 안 함.
- redirect URI는 `${PUBLIC_SITE_URL}/api/integrations/meta/callback/` 고정. 사용자 입력으로 provider URL/redirect를 만들지 않는다. HTTPS와 정확한 allowlist 설정.
- token 교환 후 debug/permissions 및 선택 자산 실제 조회로 app_id, user identity, 유효 기간, ads_read를 검증한다. token이나 scope 존재만으로 성공 처리하지 않는다. 권한 부족이면 저장하지 않는다.
- token은 암호화 at rest: `cryptography` 의존성을 추가하고 Fernet 인증 암호화, 별도 `META_TOKEN_ENCRYPTION_KEY`와 key version 사용. Django SECRET_KEY와 분리, web/worker에만 주입. 회전 시 새 키로 쓰고 이전 키로 읽을 수 있는 key ring을 두어 기존 행을 재암호화한 뒤 구키를 폐기한다. 복호화 권한을 로그/프론트/admin 일반 화면에 주지 않는다.
- Authorization 헤더 사용을 기본으로 하고, provider가 query로 요구하는 token/code/secret은 프록시·HTTP debug·APM에서 제거한다. `appsecret_proof` 지원 설정을 실제 앱으로 확인해 적용한다.
- 만료 일수를 코드에 60일 등으로 고정하지 않는다. token introspection의 실제 expires_at/data_access_expires_at을 저장하고 만료 7일 전부터 재연결 안내한다. 영구적인 refresh token이 있다고 가정하지 않는다.
- 외부 요청은 read allowlist만 허용한다. 인가 코드/토큰 교환과 권한 철회 같은 연결 관리 예외 외에 광고 객체 변경 API를 만들지 않는다.
- 인증 화면/콜백/성과 화면은 검색 색인 금지, 제3자 픽셀 금지, 토큰·사용자 프로필·광고 원문 오류·URL 전체 로그 금지.

### 11.2 Meta 측 해제·삭제와 포투런 탈퇴

- Meta 앱에 deauthorization callback 및 data deletion callback을 등록한다. 실제 signed_request 규격은 출시 선행 검증으로 확정하되, HMAC-SHA256 서명/algorithm/app secret 검증·상수시간 비교·중복 방지 없이 endpoint를 열지 않는다. 외부 webhook은 CSRF 대신 서명 검증을 적용한다.
- `POST /api/integrations/meta/deauthorize/`: 검증된 subject의 연결을 차단·generation 회전하고 token 폐기. 내부 카카오 계정 상태는 변경하지 않는다.
- `POST /api/integrations/meta/data-deletion/`: durable MetaDeletionRequest 생성 후 `{url,confirmation_code}` 응답. `url`은 불투명 고난수 확인 코드로만 조회 가능한 `/meta/data-deletion/{code}` 상태 화면. 해당 사용자의 이름/광고 데이터 비노출.
- 삭제 worker는 Meta binding을 참조하는 Visit의 meta_binding을 null로, traffic_source를 legacy_or_other로 바꾸고 해당 meta_link 일별 집계를 삭제한다. 이후 Binding→Campaign/Daily/Coverage/Job→AdAccount→Connection 순서로 정리한다. 순서는 PROTECT 관계를 고려한다.
- 포투런 탈퇴 시에는 Meta 정리 작업을 독립 큐에 즉시 넣는다. 현재 `_process_purge`는 카카오 unlink가 끝나지 않으면 지연될 수 있으므로 Meta token 폐기를 그 뒤에 두지 않는다.
- 해제 후 30일 보유, 계정 유지 중 실적 13개월, provider 삭제·포투런 탈퇴 24시간 삭제 목표를 처리방침과 함께 구현한다. 개인정보 및 플랫폼 요구사항 최종 검토 전 공개하지 않는다. 이는 법정 보유기간의 단정이 아니다.
- DB 백업은 기존 30일 순환 정책을 적용하고 삭제 목록을 복원 때 재적용한다. 삭제 성공 감사 기록은 token/subject 원문 없이 30일, 복구 방지용 삭제 목록은 백업 수명 이상 유지한다.
- 운영자 admin에 연결 상태/마스킹 ID/최근 작업/실패 코드/재시도/측정 확인/삭제 처리만 표시한다. 일반 운영자에게 token 편집/열람 기능을 제공하지 않는다.

### 11.3 관측과 성능

- 지표: 동기화 성공률·대기 시간·최근 성공 나이·요청 수·rate limit 횟수·삭제 지연·권한 상실 수. 로그에는 내부 connection/job UUID, error code, 안전한 trace ID만 기록.
- 운영 경보: 24시간 초과 갱신 지연 1계정 이상, 재시도 한도 초과, 24시간 초과 삭제 작업, worker heartbeat 5분 누락. P0 운영 경보는 기존 운영 도구/로그를 이용하며 광고주 메시지를 자동 발송하지 않는다.
- 보고서 GET은 Meta 외부 호출 0회, 90일 조회 p95 1초 이내를 초기 목표로 한다. 권한 조회와 집계를 합쳐 DB 쿼리 10개 이내, 날짜별 N+1 금지. 성능 결과는 테스트 데이터 크기와 함께 기록한다.

## 12. 구현 파일 지도와 작업 순서

| 순서 | 작업·파일 | 완료 조건 |
| --- | --- | --- |
| 0 | 실제 테스트 앱으로 §14 검증, provider 응답 fixture 익명화 | 계정 목록·캠페인·Insights 읽기·인가 취소/만료 실증, 버전 고정 |
| 1 | `meta_ads/{apps,models,admin}.py`, migrations; `growth/models.py` 추가 필드 | PostgreSQL 제약 검증, 기존 데이터 무손실, 플래그 OFF |
| 2 | `meta_ads/services/{client,oauth,connections}.py`, `views.py`, `urls.py`, `serializers.py` | 본인 연결/계정 선택/해제, 권한 격리·state 재사용 차단 |
| 3 | `meta_ads/services/{bindings,sync}.py`, `management/commands/process_meta_jobs.py` | 기간별 수집·upsert·Coverage·오류·lease·경합 검증 |
| 4 | `growth/views.py`, `serializers.py`, `finder.tsx`, `rebuild_experiment_visit_daily.py`, `purge_visits.py` | 측정 구분·24시간 코호트·삭제 후 집계 보존 |
| 5 | `meta_ads/services/{reports,insights}.py`, report serializer/API | 정의·fixture·기간·null·비교·규칙 결과 통과 |
| 6 | `src/lib/meta-ads.ts`, `src/components/meta-ads/*`, `src/app/advertiser/integrations/meta/*`, `src/app/advertiser/experiments/[id]/*`, 기존 제품 상세 | 연결 및 대시보드 전 상태 구현·반응형·표 대체 |
| 7 | `meta_ads/services/deletion.py`, 삭제 callback/상태 route, accounts 탈퇴 hook | 해제·탈퇴·지연 job 재시작에도 데이터 부활 없음 |
| 8 | `config/{settings,urls}.py`, `.env.example`, `docker-compose.yml`, 개인정보 안내, README | web/worker 설정 일치, 운영 준비·정리 명령 문서화 |

필수 환경변수: `META_ADS_ENABLED=False`, `META_APP_ID`, `META_APP_SECRET`, `META_LOGIN_CONFIG_ID`, `META_GRAPH_API_VERSION`, `META_TOKEN_ENCRYPTION_KEY`, `META_SUBJECT_HMAC_KEY`. 값은 서버 전용이며 `NEXT_PUBLIC_`로 노출하지 않는다. 기능 노출은 기존 config API에 Meta 플래그를 추가하고 로그인한 사용자의 서버 권한과 함께 판정한다.

`meta-worker`는 Django와 같은 이미지·DB·Meta 관련 secret을 사용한다. Django의 API health와 별개로 worker heartbeat 확인. `account-worker`에 광고 수집 업무를 합치지 않아 카카오 탈퇴 작업이 광고 API 지연에 막히지 않게 한다.

## 13. 테스트와 인수 기준

문서 작성 시점에는 아래 테스트가 구현·실행된 것이 아니다. 실제 구현 PR에서 자동/수동 증적을 남겨야 한다. DB 잠금·unique·동시성은 PostgreSQL에서 검증한다.

| ID | 시나리오 | 합격 기준 |
| --- | --- | --- |
| M01 | 카카오 세션 없이 Meta start/callback | 연결 저장 안 됨, 로그인 안내 |
| M02 | 정상/취소/state 위조·만료·재사용·다른 탭 계정 변경 | 정상 1회만 연결, 기존 카카오 사용자 유지 |
| M03 | 토큰 app_id/subject/scope 불일치, 계정 ID 조작 | 잘못된 자산 저장·타인 목록 노출 없음 |
| M04 | 두 광고주 동일 external_id 동시 선택 | 한 소유자만 성공, 상대 정보 비노출 |
| M05 | 타인 product/experiment/binding/job UUID·ID 접근 | 모두 동일 404, admin 권한 없는 검증 변경 금지 |
| M06 | 계정·binding 생성 재시도/응답 유실 | 동일 Idempotency-Key에 중복 없음, 다른 본문 409 |
| M07 | 3페이지 중 2페이지 실패·cursor 반복 | 기존 실적 유지, coverage 진전 없음, 0 덮어쓰기 없음 |
| M08 | 동일 날짜 재수집 및 정정 100→80→0 | 합산이 아닌 최종값 대체, 정상 무활동만 0 |
| M09 | 필드 누락·통화 불일치·ID 불일치·이상 숫자 | 정의에 따라 unavailable 또는 작업 실패, 파생값 오염 없음 |
| M10 | lease 만료 뒤 이전 worker 완료·재연결·해제 경합 | generation/lease_token 불일치 결과 폐기 |
| M11 | 429/Graph 오류/5xx/만료 토큰 | backoff·최대 횟수·reauth 상태·사용자 문구 정상 |
| M12 | 잘못된 tracking/organic/다른 실험 추천 | Meta 링크 퍼널에 포함 안 됨 |
| M13 | 방문 POST 반복·추천 클릭 반복·24시간 후 클릭 | 같은 요청 한 방문, 같은 추천 한 이동, 만료 동작 유지 |
| M14 | 자정 직전 방문 후 다음 날 응답/이동 | 방문일 코호트에 집계, 완료 전 provisional |
| M15 | §4 fixture·0 분모·가중 CTR·이전 0 | 금액/비율/null/pp 계산 일치 |
| M16 | 요청 중 일부 날짜 미수집·측정 시작 이전 | 전체 합계/비교 불가, 정상 시계열만 표시 |
| M17 | 원본 Visit 90일 purge | 집계 검증 후 삭제, 기존 보고서 합계 유지 |
| M18 | 실험/Meta 상태 불일치·수동 spend 존재 | 내부 상태 자동 변경 없음, 수동/API 합산 없음 |
| M19 | 규칙 경계 V=99/100, O=19/20, 오늘 포함, 최근 1일 잠정 | 조건 경계와 억제 우선순위 정확, 최대 2개. 축약된 안정화 구간이 근거에 표시되고 전체 KPI와 혼동 없음 |
| M20 | Meta 해제·삭제 callback 위조/중복 | 서명 거부/멱등, 카카오 계정 오삭제 없음 |
| M21 | 포투런 탈퇴 중 카카오 unlink 장애 | Meta token 즉시 폐기·독립 삭제, 24시간 목표 충족 |
| M22 | 삭제 후 진행 중 worker 완료·백업 복구 | 결과 재삽입 차단, 삭제 목록 재적용 |
| M23 | 모바일/키보드/표 대체/누락·0·로딩 | 전체 가로 넘침 없음, 색·hover만으로 정보 전달 안 함 |
| M24 | 90일 report 성능·사용자 전환·브라우저 뒤로 | Meta 호출 0회, p95 목표·캐시 격리 충족 |
| M25 | 실제 Ads Manager와 동일 계정·캠페인·기간·열 비교 | spend/노출/링크 클릭 대조, 추출 시각·정정 차이 기록. 이름이 비슷한 전체 클릭과 비교 금지 |

실행 기준: `docker compose exec django python manage.py test`, `docker compose exec django python manage.py makemigrations --check --dry-run`, `cd ptr_nextjs`에서 `pnpm typecheck`, `pnpm build`. 실제 provider 검증과 브라우저 플로우는 테스트 계정으로 별도 수행한다. 운영 광고를 테스트 목적으로 생성·중지·변경하지 않는다.

## 14. 출시 선행 검증·배포·롤백

### 14.1 불확실성을 해소할 출시 게이트

조사 중 developers.facebook.com의 일부 원문은 HTTP 429로 열리지 않았다. 공식 Postman·SDK·Meta 공지로 API 존재와 읽기 인터페이스는 확인했지만 **현재 앱별 로그인 구성, 심사 통과 여부, 정확한 token 기한·갱신 방식, callback 운영 계약을 검증 완료했다고 주장하지 않는다.** 다음을 실제 App Dashboard와 테스트 계정으로 확정해야 한다.

| 항목 | 책임·증적 |
| --- | --- |
| 자산 운영 모델 | 서비스 책임자: 첫 고객들이 고객별 광고 계정으로 연결 가능한지 확인. 공용 대행 계정만 가능하면 P1 자산 격리를 P0보다 먼저 설계 |
| Facebook Login for Business 설정 | 개발 담당: config_id, User token 방식, code 교환, state/redirect, 지원 scope 실증. 구성 미지원 시 인증 adapter 계약을 수정하고 테스트 통과 전 공개 금지 |
| 외부 광고주 접근 | 운영/개발: ads_read 권한의 외부 사용자 접근 승인, 앱 공개 상태, 요구되는 사업자 검증·데이터 사용/심사 절차 완료 증적 |
| API 사용량 등급 | 운영: 현재 Marketing API Access Tier 확인, 실제 quota/usage header 기록. 억지 호출로 자격 수치를 채우지 않음 |
| 버전·필드 | 개발: 지원 중인 정확한 Graph 버전, 필드·pagination·rate-limit 에러 fixture, 버전 종료일과 담당자 |
| 연결 해제·데이터 삭제 | 개발/운영: 앱 등록 callback 실제 서명 샘플과 재전송, 상태 URL 응답, 24시간 purge 실증 |
| 개인정보·이용 안내 | 서비스 책임자: 데이터 종류/목적/수탁·국외 처리 해당 여부/보유·삭제·문의 경로 검토와 실제 게시 |
| 운영 자격 증명 | 운영: secret 관리·복호화 키 회전·백업/복원·삭제 리허설 |

Meta 앱 설정은 저장소에서 확인되지 않았다. 이 문서에 앱 ID·도메인·키·승인 완료를 임의 기재하지 않는다. 개발자 자신의 테스트 계정 성공을 일반 광고주 사용 가능으로 간주하지 않는다.

### 14.2 배포 순서

1. additive migration과 집계 backfill, 플래그 OFF로 기존 제품 제출/카카오/추천 회귀 검증.
2. auth/worker/report/프론트/삭제 기능을 모두 배포. worker 스케줄과 비밀값 확인.
3. 내부 허용 광고주부터 플래그 활성화해 연결→수집→링크 적용→운영 확인→성과 조회→해제 리허설. 개발자/테스터 역할 계정만 쓰는 기간은 외부 공개와 구분.
4. 권한 심사와 M01~M25 통과 후 소수 실제 광고주에게 공개. 최소 48시간 오류·지연·권한/삭제 경합 관측.
5. 확대 여부는 연결 성공, 일별 데이터 일치, 보고서 이해 가능성을 확인해 결정. 기술 지표 외에 광고주가 「집행액·제품 이동·다음 점검」을 화면에서 찾는지 관찰한다.

롤백: Meta 기능 플래그로 신규 연결·수집·성과 UI를 닫고 안전한 직전 버전으로 복귀. DB 추가 테이블과 기존 수동 데이터는 보존한다. 삭제 callback/탈퇴 정리 worker는 계속 유지한다. 광고 매체에서 실제 집행 중인 캠페인은 API 플래그로 중지되지 않음을 운영자가 확인한다.

## 15. P1/P2 확장 방향

| 단계 | 추가 가치 | 시작 전 전제 |
| --- | --- | --- |
| P1 | 운영자 공용 계정 대행 모델 | MetaCredential과 고객용 binding 분리, 캠페인 허용 목록 기반 보고서, 고객에게 계정/다른 캠페인 목록 미노출 |
| P1 | 광고 세트·소재 비교 | ad 단위 별도 fact, 캠페인 합계와 중복 합산 금지, 소재/목표별 비교 가능성 검증 |
| P1 | Meta 보고 전환·CPA·ROAS | 광고주별 result_action_type 한 개 선택, attribution setting·action_report_time·통화·매출 수집 상태 저장 |
| P1 | Meta 대용량 비동기 보고서 | report_run_id·폴링·실패·중복 생성·취소·대기 시간 상한 구현 |
| P2 | 외부 제품 실제 가입/구매 이벤트·Conversions API | 이벤트 계약·동의·중복 제거 event_id·제품 소유 검증·매출/환불 정의·보안·삭제 설계 |
| P2 | 다계정·다통화·여러 캠페인 | 권한과 환율 정책, 기간 reach 별도 질의, 비교 가능한 지표 정의 |
| P2 | 예산 변경/자동 집행 | 쓰기 권한 심사·예산 상한·명시 승인·감사·실패 복구·실제 중지 확인 |

전환을 추가할 때 `actions`의 purchase/omni_purchase/offsite 계열을 모두 합치면 중복될 수 있다. 하나의 명확한 action_type을 선택하고 `action_values`도 같은 정의에 대응시킨다. 선택한 이벤트 미설정/필드 미제공은 0전환이 아니라 unavailable. Meta 보고 전환·광고주 수동 전환·제품 서버 전환은 별도 출처로 유지한다. [S3][S4]

`use_unified_attribution_setting`, `action_report_time` 등은 SDK에서 지원이 확인되지만 적용 조합과 Ads Manager 기준은 실제 선택 버전·계정에서 검증해야 한다. [S3] 광고 세트별 서로 다른 설정이나 정정 지연을 숨기지 않는다. 매출이 없는데 ROAS를 추정하거나 Meta 귀속 전환을 광고의 인과적 순증 효과로 표현하지 않는다.

## 16. 조사 출처와 해석 범위

아래 실제 확인한 자료는 Meta가 제공하는 1차 자료다. 기술 인터페이스 존재와 필드 지원의 근거이며 이 문서의 제품 범위·DB 구조·UI·규칙 임계값은 별도 설계다. Postman 컬렉션은 예시 버전/토큰 설명이 오래되거나 특정 구성에 해당할 수 있어 운영값을 그대로 복사하지 않는다.

- [S1: Meta 공식 Marketing API Postman 컬렉션](https://www.postman.com/meta/facebook-marketing-api/collection/0zr4mes/facebook-marketing-api-mapi): 계정·token·권한 접근 수준·pagination 개요.
- [S2: Meta 공식 Insights API Postman](https://www.postman.com/meta/facebook-marketing-api/folder/zzd6d5p/insights-api): 광고 통계, breakdowns, 대용량 async, 제한 안내.
- [S3: Meta 공식 Python Business SDK — AdAccount](https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/adaccount.py): Insights 조회 및 일별·레벨·필터·어트리뷰션 파라미터.
- [S4: Meta 공식 Python Business SDK — AdsInsights](https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/adsinsights.py): spend/impressions/inline_link_clicks/actions/action_values 등의 필드.
- [S5: Meta 공식 Python Business SDK — User](https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/user.py): `/adaccounts` 조회 인터페이스.
- [S6: Meta Developers — Facebook Login for Business 소개](https://www.youtube.com/watch?v=Lmr5SLIs3TY): 비즈니스 데이터 접근 동의 용도. 상세 OAuth 계약의 검증 자료로 대체 사용하지 않음.
- [S7: Meta 공식 Marketing API 접근 등급 변경 공지](https://developers.meta.com/blog/updates-to-ads-management-standard-access-feature/): Marketing API Access Tier 명칭·조건 변경. 권한별 심사와 구분.

출시 전 다시 열어 확인할 공식 문서(이번 조사에서 일부 429/접근 제한으로 본문 미검증): [Insights](https://developers.facebook.com/docs/marketing-api/insights/), [Facebook Login for Business](https://developers.facebook.com/docs/facebook-login/facebook-login-for-business/), [장기 token](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived/), [호출 제한](https://developers.facebook.com/docs/graph-api/overview/rate-limiting/), [데이터 삭제 callback](https://developers.facebook.com/docs/development/create-an-app/app-dashboard/data-deletion-callback/). 이 목록의 정책 세부를 현재 확정 사실로 취급하지 않는다.

[S1]: https://www.postman.com/meta/facebook-marketing-api/collection/0zr4mes/facebook-marketing-api-mapi
[S2]: https://www.postman.com/meta/facebook-marketing-api/folder/zzd6d5p/insights-api
[S3]: https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/adaccount.py
[S4]: https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/adsinsights.py
[S5]: https://github.com/facebook/facebook-python-business-sdk/blob/main/facebook_business/adobjects/user.py
[S6]: https://www.youtube.com/watch?v=Lmr5SLIs3TY
[S7]: https://developers.meta.com/blog/updates-to-ads-management-standard-access-feature/
