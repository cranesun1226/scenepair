# Porturun · 포투런

광고주와 인플루언서가 PPL 파트너를 찾고, 조건을 협의하고, 협업을 이어가는 서비스다. 인플루언서는 `porturun.com`, 광고주는 `advertiser.porturun.com`을 사용한다.

탐색에서 얻은 정보가 제안과 대화로 이어지게 만든다. 홈은 검색·주제·영상부터 보여 주고 분석은 판단을 돕는다. 비용·동의·공개 범위는 결정하는 자리에서 명확하게 전달한다.

## 개발

Docker Compose v2와 `just`를 준비하고 저장소 루트에서 실행한다.

```sh
just setup
```

인플루언서 <http://localhost:3000>, 광고주 <http://localhost:3200>, API <http://localhost:8100/api/health/>. `just --list`로 명령을 확인한다.

`just setup`은 기존 값을 보존하며 `.env`·Git hook·개발 서비스를 준비한다. 설정 원본은 [.env.example](.env.example)과 [docker-compose.yml](docker-compose.yml)이다.

| 명령 | 용도 |
| --- | --- |
| `just up` / `just stop` | 빌드·환경 반영 후 시작 / 중지 |
| `just start` / `just restart` | 기존 컨테이너 시작 / 재시작; 환경 변경은 반영하지 않음 |
| `just manage <명령>` | 개발 Django 명령 |
| `just qa-seed` | 합성 QA 데이터 준비; 해당 QA 데이터는 재실행 시 초기화 |
| `just upgrade-local-advertisers` | 구 캠페인 개발 DB를 백업·별도 복원한 뒤 전환 |

QA 비밀번호는 로컬 `.qa-password`에 생성된다. 금융 기록이 있는 QA 계정의 재시드는 거절하므로 새 임시 DB를 사용한다. `just reset`은 개발 DB 볼륨을 삭제한다.

역할별 Next 앱은 [ptr_nextjs/package.json](ptr_nextjs/package.json)에서 관리한다. `ptr_nextjs`의 `pnpm dev:creator`는 3000, `pnpm dev:advertiser`는 3200을 사용한다. `API_ORIGIN`과 역할별 사이트 URL은 빌드 전부터 맞춘다. 제품 화면은 `src/products`, 공유 코드는 `src/components`·`src/lib`에 있다.

## 검증

| 명령 | 용도 |
| --- | --- |
| `just check-docs` | 로컬 문서 링크·앵커·코드 블록·Django 명령 참조 |
| `just check-fast` | 백엔드 정적 검사와 프런트엔드 정적·단위 검사 |
| `just check-frontend-fast` / `just check-backend-lint` | 빠른 영역별 검사 |
| `just test-backend <모듈>` | 지정한 Django 테스트 |
| `scripts/test-e2e <파일> --project desktop` | 격리 DB와 합성 계정의 브라우저 검사 |
| `scripts/validation-plan --base <전체 SHA>` | 변경별 검사 계획 |
| `just verify --base <전체 SHA>` | 개발 중 선택된 정적·단위 검사 |
| `scripts/verify-release --base <전체 SHA>` | 선택된 검사·스모크·E2E 실행 |
| `just check` | 전체 서비스 검사 |

검증 범위와 추가 검토는 변경 영향에 맞게 판단하고 같은 내용·환경의 유효한 결과를 재사용한다. 검사 계획의 구현은 [validation_policy.py](scripts/validation_policy.py)에 있다. 합성 검사는 실제 외부 제공자의 동작을 증명하지 않는다.

Python·JS/TS·CSS는 구문과 검사 지시문이 같으면 주석·포맷 변경으로 처리한다. 새 파일·삭제·실행 권한·지시문 변경은 검사를 유지하며, 웹 구문 분석에는 로컬 프런트 의존성을 사용한다. 단위 테스트·개발 도구만 바뀌면 운영 스모크를 생략하고, E2E 파일 변경은 해당 파일을 실행한다. 공용 E2E 설정·fixture 변경은 브라우저 전체 검사를 선택한다.

운영 릴리스의 비교 기준은 실제 직전 배포 SHA이며 Git 밖의 설정 변경은 `--runtime-config`로 명시한다.

worktree 사이의 Docker 자원은 공유되며 검사 도구가 잠금을 관리한다. 충돌 종료 코드 75이면 기존 검사 종료 후 다시 실행한다. `E2E_SHARDS=2 scripts/test-e2e ...`로 한 실행 안의 파일을 격리해 나눌 수 있다. 구현은 [test-lock.py](scripts/test-lock.py), [check](scripts/check), [test-e2e](scripts/test-e2e)에 있다.

포맷은 `just format-backend`·`just format-frontend`, 규칙은 Ruff·ESLint·Prettier 설정을 따른다. 법적 문구를 변경하면 공개 버전을 갱신하고 `python3 scripts/sync-legal-content`로 프런트 사본을 생성한다. 의존성 보안 패치와 잠금은 [package.json](ptr_nextjs/package.json), [patches](ptr_nextjs/patches), [dependency-security.test.mjs](ptr_nextjs/tests/dependency-security.test.mjs)에서 함께 관리한다.

## 참고

`ptr_nextjs`는 화면, `ptr_django`는 API·데이터·권한·금융·worker, `deploy/ops`는 호스트 백업과 관측을 맡는다. 상품·약관은 [공개 원본](ptr_django/compliance/content.json)에서 관리하며 협업 보수와 포투런 크레딧은 별개다.

화면의 공통 값은 [tokens.css](ptr_nextjs/src/app/tokens.css), 조작 표현은 [interaction.css](ptr_nextjs/src/app/interaction.css)를 참고한다. 브랜드 원본은 [symbol-source.svg](ptr_nextjs/assets/brand/symbol-source.svg)와 [wordmark-source.png](ptr_nextjs/assets/brand/wordmark-source.png)이며 `ptr_nextjs`에서 `pnpm generate:brand`로 파생 자산을 만든다.

- [작업 지침](AGENTS.md)
- [배포·복구](deploy/README.md)
- [YouTube 수집기](ptr_django/automation/README.md)
