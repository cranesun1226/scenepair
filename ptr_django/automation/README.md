# 운영 보조 도구

`automation.collector`는 YouTube API 원문을 수집하고 GPT로 광고 이름·홍보 관계·명시된 소속을 판정한다. 서비스 데이터와 공개 상태 변경은 Django의 원문 검증·권한·감사 흐름이 책임진다. 작업 지침은 루트 [AGENTS.md](../../AGENTS.md)를 따른다.

## 코드와 실행 경계

Django 앱은 `automation.apps.AutomationConfig`, 기존 앱 label은 `advertiser_research`다. 기존 DB 테이블·migration·권한·Admin·감사 기록을 유지한다. 별도 수집기 프로세스는 `python -m automation.collector.server_worker`로 실행한다. collector는 Django를 초기화하거나 서비스 DB에 직접 접근하지 않고 전용 내부 API를 사용한다.

Django와 수집기는 `ptr_django/pyproject.toml`·`uv.lock`·Docker 이미지를 공유한다. 환경 원본은 로컬 루트 `.env`, 운영 `production.env`다. Compose와 `just advertiser`는 필요한 수집 값과 후보 등록 전용 토큰만 전달하며 DB·관리자·결제 비밀값은 수집기에 제공하지 않는다. 환경 파일과 원문·인증 파일은 Git·Docker 빌드에 포함하지 않는다.

## 현재 실행 방식

| 작업 | 실행 경로 | 결과 |
| --- | --- | --- |
| 최근 영상 발굴·누적 영상 갱신 | 서버 `server_worker` | API 원문과 판정 대기열을 외부 SQLite에 저장하고 Django 내부 API로 전달 |
| 원문 근거 공개 | Django `automatic_services` | 원문·관계·담당자 권한 검증 후 광고명 프로필과 영상 관계 저장; 공개 설정이 켜진 경우 공개 |
| 기존 운영 자료 검수·복구 | Admin과 기존 ZIP 가져오기 | 수동 검수·독립 공식 자료·감사 이력 보존 |
| 로컬 원문 만료 정리 | CLI `--mode purge` | 네트워크 없이 지정한 로컬 저장소의 만료 자료 정리 |
| 판정 품질 평가 | `automation.collector.advertiser_eval` | 동결 출력의 오프라인 채점 또는 명시한 GPT 평가; 서비스에 등록·공개하지 않음 |

새 발굴 경로의 기업 웹검색·법인 조사·로고 수집·브라우저·자막·보완 조사 CLI는 제거했다. 영상 설명과 API에서 작성 채널이 확인된 제작자 댓글만 판정 근거다. 제목·채널명은 문맥이며 광고 이름의 출처로 사용하지 않는다. URL은 원문에서 추출하고 정제하며 목적지 페이지를 가져오지 않는다.

자동 흐름, 관계 유형과 모델 평가 계약은 [자동 PPL 경로](../../docs/automatic-ppl.md)를 따른다. 설치·예약·재개·보존은 [수집기 운영 안내](collector/README.md)에 있다. 기본 `just up`에는 수집기가 포함되지 않는다.

## 로컬 준비와 검증

저장소 루트에서 실행한다. 기존 `.env`를 덮어쓰지 않고 공통 의존성을 사용한다.

```bash
just setup-automation
just advertiser --help
just check-automation
```

`just check-automation`은 모의 API와 합성 토큰으로 검사하며 실제 수집·GPT 호출·서비스 데이터 기록을 하지 않는다. 로컬 단위 검사는 다음 명령도 사용한다.

```bash
PYTHONPATH=ptr_django uv run --frozen --project ptr_django python -m pytest ptr_django/automation/collector/tests -q
```

CLI는 `--mode purge`만 지원한다. 실제 데이터 정리 명령이므로 도움말·단위 검사의 대체 명령으로 사용하지 않는다. 새 수집은 서버 worker가 수행한다. 기존 Sheets 자료·인증 파일은 자동으로 가져오거나 삭제하지 않는다.

## 검증·공개·데이터 보호

수집기는 단일 GPT 판정에서 여러 광고 대상을 함께 회수하며 한 PAID 후보가 다른 대상의 검사를 생략하게 하지 않는다. 잘못된 후보·별칭·상품·링크 선택은 해당 부분의 진단으로 남기고 정상 광고주는 먼저 전달한다. Django가 같은 공유 계약으로 이름·발췌·댓글 작성 채널·안내 링크를 다시 검증한다.

광고명 프로필은 영상에서 확인된 명칭을 뜻한다. 법인 실체·공식 홈페이지·가입 계정의 소유권을 확인한 것으로 표시하지 않는다. 기존 수동 기업·공식 조사·로고·운영 검수와 감사 이력은 보존하며 기계 재수집으로 덮어쓰지 않는다. 가입 계정 연결은 별도의 기업 확인 절차를 거친다.

YouTube 원문·발췌·댓글·안내 링크와 자동 판정 자료는 원래 수집 시각에서 30일 내 갱신하거나 삭제한다. 댓글 오류나 부분 재판정 때문에 이전 자료의 수명을 연장하지 않는다. 원문 만료 뒤 비가역 식별값과 감사 ID를 사용해 프로필의 연속성을 유지하되 공개에는 새 원문과 관계 검증이 필요하다.

토큰·개인정보·원문·URL 비밀 쿼리를 로그·오류 추적·검사 출력에 넣지 않는다. 검증 산출물은 저장소 밖의 접근 제한된 경로에 저장하고 복사본도 같은 원문 만료 기한을 적용한다. PR·출시 검사는 [개발 안내](../../docs/development.md), 운영 릴리스는 [운영 안내](../../deploy/README.md)를 따른다.

기본 발굴은 최근 90일·한국어·조회수 하한 0이다. 알려진 채널의 공식 uploads를 검색·LLM 없이 90일 경계까지 먼저 확보한 뒤 분석 대기열을 처리한다. 확보 단계는 중단 커서를 유지하고 장기 분석 중 15분마다 다시 확인한다. 검색 세 정렬은 이후 별도로 진행한다. 동일 원문 지문의 정상 판정 1회·실질 보정 최대 1회·실제 POST 최대 3회와 호출 원장은 [자동 PPL 경로](../../docs/automatic-ppl.md#호출-한도와-관측)에 설명한다. 실제 API 호출 없는 회귀에는 1,064개 채널 확보, 중단 재개, 90일 경계, 100회 분석 재개, 댓글 순서/링크 변환, run 간 커서, 검색 할당량과 uploads 분리, 공개 영수증 집계가 포함된다.
