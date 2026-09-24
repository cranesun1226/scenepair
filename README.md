# Porturun · 포투런

Port U Run은 광고주와 인플루언서가 캠페인과 협업을 관리하는 서비스다. Django API와 Next.js 웹 앱으로 구성되며, PostgreSQL·Redis와 백그라운드 worker를 Docker Compose로 실행한다.

## 로컬 개발

Docker Compose v2와 `just`가 필요하다. `just setup`은 `.env`와 로컬 Git hook을 준비하고 개발 서비스를 시작한다. 이후에는 다음 주소를 사용한다.

| 서비스 | 주소 |
| --- | --- |
| 메인·역할 선택 | http://localhost:3000/ |
| 인플루언서 | http://localhost:3100/ |
| 광고주 | http://localhost:3200/ |
| Django 상태 확인 | http://localhost:8100/api/health/ |

`just up`·`just stop`으로 개발 서비스를 켜고 끈다. `just check`는 백엔드·프런트엔드 검사와 테스트, production build를 실행한다.

## 로컬 QA

`just qa-seed`는 `qa-local-*` 사용자 여섯 명과 역할별 시나리오를 준비한다. 처음 실행하면 저장소 루트의 `.qa-password`에 전용 비밀번호가 생성된다. 로컬 터미널에서만 확인하고 채팅이나 화면 캡처에 붙여 넣지 않는다.

시드를 다시 실행하면 QA 계정의 데이터가 초기화되며 일반 로컬 사용자와 데이터는 유지된다. `scripts/test-e2e`도 실행 전후에 QA 시드를 재설정한다. 외부 OAuth·메일 제공자 확인은 [스테이징 안내](deploy/README.md#스테이징-외부-연동-확인)를 따른다.

## 운영

작업 지침은 [AGENTS.md](AGENTS.md), 배포·백업·롤백 절차는 [운영 안내](deploy/README.md)를 따른다.
