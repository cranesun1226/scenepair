# 운영 보조 도구

`automation.collector`는 외부 자료를 조사해 운영자가 검수할 후보를 만드는 도구다. 서비스 데이터와 공개 상태는 Django가 책임진다. 작업 지침은 루트 [AGENTS.md](../../AGENTS.md) 하나를 사용하며 하위 저장소·submodule을 만들지 않는다.

## 코드 통합과 실행 경계

기존 `advertiser_research` Django 소스와 `ptr_manage` 수집 소스는 이 `automation` 패키지로 통합했다. Django 설정은 `automation.apps.AutomationConfig`를 사용한다. 앱 label은 `advertiser_research`로 유지하므로 기존 DB 테이블·migration 이력·권한·Admin URL과 내부 API는 그대로 사용한다. collector는 `python -m automation.collector.server_worker`로 별도 프로세스에서 실행하며 Django 설정을 초기화하지 않는다. PPL 판정과 검토 표본은 부모 패키지의 단일 원본을 공유한다.

수집기는 Django와 같은 `ptr_django/pyproject.toml`·`uv.lock`·Docker 이미지를 사용한다. 운영 수집기 이미지는 backend와 같은 빌드를 `porturun-advertiser:<SHA>`로 태깅한다. 코드 경계는 유지한다. collector 모듈은 Django를 가져오지 않으며 서비스 DB에 직접 접근하지 않고 내부 API로만 후보를 등록한다.

환경 값도 하나로 관리한다. 로컬은 루트 `.env`, 운영은 `production.env`의 광고주 발굴 수집기 항목을 사용한다. `just advertiser`와 Compose는 그 중 수집 값과 후보 등록 토큰(`ADVERTISER_RESEARCH_TOKEN`을 수집기 안에서 `RESEARCH_API_TOKEN`으로 전달)만 수집 프로세스에 넘긴다. DB·관리자·결제 값은 전달하지 않는다. Docker 빌드는 로컬 설정·인증 파일·연구 데이터를 이미지에서 제외한다.

이전의 `ptr_django/automation/collector/.env`가 남아 있으면 값을 루트 `.env`의 같은 이름 항목으로 옮긴 뒤 파일을 삭제한다. `RESEARCH_API_TOKEN`은 `ADVERTISER_RESEARCH_TOKEN`과 같은 값이므로 옮기지 않는다. 인증 파일과 `research-data`는 기존 위치에 둔다.

## 실행 방식 선택

| 작업 | 방식 | 영향 |
| --- | --- | --- |
| 운영 Admin에서 광고주 발굴 | 전용 서버 수집기 | 요청한 작업의 후보·제안을 내부 API에 등록. 기능을 켠 경우 슬롯 배포에 연동 |
| 수동 조사·보완·복구 | CLI `research`·`enrich` | 외부 조회 후 독립 SQLite와 검수 ZIP 생성 |
| 기존 Google Sheets 수집 | CLI `most_popular`·`search`·`channels` | YouTube 조회 후 설정한 시트에 기록 |
| 개발 검증 | `--help`·`just check-automation` | 외부 조회·시트 기록 없이 확인 |

기본 `just up`에는 수집기가 포함되지 않는다. 수동 CLI는 요청 시 실행·종료하고, 서버 수집기는 운영 기능이 활성화된 경우 대기하며 Admin 요청과 만료 정리를 처리한다. 새 수집을 자동 예약하지 않는다. 서버 설치·중지·슬롯 전환은 [배포 안내](../../deploy/README.md#admin-광고주-발굴-수집기), 인증·검수·보관은 [수집기 안내](collector/README.md)를 따른다.

기존 `just setup-manage`·`just check-manage`도 새 명령의 호환 별칭으로 유지한다.

## 로컬 준비

저장소 루트에서 실행한다. 도구별 Python 의존성과 `uv.lock`을 관리하고 `--frozen`으로 실행·검증한다. 기존 `.env`는 덮어쓰지 않는다.

```bash
just setup-automation
just advertiser --help
```

기존 시트 모드의 `--dry-run`도 YouTube API를 호출한다. Google Sheets 연결·기록만 생략하며 옵션을 빼면 시트에 기록한다. 실제 수집·외부 쓰기는 요청된 실행 범위에 포함될 때 수행한다. `purge`는 네트워크 없이 만료 파일을 삭제하므로 단순 검증 명령으로 사용하지 않는다.

`just setup-automation`은 `ptr_django` 의존성을 동기화한다. `just advertiser`는 루트 `.env` 중 실행에 필요한 값만 `uv`에 전달한다. 환경변수 지정도 지원한다. 서비스 DB·Django·관리자·배포 자격 증명은 수집기에 제공하지 않는다.

Google 인증 파일과 `.gcloud`는 Git과 Docker 빌드에서 제외한다. 인증 파일 상대 경로는 `automation/collector/` 기준이며 절대 경로도 지원한다. 실패 출력에도 토큰·인증 파일 내용·비밀 쿼리를 남기지 않는다. worktree 이동 시 `.venv`는 재생성하고 환경·인증 파일을 자동 복사하지 않는다.

## 검증과 데이터 보호

```bash
just check-automation
```

Django 개발 이미지에서 모의 외부 API·합성 인증값으로 검사한다. 실행 컨테이너에는 네트워크·환경 파일·Google 인증 파일을 제공하지 않는다. 로컬 테스트는 다음 명령도 사용할 수 있다. PR 전 공통 검사는 루트 지침을 따른다.

```bash
PYTHONPATH=ptr_django uv run --frozen --project ptr_django python -m pytest ptr_django/automation/collector/tests -q
```

현재 시트 중복 검사는 조회 후 추가 방식이므로 동일 시트의 실제 실행을 겹치지 않는다. 정기 실행·다중 호스트 운영을 추가할 때는 단일 실행, 중복·재시도, 시간 제한과 실패 관측을 함께 설계한다.

수집값은 검수 후보이며 사람이 확인한 값을 재실행으로 덮어쓰지 않는다. 도구가 Django 모듈을 가져와 서비스 DB를 직접 수정하거나 후보를 자동 공개하지 않는다. 공개·권한·검수의 의미는 [서비스 판단 기준](../../docs/product.md)을 따른다.


### 광고주 파생 사용 승인 확인

CLI의 기존 인기/검색/채널 모드(콘솔만 출력하는 `--dry-run` 포함), research/enrich,
직접 연구 실행/후보 생성/로컬 제안 저장/ZIP 작성, Sheet 헤더/행 기록은 내부 서버의 목적별 승인 응답을 확인한다.
전용 환경 파일의 `RESEARCH_API_ORIGIN`/`RESEARCH_API_TOKEN`을 사용한다. 도구에는 서비스 DB,
Admin 또는 웹 비밀값을 전달하지 않는다. `/internal/advertiser-research/v1/approval/` 응답에서
`advertiser_derivation.approved === true`이고 범위가 `advertiser-relationships:v1`이어야 한다.
불명확한 응답·연결 실패·서버 기능 OFF는 모두 중지한다. worker의 추출 플래그 true만으로는
허용되지 않으며 현재 서버 승인 기록/플래그를 별도로 확인한다. 서버 플래그는 기본 OFF다.
원문 조회 helper, 기존 Sheet ID 읽기와 purge는 보존/삭제 점검을 위해 유지한다.
구형 인기/검색/채널 CLI도 수집 완료 후, 각 영상의 판별/브랜드 추출 전, 파생 결과 출력 전에
현재 승인을 다시 확인한다. `--dry-run`에도 같은 검사를 적용하며 수집 중 철회된 승인을
최초 검사 결과로 대신하지 않는다. 원격 응답과 로컬 작업을 하나의 DB 트랜잭션으로 묶을 수
없으므로 서버 승인 응답 사이에 일어나는 철회를 원자적으로 막는다고 주장하지 않는다.

단위 검사에서는 모의 서버·API·Sheet만 사용하며 실제 제공자 승인이나 수집을 실행하지 않는다.
