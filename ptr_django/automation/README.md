# YouTube 수집기

`automation.collector`는 YouTube 원문을 확보하고 GPT로 광고 이름·홍보 관계·명시된 소속을 판정한다. Django가 원문·권한·공개 설정·감사를 검증해 서비스에 반영한다. 영상의 광고명·안내 링크는 법인·공식 사이트·가입 소유권 확인과 구분한다.

수집기는 Django를 초기화하거나 서비스 DB에 접근하지 않는다. 전용 내부 API·토큰으로 연결하며 Django와 [의존성](../pyproject.toml)·이미지를 공유한다. 환경 원본은 루트 `.env`와 운영 `production.env`이고 필요한 수집 값만 전달한다.

## 실행과 제어

```sh
just setup-automation
just advertiser --help
just check-automation
```

기본 `just up`은 수집기를 시작하지 않는다. 서버는 `python -m automation.collector.server_worker`로 실행하며 운영 Compose와 슬롯 전환이 이를 관리한다. Admin에서 시작·중지·재개·분석 일시정지를 제어한다. 분석 일시정지는 YouTube 확보를 계속하고 `stop`은 전체 작업을 중지한다.

| 설정 | 용도 |
| --- | --- |
| `ADVERTISER_RESEARCH_ENABLED`, `ADVERTISER_RESEARCH_TOKEN` | 내부 API와 전용 인증 |
| `ADVERTISER_AUTOMATIC_ENABLED`, `ADVERTISER_AUTOMATIC_ACTOR_ID` | 자동 예약과 권한 있는 담당자 |
| `ADVERTISER_AUTOMATIC_PUBLISH_ENABLED` | 서버 검증 후 공개; OFF면 비공개 초안 |
| `ADVERTISER_AUTOMATIC_LOOKBACK_DAYS`, `ADVERTISER_AUTOMATIC_MIN_VIEWS`, `ADVERTISER_AUTOMATIC_TARGET_LANGUAGE` | 발굴 기간·조회수·언어; 원문 보존 기한과 별개 |
| `YOUTUBE_API_KEY`, `RESEARCH_OPENAI_API_KEY`, `RESEARCH_LLM_APPROVED` | 실제 제공자 호출 |
| `RESEARCH_YOUTUBE_DAILY_SEARCH_CALLS`, `RESEARCH_YOUTUBE_DAILY_OTHER_CALLS`, `RESEARCH_YOUTUBE_DAILY_COMMENT_CALLS` | 저장소 전체의 일일 호출 예산; 기본 검색 40·기타 10000·댓글 6000; 쿼터 풀 가드 7,000단위/일(검색 제외) |
| `RESEARCH_ANALYSIS_CONCURRENCY`, `RESEARCH_REASONING_EFFORT` | 실시간 판정 동시성(기본 8)과 추론 강도(`none`·`low`·`medium`·`high`, 기본 `high`) |
| `RESEARCH_BATCH_ENABLED`, `RESEARCH_BATCH_SIZE` | 24시간 이전 영상의 최초·보정 판정 Batch 대기열 |

신규 발굴은 공식 `videoPaidProductPlacement=true`, `relevanceLanguage=ko`, `regionCode=KR`로 영상을 직접 검색한다. 한국어 수집은 같은 페이지 예산 안에서 다음 경로를 병행한다.

| 주기 | 경로 | 최대 페이지 |
| --- | --- | --- |
| 6시간 | 최근 48시간 관련도순, 최근 7일 관련도순, 최근 7일 최신순 | 각 1페이지, 합계 3 |
| 12시간 | 최근 30일 한국어 주제어 조회수순, 검색어 없는 조회수순 | 각각 4·1페이지, 합계 5 |

주제어는 `브이로그|리뷰|먹방|일상|추천|여행|운동|뷰티|게임`이며 광고 고지 문구를 필수로 요구하지 않는다. 첫 페이지는 경로별로 순환한 뒤 후속 페이지를 읽는다. 하루 최대 22페이지 중 6페이지(약 27%)는 검색어 없는 최신순·조회수순으로 남겨 주제어와 관련도순의 누락을 보완한다. 각 요청은 최대 50개이며 겹친 ID의 상세는 하루 캐시를 공유한다. 이는 [실제 6개 조건 비교](search-comparison-2026-10-18.md)를 바탕으로 한 초기 고정 배분으로, 자동 학습이나 전수 수집을 뜻하지 않는다.

`ADVERTISER_AUTOMATIC_LOOKBACK_DAYS`가 더 짧으면 모든 경로에 그 기간을 적용한다. 조회수 하한 기본값은 0으로, 갓 게시된 저조회수 광고도 제외하지 않는다. 언어는 상세 원문으로 재검증한다. `relevanceLanguage=ko`는 한국어만 강제하지 않으며, `regionCode=KR`은 한국에서 시청 가능함을 뜻한다. 제작자 국적·시청자 국가를 보장하지 않는다. 전체 언어 수집에는 한국어 주제어·관련도 경로를 적용하지 않는다. 이미 시작한 구버전 시간대는 기존 페이지 수·ID·커서·대기 시각에서 재개하고 다음 시간대부터 새 경로를 적용한다. 구버전 최신순의 한국어 0개 보정도 해당 시간대가 끝날 때까지 유지한다.

각 scan의 `yield`는 반환 수·한국어 유료광고 확정 수·현재 run에서 처음 판정 큐에 넣은 확정 수·기존 상세 캐시에 없던 ID 수를 누적한다. `confirmed`는 해당 시간 범위의 언어·유료광고 조건 통과 수이며 공개 완료 수나 조회수 하한 통과 수가 아니다. 완료 후에도 경로별 집계는 보존하며 기존 호출 원장과 일일 예산은 초기화하지 않는다.

동일한 실행 구간은 고정된 검색 조건·페이지 커서를 재사용한다. 페이지 상한에 도달하면 `truncated=true`로 남겨 전체 탐색 완료와 구분한다. ID는 중복 제거하고, 하루 이내 상세 원문은 다시 요청하지 않는다. 이전 채널·90일 uploads·날짜별 3종 정렬의 신규 예약은 종료한다. 기존 채널 후보 DB는 삭제하지 않고, 이전 검색/업로드 커서는 `retired_discovery`로 보존한다. 이미 확보한 미처리 ID는 상세 갱신 큐에 원자적으로 인계하고, 기존 영상·판정·호출 원장·미완료 Batch·영수증을 그대로 이어 처리한다. 기존 결과·ID·커서·원장은 보존하되 갱신을 위해 모든 보관 영상을 다시 예약하지 않는다. 신규 검색 구간을 먼저 끝내고, 선택 갱신 feed v2가 확인한 최근 30일 광고 또는 3일 내 만료·최근 7일 내 만료된 검증 자료를 갱신한다. 이전의 불필요한 갱신은 ID를 보존한 채 정책 보류 표식을 남긴다. 작업 간 중복 ID 예약을 하루 단위로 억제하고, 실행 직전에도 하루 이내 상세 캐시를 재사용한다. 서버는 `paid_discovery_version=1` 준비 응답을 보내는 수집기에만 작업을 배정해 이전 수집기가 새 정책을 무시하지 않도록 한다.

`youtube_daily_usage`는 같은 저장소의 모든 run에 대해 태평양 날짜별 검색·기타·댓글 호출을 전송 전에 기록한다. 재시작·작업 교체로 예산이 초기화되지 않으며 댓글은 기타 예산에도 포함된다. 갱신은 기타 예산의 1/4과 500회/일 중 작은 쪽으로 별도 제한한다. 댓글 호출은 태평양 하루(서머타임 포함)에 고르게 나누어, 시간 경과에 따른 몫과 일일 상한의 1/24 버스트 여유를 넘으면 다음 정시까지 기다린다. 쿼터 풀 가드는 검색(별도 버킷, 1단위)을 뺀 엔드포인트의 기존 기타 호출 원장을 하루 7,000단위에서 멈추고 기타 예산과 같은 재개 시각을 쓴다. 남은 검색 호출마다 상세조회·재시도 3회분을 예약해 갱신과 댓글이 신규 확보 몫을 사용하지 못하게 한다. 이 값은 우리 수집기의 상한이고 실제 Cloud 프로젝트 할당량이나 다른 앱 사용량을 대신하지 않는다. 검색 예산이 소진돼도 저장된 ID 상세조회와 이미 준비된 분석/결과 회수는 계속한다. 제공자의 실제 bucket별 pause/circuit도 유지한다. 로컬 예산 소진은 다음 태평양 자정에 재개한다. 설정 상향 시에는 이전 로컬 상한 때문에 저장된 대기만 풀고 기존 호출 수·댓글 커서·제공자 대기는 유지한다.

최초·보정 요청은 모두 `gpt-6-luna`의 `reasoning.effort=high`이다. 추론 강도는 `RESEARCH_REASONING_EFFORT`로 변경할 수 있지만 기본값은 실제 API 합성 비교에서 품질을 확인한 `high`를 유지한다. 이전 요청은 당시 저장된 추론 설정과 영수증으로 회수하며, 배포 때 기존 지문·캐시·호출 원장을 초기화하지 않는다. 승인된 영상만 별도 재판정한다. 새 작업은 설명·지원되는 제목 근거를 먼저 판정하고, 미식별·부분 실패·댓글 안내가 있는 경우에만 제작자 댓글을 보강한다. 자동 10% 댓글 표본 탐색은 종료한다. 신규 댓글 보강은 영상당 최대 4회 요청하고 커서·작성 채널이 검증된 원문을 보존한다. `source_scan_limited`는 일부 댓글만 확인했다는 뜻이며 광고주가 없다는 확정이 아니다. 시청자 댓글 원문은 저장하지 않는다. 기존 제출 결과와 댓글 우선 작업의 재개 계약은 유지한다. API에는 고정 여부가 없어 고정댓글 전수 확보는 보장하지 않는다.

준비된 결과·영수증을 먼저 접수하고, 댓글 확보가 완료된 후보 → 댓글 페이지 커서가 있는 후보 → 최근 한국어 유료광고 후보를 우선 분석한다. 긴 댓글 순회가 새 후보를 독점하지 않도록 네 번 중 한 번은 새 후보를, 한 번은 기존 큐 순환을 우선한다. 할당량 제한 중에는 미완료 댓글 작업을 건너뛰되 기존 재시도 시각·댓글 커서·호출 원장을 유지한다. 준비된 분석 입력은 LLM 슬롯을 먼저 채우고, 영상 확보의 30초 실행 기회는 유지한다. 로컬 run의 `source_api_usage` 아래 `youtube_comment_calls`와 `youtube_acquisition_calls`로 실제 배분을 확인한다. 이 진단은 이전 서버와의 heartbeat 계약에 추가하지 않는다. 댓글 확보가 일시 실패해도 유효한 기존 판정은 재호출 없이 먼저 접수한다. 유료 프로모션 표시·언어 조건을 통과했고 고지·추천·구매 안내·링크가 있는 보존 설명·지원되는 제목은 확보한 원문으로 먼저 판정하고 서버 검증을 통과한 관계를 공개한다. 댓글 보강은 영수증 확정 후 원래 재시도 시각·커서에서 이어간다. 같은 설명의 선행 결과는 한 번만 접수하며, 보강 판정도 여전히 원문에서 유효한 기존 관계를 보존한다. 댓글 확인이 제한된 미식별 영상은 근거 미확인 상태로 보존한다. 이미 검증한 판정·원장은 유지한다. 잘못된 후보와 의심스러운 빈 결과는 기존 호출 상한 안에서 한 번 보정하고 검증된 첫 관계를 보존한다. 출력이 잘린 재시도는 현재 추론 설정을 유지하며 JSON 출력 공간만 기존 총 호출 상한 안에서 늘린다. 제공자가 실행 전에 명시적으로 거부한 요청은 원장에 남기되 유료 분석 재시도 횟수를 소모하지 않는다. Batch를 여러 개 제출·회수하며 앞선 Batch 완료를 기다리지 않는다. Batch 전송 크기는 설정으로 조절하고 제공자의 파일/요청 규격만 상한으로 둔다. 제공자 거부 시 15분 쿨타임을 적용하며 실시간으로 우회하지 않는다. 실시간 분석은 제공자 한도 헤더를 그대로 따르며 80% 여유분이나 동시성 8개 상한을 두지 않는다. 동시성 설정은 서버 자원에 맞춘 worker 크기다. 최근 24시간 영상과 원문 만료가 임박한 요청은 실시간 경로를 사용한다. 배포 전 Batch 응답은 당시 원문 구간 ID로 해석해 결과를 회수한다.

서버가 `publication_status_version=1`을 지원하면 내부 API로 최대 500개 영상의 현재 공개 상태를 묶음 확인한다. 댓글 보강 대기 중인 기존 공개 영상의 캐시 재접수보다 미공개 영상을 우선한다. 확보된 전체 댓글에 새 근거가 있으면 기존 공개 영상도 정상 보강한다. 만료 정리는 `secure_delete=ON`으로 원문을 지우며 시작마다 DB 전체를 VACUUM 재작성하지 않는다. 완료된 작업은 이전 writer와 큐 상태가 어긋난 경우에만 재색인한다.

실제 공개 증가는 로컬 run의 `publication_usage`에 기록한 접수 응답의 `newly_public_videos`, `updated_public_videos`, `new_relations`로 확인한다. `pipeline_progress`는 분석 원문 대기·준비 완료·상세 갱신을 분리하고 제공자 대기 사유·시각을 보존한다. 컨테이너 heartbeat만으로 처리 완료를 판단하지 않는다. 작업 인수 직후부터 저장소 정리 중에도 임대를 갱신하며, 같은 시간대에 완료한 정리는 다음 인수에서도 재사용한다. 내부 API 실패 로그는 작업 종류와 HTTP 상태만 남긴다.

신규 영상 발견의 보완 경로로 [공식 WebSub 알림](https://developers.google.com/youtube/v3/guides/push_notifications)을 검토한다. 알림은 영상·채널 ID 발견에 쓰며 유료 프로모션 표시나 검증된 제작자 댓글을 대신하지 않는다. YouTube HTML 직접 수집은 [API 클라이언트 정책](https://developers.google.com/youtube/terms/developer-policies)의 scraping 제한을 따른다.

`youtube_requests`는 예산 예약과 같은 트랜잭션에서 실제 전송 시도를 기록한다. 목적(`paid_recent:near/week/global`, `paid_popular:topics/global`, 기존 `paid_recent`·`paid_popular`, `refresh`, `comments`)·시작/종료 시각·run·resource·대상/조건 SHA-256·ID 수·성공/오류·HTTP 상태를 남긴다. 검색어도 해시 구분에만 참여하며 원장에는 원문을 남기지 않는다. HTTP 재시도는 각각 기록하며 API 키·원문·ID·pageToken·오류 전문은 저장하지 않는다. 중단된 `STARTED` 행은 성공으로 간주하지 않는다. 과거 요청별 이력을 추정해서 만들거나 기존 합계를 초기화하지 않는다.

## 상태와 보존

시작 시 실행할 작업이 있으면 먼저 인수하고 임대 heartbeat 안에서 해당 저장소의 만료 원문·outbox를 정리한다. 정리가 끝나기 전에는 분석하지 않는다. 완료한 저장소만 같은 시간대의 다음 인수에서 재사용하며, 대기 중에는 기존 주기로 다른 저장소도 정리한다.

Batch의 `UPLOADING`은 아직 분석 생성 전인 파일 업로드 단계다. 응답을 잃으면 파일 목록의 모든 페이지에서 기존 파일을 먼저 찾는다. 성공한 전체 조회에도 파일이 없고 마지막 업로드 시도부터 5분이 지났으면 같은 그룹·호출 ID·요청 본문으로 파일만 다시 올린다. 기존 호출 원장과 분석 횟수는 유지하며 수집·제출 중지 중에는 재업로드하지 않는다. 조회 오류·불완전한 페이지는 파일 부재로 판단하지 않는다. `CREATING`의 분석 생성 결과 불명 상태는 재생성하지 않고 기존 중복 방지를 유지한다. 운영 복구 전에 SQLite의 일관된 복구 사본을 접근 제한된 위치에 보존하고, 완료 후 대상 호출 ID·본문·원장과 제공자 Batch의 일대일 대응을 확인한다. 사본도 원본의 보존 기한을 연장하지 않는다.

체크포인트·SQLite·호출 원장·영수증은 공유 연구 볼륨에 보존하며 단일 worker가 상태를 소유한다. `PARTIAL`의 제공자 제한·대기·재시도는 사유를 확인하고 재개하며, 인증·모델 설정 실패는 설정을 고친 뒤 재개한다.

배포 종료는 작업 인계로 처리하고 수동 중지는 명시적인 재개까지 유지한다. Batch를 끄면 새 제출만 중지하고 기존 결과 회수·파일 삭제는 계속한다. 미완료 Batch·원응답 회수 대기가 있으면 이를 이해하지 못하는 이전 collector로 바꾸지 않는다. 직접 수집 전환 후 run 버전은 5다. 이전 1~4 run은 결과와 원장을 유지해 업그레이드한다. 이전 수집기는 버전 5 run을 재개할 수 없으므로, 롤백 시 신규 수집을 중단하고 호환되는 코드로 결과 회수부터 제한 복구한다.

API 원문·댓글·자동 판정·발췌·이름·링크와 외부 복사본은 원래 조회 시각부터 30일 내 갱신하거나 정리한다. 서버 worker가 로컬 만료를, Django worker가 서비스 사본 만료를 처리한다. 수동 검수·공식 기업·로고·감사·거래는 별도로 보존한다. `just advertiser --mode purge`는 로컬 만료 자료를 실제 삭제하는 명령이다.

주제 분류는 광고 관계 저장 시 계산해 별도 행으로 보관한다. 기존 관계는 마이그레이션에서 채우며, 원문·제품·키워드·홍보명·브랜드명 변경은 DB에서 해당 결과만 무효화한다. 이전 슬롯이나 일괄 쓰기로 무효화된 관계도 조회 시 같은 분류 규칙으로 처리한다. `just manage refresh_ppl_categories`로 변경된 관계를 다시 저장할 수 있다. 분류 규칙을 바꿀 때는 `CLASSIFICATION_VERSION`을 올리고 이 재계산을 데이터 마이그레이션에 포함한다. 공개·만료 판단은 조회 시 기존 정책을 계속 적용한다.

구현 계약은 [automatic_contract.py](automatic_contract.py), 판정은 [automatic_llm.py](collector/automatic_llm.py), 공개는 [automatic_services.py](automatic_services.py), 실행은 [server_worker.py](collector/server_worker.py)에 있다. 버전·호출 한도·응답 schema·재시도 수치는 코드에서 확인한다.

## 기존 YouTube 광고주 통합과 자체 채널 재판정

두 정리 명령은 기본 실행에서 변경을 저장하지 않는다. 운영 반영은 별도 데이터 작업이다. 먼저 Admin에서 수집을 중지하고 기존 작업·체크포인트·호출 원장을 보존한 상태에서 계획을 검토한다. `remediate_youtube_advertisers`는 같은 정규화 이름을 최초 기업으로 통합하되, 같은 영상의 별도 광고주 범위·가입 연결·수동/사람 검수 근거는 보호한다. 적용 중 오류나 계획 변경이 발생하면 전체 변경을 롤백한다. 정규식 기반 `clean_unreviewed_ppl --apply`는 지원하지 않는다.

서버 관리 환경에서 실행한다. `<관리자 이메일>`은 기업 관리 권한이 있는 계정이다.

```sh
python manage.py remediate_youtube_advertisers
python manage.py remediate_youtube_advertisers --apply --actor-email '<관리자 이메일>'
python manage.py rejudge_youtube_advertisers --export > /보존경로/ids.json
```

내보낸 목록을 수집기 환경으로 전달한 뒤 아래 실행기로 현재 보존된 설명·제작자 댓글을 재판정한다. 실제 유료 호출이며 기존 `RESEARCH_OPENAI_API_KEY`와 `RESEARCH_LLM_APPROVED=true` 설정을 사용한다. SQLite는 읽기 전용으로 열고 기존 run·Batch·호출 원장을 수정하지 않는다. 출력 파일은 새 경로여야 하며, 호출 전에 소유자 전용 권한으로 확보한다. 완료 결과를 순차 저장하고, 요청 전후의 비밀값 없는 호출 기록은 `<출력 경로>.calls.jsonl`에 즉시 기록한다. 중단된 불완전 JSON은 서버에서 거부하므로 원본 결과와 호출 기록을 보존해 복구 검토한다. 원문을 포함한 목록·결과 사본도 원래 조회 시각부터 30일 보존 정책에 맞춰 정리한다.

```sh
python -m automation.collector.rejudge --ids /보존경로/ids.json --output /보존경로/results.json --workers 4 --max-calls 5000
```

결과를 서버 관리 환경으로 전달한 뒤 같은 관리자 계정으로 미리보기와 적용을 실행한다. 미리보기는 실제 `ingest` 경로를 트랜잭션 안에서 실행한 뒤 전부 롤백하므로 쓰기 가능한 DB 연결이 필요하다. 서버 거부·더 최신인 원문·부분 분석 보존·원문 없는 근거 보관도 실제 규칙대로 계산한다. 출력은 활성 근거의 차이이며, 실제 공개 여부에는 공개 설정·기업 상태·만료 규칙이 추가로 적용된다. 적용도 전체 트랜잭션으로 처리하며 감사 작업은 정기 수집기가 가져가지 않는다. 원문이 없으면 겹치는 자동 근거만 비활성화하고 사람이 검수한 근거는 보존한다. 댓글 캐시가 없거나 부분 실패면 미확인 댓글을 삭제된 것으로 취급하지 않는다.

```sh
python manage.py rejudge_youtube_advertisers --judgments /보존경로/results.json --actor-email '<관리자 이메일>'
python manage.py rejudge_youtube_advertisers --judgments /보존경로/results.json --actor-email '<관리자 이메일>' --apply
```

## 검증

`just check-automation`은 합성 원문·모의 API를 사용하며 실제 수집·GPT 호출·Sheets 기록을 하지 않는다. 모델 품질은 단위 검사와 별도로 정답·동결 출력 또는 실제 호출을 비교한다.

```sh
PYTHONPATH=ptr_django uv run --frozen --project ptr_django python -m automation.collector.advertiser_eval_samples --output /tmp/ppl-eval/cases.json
PYTHONPATH=ptr_django uv run --frozen --project ptr_django python -m automation.collector.advertiser_eval --cases /tmp/ppl-eval/cases.json --predictions /tmp/ppl-eval/predictions.json --output /tmp/ppl-eval/report.json
```

`--predictions` 대신 `--execute`를 사용하면 실제 GPT API를 호출한다. 합성 사례의 점수와 운영 실영상의 정확도는 구분한다. [평가 도구](collector/advertiser_eval.py)와 [운영·복구](../../deploy/README.md)를 참고한다.
