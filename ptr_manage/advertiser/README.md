# Advertiser — 유튜브 유료광고 업체 수집기

조회 시점 기준 **한국 인기 동영상**(YouTube `chart=mostPopular`, `regionCode=KR`)의
제목+설명란에서 유료광고 고지 문구를 찾아내고, 추정 광고주와 함께
[Google Sheet](https://docs.google.com/spreadsheets/d/1f6Hqc44UwiM08FHVvGJA_hxDENVg_0rgpstAw6iNZl4/edit?gid=0#gid=0)에 자동 등록합니다.

> YouTube Data API는 유료 프로모션 여부를 직접 제공하지 않습니다.
> 크리에이터가 기재한 고지 문구(유료광고/협찬/제공 등) 기반 탐지이므로,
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
