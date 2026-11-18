# ScenePair · 씬페어

광고주와 인플루언서가 PPL 파트너를 찾고, 조건을 협의하고, 협업을 이어가는 포투런 서비스다. 현 운영 인플루언서 진입점은 `porturun.com`, 광고주는 `advertiser.porturun.com`을 사용한다.

탐색에서 얻은 정보가 제안과 대화로 이어지게 만든다. 홈은 검색·주제·영상부터 보여 주고 분석은 판단을 돕는다. 비용·동의·공개 범위는 결정하는 자리에서 명확하게 전달한다.

## 씬페어 공개 베타 미리보기

```sh
docker compose --env-file /dev/null -f compose.scenepair-preview.yml up -d --build
```

[씬페어](http://localhost:4330/), [광고주](http://localhost:4330/advertiser), [인플루언서](http://localhost:4330/influencer)를 한 로컬 주소에서 확인한다. DB와 데이터는 이 Compose 프로젝트에서 합성 시드로 생성한다. `NEXT_PUBLIC_SCENEPAIR_ROUTES`는 공개 베타 경로 미리보기를 켠다. 운영 서비스 전환 전에는 역할별 계정·API 경계, 외부 콜백, 기존 링크 및 검수 결과 이관을 검증한다.

## 개발

Docker Compose v2와 `just`를 준비하고 저장소 루트에서 실행한다.

```sh
just setup
```

인플루언서 <http://localhost:3000>, 광고주 <http://localhost:3200>, API <http://localhost:8100/api/health/>. `just --list`로 명령을 확인한다.

`just setup`은 기존 값을 보존하며 `.env`·Git hook·개발 서비스를 준비한다. `just env`는 [.env.example](.env.example)에 추가된 항목만 채우고 기존 비밀값·활성화 상태는 유지한다. 변경 전 `.env.backup-*` 사본을 권한 600으로 보관한다. 미사용 Sheets·Naver 설정을 정리할 때는 `python3 scripts/sync-env.py --retire-legacy`를 명시한다. 설정 전달 원본은 [docker-compose.yml](docker-compose.yml)이다.

API 키는 용도별로 분리한다. YouTube 연결은 `GOOGLE_CLIENT_ID`·`GOOGLE_CLIENT_SECRET`, 수집은 `YOUTUBE_API_KEY`·`RESEARCH_OPENAI_API_KEY`, 검수는 `VIDEO_REVIEW_OPENAI_API_KEY`를 사용한다. 키를 등록해도 기능은 자동 활성화되지 않는다. 검수의 처리·보관 범위는 [검수 AI 문서](docs/video-review-ai.md)를 따른다. SMS·결제·외부 알림은 필요한 기능만 활성화하며, 프런트에는 공개 설정만 전달한다. 환경값 변경은 `just up <대상 서비스>`로 컨테이너를 재생성해 반영한다.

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

기본 명령은 `just check`다. 브랜치 변경과 미커밋 변경을 함께 읽고, 변경 파일의 정적 검사와 import·API 경로로 찾은 관련 테스트 모듈을 실행한다. 공통 설정·DB 구조나 범위를 판단할 수 없는 입력은 회귀 범위를 넓힌다. `just verify`도 같은 명령이다. `--base <검증한 전체 SHA>`로 이미 확인한 상태 이후의 변경만 검사할 수 있다.

| 명령 | 용도 |
| --- | --- |
| `just check --plan` | 실행 없이 검사 범위 확인 |
| `just check` | 변경 기반 검사; 전체 빌드·E2E·배포 시뮬레이션 생략 |
| `just test-backend <모듈>` | 관련 Django 테스트; 과거 마이그레이션은 기본 제외 |
| `scripts/check backend --include-migrations --schema` | DB 변경의 마이그레이션 회귀·누락 확인 |
| `scripts/test-e2e <파일>` | 격리된 합성 데이터·개발 서버·데스크톱 브라우저 검사 |
| `just verify --e2e` | 변경된 브라우저 테스트 또는 핵심 흐름 추가 |
| `scripts/test-production` | 한 번의 격리 배포·백업 복원 확인 |
| `just verify --compatibility --base <직전 운영 SHA>` | 실제 이전 코드 → 현재 배포 → 왕복 롤백·백업 복원 추가 |
| `just check-full` | 전체 서비스 회귀·프로덕션 빌드; 필요할 때 선택 |

문서·일반 주석·포맷 변경에는 런타임 검사를 실행하지 않는다. 실행 권한·검사 지시문·문자열·구문 변경은 검사를 유지한다. 검사 계획은 [validation_policy.py](scripts/validation_policy.py), 실행과 시간 기록은 [check](scripts/check)에 있다. 같은 코드·설정·환경에서 통과한 결과를 재사용하며 변경한 위험에 필요한 추가 검사는 개발자가 판단한다.

Django의 일반 테스트는 격리 DB·Redis를 사용하는 4개 프로세스로 실행하고 transaction 테스트는 직렬로 실행한다. 자원이 부족하면 `CHECK_TEST_PROCESSES=1`로 조정한다. 과거 데이터 이관 검사는 `migration` 태그로 분리되어 DB 변경이나 전체 회귀에서 포함된다. 기능 테스트와 쿼리 수·권한·금융 검사는 유지한다. E2E의 모바일·Firefox·WebKit은 관련 파일과 `--project=mobile-390`, `--project=firefox`, `--project=webkit`을 지정한다. 프로덕션 빌드 동작이 필요하면 `E2E_NEXT_COMMAND='pnpm build && pnpm exec next start --hostname 0.0.0.0 --port 3000' scripts/test-e2e <파일>`로 실행한다.

운영 배포는 자체 사전 검사·백업·HTTPS·SHA·worker 확인을 한 번 수행한다. 개발 검사 뒤 운영 전체 시뮬레이션을 일괄 요구하지 않는다. 운영 설정 변경은 `--runtime-config`로 기록하고 필요한 검사를 추가한다. 합성 검사는 실제 외부 제공자의 동작을 증명하지 않는다.

worktree 사이의 Docker 자원은 공유되며 도구가 잠금을 관리한다. 충돌 종료 코드 75이면 기존 검사 종료 후 재실행한다. `E2E_SHARDS=2 scripts/test-e2e ...`로 한 실행의 파일을 격리해 나눌 수 있다.

포맷은 `just format-backend`·`just format-frontend`, 규칙은 Ruff·ESLint·Prettier 설정을 따른다. 공개 약관을 변경하면 원본 버전을 갱신하고 `python3 scripts/sync-legal-content`로 프런트 사본을 생성한다. 의존성 보안 패치는 [package.json](ptr_nextjs/package.json), [patches](ptr_nextjs/patches), [dependency-security.test.mjs](ptr_nextjs/tests/dependency-security.test.mjs)에서 관리한다.

## 참고

`ptr_nextjs`는 화면, `ptr_django`는 API·데이터·권한·금융·worker, `deploy/ops`는 호스트 백업과 관측을 맡는다. 상품·약관은 [공개 원본](ptr_django/compliance/content.json)에서 관리하며 협업 보수와 포투런 크레딧은 별개다.

화면의 공통 값은 [tokens.css](ptr_nextjs/src/app/tokens.css), 조작 표현은 [interaction.css](ptr_nextjs/src/app/interaction.css)를 참고한다. 브랜드 원본은 [symbol-source.svg](ptr_nextjs/assets/brand/symbol-source.svg)와 [wordmark-source.png](ptr_nextjs/assets/brand/wordmark-source.png)이며 `ptr_nextjs`에서 `pnpm generate:brand`로 파생 자산을 만든다.

- [작업 지침](AGENTS.md)
- [배포·복구](deploy/README.md)
- [YouTube 수집기](ptr_django/automation/README.md)
