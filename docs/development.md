# 로컬 개발과 검증

명령은 저장소 루트에서 실행한다. 배포 절차는 [운영 안내](../deploy/README.md), 보조 도구 환경은 [별도 안내](../ptr_manage/README.md)를 사용한다.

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

시드를 다시 실행하면 QA 계정의 데이터가 초기화되며 일반 로컬 사용자와 데이터는 유지된다. 크레딧 지갑을 만든 QA 계정은 금융 기록 보호를 위해 재시드를 거절하므로 새 임시 DB를 사용한다. `scripts/test-e2e`는 독립 환경에 QA 시드를 생성한다. 외부 OAuth·메일 제공자 확인은 [스테이징 안내](../deploy/README.md#스테이징-외부-연동-확인)를 따른다.

자동 E2E는 Chrome과 Playwright Firefox·WebKit을 사용한다. 직접 사용하는 UX 검토는 Google·포투런 로그인 세션이 있는 기존 Chrome 프로필에서 수행한다. 최초 실행 전 `ptr_nextjs`에서 `pnpm install --frozen-lockfile`과 `pnpm exec playwright install firefox webkit`을 실행한다. 채팅 시각 기준은 macOS Chrome의 `e2e/chat-visual.spec.ts-snapshots`에 보관하며, 의도한 디자인 변경 시 `scripts/test-e2e chat-visual.spec.ts --update-snapshots`로 갱신한 뒤 이미지를 검토한다.

`scripts/test-e2e`는 임시 Docker 프로젝트의 독립 DB·Redis·캐시와 기본 3300/3310/3320/18100 포트를 사용하고 종료 시 해당 환경만 정리한다. 공유 개발 DB의 기록과 설정을 변경하지 않는다.

## 변경에 맞는 검증

작업 중에는 영향받는 검사를 선택한다. 문서만 바꿨다면 링크·명령·설정과의 일치 여부를 확인하고, UI는 해당 사용자 흐름과 접근성을 확인한다. 스키마 변경은 `makemigrations --check --dry-run`과 구버전 호환성을 확인한다. 상태·권한·운영 흐름 변경에는 Django Admin도 포함한다. PR 전 필수 검사는 루트 [AGENTS.md](../AGENTS.md)를 따른다.

`just check`의 백엔드 단계는 개발 PostgreSQL·Redis를 시작하고 Django 테스트 DB를 사용하므로, 모든 명령이 완전 격리되거나 외부 접근이 없다고 가정하지 않는다. 동시 작업은 별도 worktree와 테스트 환경을 사용한다. 검사 통과 후에는 새 변경이나 실패가 있을 때 영향받는 검사를 다시 실행한다.
