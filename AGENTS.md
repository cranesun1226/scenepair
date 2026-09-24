# Porturun 개발 지침

## 작업

- 현재 브랜치에서 작업한다. `main`에서 시작할 때만 `<사용자명>/<YYMMDD>` 브랜치를 만들고, `main`에는 직접 커밋하거나 push하지 않는다.
- 변경은 검토 가능한 단위로 나누고 `[범위] 짧은 한국어 설명` 형식으로 커밋한다.
- 사용자 흐름과 API 계약을 따라 인증·인가, CSRF, 입력 검증, 재시도·중복 처리, 데이터 마이그레이션과 구버전 호환성을 확인한다. 상태·권한·운영 흐름을 바꾸면 Django Admin도 확인한다.
- 분석 이벤트에는 개인정보·자유 입력·순차 DB 키를 넣지 않는다. 로그와 오류 추적에서 URL 쿼리, 인증 정보, 개인정보가 제거되는지 확인한다.
- 환경 설정을 바꾸면 `.env.example`, Compose, 빌드 인자와 운영 설정 예시를 함께 갱신한다. 스키마 변경은 확장 우선으로 작성하고 `makemigrations --check --dry-run`을 포함한 검사를 한다.
- 코드와 테스트를 동작의 기준으로 삼는다. 장기 보존이 필요한 로컬 시작·운영 절차만 README 또는 `deploy/README.md`에 기록한다.

## 검토와 배포

- PR 전 `just check`와 `scripts/test-production`을 실행한다. GitHub Actions에 의존하지 않고 작업 단위 커밋을 보존하는 merge commit으로 병합한다.
- 운영 배포는 병합된 `main`의 전체 SHA로만 한다. 배포·백업·롤백은 [`deploy/README.md`](deploy/README.md)의 절차를 따른다.
