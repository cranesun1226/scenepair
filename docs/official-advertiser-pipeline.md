# 독립 공식자료 광고주 파일럿

2026-10-01 승인 범위: 공식 브랜드·운영 그룹의 캠페인/후원/크리에이터 모집 원문에서 **새 후보를 발견 → 항목별 확인 → 검수 승인 → 비공개 초안 인계 → 로고 별도 권리 검수·적용 → 명시적 공개**. 이번 PR은 격리 QA용이며 운영 등록·공개는 부모 작업이 출시 관문을 확인한 뒤 별도로 조율한다. 기존 7개 브랜드와 API 기반 10개 HELD 후보, PR144의 실제 업로드 검증 0/8 상태는 변경하지 않는다.

## 구조와 권한

- `OfficialSourceCandidate`는 `AdvertisingCandidate`/`VideoSnapshot`과 연결하지 않는다. 항목별 공식 URL·확인일·근거, 발견 경로, 접근/보관 근거, 로고 원본 위치·권리 판단·픽셀 확인, 노력 기록을 보존한다. 중첩 키도 허용 목록으로 검증한다. API 데이터를 공식 출처라고 다시 표시하거나 JSON 안에 숨겨 넣을 수 없다.
- `OfficialSourceReview`는 접수·보류·승인·초안 인계 시점의 payload, 실제 정규화 로고, 지문, 보류 항목, 이유, 검수자, revision을 변경 불가 스냅샷으로 보존한다. 운영 조회자는 읽기 전용이다. 쓰기는 기존 MFA Admin과 운영 관리자 권한을 사용한다.
- PostgreSQL transaction advisory lock은 운영자·프로세스가 달라도 공식 후보 쓰기/검수/인계를 직렬화한다. 브랜드+법인의 정규화 키는 도메인 변경을 새 브랜드로 오인하지 않는다. 같은 법인의 서로 다른 브랜드는 각각 허용하며, 같은 브랜드의 미확인 법인은 중복 보류한다. 기존 디렉터리의 이름이 같으면 자동 병합·계정 연결하지 않는다.
- 인계는 `DRAFT`와 `OTHER` 공식 근거, `PENDING` 로고 후보만 만든다. 자동 가입·메일·협업 수요·계정 소유권을 생성하지 않는다. 공개는 기존 기업 공개 흐름에서 공식 승인 지문/내용/근거/로고 적용 버전까지 검증한다. 로고는 기존 불변 `CompanyLogoReview`의 원본 URL·사용 조건·권리 근거·실제 바이트와 같아야 한다.
- 서비스 공개와 `CompanyDirectoryEntry.save`의 직접 공개 전환 모두 검사한다. 공개 후 본문/근거/로고의 일반 ORM·Admin 변경은 atomic save와 신호에서 재검증하고 불일치하면 감사 기록과 함께 `DRAFT`로 돌아간다. `QuerySet.update`/raw SQL은 운영 인터페이스로 제공하지 않으며 이 규칙을 우회하는 신규 코드는 허용하지 않는다.
- 등록한 후보도 revision을 올려 필요한 항목만 갱신할 수 있다. 변경/재검수는 기존 공개를 초안으로 되돌리고 이전 스냅샷을 보존한다. 브랜드·운영 법인을 다른 기업으로 바꾸지는 못한다. 승인 후 재인계는 같은 디렉터리 ID에 사실을 갱신하고 새 로고 후보를 남기며 별도 재공개가 필요하다.
- 모든 확인일은 30일 이내여야 인계/재공개할 수 있다. 과거 캠페인은 게시일과 현재 확인일을 구분한다. 실제 게시 날짜를 추정하지 않는다. 현재 모집은 크리에이터 모집 원문과 확인한 마감일이 있을 때만 별도 라벨을 쓴다. 기한을 넘기면 모집 기간 확인 라벨이 사라진다. 공식 발표(향후 행사 또는 날짜 미확인 자료)는 모집 미확인으로 표시한다.

## 명령과 검수

```sh
# 기본은 읽기 전용이며 부족/오래된 항목만 보고한다.
python manage.py official_source_pilot ../docs/research/official-source-pilot-2026-10-01.jsonl
# 명시적으로 검증한 운영 관리자만 HELD 후보를 접수한다. 승인/인계/공개 안 함.
python manage.py official_source_pilot <jsonl> --import-held --actor-id <운영관리자ID>
# 배포 이미지 코드의 지원 여부만 증명한다. 운영 허가·rollback 보호를 의미하지 않는다.
python manage.py official_source_check --compatible
```

최대 10개/500KB 입력만 처리한다. 같은 UUID와 지문 재실행은 새 revision/감사 기록을 쓰지 않는다. 다른 내용으로 기존 UUID를 덮는 batch는 거부하며 Admin의 관찰한 revision으로만 수정한다. 전체 import는 atomic이다. 파일은 이번 경로에서 네트워크로 가져오지 않으며 접근 차단·정책 제한·로그인 요청이 있으면 해당 자료를 보류한다.

Admin의 **공식 자료 광고주 후보**에서 JSON과 원본 출처 로고 파일을 확인하고 사유를 남겨 저장/보류/내용 승인/초안 인계를 선택한다. 필수 값은 `legal_name`, `website`, `description`(300자), `products`이며 각각 `{value, source_url, checked_on, basis}`를 갖는다. 모르는 값은 `null`이다. JSON 구조는 파일럿 JSONL을 따른다. 로고 `rights_status=REVIEWED`와 판단 근거·사용 조건·픽셀 검토는 운영자가 실제로 확인한 경우만 입력한다. 기술 검증은 사람이 복사한 사실 문자열의 실제 출처를 자동 증명할 수 없으므로 원문 대조가 여전히 필수다.

`REVIEWED`는 기존 경로와 같은 **사용 범위 검토 기록**이며 권리자 허락·라이선스 확보를 의미하지 않는다. 운영자의 기업 식별용 표시 결정, 미확인 허락, 발견한 제한, 원형 유지 범위를 사실대로 남긴다. 기존 듀릭서/하트퍼센트 준비 기록도 허락 미확인과 하트퍼센트 제22조 제한을 보존했다. 그 두 브랜드에 대한 이전 결정은 새 브랜드에 대한 승낙이 아니며, 새 명시 금지를 해소했다고 적을 수 없다. 이 경로는 새로운 5분 추가 인증을 도입하지 않고 기존 MFA 로그인·권한·CSRF·감사 흐름을 재사용한다. 현재 main의 로고 적용은 전용 서명 확인 페이지와 로그인 세션 검증을 사용하여 generic danger 추가 인증 분기를 타지 않는다. 공개 처리도 기존 전용 확인 흐름을 그대로 사용한다.

## 10개 신규 묶음 결과

모든 링크는 이번 조사에서 공식 페이지를 직접 열어 확인했다. 기존 API 후보/영상/Sheets에서 가져오지 않았다. 아래는 발견된 캠페인 근거이며 Porturun 가입이나 현재 모집 확인이 아니다. 로고 파일은 내려받거나 생성하지 않았다. 따라서 **10개 모두 HELD, 내용 승인 0, 운영 인계/공개 0**이다.

| 신규 후보 | 공식 캠페인 원문 | 관찰한 게시일 | 다음 확인 항목 |
|---|---|---|---|
| 삼성전자 | [Spider-Man 브랜드 캠페인](https://news.samsung.com/kr/삼성전자-영화-스파이더맨-브랜드-뉴-데이-신규) | 2026-07-16 | 로고 원본·사용 범위·픽셀 |
| LG전자 | [Life’s Good Radio Optimism](https://www.lge.co.kr/lifesgood) | 미확인 | 정확한 날짜, 로고 원본·사용 범위·픽셀 |
| 현대자동차 | [FIFA 게이밍 캠페인](https://www.hyundai.com/worldwide/en/brand-journal/sports-gaming/fans-through-gaming) | 2026-07-23 | 로고 원본·사용 범위·픽셀 |
| 기아 | [FIFA 파트너십](https://worldwide.kia.com/en/brand/our-movement/partnership/fifa) | 미확인 | 정확한 날짜, 로고 ZIP에서 사용할 원본·사용 범위·픽셀 |
| bibigo | [미국 스포츠 팬 캠페인](https://newsroom.cj.net/bibigo-korean-seaweed-us-sports-fans/) | 2026-09-11 | 계약 운영 법인, 상업적 로고 이용 근거·원본·픽셀 |
| 뚜레쥬르 | [미국 행사 베이커리 후원](https://newsroom.cj.net/tous-les-jours-k-bakery-us/) | 2026-09-22 | 국내/미국 계약 운영 법인 관계, 로고 이용 근거·원본·픽셀 |
| 쿠팡플레이 | [2026 시리즈 현장](https://news.coupang.com/archives/66156/) | 2026-09-03 | 서비스 계약 법인·공식 사이트 연결, 로고 원본·사용 범위·픽셀 |
| 롯데웰푸드 | [설레임런 Effie 수상](https://www.lottewellfood.com/prcenter/news/2132?page=1&searchType2=Y) | 페이지 2026-09-18 / 본문 불일치 | 날짜 정합성, 로고 원본·사용 범위·픽셀 |
| 농심 | [시알 파리·신라면 팝업 공식 발표](https://www.nongshim.com/newsroom/news/view?category=all&id=210&page=1) | 2026-09-29 | CI 적용·정규화 사용 범위와 원본 픽셀 |
| 올리브영 | [FESTA LA 크리에이터 초청](https://newsroom.cj.net/olive-young-festa-la-2026-2/) | 2026-08-20 | 국내/미국 계약 운영 법인·사이트 연결, 로고 이용 근거·원본·픽셀 |

6개 운영 법인 표기와 8개 페이지 날짜를 관찰했다. 날짜 충돌 1개는 기계 입력 `published_on=null`로 보류하므로 인계에 쓸 확정 게시일은 7개다. 법인/사이트가 미확인인 항목은 그룹 발행사를 계약 운영사로 추정하지 않았다. 기아·농심은 공식 로고 ZIP 원본 위치만 확인했으며 ZIP 콘텐츠는 검수하지 않았다. 다른 8개는 로고 출처 페이지 또는 탐색 시작점만 있고 원본 파일 URL은 미확인이다.

[기아 로고 원본 페이지](https://worldwide.kia.com/ko/brand/our-brand/brand-elements/brand-logo-story), [농심 CI](https://www.nongshim.com/introduce/ci), [농심 운영정책](https://www.nongshim.com/newsroom/policy/operation)을 보존했다. [CJ Media Library](https://newsroom.cj.net/medialibrary/albums)는 언론 목적 전용·상업 이용 금지를 명시하고, [bibigo Legal](https://www.bibigo.com/kr/en/legal)은 개인 목적 이용을 설명하므로 로고 디렉터리 적용 근거로 간주하지 않았다. 기억 속 `lgnewsroom.com`은 이번 접근에서 무관한 내용이어서 제외하고 `lge.co.kr`로 확인했다. 정책·접근 오류를 다른 URL/복제 이미지로 우회하지 않았다.

후보별 순수 조사 시간은 코드·리뷰·자료 탐색을 교차 진행하여 측정하지 못했다. JSON `effort`는 추정 수치를 넣지 않고 `null`과 측정 한계를 기록한다. 이번 실용 지표는 10개 발견, 10개 공식 원문 관계 확인, 확정 날짜 7개, 법인 표기 6개, 로고 권리/픽셀 통과 0개, 현재 모집 0개, 인계 완료 0개다. 등록 처리 속도는 실제 권리 검토 처리량을 대변하지 않는다. 다음 회차는 후보별 discovery/verification stopwatch를 분리하고 이 파일의 `research_only` 항목만 보완한다.

병목을 하나의 권리 실패로 합산하지 않는다. CJ 3개는 **확인한 Media Library 자산의 상업 사용 제한**이 있고, 다른 원본 브랜드킷까지 금지됐다고 단정하지 않는다. 나머지 7개는 적합한 사용 범위 검토가 미완료다. 원본 파일 위치는 ZIP 2개 발견/8개 미발견, 실제 원본 확보 0개, 픽셀 검수 미수행 10개다. 미발견·미검수는 금지 판정이 아니다.

선택 편향 대조군도 읽기만 조사했다. [GitHub 공식 브랜드킷](https://brand.github.com/foundations/logo)은 링크·뉴스 소개 등 용도를 명시하면서 서면 허락 조항도 함께 둔다. [Python 공식 상표 정책](https://www.python.org/psf/trademarks/)은 변형하지 않은 로고의 특정 지칭 용도에 상업/비상업 사전 승인 불필요를 명시하지만, 일반 광고주 등록 허용으로 확대하지 않는다. [Shopify 공식 모집](https://www.shopify.com/affiliates)은 현재 크리에이터 제휴 지원을 명시하고, [브랜드킷](https://www.shopify.com/brand-assets)은 원본과 규격을 제공하되 서면 승인을 요구한다. 이들은 기존 10개의 통과율에 섞지 않은 추가 전망 후보이며 법인·정확한 게시일·디렉터리 사용 범위·픽셀 미확인으로 등록하지 않았다. 다운로드·지원·약관 수락·연락도 하지 않았다. 명시적 조건부 허용 자료가 존재하므로 10개 HELD만으로 모든 브랜드의 표시가 불가능하다고 결론낼 수 없다.

## 출시·rollback 차단 조건

이 PR의 base는 운영 main `fa848e7118ee6f23d952b1552d6650f87effddc6`이다. PR146은 별도이며 목적별 승인·출처 보존·commit 경계 보호를 약화하지 않는다. PR146 통합 코드가 있으면 해당 `api_derived_entry`와 `require_advertiser_derivation`을 그대로 호출한다. 없으면 공식 후보에 알려진 YouTube/API 출처가 섞인 공개는 거부한다. 영상 URL/후보 연결/브랜드 조사 기록을 공식 원문으로 다시 표시하지 않는다. 신규 공식 기업의 영상 근거 삭제에도 원문 없는 정적 출처 감사 표식을 보존한다.

**확장 테이블 호환은 공개 정책 호환이 아니다.** `official-review-v1` 표식은 새 검사 코드가 있다는 정보만 제공한다. `fa848e7` 및 official-review를 모르는 PR146 슬롯은 이 새 snapshot 관문을 강제하지 못한다. 운영 후보 접수·인계·공개 전에 부모가 PR146 출시와 함께 실제 양 슬롯의 official-review 지원, 혼합 출처의 두 관문, 구버전 정상 rollback 거부 및 제한 복구의 쓰기/worker freeze를 검증하고 enforce해야 한다. 이 운영 capability floor 연동은 이 draft의 남은 출시 blocker이며 현재 배포 스크립트가 이를 이미 enforce한다고 주장하지 않는다. 첫 배포 승인이나 YouTube provider approval을 이번 조사 결과로 대신하지 않는다.

0038 expansion에만 의존하는 새 migration은 expansion에서0039/0040을 당겨 적용하지 않는다. transition에서0043 및 공식 테이블이 준비되고0040은 미적용이며, 이후 contract0044도 정방향으로 확인한다. 역마이그레이션은 하지 않는다.

## 화면 검사·증거 전달

신규 격리 QA 화면만 로컬 `output/playwright` 원본 PNG/JPEG에 저장하고 구현자와 독립 검토자가 직접 픽셀을 연다. 자동 E2E는 격리 브라우저, 직접 UX는 기존 Google 로그인 Chrome 프로필을 사용한다. 실제 후보는 HELD만 접수하며 공개 흐름은 명확히 이름을 붙인 합성 QA 브랜드로 확인한다. 부모 Library의 materialization403을 복사·재업로드·대체 URL로 우회하지 않는다. 사진·실제 브랜드 로고는 QA 증거에 새로 materialize하지 않는다. 실제 외부 후보 권리·픽셀 검수는 현재 미완료다.
