# Advertiser — 유튜브 협찬·PPL 광고주 조사

## 운영 Admin에서 광고주 발굴

운영 Admin의 **광고주 발굴·검수**에서 기간(기본 30일)·업종(기본 14개 전체)을 선택하고 수집을 시작한다.
별도 서버 수집기가 요청 작업만 실행하며 후보를 페이지별로 자동 등록한다. ZIP 업로드와 Mac 실행은 필요하지 않다.
기존 로컬 조사 데이터는 자동으로 가져오지 않는다. 국적 필터는 없으며 한국어 관련 검색으로 발견한 후보를 사람이 판단한다.
수집 영상 수와 확정 광고주 기업 수는 별도로 표시한다. 제품 제공·제휴 링크만 있는 관계는 유료 광고주로 확정하지 않는다.

실행당 YouTube·네이버 검색 합계 80회·YouTube 및 네이버 API 요청 합계 200회·영상 상세 1,000건·30분의 상한을 적용한다. 채널에서도 광고 단서가 있는 영상만 후보로 등록한다.
상한·할당량에 도달하면 **부분 완료**로 남고, 운영자가 **이어하기**로 계속한다. 한 번에 하나만 실행하며 **중단**한 결과도 보존한다.
작업 점유가 만료되면 새 수집기가 체크포인트와 미전송 배치를 재개한다. 자동 예약 수집은 하지 않는다.

검수 화면에서 영상·유료 광고 관계·공식 기업을 확인하고 확정하거나, 사유를 남겨 제외한다. 브랜드 미확인 후보는 직접 브랜드를 지정한다.
확정에는 브랜드, 유료 협찬 유형, 사람이 확인한 광고 근거, 기업 연결, 공식 사이트, **기업 확인 공식 출처·기업 실체 확인 내용**이 필요하다.
같은 브랜드 묶음의 다른 영상까지 확정하지 않으며 기업 공개는 기존 Admin에서 별도로 한다.
공식 사이트를 입력하고 **공식 사이트 보완 조사**를 누르면 별도 작업으로 기업 제안이 자동 반영된다. 공식 기업 정보와 사람 검수값은 구분한다.
재수집·재전송은 기존 검수값을 덮어쓰지 않고 원문 변경은 재검수 표시로 남긴다. 동시에 다른 검수가 저장되면 다시 화면을 열어야 한다.

수집기 전용 환경 파일에는 YouTube/네이버 수집 설정과 `RESEARCH_API_TOKEN`만 저장한다. DB·Django·관리자·배포 자격 증명은 넣지 않는다.
`RESEARCH_API_ORIGIN`은 내부 Django 주소이며 운영 Compose가 활성 슬롯 주소를 지정한다. `RESEARCH_DATA_DIR=/state` 작업 볼륨은 슬롯 간 유지된다.
승인 설정이 false이면 자동 브랜드 추출·네이버 검색을 실행하지 않는다. 공식 사이트 지정 보완 조사는 네이버 없이 가능하다.
수집을 하지 않는 동안에도 worker가 시간마다 API 원문·만료 ZIP·전송 대기 자료를 정리한다.
기존 CLI·ZIP 가져오기는 수동 복구용으로 유지한다.

## 독립 조사와 Admin 검수

`research`와 `enrich`는 독립 SQLite 작업 저장소와 검수 ZIP만 사용한다.
Google Sheets·웹서비스 DB·유료 AI에는 연결하지 않는다. 아래 기존 시트 모드는 계속 사용할 수 있다.

```bash
just setup-manage
just advertiser --mode research --lookback-days 90 --output ptr_manage/advertiser/research-data/exports
just advertiser --mode research --resume <작업ID>
just advertiser --mode enrich --input <Admin에서_내려받은_JSON> --output ptr_manage/advertiser/research-data/exports
just advertiser --mode purge
```

조사에는 수집기 `.env`의 `YOUTUBE_API_KEY`를 사용한다. 공식 사이트 발견에는 별도 네이버 애플리케이션의
`NAVER_SEARCH_CLIENT_ID`·`NAVER_SEARCH_CLIENT_SECRET`이 필요하다. 웹서비스의 DB·배포 설정이나
클라우드 계정의 메인 Access Key를 이 환경 파일에 넣지 않는다.

2026-07-31부터 검색 API 신규 신청은 [NAVER API HUB](https://www.ncloud.com/product/applicationService/naverApiHub)에서 한다.
네이버 클라우드 콘솔 → NAVER API HUB → Application 등록에서 **웹문서**만 선택한다.
서비스 이용 신청·약관 확인 후 발급되는 Application의 Client ID·Client Secret을 수집기 `.env`에 저장하고
`NAVER_SEARCH_PROVIDER=api_hub`를 설정한다. 파일 권한은 600으로 유지하며 키를 로그·Git·결과 묶음에 넣지 않는다.
API HUB는 `https://naverapihub.apigw.ntruss.com/search/v1/webkr`와 `X-NCP-APIGW-API-KEY-ID`·`X-NCP-APIGW-API-KEY`를 사용한다.
기존 개발자센터 키는 `NAVER_SEARCH_PROVIDER=developers`로 지정해야 하며, provider 미지정 시 구형 동작을 유지한다.
신·구 키는 서로 호환되지 않는다. [공식 이관 가이드](https://guide.ncloud-docs.com/docs/apihub-migration)

**검색 데이터의 기업 조사 목적 이용 범위를 확인하기 전에는 `NAVER_SEARCH_APPROVED=false`를 유지한다.**
인증값을 저장해도 자동 검색은 실행하지 않고 `naver_policy_review_required`를 보고한다.
개발자센터의 [2026-09-07 검색 API 약관 개정](https://developers.naver.com/notice/article/33400)은 검색결과 제공 목적,
가공·저장·AI 입력·수익 활용을 제한한다. API HUB에 적용되는 조건과 우리 조사 방식의 허용 여부를 별도로 확인한 뒤에만 true로 설정한다.
검색 결과 원문은 기업 근거로 저장하지 않으며 실제 공식 페이지에서 확인한 값과 출처를 사용한다.
키가 없으면 `naver_not_configured`로 기업 확인 대기 상태가 된다.
운영자가 공식 사이트를 지정한 `enrich`는 이 검색 API와 승인 옵션 없이도 실행할 수 있다.

`research_terms.json`의 14개 업종에 유료 프로모션 필터 검색과 `유료광고`·`협찬` 텍스트 검색을 적용한다.
처음에는 90일을 30일 구간으로 순회하고, 다음 완료 작업부터는 7일을 겹쳐 수집한다.
채널 전체 업로드 자동 확장은 하지 않는다. 수동 CLI의 명시적 채널 입력만 별도로 지원한다. 영상 상세는 50개씩 조회한다.
검색 요청은 재시도를 포함해 실행당 기본 80회(`--search-call-budget 1~80`)로 제한한다.
상한·할당량에 도달하면 부분 ZIP과 작업 ID를 출력하므로 다음 실행에서 `--resume`을 사용한다.
브랜드 보조 필드 미반환·권한 오류는 영상 상세 수집을 막지 않는다. 누락된 프로모션 표시를 false로 바꾸지 않는다.

**정책 확인 전에는 `YOUTUBE_EXTRACTION_APPROVED=false`를 유지한다.** 미승인 상태에서는 수집을 차단한다.
검색 결과나 API 유료 프로모션 표시로 후보를 우회 등록하지 않는다. 명시적 유료 고지는 제목과 설명을 모두 검사한다.
유료 PPL 고지 없는 영상, 제품 제공·제휴 수수료·자체 홍보만 있는 영상은 등록하지 않는다.
수수료/제품 제공이 함께 있으면 독립된 브랜드의 유료 관계 고지가 필요하다. 제품명·해시태그로 기업을 추론하지 않는다.
영상 다운로드·자막 수집·YouTube DOM 수집은 하지 않고, 운영자가 정상 재생으로 브랜드·기업을 최종 확인한다.
판정 원본은 `ptr_django/advertiser_research/ppl_policy.py`이며 `python3 scripts/sync-ppl-policy`로 수집기에 복사한다.
`just check`는 모듈과 실제 검토 표본의 동일성을 검사한다.

공식 기업 사이트는 HTTP HTML, JSON-LD, 회사·제품·문의·캠페인 페이지의 명시적 값만 조사한다.
브랜드와 법인명, 업무 문의와 일반 문의는 분리한다. 검색 순위나 같은 도메인만으로 법인·기업을 합치지 않는다.
기업당 HTML 10페이지·총 120초·요청 15초·응답 2MB, 로고 다운로드 3개까지 제한한다.
robots 규칙, 공개 IP 확인, DNS 고정 연결과 리다이렉트 재검증을 사용한다. 로그인·폼 제출은 하지 않는다.
JavaScript 사이트만 아래처럼 브라우저를 설치하고 `RESEARCH_BROWSER=true`로 설정할 수 있다.

```bash
uv run --frozen --project ptr_manage/advertiser playwright install chromium
# Linux에서는 playwright install --with-deps chromium 사용
# 컨테이너 선택 설치: docker build --target browser -t advertiser-browser ptr_manage/advertiser
```

브라우저 요청도 공개 주소 검사 HTTP를 통해 중계하며 POST·WebSocket은 차단한다.
Chromium이 없거나 렌더링에 실패하면 기업 확인 대상으로 남긴다.
PNG·JPEG·WebP는 크기·형식·메타데이터를 검증하고 WebP로 정규화한다.
SVG는 출처 URL만 보존한다. 로고 사용 조건은 자동 승인하지 않는다.

결과 폴더는 `RESEARCH_DATA_DIR`(기본 `ptr_manage/advertiser/research-data`) 안에 둔다.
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

API 원문은 마지막 조회 후 30일 내 갱신·삭제해야 한다. 수집기 실행 시작과 `--mode purge`가 SQLite 원문·제안·만료 ZIP을
정리한다. 수집을 쉬는 동안에도 최소 일 단위로 purge와 Django 만료 명령을 수행한다. 수집 예약은 만들지 않는다.
관리 폴더 밖으로 내려받거나 복사한 ZIP·보완 JSON·백업 사본도 운영자가 같은 기한에 삭제한다.
Admin에서 가져온 원문은 `python manage.py expire_advertiser_research`로 외부 요청 없이 삭제한다.
공개 응답에서도 만료된 API 제목·채널명·게시일을 숨긴다. 운영자가 직접 확인한 근거와 독립 기업 공식 자료는 보존한다.
이미 확정한 영상의 삭제·비공개를 확인하려면 `research` 갱신 ZIP을 다시 가져온다.

실제 운영 시작 전에는 14개 업종에 걸친 영상 100건을 사람이 정상 재생으로 확인하고, 검색·채널 발견 경로별 누락,
브랜드 제안 오판, 공식 사이트·법인·업무 문의·로고 확보율, 미확인 건수와 검수 소요 시간을 각각 기록한다.
검색 기간·작업 완료 여부·부분 수집 범위를 함께 보고하고 전수 수집으로 표현하지 않는다.
자동 테스트의 합성 표본은 이 실제 검증을 대신하지 않는다.

## 기존 Google Sheets 수집

조회 시점 기준 **한국 인기 동영상**(YouTube `chart=mostPopular`, `regionCode=KR`)의
제목+설명란에서 유료광고 고지 문구를 찾아내고, 추정 광고주와 함께
[Google Sheet](https://docs.google.com/spreadsheets/d/1f6Hqc44UwiM08FHVvGJA_hxDENVg_0rgpstAw6iNZl4/edit?gid=0#gid=0)에 자동 등록합니다.

> 기존 시트 모드는 크리에이터가 기재한 고지 문구(유료광고/협찬/제공 등)를 사용하므로,
> 시트의 `추정광고주` 컬럼은 후보이며 검수가 필요할 수 있습니다.

## 1. 사전 준비

1. **YouTube Data API v3 키 발급**: Google Cloud Console → API 사용 설정
   (YouTube Data API v3) → 사용자 인증 정보 → API 키 생성
2. **서비스계정 인증**: 같은 프로젝트에서 서비스계정을 생성합니다.
   조직에서 JSON 키 발급을 차단한 경우 아래의 키 없는 위임 인증을 사용합니다.
   키 발급이 허용된 환경에서는 JSON을 `ptr_manage/advertiser/service-account.json`으로
   저장할 수 있습니다. 인증 파일은 Git에 커밋하지 않습니다.
3. **시트 공유**: 위 구글 시트에 서비스계정 이메일(`xxx@xxx.iam.gserviceaccount.com`)을
   **편집자**로 초대 (gid=0 첫 번째 탭에 기록됨)

### JSON 키가 차단된 조직의 인증

[Google 공식 위임 인증 절차](https://docs.cloud.google.com/docs/authentication/use-service-account-impersonation)를
사용합니다. 서비스계정에는 프로젝트 역할을 부여하지 않아도 됩니다.
사용자에게 해당 서비스계정 리소스의 **서비스 계정 토큰 생성자**
(`roles/iam.serviceAccountTokenCreator`) 역할을 부여하고 프로젝트의
**IAM Service Account Credentials API**를 사용 설정해야 합니다.
이 권한은 해당 서비스계정으로 단기 토큰을 발급할 수 있게 하므로
서비스계정의 시트 공유 범위를 제한하세요.

Google Cloud CLI 설치 후 저장소의 `ptr_manage/advertiser/`에서 실행합니다.

```bash
mkdir -p .gcloud
chmod 700 .gcloud
CLOUDSDK_CONFIG="$PWD/.gcloud" gcloud auth application-default login \
  --impersonate-service-account=advertiser-collector@porturun-youtube.iam.gserviceaccount.com \
  --project=porturun-youtube --disable-quota-project \
  --scopes=https://www.googleapis.com/auth/cloud-platform
```

이 Mac에 설치한 CLI 경로는
`~/.local/share/advertiser-tools/google-cloud-sdk/bin/gcloud`입니다.
`gcloud`가 PATH에 없으면 위 명령의 `gcloud`를 해당 경로로 바꾸고
`CLOUDSDK_PYTHON="$PWD/.venv/bin/python"`도 명령 앞에 지정하세요.

로그인을 완료한 뒤 `.env`에 다음 값을 설정합니다.

```dotenv
GOOGLE_CREDENTIALS_JSON=./.gcloud/application_default_credentials.json
```

`GOOGLE_CREDENTIALS_JSON`은 기존 `GOOGLE_SERVICE_ACCOUNT_JSON`보다
우선하며, 서비스계정 키와 Google Cloud CLI 위임 인증 파일을 모두 지원합니다.
위임 인증 파일에도 사용자 갱신 토큰이 들어 있으므로 `.gcloud/`는
Git에서 제외되며 다른 사람과 공유하면 안 됩니다.
인증 파일을 저장한 뒤 `chmod 600 .gcloud/application_default_credentials.json`으로
파일 권한을 제한하세요. 로그인 만료나 철회로 갱신이 실패하면 위 로그인
명령으로 다시 인증합니다.

## 2. 설치

Python 3.12와 `uv.lock`을 기준으로 실행합니다. 저장소 루트에서 준비하면
전용 `.venv`를 생성하고 `.env`가 없을 때만 예시 파일을 복사합니다.

```bash
just setup-manage
```

`ptr_manage/advertiser/.env`에 API 키와 인증 경로를 설정합니다.
기존 환경 파일을 예시 파일로 덮어쓰지 않습니다. 이 도구는 루트 Git 저장소에서
관리하며 웹서비스와 의존성·환경 파일을 공유하지 않습니다.

## 3. 실행

```bash
just advertiser --help
just advertiser --mode most_popular --dry-run          # YouTube 조회만, 시트 연결 없음
just advertiser --mode most_popular --max-results 50    # 지정한 시트에 기록
just advertiser --mode search --query 프로틴 --order viewCount
just advertiser --mode channels --channels-file channels.txt
```

`channels.txt`는 `channels.txt.example`을 복사해 채널 ID를 한 줄에 하나씩 적습니다.

`--max-results`는 1~50이며, 생략하면 `.env`의 `MAX_RESULTS`(기본 50)를
사용합니다. 채널 모드에서는 각 채널의 조회 개수에 적용됩니다.
`--max-pages`는 인기 영상 모드의 페이지 수이며 1 이상이어야 합니다.
검색 모드에는 비어 있지 않은 `--query`가 필요합니다.

`.env`의 `SHEET_NAME`을 비워 두면 첫 번째 탭에 기록합니다.
현재 연결 검증 결과는 `API 연결 테스트` 탭에 있으며, 이 탭으로 실행하려면
다음처럼 이름을 지정할 수 있습니다.

```bash
SHEET_NAME="API 연결 테스트" uv run --frozen --project ptr_manage/advertiser python ptr_manage/advertiser/main.py --max-results 50
```

### 판별과 기록 방식

- 영문 키워드는 단어 경계를 확인하므로 `Apple`을 `PPL`로 감지하지 않습니다.
- `유료광고가 아닙니다`, `협찬을 받지 않았습니다`, `#광고아님` 등의
  부정 표현은 제외하고, 다른 문장의 실제 광고 고지는 유지합니다.
- `광고/협찬 문의` 같은 연락 안내는 광고 집행 고지로 취급하지 않습니다.
- 광고주 후보는 `[나이키] 광고`, `삼성전자에서 협찬`, `sponsored by Nike`
  등의 문구에서 브랜드와 광고·협찬 관계가 명시된 경우에만 추출합니다.
  해시태그는 광고 고지와 같은 줄에 있어도 광고주의 근거로 사용하지 않습니다.
- 후보는 대소문자를 구분하지 않고 중복을 제거합니다. 규칙 기반 추정이므로
  후보 검수는 필요합니다. 광고 고지가 있지만 브랜드를 확인할 수 없으면
  `추정광고주`는 빈칸으로 기록하고 콘솔에 미확인 건수를 표시합니다.
  광고 고지와 근거는 계속 기록하므로 수동 검수 대상을 놓치지 않습니다.
- 실제 검수한 불도그 영상(`OAr4oTwtL8A`)의 광고 브랜드는 영상 배너에만
  표시되어 있습니다. 텍스트의 `#리니지클래식 #리니지m #불도그`는 광고주로
  추정하지 않습니다. 배너 분석은 현재 자동 수집기의 지원 범위에 포함되지 않습니다.
- 영상 ID로 한 번의 수집 안에서 중복을 제거하며, 시트에 이미 있는 영상도
  다시 추가하거나 수정하지 않습니다. 따라서 수동으로 검수한 광고주와 근거는
  재실행 시 덮어쓰지 않습니다. ID가 없는 영상은 제외합니다.
- 기존 영상 ID 조회에 실패하면 헤더 수정과 행 추가를 중단합니다.
  `--dry-run`에서는 시트에 연결하지 않습니다.

## 4. 테스트

```bash
just check-manage
```

테스트 컨테이너는 네트워크와 실제 API 키·서비스계정 없이 실행합니다.
광고 판별 회귀 테스트와 함께 모의 YouTube API·워크시트로 인기 영상,
검색, 채널 수집부터 시트 기록까지 검증합니다. 동일 데이터 재실행,
수집·기존 ID 조회 실패, dry-run, CLI 입력값 검증도 포함합니다.

## 파일 구성

| 파일 | 역할 |
| --- | --- |
| `main.py` | 수집→판별→시트 기록 오케스트레이션 |
| `config.py` | `.env` 설정 로딩/검증 |
| `youtube_client.py` | 인기/검색/채널 영상 수집 |
| `ad_detector.py` | 고지 문구 판별 + 광고주 후보 추출 |
| `sheets_client.py` | 시트 헤더/중복제거/추가 |
| `tests/` | 판별 회귀 테스트 및 모의 API 통합 테스트 |
