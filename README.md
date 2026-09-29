# Porturun · 포투런

Port U Run은 광고주와 인플루언서가 기업별 제안과 협업을 관리하는 서비스다. Django API와 Next.js 웹 앱으로 구성되며, PostgreSQL·Redis와 백그라운드 worker를 Docker Compose로 실행한다.

세 프로그램은 하나의 Git 저장소에서 관리하며 의존성·환경 설정·실행 단위는 구분한다.

| 폴더 | 역할 |
| --- | --- |
| `ptr_nextjs` | 고객용 웹 |
| `ptr_django` | API·서비스 데이터·Django Admin·worker |
| `ptr_manage` | 광고주 후보 수집 등 운영 보조 도구 |

## 로컬 개발

Docker Compose v2와 `just`가 필요하다. `just setup`은 `.env`와 로컬 Git hook을 준비하고 개발 서비스를 시작한다. 이후에는 다음 주소를 사용한다.

| 서비스 | 주소 |
| --- | --- |
| 메인·역할 선택 | http://localhost:3000/ |
| 인플루언서 | http://localhost:3100/ |
| 광고주 | http://localhost:3200/ |
| Django 상태 확인 | http://localhost:8100/api/health/ |

`just up`·`just stop`으로 개발 서비스를 켜고 끈다. `just check`는 백엔드·프런트엔드 검사와 테스트, production build, 운영 보조 도구·백업·알림 도구의 외부 연결 없는 테스트를 실행한다.

`.env.example`에 항목이 추가되면 기존 `.env`의 값을 보존하며 누락된 항목만 반영한다. 운영 비밀값을 로컬로 복사하지 않는다. 환경 값을 수정한 뒤에는 `just up`으로 컨테이너를 다시 만들고 이미지를 빌드한다. `just restart`는 변경된 환경 값을 반영하지 않는다. 광고주 시청자 분석은 로컬도 `ADVERTISER_AUDIENCE_ENABLED=false`가 기본이며, 해당 기능을 검증할 때만 켠 뒤 검증 후 원래 값으로 돌린다.

이전 캠페인 QA 데이터가 있는 개발 DB에서는 광고주 전환의 보호 검사로 `just up`이 중단될 수 있다. `just upgrade-local-advertisers`로 원본 DB와 `.env`를 `.local-backups/`에 백업하고, 별도 DB에 실제 복원한 뒤 구형 QA 협업을 정리한다. 계정·채널·네 가지 PPL 단가·OAuth·분석·동의 지문이 모두 같고 마이그레이션이 완료된 경우에만 `.env`의 `POSTGRES_DB`를 새 DB로 바꾼다. 이후 `just up`으로 시작한다. 원본 DB는 같은 PostgreSQL 볼륨에 그대로 남으며, QA 외 캠페인이나 미이관 문의가 있으면 자동 전환을 거부한다. 기존 승인 계정의 기업명·사이트가 부족하면 원본 정보를 유지한 비공개 기업으로 연결한다. 백업에는 비밀 설정과 개인정보가 있으므로 로컬에서만 보관한다.

전환 전 개발 상태로 돌아가야 하면 서비스를 끄고 해당 백업의 `development.env.before`를 `.env`로 복원한 뒤 이전 캠페인 코드로 시작한다. 현재 코드는 이전 DB의 캠페인을 읽지 못하므로 코드와 설정을 함께 맞춰야 한다. `just reset`이나 DB 역마이그레이션으로 복구하지 않는다.

## 로컬 QA

`just qa-seed`는 `qa-local-*` 사용자 여덟 명과 역할별 시나리오를 준비한다. 채널 연결 후 첫 협업 조건을 등록하는 인플루언서 계정도 포함한다. 처음 실행하면 저장소 루트의 `.qa-password`에 전용 비밀번호가 생성된다. 로컬 터미널에서만 확인하고 채팅이나 화면 캡처에 붙여 넣지 않는다.

시드를 다시 실행하면 QA 계정의 데이터가 초기화되며 일반 로컬 사용자와 데이터는 유지된다. 크레딧 지갑을 만든 QA 계정은 금융 기록 보호를 위해 재시드를 거절하므로 새 임시 DB를 사용한다. `scripts/test-e2e`는 독립 환경에 QA 시드를 생성한다. 외부 OAuth·메일 제공자 확인은 [스테이징 안내](deploy/README.md#스테이징-외부-연동-확인)를 따른다.

브라우저 검사는 로컬 Chrome과 Playwright Firefox·WebKit을 사용한다. 최초 실행 전 `ptr_nextjs`에서 `pnpm install --frozen-lockfile`과 `pnpm exec playwright install firefox webkit`을 실행한다. 채팅 시각 기준은 macOS Chrome의 `e2e/chat-visual.spec.ts-snapshots`에 보관하며, 의도한 디자인 변경 시 `scripts/test-e2e chat-visual.spec.ts --update-snapshots`로 갱신한 뒤 이미지를 검토한다.

## 운영

작업 지침은 [AGENTS.md](AGENTS.md), 배포·백업·롤백 절차는 [운영 안내](deploy/README.md)를 따른다.

보조 도구는 [ptr_manage 안내](ptr_manage/README.md)를 따른다. 로컬 실행 준비는 `just setup-manage`, 독립 검사는 `just check-manage`를 사용한다. 기본 웹서비스 시작에는 보조 도구가 포함되지 않는다.

작업 브랜치와 PR은 이 저장소에서 관리한다. 기존 보조 저장소의 마지막 커밋과 전체 이력은 `archive/porturun-sub-20260927` 태그와 통합 커밋의 부모 이력에 보존한다. 운영 배포는 계속 병합된 `main`의 전체 SHA를 기준으로 하며, 보조 도구 변경 자체가 웹서비스 재배포를 요구하지는 않는다.

### 미가입 기업 등록

운영 관리자는 Django Admin의 **광고주 기업**에서 기업 정보·선택적 로고·광고 근거 URL과 확인일을 입력한다. 저장하면 초안으로 남으며, **공개 미리보기 → 기업 공개**에서 확인 후 인플루언서 탐색에 노출한다. 운영 등록 기업은 공식 사이트와 광고 근거가 최소 한 개 필요하고 내부 연락처·메모는 공개하지 않는다. 공개 중인 정보는 저장 즉시 반영되며, 마지막 광고 근거를 지우려면 먼저 사유를 기록해 비공개 처리한다.

동일 기업이 가입·승인되면 **가입 계정 연결**에서 기업명과 사이트를 비교하고 사유를 기록한다. 연결 후에도 같은 기업 ID·공개 정보·제안·대화를 유지한다. 연결 해제 후에는 비공개 상태로 남으므로 다시 검수·공개해야 한다. 운영 조회자는 정보와 이력만 확인할 수 있다. `just qa-seed`에는 공개된 조사 브랜드 예시가 포함되며, QA 운영 계정으로 등록한 기업은 시드 재실행 시 초기화된다.

브라우저 검사는 `scripts/test-e2e`로 실행한다. 임시 Docker 프로젝트의 독립 DB·Redis·캐시와 기본 3300/3310/3320/18100 포트를 사용하고 종료 시 해당 환경만 정리한다. 공유 개발 DB의 기록과 설정을 변경하지 않는다.
