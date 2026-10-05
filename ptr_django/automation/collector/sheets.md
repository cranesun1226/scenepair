# Google Sheets 수동 수집

기존 시트 업무가 필요할 때 사용하는 절차입니다. 서버 조사와 검수 ZIP은 [광고주 조사 안내](README.md)를 사용합니다.

조회 시점 기준 **한국 인기 동영상**(YouTube `chart=mostPopular`, `regionCode=KR`)의
제목+설명란에서 유료광고 고지 문구를 찾아내고, 추정 광고주와 함께
수집기 `.env`의 `SPREADSHEET_ID`로 지정한 Google Sheet에 등록합니다. 실행 전 대상 시트와 탭을 확인합니다.

> 기존 시트 모드는 크리에이터가 기재한 고지 문구(유료광고/협찬/제공 등)를 사용하므로,
> 시트의 `추정광고주` 컬럼은 후보이며 검수가 필요할 수 있습니다.

## 인증 준비

1. **YouTube Data API v3 키 발급**: Google Cloud Console → API 사용 설정
   (YouTube Data API v3) → 사용자 인증 정보 → API 키 생성
2. **서비스계정 인증**: 같은 프로젝트에서 서비스계정을 생성합니다.
   조직에서 JSON 키 발급을 차단한 경우 아래의 키 없는 위임 인증을 사용합니다.
   키 발급이 허용된 환경에서는 JSON을 `ptr_django/automation/collector/service-account.json`으로
   저장할 수 있습니다. 인증 파일은 Git에 커밋하지 않습니다.
3. **시트 공유**: 대상 구글 시트에 서비스계정 이메일(`xxx@xxx.iam.gserviceaccount.com`)을
   **편집자**로 초대 (gid=0 첫 번째 탭에 기록됨)

### JSON 키가 차단된 조직의 인증

[Google 공식 위임 인증 절차](https://docs.cloud.google.com/docs/authentication/use-service-account-impersonation)를
사용합니다. 서비스계정에는 프로젝트 역할을 부여하지 않아도 됩니다.
사용자에게 해당 서비스계정 리소스의 **서비스 계정 토큰 생성자**
(`roles/iam.serviceAccountTokenCreator`) 역할을 부여하고 프로젝트의
**IAM Service Account Credentials API**를 사용 설정해야 합니다.
이 권한은 해당 서비스계정으로 단기 토큰을 발급할 수 있게 하므로
서비스계정의 시트 공유 범위를 제한하세요.

Google Cloud CLI 설치 후 저장소의 `ptr_django/automation/collector/`에서 실행합니다. 아래 `<...>`는 실행 환경의 실제 값으로 바꿉니다.

```bash
mkdir -p .gcloud
chmod 700 .gcloud
CLOUDSDK_CONFIG="$PWD/.gcloud" gcloud auth application-default login \
  --impersonate-service-account='<수집용-서비스계정-이메일>' \
  --project='<수집용-프로젝트-ID>' --disable-quota-project \
  --scopes=https://www.googleapis.com/auth/cloud-platform
```

`gcloud`는 실행 환경의 설치 경로를 확인해 사용합니다. 특정 개발자의 Mac 경로에 의존하지 않습니다. Python 경로 지정이 필요한 환경에서는 `CLOUDSDK_PYTHON`에 준비한 가상환경의 Python을 지정합니다.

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

## 설치

Python 3.12와 `uv.lock`을 기준으로 실행합니다. 저장소 루트에서 준비하면
전용 `.venv`를 생성하고 `.env`가 없을 때만 예시 파일을 복사합니다.

```bash
just setup-manage
```

`ptr_django/automation/collector/.env`에 API 키와 인증 경로를 설정합니다.
기존 환경 파일을 예시 파일로 덮어쓰지 않습니다. 이 도구는 루트 Git 저장소에서
관리하며 웹서비스와 의존성·환경 파일을 공유하지 않습니다.

## 실행

다음 명령은 저장소 루트에서 실행합니다.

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
별도 검증용 탭에 실제 기록하도록 요청받았다면 다음처럼 이름을 지정합니다. 아래 명령은 외부 기록을 수행하며 일반 테스트 명령이 아닙니다.

```bash
SHEET_NAME="API 연결 테스트" uv run --frozen --project ptr_django/automation/collector python ptr_django/automation/collector/main.py --max-results 50
```

## 기록과 재실행

광고 고지와 명시적인 브랜드 관계에서 후보를 만들며, 브랜드를 확인할 수 없으면 추정광고주를 비워 두고 근거를 남깁니다. 배너 분석은 지원하지 않습니다. 판별 세부 규칙과 표본의 기준은 코드·회귀 테스트입니다.

영상 ID로 중복을 제거하고 기존 행을 다시 추가하거나 수정하지 않습니다. 따라서 운영자의 검수값은 재실행으로 덮어쓰지 않습니다. 기존 ID 조회에 실패하면 헤더 수정과 행 추가를 중단합니다. 같은 시트에 여러 실행을 겹치지 않습니다. `--dry-run`은 YouTube를 조회하지만 시트에 연결하지 않습니다.

수집값은 확정 광고주가 아닙니다. 서비스 반영은 [Admin 검수·공개](../../../deploy/README.md#기업-수집연락가입-인계)를 거칩니다. 실제 외부 기록 없는 검증은 [보조 도구 테스트](../README.md#검증과-데이터-보호)를 사용합니다.
