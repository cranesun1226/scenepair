# 운영 보조 도구

`automation.collector`는 외부 자료를 조사해 운영자가 검수할 후보를 만드는 도구다. 서비스 데이터와 공개 상태는 Django가 책임진다. 작업 지침은 루트 [AGENTS.md](../../AGENTS.md) 하나를 사용하며 하위 저장소·submodule을 만들지 않는다.

## 코드 통합과 실행 경계

기존 `advertiser_research` Django 소스와 `ptr_manage` 수집 소스는 이 `automation` 패키지로 통합했다. Django 설정은 `automation.apps.AutomationConfig`를 사용한다. 앱 label은 `advertiser_research`로 유지하므로 기존 DB 테이블·migration 이력·권한·Admin URL과 내부 API는 그대로 사용한다. collector는 `python -m automation.collector.server_worker`로 별도 프로세스에서 실행하며 Django 설정을 초기화하지 않는다. PPL 판정과 검토 표본은 부모 패키지의 단일 원본을 공유한다.

수집기는 Django와 같은 `ptr_django/pyproject.toml`·`uv.lock`·Docker 이미지를 사용한다. 운영 수집기 이미지는 backend와 같은 빌드를 `porturun-advertiser:<SHA>`로 태깅한다. 코드 경계는 유지한다. collector 모듈은 Django를 가져오지 않으며 서비스 DB에 직접 접근하지 않고 내부 API로만 후보를 등록한다.

환경 값도 하나로 관리한다. 로컬은 루트 `.env`, 운영은 `production.env`의 광고주 발굴 수집기 항목을 사용한다. `just advertiser`와 Compose는 그 중 수집 값과 후보 등록 토큰(`ADVERTISER_RESEARCH_TOKEN`을 수집기 안에서 `RESEARCH_API_TOKEN`으로 전달)만 수집 프로세스에 넘긴다. DB·관리자·결제 값은 전달하지 않는다. Docker 빌드는 로컬 설정·인증 파일·연구 데이터를 이미지에서 제외한다.

이전의 `ptr_django/automation/collector/.env`가 남아 있으면 값을 루트 `.env`의 같은 이름 항목으로 옮긴 뒤 파일을 삭제한다. `RESEARCH_API_TOKEN`은 `ADVERTISER_RESEARCH_TOKEN`과 같은 값이므로 옮기지 않는다. `research-data`와 기존 인증 파일은 삭제하지 않는다. Sheets 관련 환경 값은 더 이상 읽거나 전달하지 않는다.

## 실행 방식 선택

업종 키워드 없이 유료 프로모션 영상과 기업·로고를 조사하는 opt-in [자동 PPL 경로](../../docs/automatic-ppl.md)를 추가했다. 아래의 자동 예약 없음·사람 검수 설명은 기존 수동 `research`·`enrich` 경로에 적용된다. 자동 경로도 서비스 DB에 직접 접근하지 않는다.

| 작업 | 방식 | 영향 |
| --- | --- | --- |
| 운영 Admin에서 광고주 발굴 | 전용 서버 수집기 | 요청한 작업의 후보·제안을 내부 API에 등록. 기능을 켠 경우 슬롯 배포에 연동 |
| 수동 조사·보완·복구 | CLI `research`·`enrich` | 외부 조회 후 독립 SQLite와 검수 ZIP 생성 |
| 개발 검증 | `--help`·`just check-automation` | 외부 조회·후보 등록 없이 확인 |

기본 `just up`에는 수집기가 포함되지 않는다. 수동 CLI는 요청 시 실행·종료하고, 서버 수집기는 운영 기능이 활성화된 경우 대기하며 Admin 요청과 만료 정리를 처리한다. 새 수집을 자동 예약하지 않는다. 서버 설치·중지·슬롯 전환은 [수집기 운영](collector/README.md#서버-설치와-슬롯-전환), 인증·검수·보관은 [수집기 안내](collector/README.md)를 따른다.

기존 `just setup-manage`·`just check-manage`도 새 명령의 호환 별칭으로 유지한다.

## 로컬 준비

저장소 루트에서 실행한다. `ptr_django`의 공통 Python 의존성과 `uv.lock`을 사용하고 `--frozen`으로 실행·검증한다. 기존 `.env`는 덮어쓰지 않는다.

```bash
just setup-automation
just advertiser --help
```

Google Sheets 연동과 구형 `most_popular`·`search`·`channels` 모드는 제거했다. `--mode research|enrich|purge`를 명시해야 실행하며, 기본 실행으로 외부 조회나 기록을 시작하지 않는다. 실제 수집·후보 등록은 요청된 실행 범위에 포함될 때 수행한다. `purge`는 네트워크 없이 만료 파일을 삭제하므로 단순 검증 명령으로 사용하지 않는다.

`just setup-automation`은 `ptr_django` 의존성을 동기화한다. `just advertiser`는 루트 `.env` 중 실행에 필요한 값만 `uv`에 전달한다. 환경변수 지정도 지원한다. 서비스 DB·Django·관리자·배포 자격 증명은 수집기에 제공하지 않는다.

기존 Google 인증 파일과 `.gcloud`는 Git과 Docker 빌드에서 계속 제외하지만 수집기에서 사용하지 않는다. 실패 출력에도 토큰·비밀 쿼리를 남기지 않는다. worktree 이동 시 `.venv`는 재생성하고 환경·인증 파일을 자동 복사하지 않는다.

## 검증과 데이터 보호

```bash
just check-automation
```

Django 개발 이미지에서 모의 외부 API·합성 토큰으로 검사한다. 실행 컨테이너에는 네트워크·환경 파일을 제공하지 않는다. 로컬 테스트는 다음 명령도 사용할 수 있다. PR 전 공통 검사는 루트 지침을 따른다.

```bash
PYTHONPATH=ptr_django uv run --frozen --project ptr_django python -m pytest ptr_django/automation/collector/tests -q
```

수집값은 검수 후보이며 사람이 확인한 값을 재실행으로 덮어쓰지 않는다. 도구가 Django 모듈을 가져와 서비스 DB를 직접 수정하거나 후보를 자동 공개하지 않는다. 공개·권한·검수의 의미는 [서비스 판단 기준](../../docs/product.md)을 따른다.

### 수집기 실행 경계

광고주 관계의 별도 목적 승인 조회는 사용하지 않는다. 수집기는 후보 등록 토큰으로 내부 API를 호출하며 서비스 DB·Admin·웹 비밀값을 받지 않는다. 실행 설정, 후보 검증, 담당자 권한, 공식 기업·로고 검증과 보존 기한은 유지한다.
단위 검사에서는 모의 서버·API만 사용하며 실제 수집을 실행하지 않는다.


### 영상 내부 근거 검수

`automation.collector.video_evidence_review`는 공개되지 않은 검수 제안을 만드는 별도 도구다.
100개 이하의 `records` JSON과 같은 영상 ID의 YouTube 기본 자막 내보내기 파일을 입력한다.
설명과 자막에서 고지·지원·수수료·판매 표현을 검색하고 실제 구간, 줄 번호, 타임스탬프를 보존한다.
영상 간 정보를 섞지 않으며 자동 자막의 오인식, 접근 실패, 검색 한도 초과는 미확인 범위다.
공식 홈페이지의 기업 정보는 지급 근거로 사용하지 않는다. 이 도구는 서비스 DB를 사용하거나 후보를 확정·공개하지 않는다.

```sh
PYTHONPATH=ptr_django python -m automation.collector.video_evidence_review /tmp/sample.json --transcripts /tmp/transcripts --output /tmp/review.json
```

`RESEARCH_OPENAI_API_KEY` 환경변수를 사용하며 기본 영상당 두 번, 인용 보완이 필요한 경우 최대 세 번의 유료 API 요청을 한다.
출력은 `REVIEW_PROPOSAL` 또는 `UNRESOLVED`, 사람 QA는 `UNREVIEWED`다.
브랜드가 인용 구간에 존재하는지 검증하지만 관계 의미의 정답을 보장하지 않는다.
광고 고지와 현금 수령은 별개이며 `PAID`의 기본 보상 형태는 `UNSPECIFIED`다.
구매 링크·할인만으로 수수료 관계를 승인하지 않는다. 관계 캐시 버전은 3이며 이전 결과를 재사용하지 않는다.

광고 연결 검수는 대상 구간·광고 고지 구간·연결 문맥을 별도로 저장한다.
명시적 광고 고지를 우선 검색하므로 영상 후반의 고지도 검색 예산에 포함한다.
서로 떨어진 구간은 직접 고지 또는 명시적인 영상 홍보 범위·협업 문맥으로만 연결 제안을 만든다.
경품·비교 제품·장비 언급은 같은 영상에 있다는 이유로 광고 대상에 포함하지 않는다.
세 역할의 원문 출처·발췌를 검증하고, 줄바꿈·자막 시간 표시만 다른 인용은 실제 원문으로 복원한다.
부정 고지를 잘라낸 발췌는 거절한다. 문장을 재작성하거나 바꾼 인용은 복원하지 않는다.
2차 반증 검수에서 모호한 연결은 `unresolved_links`에 보존한다.
2차 응답 누락·API 오류가 발생해도 1차의 원문 검증된 근거를 `verification_failed`로 보존한다.
현재 결과는 검수 제안이며 기존 서비스 후보 확정·공개 경로와 연결되지 않는다.


### 보류 영상의 자동 보완

서버가 발급한 `video_links_version=1` 작업에서 설명·제작자 댓글로 PAID를 확인하지 못한 영상만
영상 내부 관계 검증을 추가로 실행한다. 명시적 공동 광고 제작 문장은 각 지원 주체를 검토한다.
인용 검증 실패는 해당 후보만 분리하며 원문으로 확인 가능한 인용을 최대 한 번 보완한다.
추가 검증은 설명·검증된 제작자 댓글을 먼저 사용하고, 광고 연결이 없을 때만 자막을 요청한다.

자막 기본 경로는 무료 `youtube-transcript-api`이며 한국어 기존 자막만 조회한다.
`RESEARCH_TRANSCRIPT_PROVIDER=youtube`가 기본이고 API 키·가입이 필요하지 않다.
일일 요청 상한 `RESEARCH_TRANSCRIPT_DAILY_CALLS`와 요청 타임아웃·1일 캐시·원문 크기 제한을 적용한다.
IP 차단·자막 없음·접근 실패는 미확정으로 남긴다. 유료 제공자나 AI 자막 생성으로 자동 전환하지 않는다.
운영 서버 IP에서의 가용성은 별도 확인해야 한다. 기존 API 원문 보존 기간은 유지한다.
Supadata는 `RESEARCH_TRANSCRIPT_PROVIDER=supadata`와 별도 키를 명시했을 때만 사용하는 선택 경로다.
실제 제공자 연결 검증과 기존 Chrome 내보내기 자막을 사용한 LLM 검증은 별도로 기록한다.

복구한 `AD_LINK`는 기업·공식 출처·실제 로고 조사로 전달된다. Django가 현재 설명·댓글·자막의
대상/고지/연결 문맥과 수집 시각·영상 ID를 재검증하고 기존 감사·후보 등록 경로로 저장한다.
연결 근거와 조사한 기업·로고는 검수 대기다. `AD_LINK`는 PAID로 바꿔 제출할 수 없으며,
자동 공개 설정이 켜져도 기업 자동 공개·활성 광고 근거·기존 공개 기업의 새 로고 적용을 하지 않는다.
원문·관계·기업·로고의 사람 검수 후 공개하는 기존 운영 절차를 따른다.

새 서버만 작업 옵션을 발급하고 이전 작업에서는 추가 경로를 실행하지 않는다.
관계 캐시 버전4/전체13으로 구버전 판정을 재사용하지 않는다. 스키마 마이그레이션은 없다.

### 무료 자막 수집의 재개

무료 기본 자막은 성공 결과를 7일 동안 재사용한다. 자막 비활성·한국어 자막 없음·영상 접근 불가는 `UNAVAILABLE`로 저장하고 하루 뒤 재확인한다. 통신 실패·시간 초과는 `RETRY_PENDING`으로 저장하며 60초부터 최대 30분까지 증가하는 대기 기한 이후 다음 실행에서 다시 시도한다. IP 차단은 같은 캐시 저장소의 무료 수집원 전체를 최초 6시간 대기하며, 7일 안에 반복되면 최대 72시간까지 증가한다. 서로 다른 실행 저장소의 제한 상태는 공유하지 않는다. 무료 수집 요청 시작 간격은 최소 10초이고 성공 캐시는 7일 동안 원래 수집 시각을 유지한다. 차단 시 접근 제한을 우회하거나 유료 수집원으로 자동 전환하지 않는다. 각 실제 시도는 일일 수집 예산에 포함된다. 실패·대기 상태는 광고주가 없다는 판정이 아니며 `video_link_review.transcript_collection`에 원인 코드와 재시도 시각을 기록한다.

### Decisions 병렬 비교

`automation.collector.decision_shadow`는 동일한 설명·제작자 댓글·기본 자막으로 기존 `review_links`와 새 분석을 비교하는 독립 도구다. 실제 서비스 작업의 결과·기업·로고·공개 상태를 변경하지 않는다. 최신 수집 시각이 있는 1~100개 `records` JSON을 받으며 같은 저장소 안에 출력할 수 없다. 기본 실행은 네트워크 요청 없이 계획만 저장한다.

```sh
PYTHONPATH=ptr_django python -m automation.collector.decision_shadow /tmp/sample.json --output /tmp/decision-comparison --collect-transcripts
```

`--execute`를 명시하고 `RESEARCH_LLM_APPROVED=true`, `RESEARCH_OPENAI_API_KEY`를 프로세스에 제공하면 무료 기본 자막과 유료 LLM을 호출한다. `--max-llm-calls`(기본 1000), `--max-transcript-calls`(기본 100)는 중단·재개에도 누적 예약된다. 이미 수집한 자막은 `--transcripts /tmp/transcripts`의 `<video_id>.json`으로 전달할 수 있다. `video_id`, `provider`, `checked_at`, `text`가 필요하며 같은 영상·보존 기한을 검증한다. 유료 자막 API로 자동 전환하지 않는다.

새 경로는 먼저 기존 모델로 설명의 후보를 추출한다. 모든 후보가 원문 검증을 통과한 직접 광고 고지에 연결되면 짧은 메타데이터만 Decisions에 전달한다. 그 밖에는 Decisions가 자막 전체에서 관련 구간을 선택하고, Responses가 실제 브랜드명·대상/고지/연결 문맥 발췌를 추출한다. Decisions는 후보별 관계와 지급 형태를 서로 독립된 질문으로 분류한다. 설명의 원문으로 검증된 공동 광고는 지급 형태의 불확실성으로 누락하지 않는다. 광고 관계가 불확실하거나 답변이 거절되면 기존 모델로 보완한다. 자동 채택 임계값은 아직 정답 평가로 보정하지 않았으므로 비교 경로는 `shadow_only`이며 현금 지급을 추정하지 않는다. 공식 기업·홈페이지·로고 조사는 기존 경로를 유지한다.

출력 `comparison.json`에는 영상별 두 결과, 단계 실패, 자막 상태, 원문 지문, 요청·토큰·시간·기본 단가 비용 추정이 담긴다. 양쪽 모두 정상 판정한 경우에만 광고주 연결을 비교하며 검증 API 실패를 광고주 없음으로 집계하지 않는다. 사용량이 없는 실패·응답 유실 요청의 실제 과금은 알 수 없으며 비용 추정은 청구 금액이 아니다. GPT-6 Luna Standard 토큰 단가는 2026-10-08 [공식 모델 문서](https://developers.openai.com/api/docs/models/gpt-6-luna), Decisions 단가는 [공식 안내](https://developers.openai.com/api/docs/guides/decisions)를 기준으로 한다. 지역·긴 문맥·cache write 할증은 추정에서 제외한다.

같은 입력과 검증 코드 지문이면 완료 단계를 재사용한다. 공유 원문 검증 계약이나 분석 코드가 바뀌면 두 단계를 다시 평가한다. 실패·요청 중단 단계는 `--retry-failed`를 명시해야 재시도하며 이전 측정 호출 이력도 누적 보존한다. 응답 유실 요청을 재시도하면 중복 과금될 수 있다. 입력 스냅샷·결과·독립 체크포인트는 접근 제한된 외부 디렉터리에 저장하고, 원문 수집 시각부터 최대 30일의 만료를 독립 Store에 등록한다. 재실행 시 만료 자료를 정리한다. 사람 정답 검수 전에는 차이 건수·연결 제안을 정확도나 출시 근거로 해석하지 않는다.

메타데이터의 모든 회수 후보가 직접 고지된 경우에도 자막에 추가 광고주가 있을 수 있다. 짧은 경로는 이 추가 대상의 완전 회수를 보장하지 않는다. 전체 자막 경로의 추가 회수 효과와 비용을 정답 표본으로 함께 평가한 뒤 기본 적용 범위를 결정한다.


### 고지 재선택·대상 구분·링크 조사

Decisions 비교 경로는 인용 검증 실패 및 고지 역할 오류에 한해 동일 영상의 기존 원문에서 대상·고지·연결 문맥을 한 번 재선택한다. 초기 추출에는 관련 구간만 보내고 전체 재선택 창을 중복 전송하지 않는다. PPL 라벨·광고 구간 전환은 검색 후보이며 일반 광고 산업 이야기·광고 문의·부정 고지는 광고 근거가 아니다. 재선택된 광고 관계는 원문 검증과 별도 반증 검수를 통과해야 한다. `source_failure`에 구체적인 실패 사유가 남으며 현금 지급은 추정하지 않는다.

비교 CLI의 `--organize-targets`는 명칭을 COMPANY/BRAND/PRODUCT/PERSON/PLACE/UNKNOWN으로 구분하고 소속·별칭 관계가 원문에 명시된 경우만 묶는다. 발췌 검증과 별도 반증 검수를 거치며 기존 이름·관계 근거는 유지한다. `target_groups`는 회사 조사 후보이고 공식 법인 확인이 아니다. `target_identity_status`, `target_identity_failures`, `baseline_entity_links`, `decisions_entity_links`를 이름 연결 수와 별도로 보고한다. 옵션은 알고리즘 지문에 포함된다.

보류 사례의 보완 순서는 설명문·제작자 댓글·링크 조사, 원문 관계 재검수, 근거가 부족하면 자막이다. [YouTube commentThreads API](https://developers.google.com/youtube/v3/docs/commentThreads/list)의 관련도순 상위 50개 중 작성 채널 ID가 영상 채널과 같은 댓글만 사용한다. API는 고정 여부를 제공하지 않아 고정 댓글이라고 추정하지 않는다. 이 범위에서 제작자 댓글을 찾지 못해도 제작자 댓글이 없다는 뜻은 아니다.

설명문과 확인된 제작자 댓글의 URL을 함께 탐색하며 광고·협찬 문맥의 댓글 링크를 우선한다. 최대 2개 링크는 기존 공개 DNS·robots·redirect 검사를 거쳐 목적지 페이지를 확인한다. 출처 필드와 주변 원문, 쿼리를 제거한 목적지를 보존한다. 이 페이지는 브랜드·운영 기업 조사 단서이며 광고 관계를 증명하지 않는다. 실제 회사 조사에도 `video_link_leads`로 전달하고 공식 회사·홈페이지·로고의 기존 검증은 계속 수행한다. 구매 페이지·제휴 링크·리셀러를 공식 홈페이지로 자동 승격하지 않는다.

무료 자막은 알려진 클라우드 IP 차단과 일시 차단의 영향을 받으므로 100% 확보를 보장하지 않는다. 실패와 대기를 광고주 부재로 집계하지 않으며 다음 실행에서 기한 이후 재확인한다. 로그인 세션·쿠키나 자동 IP 변경을 추가하지 않고 유료 공급자로 자동 전환하지 않는다.

링크 수집은 페이지 접근 실패와 무관하게 원문 URL·출처 필드·주변 문맥·확인 상태를 `link_candidates`에 최대 12개 보존한다. 실제 페이지 확인은 우선순위 상위 2개로 제한하고 나머지는 `NOT_FETCHED`, 접근 실패는 `ACCESS_UNAVAILABLE`로 구분한다. 미확인 링크도 동일 원문에서 검증된 경우 회사 조사 단서로 전달하며 공식 출처 검증을 생략하지 않는다.

### 브라우저 고정댓글·링크 보완

`RESEARCH_BROWSER=true`이고 Chromium이 설치된 경우, 관계 근거가 부족해 설명·제작자 댓글을 보완하는 경로에서 공개 영상의 최상위 댓글을 최대 20개 확인한다. 기존 기업 사이트 렌더링 설정을 함께 사용하며 기존 프로필·로그인·인증 쿠키·유료 API는 사용하지 않는다. 공개 페이지가 새 세션에 발급한 YSC·VISITOR_INFO1_LIVE·VISITOR_PRIVACY_METADATA만 그 실행 안에서 사용하고 저장하지 않는다. 계정·동의 쿠키는 전달하거나 생성하지 않는다. 설치는 [수집기 안내](collector/README.md)를 따른다.

실제로 보이는 고정 배지 컨테이너만 `pinned_status=CONFIRMED`로 기록한다. 댓글 본문의 ‘고정’ 문구나 정렬 순서로 추정하지 않는다. 작성 채널 ID 또는 API의 같은 댓글 ID·작성 채널로 제작자임을 확인한 댓글만 관계 근거로 전달한다. 표시 이름·핸들만 있고 작성 채널을 검증할 수 없는 댓글은 제외한다. DOM에서 축약된 링크는 앵커의 실제 목적지를 원래 문맥에 복원하고 고정된 제작자 댓글 링크를 우선 조사한다. 고정 상태 자체는 지급 증명이 아니다.

브라우저는 최대 45초, 댓글 20개, 요청 100개, 응답 합계 32 MiB로 제한한다. 고정된 영상 주소와 제한된 YouTube 정적 자산 GET·공개 댓글 조회 POST만 허용하고 DNS를 공개 주소로 검증·고정한다. 외부 링크 탐색·동영상·쓰기·WebSocket은 차단한다. 대상 사이트 조회는 기존 robots·공개 DNS 검증을 거친다. 브라우저 실패 시 API로 확보한 댓글과 링크를 유지하며 공급자 오류 원문을 기록하지 않는다. CAPTCHA·로그인·IP 차단은 자동 우회하지 않으며 같은 IP에서의 수집 성공을 보장하지 않는다.

브라우저 단위 검사는 외부 연결 없이 합성 DOM과 모의 API로 수행한다. 실제 YouTube DOM은 변경될 수 있으므로 제작자 확인 실패·댓글 로딩 실패를 진단과 함께 남긴다. 배지·링크의 실제 표본 QA와 100개 회귀는 별도 검증이며 이 기능 구현만으로 출시 준비 완료를 판단하지 않는다.

Chromium을 설치한 로컬 환경에서만 `RUN_COLLECTOR_BROWSER_TESTS=1`을 지정해 합성 DOM 검사를 추가 실행한다. 이 검사는 모든 외부 요청을 차단하며 회사 Chrome 프로필을 사용하지 않는다. 기본 검사에는 브라우저 바이너리가 필요하지 않다.

댓글 조회 요청의 gzip 본문은 변형하지 않고 `Content-Encoding`과 함께 중계한다. 이 헤더가 빠지면 실제 조회가 HTTP 400으로 거절되므로 400·401 및 전체 HTTP 오류 횟수를 별도 진단하며, 400은 `browser_request_rejected`로 보존한다. 댓글 본문의 해시태그·YouTube 시간 링크는 표시 문구를 유지하고 이미지 이모지는 alt 텍스트로 보존한다. 실제 외부 링크만 목적지로 복원해 제작자 원문 비교와 기업 조사에 사용한다.
