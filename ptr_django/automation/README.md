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
| `RESEARCH_ANALYSIS_CONCURRENCY` | 실시간 판정 동시성 |
| `RESEARCH_UPLOADS_STEPS` | 확보 기회당 uploads 페이지 묶음; 기본 8, 결과 회수를 위해 2초 후 교대 |
| `RESEARCH_BATCH_ENABLED`, `RESEARCH_BATCH_SIZE` | 24시간 이전 영상의 최초·보정 판정 Batch 대기열 |

기본 발굴은 최근 90일·한국어·조회수 하한 0·유료 프로모션 표시 영상이다. 알려진 채널의 uploads 확보와 검색, 원문 갱신, 판정 대기열을 분리한다. 실제 관계는 설명·작성 채널이 확인된 제작자 댓글과 제한된 명시적 유료광고 제목으로 판단하며 원문 밖의 회사·별칭·URL을 만들지 않는다. 언어 불확실·광고주 미식별 영상은 확보와 공개를 구분해 보존한다.

채널 후보는 회원 소유 채널과 별도의 DB에 중복 없이 저장한다. 연락처 없는 JSONL(`channel_id`, `language_hint`만 허용)을 `python manage.py import_youtube_channels --input 파일.jsonl --include-known`으로 등록한다. 한국 추정·언어 미확인 후보의 최근 90일 uploads와 영상 상세를 먼저 확보한다. 확보와 댓글·분석을 교대하며 이미 제출한 Batch/HTTP 결과는 계속 회수한다. 댓글 대기가 있으면 실제 비검색 API 호출을 기준으로 댓글:영상 확보를 3:1 목표로 배분하되, 영상 확보에도 30초마다 실행 기회를 준다. 일일 한도를 가정하는 제한은 아니다. 초기 확보 후 신규 채널 검색 → 해당 채널 uploads 확보 → 기존 채널 최신 갱신을 반복한다. 영상을 분석·공개할 때 한국어 여부와 유료 프로모션 표시를 검증한다.

채널 배정은 `channels.list`의 ID 묶음 규격에 맞춰 전송하며 완료한 슬롯을 즉시 보충한다. 일일 검색/영상 호출 총량을 코드에서 가정하거나 중단하지 않는다. 채널·영상 검색 모두 실제 `search.list` 응답으로 제한을 감지한다. `quotaExceeded`와 `dailyLimitExceeded` 모두 해당 bucket만 15분 후 재확인하고, 과거 장시간 대기도 체크포인트·원장·영수증을 유지하며 단축한다. 제공자의 검색/비검색 bucket 제한은 실제 오류를 근거로 기록한다. 채널 ID 확보는 영상 API의 무제한 사용을 의미하지 않는다.

최초·보정 요청은 모두 `gpt-6-luna`의 `reasoning.effort=none`이다. 신규 분석은 별도 분석 단계에서 설명과 제작자 댓글을 확보해 한 번에 판정한다. 설명 전문과 선택한 제작자 댓글 전문은 중첩 없이 한 번씩 입력하며, 공개 근거만 실제 연속 원문 900자 이내로 추린다. 댓글·답글은 제공자가 반환하는 페이지 끝까지 읽고 작성 채널이 확인된 제작자 댓글을 개수 제한 없이 보존한다. 페이지마다 커서·제작자 원문을 저장하고 영상 확보와 교대로 진행하며, 제한/재시작 뒤 같은 페이지를 반복 소비하지 않는다. 시청자 댓글 원문은 저장하지 않는다. 개별 댓글 크기·출처·보존 기한 검증은 유지한다. API에는 고정 여부가 없어 고정댓글 전수 확보는 보장하지 않는다.

준비된 결과·영수증을 먼저 접수하고, 댓글 확보가 완료된 후보 → 댓글 페이지 커서가 있는 후보 → 최근 한국어 유료광고 후보를 우선 분석한다. 긴 댓글 순회가 새 후보를 독점하지 않도록 네 번 중 한 번은 새 후보를, 한 번은 기존 큐 순환을 우선한다. 할당량 제한 중에는 미완료 댓글 작업을 건너뛰되 기존 재시도 시각·댓글 커서·호출 원장을 유지한다. 준비된 분석 입력은 LLM 슬롯을 먼저 채우고, 영상 확보의 30초 실행 기회는 유지한다. 로컬 run의 `source_api_usage` 아래 `youtube_comment_calls`와 `youtube_acquisition_calls`로 실제 배분을 확인한다. 이 진단은 이전 서버와의 heartbeat 계약에 추가하지 않는다. 댓글 확보가 일시 실패해도 유효한 기존 판정은 재호출 없이 먼저 접수한다. 유료 프로모션 표시·언어 조건을 통과했고 고지·추천·구매 안내·링크가 있는 보존 설명·지원되는 제목은 확보한 원문으로 먼저 판정하고 서버 검증을 통과한 관계를 공개한다. 댓글 보강은 영수증 확정 후 원래 재시도 시각·커서에서 이어간다. 같은 설명의 선행 결과는 한 번만 접수하며, 보강 판정도 여전히 원문에서 유효한 기존 관계를 보존한다. 고지나 재사용 가능한 판정이 없는 영상은 원문 확보를 기다린다. 이미 검증한 판정·원장은 유지한다. 잘못된 후보와 의심스러운 빈 결과는 기존 호출 상한 안에서 한 번 보정하고 검증된 첫 관계를 보존한다. 출력이 잘린 재시도는 none을 유지하며 JSON 출력 공간만 기존 총 호출 상한 안에서 늘린다. 제공자가 실행 전에 명시적으로 거부한 요청은 원장에 남기되 유료 분석 재시도 횟수를 소모하지 않는다. Batch를 여러 개 제출·회수하며 앞선 Batch 완료를 기다리지 않는다. Batch 전송 크기는 설정으로 조절하고 제공자의 파일/요청 규격만 상한으로 둔다. 제공자 거부 시 15분 쿨타임을 적용하며 실시간으로 우회하지 않는다. 실시간 분석은 제공자 한도 헤더를 그대로 따르며 80% 여유분이나 동시성 8개 상한을 두지 않는다. 동시성 설정은 서버 자원에 맞춘 worker 크기다. 최근 24시간 영상과 원문 만료가 임박한 요청은 실시간 경로를 사용한다. 배포 전 Batch 응답은 당시 원문 구간 ID로 해석해 결과를 회수한다.

서버가 `publication_status_version=1`을 지원하면 내부 API로 최대 500개 영상의 현재 공개 상태를 묶음 확인한다. 댓글 보강 대기 중인 기존 공개 영상의 캐시 재접수보다 미공개 영상을 우선한다. 확보된 전체 댓글에 새 근거가 있으면 기존 공개 영상도 정상 보강한다. 만료 정리는 `secure_delete=ON`으로 원문을 지우며 시작마다 DB 전체를 VACUUM 재작성하지 않는다. 완료된 작업은 이전 writer와 큐 상태가 어긋난 경우에만 재색인한다.

실제 공개 증가는 로컬 run의 `publication_usage`에 기록한 접수 응답의 `newly_public_videos`, `updated_public_videos`, `new_relations`로 확인한다. `pipeline_progress`는 분석 원문 대기·준비 완료·상세 갱신을 분리하고 제공자 대기 사유·시각을 보존한다. 컨테이너 heartbeat만으로 처리 완료를 판단하지 않는다.

신규 영상 발견의 보완 경로로 [공식 WebSub 알림](https://developers.google.com/youtube/v3/guides/push_notifications)을 검토한다. 알림은 영상·채널 ID 발견에 쓰며 유료 프로모션 표시나 검증된 제작자 댓글을 대신하지 않는다. YouTube HTML 직접 수집은 [API 클라이언트 정책](https://developers.google.com/youtube/terms/developer-policies)의 scraping 제한을 따른다.

## 상태와 보존

체크포인트·SQLite·호출 원장·영수증은 공유 연구 볼륨에 보존하며 단일 worker가 상태를 소유한다. `PARTIAL`의 제공자 제한·대기·재시도는 사유를 확인하고 재개하며, 인증·모델 설정 실패는 설정을 고친 뒤 재개한다.

배포 종료는 작업 인계로 처리하고 수동 중지는 명시적인 재개까지 유지한다. Batch를 끄면 새 제출만 중지하고 기존 결과 회수·파일 삭제는 계속한다. 미완료 Batch·원응답 회수 대기가 있으면 이를 이해하지 못하는 이전 collector로 바꾸지 않는다. 확장 댓글/채널 큐가 활성화된 공유 상태는 protocol v4 이전 수집기로 정상 롤백하지 않으며 제한 복구를 사용한다.

API 원문·댓글·자동 판정·발췌·이름·링크와 외부 복사본은 원래 조회 시각부터 30일 내 갱신하거나 정리한다. 서버 worker가 로컬 만료를, Django worker가 서비스 사본 만료를 처리한다. 수동 검수·공식 기업·로고·감사·거래는 별도로 보존한다. `just advertiser --mode purge`는 로컬 만료 자료를 실제 삭제하는 명령이다.

주제 분류는 광고 관계 저장 시 계산해 별도 행으로 보관한다. 기존 관계는 마이그레이션에서 채우며, 원문·제품·키워드·홍보명·브랜드명 변경은 DB에서 해당 결과만 무효화한다. 이전 슬롯이나 일괄 쓰기로 무효화된 관계도 조회 시 같은 분류 규칙으로 처리한다. `just manage refresh_ppl_categories`로 변경된 관계를 다시 저장할 수 있다. 분류 규칙을 바꿀 때는 `CLASSIFICATION_VERSION`을 올리고 이 재계산을 데이터 마이그레이션에 포함한다. 공개·만료 판단은 조회 시 기존 정책을 계속 적용한다.

구현 계약은 [automatic_contract.py](automatic_contract.py), 판정은 [automatic_llm.py](collector/automatic_llm.py), 공개는 [automatic_services.py](automatic_services.py), 실행은 [server_worker.py](collector/server_worker.py)에 있다. 버전·호출 한도·응답 schema·재시도 수치는 코드에서 확인한다.

## 검증

`just check-automation`은 합성 원문·모의 API를 사용하며 실제 수집·GPT 호출·Sheets 기록을 하지 않는다. 모델 품질은 단위 검사와 별도로 정답·동결 출력 또는 실제 호출을 비교한다.

```sh
PYTHONPATH=ptr_django uv run --frozen --project ptr_django python -m automation.collector.advertiser_eval_samples --output /tmp/ppl-eval/cases.json
PYTHONPATH=ptr_django uv run --frozen --project ptr_django python -m automation.collector.advertiser_eval --cases /tmp/ppl-eval/cases.json --predictions /tmp/ppl-eval/predictions.json --output /tmp/ppl-eval/report.json
```

`--predictions` 대신 `--execute`를 사용하면 실제 GPT API를 호출한다. 합성 사례의 점수와 운영 실영상의 정확도는 구분한다. [평가 도구](collector/advertiser_eval.py)와 [운영·복구](../../deploy/README.md)를 참고한다.
