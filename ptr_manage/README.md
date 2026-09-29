# 운영 보조 도구

`ptr_manage`는 Porturun 루트 Git 저장소의 일부다. 별도 `.git`이나 submodule 없이 작업 브랜치·PR·공통 검증을 사용한다. 현재 도구는 [YouTube 광고주 후보 수집기](advertiser/README.md)다.

## 로컬 준비와 실행

저장소 루트에서 `uv`로 잠금 파일에 맞는 Python 환경을 준비한다. 기존 `.env`는 덮어쓰지 않는다.

```bash
just setup-manage
just advertiser --help
just advertiser --mode most_popular --dry-run
```

`--help`는 외부 연결을 하지 않는다. 기존 시트 모드의 `--dry-run`은 YouTube API를 호출하지만 Google Sheets에 연결하거나 기록하지 않는다. 기존 모드에서 `--dry-run`을 생략하면 지정한 시트에 기록한다. `research`·`enrich`는 검수 ZIP만 출력하고, `purge`는 네트워크 없이 만료 파일을 정리한다. 인증·검수·보관 절차는 수집기 README를 따른다.

웹서비스 루트 `.env`와 수집기 `advertiser/.env`는 각각 관리한다. `just setup-manage`와 `just advertiser`는 웹서비스 환경값을 제외하고 실행에 필요한 값만 `uv`에 전달한다. 수집기 설정의 환경변수 지정은 계속 지원한다. Google 인증 파일과 `.gcloud`는 Git과 Docker 빌드에서 제외한다. 인증 파일의 상대 경로는 `advertiser/` 기준으로 해석하며 절대 경로도 지원한다. 로컬 가상환경과 인증 파일을 다른 worktree에 자동 복사하지 않는다.

## 검증

```bash
just check-manage
just check
scripts/test-production
```

`check-manage`는 잠금 파일로 만든 Docker 테스트 이미지에서 기존 회귀·통합 테스트를 실행한다. 실행 컨테이너에는 네트워크·환경 파일·Google 인증 파일을 제공하지 않는다. 로컬 Python 환경에서도 다음 명령으로 같은 테스트를 실행할 수 있다.

```bash
uv run --frozen --project ptr_manage/advertiser python -m pytest ptr_manage/advertiser/tests -q
```

## 실행 경계

수집기는 요청할 때 실행하고 종료하는 도구이며 기본 `just up`과 웹서비스 운영 배포에 포함되지 않는다. 현재 시트 중복 검사는 조회 후 추가 방식이므로 같은 시트에 대한 실행을 겹치지 않는다. 정기 실행·다중 호스트 운영을 추가할 때는 중복 실행 방지, 재시도·시간 제한, 실패 알림을 먼저 검증한다.

수집한 광고주와 근거는 검수 대상이다. 서비스에 반영할 때는 Django의 입력 검증·권한·감사 기록을 거친다. 도구가 서비스 DB를 직접 수정하거나 추정 후보를 자동 공개하지 않는다.
