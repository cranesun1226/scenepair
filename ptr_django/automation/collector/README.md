# Advertiser — 유튜브 협찬·PPL 광고주 조사

이 문서는 조사·검수 담당자의 실행 절차다. 개발 경계와 실행 모드 선택은 [보조 도구 안내](../README.md), 서버 설치는 [서버 설치와 슬롯 전환](#서버-설치와-슬롯-전환)를 따른다.

- 평소 운영: [Admin 발굴](#운영-admin에서-광고주-발굴)
- 수동 조사·복구: [독립 조사와 검수](#독립-조사와-admin-검수)
- 자동 예약·기업 누적·실제 로고 확보: [자동 PPL 경로](../../../docs/automatic-ppl.md). 새 광고주 발굴은 자동 경로만 사용한다. 이 문서의 업종 키워드·수동 수집 설명은 이전 작업 기록과 CLI 복구 경로를 위한 것이다.

## 운영 Admin에서 광고주 발굴

운영 Admin의 **광고주 발굴·검수**는 자동 수집 상태(최근 시작·다음 예약)와 기존 후보 검수를 보여 준다. 업종 키워드로 수동 수집을 시작하는 기능은 종료했다.
이미 발급된 수동 작업은 수집기가 끝까지 처리하지만 중단 후 이어하지 않는다. ZIP 업로드와 Mac 실행은 필요하지 않다.
기존 로컬 조사 데이터는 자동으로 가져오지 않는다. 국적 필터는 없으며 한국어 관련 검색으로 발견한 후보를 사람이 판단한다.
수집 영상 수와 확정 광고주 기업 수는 별도로 표시한다. 제품 제공·제휴 링크만 있는 관계는 유료 광고주로 확정하지 않는다.

실행당 YouTube·네이버 검색 합계 80회·YouTube 및 네이버 API 요청 합계 200회·영상 상세 1,000건·30분의 상한을 적용한다. 채널에서도 광고 단서가 있는 영상만 후보로 등록한다.
상한·할당량에 도달하면 **부분 완료**로 남는다. 이어하기는 보완 조사 작업에만 제공한다. 한 번에 하나만 실행하며 **중단**한 결과도 보존한다.
작업 점유가 만료되면 새 수집기가 체크포인트와 미전송 배치를 재개한다. 자동 예약 수집은 하지 않는다.

검수 화면에서 영상·유료 광고 관계·공식 기업을 확인하고 확정하거나, 사유를 남겨 제외한다. 브랜드 미확인 후보는 직접 브랜드를 지정한다.
확정에는 브랜드, 유료 협찬 유형, 사람이 확인한 광고 근거, 기업 연결, 공식 사이트, **기업 확인 공식 출처·기업 실체 확인 내용**이 필요하다.
같은 브랜드 묶음의 다른 영상까지 확정하지 않으며 기업 공개는 기존 Admin에서 별도로 한다.
공식 사이트를 입력하고 **공식 사이트 보완 조사**를 누르면 별도 작업으로 기업 제안이 자동 반영된다. 공식 기업 정보와 사람 검수값은 구분한다.
재수집·재전송은 기존 검수값을 덮어쓰지 않고 원문 변경은 재검수 표시로 남긴다. 동시에 다른 검수가 저장되면 다시 화면을 열어야 한다.

수집기는 루트 `.env` 또는 운영 `production.env`에서 YouTube/네이버 수집 설정과 후보 등록 토큰만 전달받는다. DB·Django·관리자·배포 자격 증명은 수집기 프로세스에 전달하지 않는다.
`RESEARCH_API_ORIGIN`은 내부 Django 주소이며 운영 Compose가 활성 슬롯 주소를 지정한다. `RESEARCH_DATA_DIR=/state` 작업 볼륨은 슬롯 간 유지된다.
`NAVER_SEARCH_APPROVED=false`이면 네이버 검색을 실행하지 않는다. 유료 고지 기반 브랜드 추출에는 별도 목적 승인 설정을 사용하지 않는다. 공식 사이트 지정 보완 조사는 네이버 없이 가능하다.
수집을 하지 않는 동안에도 worker가 시간마다 API 원문·만료 ZIP·전송 대기 자료를 정리한다.
기존 CLI·ZIP 가져오기는 수동 복구용으로 유지한다.

## 서버 설치와 슬롯 전환

`ADVERTISER_RESEARCH_ENABLED=False` 상태로 확장 스키마·검수 화면·내부 API를 먼저 배포한다.
`ADVERTISER_RESEARCH_TOKEN`에는 새 수집 전용 무작위 인증값(32자 이상)을 설정한다. DB·관리자 비밀번호를 재사용하지 않는다.
수집 값(별도의 YouTube 수집 키, 네이버 검색 키, 기존 정책 승인 옵션)은 `production.env`의 광고주 발굴 수집기 항목에 저장한다.
`compose.release.yml`은 이 값과 `ADVERTISER_RESEARCH_TOKEN`만 수집기 컨테이너에 전달하며 DB·관리자·결제 값은 넘기지 않는다.
이전 `/etc/porturun/advertiser-collector.env`를 쓰던 서버는 배포 전에 값을 `production.env`로 옮기고(`RESEARCH_API_TOKEN` 제외),
`ADVERTISER_COLLECTOR_ENV_FILE` 항목을 지운다. 이전 파일은 rollback 기간 동안 권한 600으로 보관한다. 토큰·API 키는 로그·Git·채팅에 출력하지 않는다.

검수 기능은 기존 관리자 MFA·운영 관리자 그룹을 사용한다. 기능 비활성 상태에서도 기존 후보 검수는 가능하다.
내부 API `/internal/advertiser-research/v1/`은 전용 토큰을 요구하고 모든 공개 Nginx 경로에서 404로 차단된다.
수집기는 해당 릴리스의 Django 내부 주소만 사용하며 기계 토큰으로 확정·제외·기업 공개를 실행할 수 없다.

격리 검사 후 병합된 main의 전체 SHA로 배포한다. 설정과 공식 API 승인 범위를 확인한 뒤 기능을 true로 설정하고 같은 배포 절차를 실행한다.
배포 스크립트는 이전 수집기를 중지한 후 새 슬롯의 수집기 이미지와 내부 API 인증을 확인하고 시작한다.
일반 rollback은 복귀 슬롯의 [현재 보호 기준](../../../deploy/compatibility.md#보호된-슬롯-기준)을 검사한다. 수집기의 enabled/PPL 버전 2만으로 목적별 관문을 보장하지 않는다. 관문 없는 구버전은 일반 rollback에서 거부하며 [명시적 제한 복구](../../../deploy/compatibility.md#제한-복구와-실패-대응)만 가능하다.
공유 이름의 `${DEPLOY_PROJECT}-advertiser-research` 볼륨은 슬롯 교체·rollback 중 삭제하지 않는다.
`ADVERTISER_RESEARCH_ENABLED=False`로 다시 배포하면 새 수집을 끄고 기존 후보·검수 결과는 보존한다.

수집기는 내부 claim/heartbeat에 판정 버전과 기존 `YOUTUBE_EXTRACTION_APPROVED` 상태를 보고한다.
최근 240초 내 준비 보고·판정 버전 2·승인 true가 모두 확인되어야 새 수집/이어하기가 가능하다.
기존 정책 승인 설정을 임의 변경하지 않는다. 구버전 작업·배치는 차단하고 새 작업만 수동 시작한다.
상세 조회 수와 고지를 통과한 PPL 영상 수, 검수 후보 수, 확정 기업 수를 따로 확인한다.

기존 자동 수집의 미검수 후보는 백업 후 아래 명령으로 먼저 사전 점검한다. 구버전의 `--legacy-job`은 자동 배치 수신 기록,
요청자·생성 기간·수집 경로와 수동 가져오기 부재로 출처를 확인한다. 사람이 검수/수정했거나 기업·광고 근거에 연결된 자료와
출처 불명 자료는 보호한다. 동일 점검 지문으로만 적용하며 후보·제안 잠금 후 상태를 다시 확인한다.

```bash
python manage.py clean_unreviewed_ppl --actor <운영자명> --legacy-job <기존-작업-UUID>
python manage.py clean_unreviewed_ppl --actor <운영자명> --legacy-job <기존-작업-UUID> --apply --expected-digest <사전점검-digest>
```

삭제는 부적합 미검수 후보와 연결 원문·제안에 한정한다. 기업·사람의 기록·작업 체크포인트는 삭제하지 않는다.
구버전 수집기 임시 자료는 기존 30일 만료를 유지하며 해당 작업을 재개하거나 배치를 재전송하지 않는다.

운영에서는 새 수집·부분 완료·중단·수동 이어하기를 확인한다. 실제 품질 검수 기준은 아래 만료 정리와 품질 확인을 따른다. matching-worker는 시간 단위로 Django API 사본을 정리하고 수집기는 로컬 원문·ZIP·전송 대기 자료를 정리한다. 외부로 복사한 자료도 같은 기한에 정리한다.

## 독립 조사와 Admin 검수

`research`와 `enrich`는 독립 SQLite 작업 저장소와 검수 ZIP만 사용한다.
Google Sheets 연동은 제거했다. 웹서비스 DB·유료 AI에는 연결하지 않는다. 운영 후보 등록은 내부 API를 사용하고, 수동 조사 결과는 Admin에서 검수 ZIP으로 가져온다.

```bash
just setup-automation
just advertiser --mode research --lookback-days 90 --output ptr_django/automation/collector/research-data/exports
just advertiser --mode research --resume <작업ID>
just advertiser --mode enrich --input <Admin에서_내려받은_JSON> --output ptr_django/automation/collector/research-data/exports
just advertiser --mode purge
```

### API 설정과 이용 범위

조사에는 루트 `.env`(운영은 `production.env`)의 수집 전용 `YOUTUBE_API_KEY`를 사용한다. 공식 사이트 발견에는 별도 네이버 애플리케이션의
`NAVER_SEARCH_CLIENT_ID`·`NAVER_SEARCH_CLIENT_SECRET`이 필요하다. 수집기 프로세스에는
`just advertiser`와 Compose가 수집 값과 후보 등록 토큰만 전달한다. 클라우드 계정의 메인 Access Key를 수집 값으로 쓰지 않는다.

2026-07-31부터 검색 API 신규 신청은 [NAVER API HUB](https://www.ncloud.com/product/applicationService/naverApiHub)에서 한다.
네이버 클라우드 콘솔 → NAVER API HUB → Application 등록에서 **웹문서**만 선택한다.
서비스 이용 신청·약관 확인 후 발급되는 Application의 Client ID·Client Secret을 루트 `.env`에 저장하고
`NAVER_SEARCH_PROVIDER=api_hub`를 설정한다. 파일 권한은 600으로 유지하며 키를 로그·Git·결과 묶음에 넣지 않는다.
API HUB는 `https://naverapihub.apigw.ntruss.com/search/v1/webkr`와 `X-NCP-APIGW-API-KEY-ID`·`X-NCP-APIGW-API-KEY`를 사용한다.
기존 개발자센터 키는 `NAVER_SEARCH_PROVIDER=developers`로 지정해야 하며, provider 미지정 시 구형 동작을 유지한다.
신·구 키는 서로 호환되지 않는다. [공식 이관 가이드](https://guide.ncloud-docs.com/docs/apihub-migration)

**검색 데이터의 기업 조사 목적 이용 범위를 확인하기 전에는 `NAVER_SEARCH_APPROVED=false`를 유지한다.**
검색 목적 승인이 없으면 자동 검색을 실행하지 않고 `naver_policy_review_required`를 보고한다.
개발자센터의 [2026-09-07 검색 API 약관 개정](https://developers.naver.com/notice/article/33400)은 검색결과 제공 목적,
가공·저장·AI 입력·수익 활용을 제한한다. API HUB에 적용되는 조건과 우리 조사 방식의 허용 여부를 별도로 확인한 뒤에만 true로 설정한다.
검색 결과 원문은 기업 근거로 저장하지 않으며 실제 공식 페이지에서 확인한 값과 출처를 사용한다.
키가 없으면 `naver_not_configured`로 기업 확인 대기 상태가 된다.
운영자가 공식 사이트를 지정한 `enrich`는 이 검색 API와 승인 옵션 없이도 실행할 수 있다.

### 수집과 공식 기업 확인

CLI `research`는 부모 패키지 `automation/research_defaults.py`의 14개 업종 키워드에 `유료광고`·`paid sponsorship` 텍스트 검색을 적용한다. 복구용으로만 남아 있으며 업종 분류 정리 릴리스에서 제거한다.
처음에는 90일을 30일 구간으로 순회하고, 다음 완료 작업부터는 7일을 겹쳐 수집한다.
채널 전체 업로드 자동 확장은 하지 않는다. 수동 CLI의 명시적 채널 입력만 별도로 지원한다. 영상 상세는 50개씩 조회한다.
검색 요청은 재시도를 포함해 실행당 기본 80회(`--search-call-budget 1~80`)로 제한한다.
상한·할당량에 도달하면 부분 ZIP과 작업 ID를 출력하므로 다음 실행에서 `--resume`을 사용한다.
브랜드 보조 필드 미반환·권한 오류는 영상 상세 수집을 막지 않는다. 누락된 프로모션 표시를 false로 바꾸지 않는다.

유료 PPL 고지 판정은 별도 목적 승인 플래그 없이 실행한다.
검색 결과나 API 유료 프로모션 표시로 후보를 우회 등록하지 않는다. 명시적 유료 고지는 제목과 설명을 모두 검사한다.
유료 PPL 고지 없는 영상, 제품 제공·제휴 수수료·자체 홍보만 있는 영상은 등록하지 않는다.
수수료/제품 제공이 함께 있으면 독립된 브랜드의 유료 관계 고지가 필요하다. 제품명·해시태그로 기업을 추론하지 않는다.
영상 다운로드·자막 수집·YouTube DOM 수집은 하지 않고, 운영자가 정상 재생으로 브랜드·기업을 최종 확인한다.
판정은 Django와 수집기가 `automation.ppl_policy`에서 함께 가져온다.
`just check`는 단일 정책의 실제 검토 표본을 검사한다.

공식 기업 사이트는 HTTP HTML, JSON-LD, 회사·제품·문의·캠페인 페이지의 명시적 값만 조사한다.
브랜드와 법인명, 업무 문의와 일반 문의는 분리한다. 검색 순위나 같은 도메인만으로 법인·기업을 합치지 않는다.
기업당 HTML 10페이지·총 120초·요청 15초·응답 2MB, 로고 다운로드 3개까지 제한한다.
robots 규칙, 공개 IP 확인, DNS 고정 연결과 리다이렉트 재검증을 사용한다. 로그인·폼 제출은 하지 않는다.
JavaScript 사이트만 아래처럼 브라우저를 설치하고 `RESEARCH_BROWSER=true`로 설정할 수 있다.

```bash
uv run --frozen --project ptr_django playwright install chromium
# Linux에서는 playwright install --with-deps chromium 사용
# 컨테이너 선택 설치: docker build --target browser -t advertiser-browser ptr_django
```

브라우저 요청도 공개 주소 검사 HTTP를 통해 중계하며 POST·WebSocket은 차단한다.
Chromium이 없거나 렌더링에 실패하면 기업 확인 대상으로 남긴다.
PNG·JPEG·WebP는 크기·형식·메타데이터를 검증하고 WebP로 정규화한다.
SVG는 출처 URL만 보존한다. 로고 사용 조건은 자동 승인하지 않는다.

### ZIP 가져오기와 검수

결과 폴더는 `RESEARCH_DATA_DIR`(기본 `ptr_django/automation/collector/research-data`) 안에 둔다.
출력은 `<작업ID>-001.zip`이며 큰 결과는 여러 ZIP으로 분할한다. 각 묶음의 manifest에는 버전 1, 기간, 완료 여부,
만료 시각, 분할 순서, 정제된 실패 사유와 파일 SHA-256을 기록한다.
`candidates.jsonl`, `suggestions.jsonl`, `logos/`를 포함하며 영상·항목별 출처·확인 시각·원문 위치를 보존한다.
작업 저장소 잠금으로 중복 실행을 막고 검색 페이지·영상·기업 조사 결과를 재개한다.

로컬 Admin에 새 조사 테이블을 적용할 때는 `just manage migrate advertiser_research`를 사용한다.
이 확장은 `matching.0038`에 의존하며 기존 `0040` 제거 단계를 앞당기지 않는다. 운영 적용은 배포 절차를 따른다.
Django Admin의 **브랜드 조사 후보 → 조사 ZIP 가져오기**에서 미리보기 후 등록한다.
브랜드마다 기존 기업을 선택하거나 새 초안을 만들고, 사람이 확인한 근거·영상 시각·제품·협찬 유형을 입력한다.
법인명·업무 문의·기업 제품은 공식 출처와 대조해 검수 필드에 입력한다.
`확인한 제품·업무 문의 정보를 기업에 반영`을 선택한 경우에만 해당 기업 값에 반영한다.
로고는 `로고 공개 사용 조건 확인`을 선택해야 기업에 반영된다. 후속 조사 로고는 기존 검수 로고와 별도로 보존되며
운영자가 `최신 로고 제안을 검수 로고로 선택`을 선택한 뒤 출처·사용 조건을 다시 확인한다.
기업 공개는 기존 기업 Admin의 공개 검증·권한·감사 절차를 사용한다.
모든 브랜드가 확정·제외되어야 영상 검수가 끝난다. 원문 변경·삭제 시 기존 검수값을 유지하고 재검수 표시를 남긴다.
사이트가 불확실하면 `보완 조사할 공식 사이트`를 입력하고 목록의 보완 조사 파일 내려받기 → `enrich` → ZIP 가져오기로 보완한다.
미리보기는 사용자별로 서명되며 최대 15분·원문 만료 시각까지만 유효하다.

### 만료 정리와 품질 확인

API 원문은 마지막 조회 후 30일 내 갱신·삭제해야 한다. 수집기 실행 시작과 `--mode purge`가 SQLite 원문·제안·만료 ZIP을
정리한다. 수집을 쉬는 동안에도 최소 일 단위로 purge와 Django 만료 명령을 수행한다. 수집 예약은 만들지 않는다.
관리 폴더 밖으로 내려받거나 복사한 ZIP·보완 JSON·백업 사본도 운영자가 같은 기한에 삭제한다.
Admin에서 가져온 원문은 운영의 `scripts/production manage expire_advertiser_research`로 외부 요청 없이 삭제한다.
공개 응답에서도 만료된 API 제목·채널명·게시일을 숨긴다. 운영자가 직접 확인한 근거와 독립 기업 공식 자료는 보존한다.
이미 확정한 영상의 삭제·비공개를 확인하려면 `research` 갱신 ZIP을 다시 가져온다.

실제 운영 시작 전에는 14개 업종에 걸친 영상 100건을 사람이 정상 재생으로 확인하고, 검색·채널 발견 경로별 누락,
브랜드 제안 오판, 공식 사이트·법인·업무 문의·로고 확보율, 미확인 건수와 영상별 실제 검수 시간을 각각 기록한다. 영상은 중복 집계하지 않고 확정 기업 UUID의 고유 개수는 별도로 보고한다.
검색 기간·작업 완료 여부·부분 수집 범위를 함께 보고하고 전수 수집으로 표현하지 않는다.
자동 테스트의 합성 표본은 이 실제 검증을 대신하지 않는다.

## 이전 Sheets 작업 정리

구형 `most_popular`·`search`·`channels` 모드와 `--dry-run`은 실행 전에 거부한다.
인기 영상 기반 시트 작업은 운영 Admin 발굴 또는 `--mode research`로 전환한다.
추가 채널 목록은 `research --channels-file <파일>`로 지정한다.
기존 시트 데이터와 인증 파일은 자동 삭제·가져오기를 하지 않는다. Sheets 환경 설정은 더 이상 필요하지 않다.

## 개발 검증

```bash
just check-automation
```

테스트 컨테이너는 네트워크와 실제 API 키 없이 실행한다.
광고 판별·서버 후보 등록·재시도·검수값 보존·ZIP 복구를 모의 API로 검증한다.
제거한 시트 명령의 실행 차단, 수집기 환경 경계와 CLI 입력값 검증도 포함한다.
