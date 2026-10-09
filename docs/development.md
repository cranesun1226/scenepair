# 로컬 개발과 검증

명령은 저장소 루트에서 실행한다. 배포 절차는 [운영 안내](../deploy/README.md), 보조 도구 환경은 [별도 안내](../ptr_django/automation/README.md)를 사용한다.

## 로컬 개발

Docker Compose v2와 `just`가 필요하다. `just setup`은 `.env`와 로컬 Git hook을 준비하고 개발 서비스를 시작한다. 이후에는 다음 주소를 사용한다.

| 서비스 | 주소 |
| --- | --- |
| 메인·인플루언서 | http://localhost:3000/ |
| 이전 인플루언서 화면 주소 → 메인으로 이동 | http://localhost:3100/ |
| 광고주 | http://localhost:3200/ |
| Django 상태 확인 | http://localhost:8100/api/health/ |

`just up`·`just stop`으로 개발 서비스를 켜고 끈다. `just check`는 백엔드·프런트엔드 검사와 테스트, production build, 운영 보조 도구·백업·알림 도구의 외부 연결 없는 테스트를 실행한다.

일상 개발에서는 다음 명령으로 피드백 범위를 줄인다. 릴리스 검사도 변경 영향에 따라 선택한다.

| 명령 | 검사 범위 |
| --- | --- |
| `just check-fast` | 정책 동기화, Django 설정·마이그레이션·Ruff, 프런트엔드 lint·포맷·타입·단위 테스트 |
| `just test-backend accounts.test_entry` | 지정한 Django 모듈·클래스·메서드만 검사 |
| `just check-frontend-fast` | 프런트엔드 검사, production build 제외. 다른 worktree의 무거운 검사와 실행 가능 |
| `just check-backend-lint` | DB 없이 Ruff lint·포맷만 검사. 다른 worktree의 무거운 검사와 실행 가능 |
| `just validation-plan --base <전체 SHA>` | 실행 없이 변경별 검사 범위·이유 확인 |
| `just verify-release --base <전체 SHA>` | 선택된 검사·스모크·관련 E2E를 순차 실행 |
| `just check`와 `scripts/test-production --base <전체 SHA>` | 전체 코드 검사와 실제 이전 릴리스·기존 호환 복구 검사 |

`scripts/check`는 매 실행마다 외부 네트워크가 차단된 독립 Compose 프로젝트와 DB·Redis를 만들며, 개발 `.env`의 서비스 자격 증명을 전달하지 않는다. 종료 시 그 프로젝트의 데이터 볼륨을 제거한다. 단독 전체 Django 검사는 전체 테스트를 한 번에 순차 실행한다. 자동 계획의 일반 백엔드 변경은 해당 앱 테스트만 실행하며 테스트만 바꾸면 해당 테스트 모듈을 실행하되 다른 모듈에서 가져오는 fixture·기반 클래스가 있으면 백엔드 전체를 실행한다. DB·잠금·트랜잭션 코드가 그대로인 일반 변경에는 regular 그룹만 사용하고, 테스트 파일도 바뀌면 상속 관계에 상관없이 트랜잭션 그룹을 유지한다. 공통 설정·공유 worker 명령은 다른 앱의 회귀 검사도 있어 백엔드 전체를 사용한다. 모든 Django 테스트는 `config.test_settings`에서 합성 비밀번호에만 빠른 해시를 쓰고 운영 해시도 읽을 수 있게 유지한다. 운영의 `config.settings`와 스모크·E2E는 운영 해시를 유지하며 별도 회귀 검사에서 실제 운영 해시의 생성·인증을 확인한다. `CHECK_TEST_PROCESSES=4 just test-backend`를 명시하면 일반 테스트를 최대 4개 프로세스로 실행하고, 실제 트랜잭션·마이그레이션·동시성 테스트는 별도 단계에서 순차 실행한다. 각 프로세스는 독립 테스트 DB와 Redis DB를 사용한다. 두 단계 사이에서는 이번 실행에서 만든 테스트 DB를 `--keepdb`로 재사용해 초기 마이그레이션을 반복하지 않는다. 다음 실행이나 다른 작업의 DB를 재사용하지 않는다. 두 그룹의 합집합은 전체 테스트이며 테스트를 생략하지 않는다. 병렬 검사 후 별도 트랜잭션 단계의 실행 비용이 전체 시간을 늘릴 수 있으므로 환경에서 측정한 뒤 병렬 옵션을 선택한다.

검사 이미지는 worktree별 고정 이름으로 재사용한다. 프런트엔드 검사들은 한 컨테이너에서 실행하며 `.next/cache`만 전용 외부 캐시 볼륨에 보존한다. 검사 DB·세션은 그 캐시에 보관하지 않는다. BuildKit은 pnpm·uv 다운로드와 production Next 빌드 캐시도 재사용한다. 슬롯별 API 주소·공개 주소·릴리스 값은 계속 빌드 계약에 포함되므로 운영 이미지를 임의로 다른 슬롯·환경에 재사용하지 않는다.

검사와 배포 명령은 단계별 소요 시간과 종료 코드를 출력한다. 각 검사 디렉터리의 `manifest.json`에는 시작·종료 SHA, 미커밋 여부, Git 관리 소스와 무시되지 않은 새 파일의 내용·실행 권한 지문, 검사 선택 범위·환경 지문, 도구 이미지 ID·아키텍처와 결과를 기록한다. 원문 인자·환경값은 기록하지 않는다. 검사 중 소스가 바뀌면 성공으로 인정하지 않는다. `image_identity_complete=false`인 기록은 이미지 동일성 근거로 재사용하지 않는다. 이 기록은 결과 식별용이며 검사 생략을 자동 승인하지 않는다. `scripts/check`, `scripts/test-e2e`, `scripts/test-production`은 OS 임시 디렉터리에 `timings.jsonl`을 남기고 경로를 출력한다. 원본 명령 인자·환경 값은 시간 기록에 넣지 않는다. 개별 운영 명령의 시간 기록이 필요하면 저장소 밖의 절대 경로로 `PORTURUN_TIMING_FILE`을 지정한다.

`.env.example`에 항목이 추가되면 기존 `.env`의 값을 보존하며 누락된 항목만 반영한다. 운영 비밀값을 로컬로 복사하지 않는다. 환경 값을 수정한 뒤에는 `just up`으로 컨테이너를 다시 만들고 이미지를 빌드한다. `just restart`는 변경된 환경 값을 반영하지 않는다. 광고주 시청자 분석은 로컬도 `ADVERTISER_AUDIENCE_ENABLED=false`가 기본이며, 해당 기능을 검증할 때만 켠 뒤 검증 후 원래 값으로 돌린다.

이전 캠페인 QA 데이터가 있는 개발 DB에서는 광고주 전환의 보호 검사로 `just up`이 중단될 수 있다. `just upgrade-local-advertisers`로 원본 DB와 `.env`를 `.local-backups/`에 백업하고, 별도 DB에 실제 복원한 뒤 구형 QA 협업을 정리한다. 계정·채널·네 가지 PPL 단가·OAuth·분석·동의 지문이 모두 같고 마이그레이션이 완료된 경우에만 `.env`의 `POSTGRES_DB`를 새 DB로 바꾼다. 이후 `just up`으로 시작한다. 원본 DB는 같은 PostgreSQL 볼륨에 그대로 남으며, QA 외 캠페인이나 미이관 문의가 있으면 자동 전환을 거부한다. 기존 승인 계정의 기업명·사이트가 부족하면 원본 정보를 유지한 비공개 기업으로 연결한다. 백업에는 비밀 설정과 개인정보가 있으므로 로컬에서만 보관한다.

전환 전 개발 상태로 돌아가야 하면 서비스를 끄고 해당 백업의 `development.env.before`를 `.env`로 복원한 뒤 이전 캠페인 코드로 시작한다. 현재 코드는 이전 DB의 캠페인을 읽지 못하므로 코드와 설정을 함께 맞춰야 한다. `just reset`이나 DB 역마이그레이션으로 복구하지 않는다.

## 제품별 프론트엔드

인플루언서와 광고주는 독립된 Next 앱으로 실행·빌드한다. 도구와 의존성 잠금은 `ptr_nextjs`에서 함께 관리한다.

| 제품 | 앱·경로 소유 | 화면·흐름 소유 | 실행 | 빌드 |
| --- | --- | --- | --- | --- |
| 인플루언서 | `ptr_nextjs/apps/creator` | `ptr_nextjs/src/products/creator` | `pnpm dev:creator` (3000) | `pnpm build:creator` |
| 광고주 | `ptr_nextjs/apps/advertiser` | `ptr_nextjs/src/products/advertiser` | `pnpm dev:advertiser` (3200) | `pnpm build:advertiser` |

위 명령은 `ptr_nextjs`에서 실행한다. 제품 앱은 `UNIFIED_AUTH_ENABLED=True`인 Django에 연결한다. 로컬 기본 API는 8100이며 다른 API를 쓰면 **빌드 전부터** `API_ORIGIN`을 맞춘다. `PUBLIC_SITE_URL`과 `INFLUENCER_SITE_URL`은 인플루언서 주소, `ADVERTISER_SITE_URL`은 광고주 주소로 지정한다. 제품 앱의 프록시는 다른 제품 Host의 요청을 거절하며, API의 최종 역할·소유권 검증은 Django가 수행한다.

각 앱의 `/`는 소개, `/login`·`/signup`은 인증, `/console`은 협업, `/console/discover`는 상대 탐색, `/settings`는 계정 설정이다. 채널·단가 관리는 인플루언서 `/console/channels`, 회사·크레딧은 광고주 `/console/company`·`/console/credits`가 소유한다. 새 URL 안에서는 패널 전환과 뒤로가기를 같은 문서에서 처리한다. 인증·필수 약관을 거치면 허용된 같은 제품 경로로 복귀한다.

`ptr_nextjs/src/components`는 화면 조각, `src/lib`는 순수 규칙·API 계약·세션 전달을 공유한다. 제품 전체 화면은 `src/products`에서 소유한다. Django 계정·권한·기업·채널·협업·금융 원장은 그대로 사용하며 이메일이 같다는 이유로 계정을 연결하지 않는다. YouTube 연결과 카카오 로그인, 광고주 회사 정보와 담당자 로그인은 각각 별도 관리한다. 현재 회원 탈퇴는 계정 전체에 적용되며 다른 서비스가 연결된 계정도 함께 종료된다. 서비스별 탈퇴나 조직 멤버십은 구현된 기능으로 표현하지 않는다.

기존 `pnpm dev`·`pnpm build`와 Compose는 호스트별로 두 제품 경로를 연결하는 통합 런타임을 유지한다. 내부 `/product-surfaces/*` 주소는 직접 접근할 수 없다. 기존 세 진입점과 루트 `?tab=` 주소도 복귀 기간 동안 지원한다. 루트에서 새 콘솔로 이동할 때 채널·대화 선택을 보존한다.

같은 `ptr_nextjs/Dockerfile`에 `--build-arg WEB_PRODUCT=creator` 또는 `advertiser`를 전달하면 해당 앱만 담은 독립 실행 이미지를 만든다. 기본값 `compat`은 기존 통합 이미지다. 앱별 `.next/standalone`과 정적 자산을 런타임으로 묶고 공통 아이콘 원본을 빌드 시 복사한다. 두 이미지를 운영에서 동시에 실행하려면 역할별 프론트엔드 서비스와 도메인 프록시 배선을 추가해야 한다. 이 구조 변경만으로 운영 분리 배포가 완료된 것은 아니다.

## 로컬 QA

`just qa-seed`는 `qa-local-*` 사용자 여덟 명과 역할별 시나리오를 준비한다. 채널 연결 후 첫 협업 조건을 등록하는 인플루언서 계정도 포함한다. 처음 실행하면 저장소 루트의 `.qa-password`에 전용 비밀번호가 생성된다. 로컬 터미널에서만 확인하고 채팅이나 화면 캡처에 붙여 넣지 않는다.

시드를 다시 실행하면 QA 계정의 데이터가 초기화되며 일반 로컬 사용자와 데이터는 유지된다. 크레딧 지갑을 만든 QA 계정은 금융 기록 보호를 위해 재시드를 거절하므로 새 임시 DB를 사용한다. `scripts/test-e2e`는 독립 환경에 QA 시드를 생성한다. 외부 OAuth·메일 제공자 확인은 [스테이징 안내](../deploy/README.md#스테이징-외부-연동-확인)를 따른다.

자동 E2E는 합성 QA 계정과 격리된 Chrome·Playwright Firefox·WebKit을 사용하며, 업무용 로그인 프로필의 사용자 데이터 디렉터리·쿠키·인증 상태를 가져오거나 초기화하지 않는다. 직접 사용하는 UX 검토는 [브라우저 선택 지침](../AGENTS.md#작업-경계)에 따라 지원 브라우저 inventory와 Chrome 프로필 UI에서 이메일이 `leehaksun@porturun.com`으로 확인된 기존 Chrome 프로필의 브라우저 ID를 명시해 수행한다. 표시 이름만으로 선택하지 않으며, 회사 프로필이 없거나 확인되지 않으면 개인 프로필로 대체하지 말고 미확인 범위를 보고한다. 최초 실행 전 `ptr_nextjs`에서 `pnpm install --frozen-lockfile`과 `pnpm exec playwright install firefox webkit`을 실행한다. 채팅 시각 기준은 macOS Chrome의 `e2e/chat-visual.spec.ts-snapshots`에 보관하며, 의도한 디자인 변경 시 `scripts/test-e2e chat-visual.spec.ts --update-snapshots`로 갱신한 뒤 이미지를 검토한다.

`QA_UNIFIED_AUTH=True scripts/test-e2e home-signup.spec.ts --project desktop`은 두 역할 홈의 통합 가입 화면을 합성 응답으로 검사한다. 외부 메일·카카오는 호출하지 않는다.

`scripts/test-e2e`는 임시 Docker 프로젝트의 독립 DB·Redis·캐시와 기본 인플루언서 3300/이전 화면 주소 3310/광고주 3320/API 18100 포트를 사용하고 종료 시 해당 환경만 정리한다. 공유 개발 DB의 기록과 설정을 변경하지 않는다.

`E2E_SHARDS=2 just test-e2e core-flow.spec.ts creator-layout.spec.ts --project=desktop`처럼 실행하면 파일 단위로 테스트를 두 조각에 나눠 병렬 검증한다. 각 조각은 독립 DB·Redis·캐시·합성 계정·임시 포트를 쓰고 기본 브라우저 worker는 1개로 유지하므로 기존 시나리오가 공유 계정을 동시에 수정하지 않는다. 파일 내부의 실행 순서는 유지한다. 기본값은 1이며 최대 4개까지 지정할 수 있다. 여러 조각의 로그는 출력된 OS 임시 경로에 보관한다. 도구 이미지는 worktree별로 한 번 빌드하고 재사용하므로 실행마다 새 이미지 태그가 쌓이지 않는다.

각 환경의 새 `node_modules` 볼륨은 frozen lockfile로 빌드한 개발 이미지에서 채워지므로 런타임 설치를 반복하지 않는다. 각 환경의 production build·시드는 순차 준비하고 브라우저 테스트만 병렬 실행해 동시 빌드의 메모리 경쟁을 줄인다. `.next/cache`의 컴파일 캐시는 worktree별 외부 볼륨에 재사용하지만 각 환경의 빌드 결과·DB·Redis·세션은 공유하지 않는다.

로그인·가입·필수 동의와 복구 범위는 [인증과 가입](unified-home-auth.md), 기업 검수·로고·공개는 [기업 디렉터리 운영](../deploy/advertisers.md)을 따른다.

공개 페이지의 검색 허용·canonical·사이트맵과 검색엔진 등록 확인은 [검색 노출 관리](seo.md)를 따른다.

## 변경에 맞는 검증

PR과 운영 릴리스는 같은 변경별 기준을 사용한다. 모든 운영 릴리스에 `just check`와 확장 운영 스모크를 일괄 요구하지 않는다. `scripts/validation-plan --base <전체 SHA>`로 범위·이유를 확인하고 `scripts/verify-release --base <전체 SHA>`로 선택된 검사를 한 번 실행한다. 판별은 파일 경로와 변경된 백엔드 모듈의 현재·이전 권한/세션/잠금 코드를 함께 확인한다. 삭제한 접근 검사도 고위험 변경으로 취급한다. 판별은 기준 SHA부터 현재 작업 트리까지의 전체 변경, 삭제·이름 변경·무시되지 않은 새 파일을 포함한다.

| 변경 | 자동 선택 | 추가 확인 |
| --- | --- | --- |
| 문서만 | 문서 검사, 서비스 스모크 없음 | 명령·설정 대조와 `git diff --check`. 운영 절차·계약을 바꾸면 관련 동작과 승인도 확인 |
| 수집 보조 도구만 | 외부 연결 없는 automation 검사, 서비스 스모크 없음 | 실제 수집·시트 기록은 별도 승인 범위. 웹서비스 배포를 자동 요구하지 않음 |
| 일반 프런트엔드 | lint·format·type·단위 검사, 일반 릴리스 스모크, 격리 desktop core E2E | 변경한 사용자 흐름·오류·접근성 QA와 필요한 추가 E2E |
| 일반 백엔드 | 백엔드 정적·변경 앱 테스트, 일반 릴리스 스모크 | 변경한 회귀 테스트·관련 QA. E2E 실행 도구 변경은 core E2E도 선택 |
| 공통 검사 보조 도구 | 전체 서비스 검사, 일반 릴리스 스모크 | 실행·잠금·실패 처리 회귀 확인 |
| DB·인증·권한·금융·배포 호환성 경계·배포 스모크 실행 경로, 분류되지 않은 코드 | 전체 서비스 검사, 확장 스모크 | 실제 이전 슬롯의 읽기·쓰기 호환, 관련 E2E와 실제 제공자 QA |
| 운영 환경 변경 | `verify-release --runtime-config`로 전체 서비스·확장 스모크 선택 | 실제 환경의 사전 검사·승인·백업·복원 가능성 확인 |

`scripts/test-production`의 범위는 자동 결정한다. 검사 모드를 직접 선택하는 옵션과 개발용 현재 버전 전용 경로는 제거했다. 두 모드 모두 현재 버전과 실제 비교 기준 SHA 하나를 검사하며 고정된 과거 SHA 매트릭스는 사용하지 않는다. 비교 기준 소스는 해당 전체 SHA의 실제 Git 소스로 빌드하고 원본 지문을 확인한다. 새 보호 기준과 호환되지 않는 이전 슬롯을 일반 rollback 성공으로 취급하지 않으며 제한 복구와 쓰기 차단을 확인한다. 확장 스모크는 기존 DB 확장·공식 검수·백업 복원 호환 검사를 보존한다. 통합 실행의 전체 서비스 검사는 별도 production build를 반복하지 않고 뒤따르는 스모크의 실제 슬롯 이미지 빌드로 확인한다. 단독 `just check`는 기존 production build를 유지한다. 일반 스모크는 백업 복원·HTTPS·전환·실제 이전 이미지 왕복 rollback·worker를 확인한다. 확장 스모크는 확장/제거 DB 복원·제한 복구·인증 전환 실패·암호화 백업 복구를 추가로 한 번 검사한다.

운영 릴리스의 `--base`는 실제 직전 배포의 전체 SHA여야 한다. 개발에서는 마지막 검증 SHA를 사용할 수 있다. 생략 시 `origin/main`과의 merge base 또는 HEAD의 첫 부모를 사용하므로 운영 직전 버전을 자동 보장하지 않는다. 검사 범위를 줄이려고 임의의 더 최근 SHA로 기준을 바꾸지 않는다. Git에 없는 환경 변경은 자동 추론할 수 없으므로 `--runtime-config`로 명시한다. 서비스 런타임 변경이 없어 스모크가 선택되지 않은 결과는 웹서비스 배포 준비 근거가 아니다.

스키마 변경은 `makemigrations --check --dry-run`과 실행 중인 이전 슬롯의 읽기·쓰기 호환을 확인한다. 검사 결과에는 전체 HEAD SHA, 미커밋 변경 식별 정보, 명령·결과·미확인 범위를 남긴다. 코드·설정·의존성·실행 환경과 검사 범위가 같은 유효한 결과는 재사용한다. 문서 수정이나 같은 내용을 병합한 SHA 변경만으로 모든 검사를 다시 실행하지 않는다. 변경·실패가 생기면 영향받는 검사와 검토를 갱신한다. 독립 검토와 사람 QA 결과는 [완료 기준](../AGENTS.md#완료와-전달)을 따른다. 실제 배포의 사전 검사·백업·공개 응답·worker 확인은 매번 유지한다.

`just check-docs`는 Git 관리 대상과 무시되지 않은 새 Markdown 파일의 인라인 로컬 링크·제목 앵커·코드 블록 및 Django 관리 명령 참조를 검사한다. 외부 URL, 실행 동작, 설명과 설정의 의미상 일치는 별도로 확인한다. Docker나 공유 검사 자원을 사용하지 않아 다른 검사와 함께 실행할 수 있다. 전체 `just check`에도 포함된다.

## 테스트 자원 격리

`scripts/check`의 실행 환경 검사, `just check-fast`, `just check`, `just check-backend`, `just test-backend`, `just check-frontend`, `just check-automation`, `just check-operations`, `scripts/test-e2e`, `scripts/test-production`은 같은 사용자·호스트의 공통 파일 잠금을 사용한다. 개별 `scripts/check`·E2E는 자원 충돌 시 종료 코드 75로 중단한다. `scripts/verify-release`와 운영 스모크는 `test-lock.py --wait`로 자원을 건드리기 전에 한 번 대기한다. 릴리스 검사는 잠금을 유지한 채 선택된 단계를 순차 실행해 재시도 반복과 단계 사이의 잠금 경쟁을 피한다. 잠금은 검사 프로세스와 자식 프로세스가 종료하면 OS가 해제하며 파일을 수동 삭제해 우회하지 않는다.

E2E와 운영 스모크는 독립 프로젝트·볼륨을 사용하지만 기본 포트와 일부 이미지 태그는 공유한다. worktree 사이의 전체 검사는 공통 잠금으로 순차 실행하고, 한 E2E 실행 안의 분할 환경은 위의 `E2E_SHARDS`로 격리해 병렬 처리한다. 직접 `docker compose`, `just up`, 포맷 명령을 실행하는 동안에도 검사와 같은 자원을 변경하지 않는다. 빠른 프런트엔드 검사와 `just check-backend-lint`만 worktree별 잠금을 사용한다. 이들은 공개 포트·DB·릴리스 이미지 태그를 쓰지 않으며 도구 이미지와 캐시는 checkout별로 분리한다. 전체 검사·E2E·스모크는 호스트 공통 잠금과 worktree 잠금을 모두 유지한다. 같은 worktree에서는 정적 검사와 전체 검사도 겹쳐 실행되지 않는다. 공통 BuildKit 다운로드 캐시는 잠금된 mount로 보호한다. 잠금 표식은 직접 설정하지 않는다.

`just check`의 백엔드 단계는 격리 PostgreSQL·Redis와 Django 테스트 DB를 사용한다. 검사 전용 컨테이너는 메일·Slack·SMS 발송과 Sentry·제품 분석을 비활성화하고 외부 네트워크도 차단한다. 이미지·의존성 설치는 Docker 빌드 단계에서 네트워크를 사용할 수 있다. 동시 작업은 별도 worktree와 테스트 환경을 사용한다. 검사 통과 후에는 새 변경이나 실패가 있을 때 영향받는 검사를 다시 실행한다.

## 코드 스타일

Python은 기존 Ruff 규칙과 Ruff formatter를 사용한다. Next.js는 ESLint의
`eslint-config-next/core-web-vitals`, TypeScript 권장 규칙, Prettier를 사용한다.
`.editorconfig`는 UTF-8, LF, 마지막 개행과 언어별 들여쓰기를 지정한다.

저장소 루트의 `just check`는 Python lint·format 검사와 프런트엔드 lint·format
검사를 기존 타입 검사·테스트·빌드와 함께 실행한다.

자동 정리는 다음 명령으로 수행한다.

```sh
just format-backend
just format-frontend
```

프런트엔드만 검사하거나 ESLint 자동 수정을 적용할 때는 `ptr_nextjs`에서 실행한다.

```sh
pnpm lint
pnpm lint:fix
pnpm format:check
```

생성 파일인 `next-env.d.ts`, 빌드·테스트 산출물과 Django 원본에서 생성되는
`src/lib/legal-content.json`은 Prettier 대상에서 제외한다. 잠금 파일은 pnpm이 관리한다.

### ESLint 기존 경고 관리

기존 컴포넌트의 effect 의존성·동기 상태 갱신·ref 접근·순수성 관련 경고는
`ptr_nextjs/eslint-suppressions.json`에 파일·규칙별 개수로 기록했다. 이 파일은
기존 경고의 점진적 개선을 위한 기준이며 해결 완료를 뜻하지 않는다. 해당 규칙은
계속 활성화되어 있고 기록된 개수를 초과하는 위반은 lint 실패로 처리한다.
같은 파일·규칙에서 위반 하나를 없애고 다른 위반을 추가하면 개수 기준만으로는
구분하지 못하므로 변경 검토에서도 확인한다.

관련 동작을 검증하며 경고를 수정한 뒤 `pnpm exec eslint . --prune-suppressions`로
기록을 줄인다. 검사 통과만을 위해 기준을 늘리거나 `--suppress-all`을 사용하지 않는다.

서버 세션을 다시 조회해야 하는 진입·복구·인증 경로의 전체 페이지 이동과
blob 미리보기·외부 썸네일의 직접 이미지 사용은 `eslint.config.mjs`에 이유와
대상 파일을 명시했다. 그 밖의 파일에는 Next.js 기본 규칙을 적용한다.

## 프론트엔드 의존성 보안 패치

현재 의존성 버전·override·패치 경로는 `ptr_nextjs/package.json`과 `pnpm-lock.yaml`을 기준으로 확인한다.
`tests/dependency-security.test.mjs`는 source-map-js 수정 버전, sharp의 librsvg 버전과 SVG→PNG 변환, braces 파서의 중첩 제한을 검사한다.
`braces` 패치는 문자열 파싱의 AST 중첩 깊이를 100으로 제한한다.
중괄호·소괄호를 함께 제한하며 정상 glob, 이스케이프, 깊이 경계와 공격 입력은 `dependency-security.test.mjs`에서 검증한다.
외부에서 만든 AST 객체를 직접 `compile`·`expand`에 전달하는 사용은 이 방어 범위에 포함되지 않는다. 앱의 사용자 입력을 glob 패턴으로 전달하지 않는다.

패치는 `ptr_nextjs/patches/`와 잠금 파일에 함께 보관하고 Docker도 `pnpm install --frozen-lockfile` 전에 복사한다.
공식 수정 버전이 나오면 일반 설치·검사·빌드를 통과한 뒤 로컬 패치를 제거한다.
GitHub의 버전 기반 `braces` 경고는 패치를 인식하지 못할 수 있으므로 무시·해제하지 않고 별도로 추적한다.
운영 환경 파일에 보안 검사를 끄는 옵션을 추가하지 않으며 운영 반영은 새 프론트엔드 이미지 배포로 수행한다.
