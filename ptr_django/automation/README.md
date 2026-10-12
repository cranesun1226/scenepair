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
| `RESEARCH_BATCH_ENABLED`, `RESEARCH_BATCH_SIZE` | 오래된 초기 판정의 Batch 병행 |

기본 발굴은 최근 90일·한국어·조회수 하한 0·유료 프로모션 표시 영상이다. 알려진 채널의 uploads 확보와 검색, 원문 갱신, 판정 대기열을 분리한다. 실제 관계는 설명·작성 채널이 확인된 제작자 댓글과 제한된 명시적 유료광고 제목으로 판단하며 원문 밖의 회사·별칭·URL을 만들지 않는다. 언어 불확실·광고주 미식별 영상은 확보와 공개를 구분해 보존한다. [누락 복구 방식과 개선 전후 검증](../../docs/validation/youtube-paid-recovery/README.md)을 참고한다.

## 상태와 보존

체크포인트·SQLite·호출 원장·영수증은 공유 연구 볼륨에 보존하며 단일 worker가 상태를 소유한다. `PARTIAL`의 제공자 제한·대기·재시도는 사유를 확인하고 재개하며, 인증·모델 설정 실패는 설정을 고친 뒤 재개한다.

배포 종료는 작업 인계로 처리하고 수동 중지는 명시적인 재개까지 유지한다. Batch를 끄면 새 제출만 중지하고 기존 결과 회수·파일 삭제는 계속한다. 미완료 Batch·원응답 회수 대기가 있으면 이를 이해하지 못하는 이전 collector로 바꾸지 않는다.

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
