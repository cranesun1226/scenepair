# Porturun · 포투런

광고주와 인플루언서가 PPL 파트너를 찾고, 조건을 협의하고, 협업을 이어가는 서비스다. 인플루언서는 `porturun.com`, 광고주는 `advertiser.porturun.com`을 사용한다.

탐색에서 얻은 정보가 제안과 대화로 이어지게 만든다. 홈은 검색·주제·영상부터 보여 주고 분석은 판단을 돕는다. 비용·동의·공개 범위는 결정하는 자리에서 명확하게 전달한다.

## 시작

Docker Compose v2와 `just`를 준비하고 저장소 루트에서 실행한다.

```sh
just setup
```

인플루언서 <http://localhost:3000>, 광고주 <http://localhost:3200>, API <http://localhost:8100/api/health/>. `just --list`로 명령을 확인한다.

- [작업 지침](AGENTS.md)
- [개발·검증](docs/development.md)
- [배포·복구](deploy/README.md)
- [YouTube 수집기](ptr_django/automation/README.md)

`ptr_nextjs`는 화면, `ptr_django`는 API·데이터·권한·금융·worker, `deploy/ops`는 호스트 백업과 관측을 맡는다. 상품·약관은 [공개 원본](ptr_django/compliance/content.json)에서 관리하며 협업 보수와 포투런 크레딧은 별개다.

화면의 공통 값은 [tokens.css](ptr_nextjs/src/app/tokens.css), 조작 표현은 [interaction.css](ptr_nextjs/src/app/interaction.css)를 참고한다. 브랜드 원본은 [symbol-source.svg](ptr_nextjs/assets/brand/symbol-source.svg)와 [wordmark-source.png](ptr_nextjs/assets/brand/wordmark-source.png)이며 `ptr_nextjs`에서 `pnpm generate:brand`로 파생 자산을 만든다.
