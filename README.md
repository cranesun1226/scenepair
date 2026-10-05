# Porturun · 포투런

포투런은 광고주와 인플루언서가 PPL 파트너를 찾고, 조건을 협의하고, 진행 상황을 함께 관리하는 서비스다. 비교할 정보를 한곳에 모으고 다음 할 일을 분명하게 보여 주어 협업을 시작하고 이어가는 부담을 줄인다.

광고주는 채널·PPL 유형·보수를 비교하고 제안한다. 인플루언서는 채널과 협업 조건을 관리하며 기업에 먼저 제안할 수도 있다. 운영팀은 기업과 광고 근거를 검수하고 미가입 기업으로의 전달·가입 인계·고객지원을 맡는다. 광고계약과 광고 보수 지급은 협업 당사자가 결정하며, 포투런의 크레딧 결제와 구분한다.

## 업무별 안내

| 필요한 배경 | 문서 |
| --- | --- |
| 누구의 어떤 문제를 해결하는지, 수익모델·신뢰·판단 기준 | [서비스 판단 기준](docs/product.md) |
| 화면 구성·문구·상호작용·접근성 | [디자인 원칙](docs/design.md) |
| 에이전트의 작업 범위·Git·검토 규칙 | [AGENTS.md](AGENTS.md) |
| 로컬 시작·QA 계정·이전 개발 DB 전환·검증 | [개발 안내](docs/development.md) |
| 인프라 경계·배포·출시·보안·백업·복구 | [운영 안내](deploy/README.md) |
| 광고주 조사·외부 API·Google Sheets | [보조 도구 안내](ptr_django/automation/README.md) |

## 로컬 시작

Docker Compose v2와 `just`를 준비하고 저장소 루트에서 실행한다. `just setup`은 `.env`와 Git hook을 준비하고 개발 서비스를 시작한다. 기존 환경 파일을 덮어쓰지 않는다.

```bash
just setup
```

메인은 [localhost:3000](http://localhost:3000/), 인플루언서는 [localhost:3100](http://localhost:3100/), 광고주는 [localhost:3200](http://localhost:3200/)이다. `just up`·`just stop`으로 시작·중지한다. QA와 환경 갱신은 [개발 안내](docs/development.md)를 참고한다.

## 시스템의 책임

| 구성 | 맡는 일 |
| --- | --- |
| `ptr_nextjs` | 사용자에게 비교 정보·비용·진행 상태와 다음 행동을 전달 |
| `ptr_django` | API·서비스 데이터·권한·동의·금융 기록·Admin·백그라운드 처리 |
| `ptr_django/automation` | 광고주 조사·검수와 외부 수집 자동화. 수집기는 전용 환경에서 실행 |
| `deploy/ops` | 호스트 관측·암호화 백업·복원 검사·장애 알림 |

하나의 Git 저장소에서 관리하되 실행 환경과 자격 증명의 경계는 유지한다. 세부 구조와 명령의 기준은 코드·설정·테스트다. 기존 보조 저장소 이력은 `archive/porturun-sub-20260927` 태그와 통합 커밋의 부모 이력에 보존되어 있다.

## 문서를 유지하는 방식

`AGENTS.md`는 루트 하나만 둔다. 도메인 지식은 업무별 문서에, 실행·복구 방법은 해당 README와 운영 문서에 둔다. 파일·함수 목록, 테스트 개수, 일회성 작업 일지와 현재 서버 상태는 장기 지침으로 복제하지 않는다. 반복해서 필요한 판단 이유와 운영 절차를 남기고, 정책이나 절차가 바뀌면 그 내용을 소유한 문서와 연결된 안내를 함께 갱신한다.

제품 방향, 코드로 확인한 동작, 실제 운영에서 확인한 상태를 구분한다. 운영 계약·자격 증명·승인 근거는 접근이 제한된 운영 기록에 두고, 저장소에는 확인 방법만 남긴다. 공개 상품·약관의 원본은 [compliance/content.json](ptr_django/compliance/content.json)이며 내부 문서가 이를 덮어쓰지 않는다.

이 구성은 [OpenAI의 GPT-6 Astra 지침 정리 권고](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra)의 작업별 문서 참조와 [AGENTS.md 적용 범위](https://learn.chatgpt.com/docs/agent-configuration/agents-md)를 참고했다(2026-09-30 확인). 하위 지침도 지원되지만, 지금의 단일 서비스에서는 루트 통일을 선택했다. 모델의 능력을 가정한 코드 설명은 줄이고 포투런만의 판단 맥락을 남긴다.
