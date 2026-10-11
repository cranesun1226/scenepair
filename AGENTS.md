# Porturun

광고주와 인플루언서가 상대를 찾고 조건을 협의하며 협업을 이어가는 서비스다.

구현·구조·검증 방식은 목표와 변경 영향에 맞게 자율적으로 결정하고 완료까지 진행한다. 문서는 필요할 때만 읽는다: [개발](README.md#개발), [운영](deploy/README.md), [수집기](ptr_django/automation/README.md).

사용자 작업·서비스 데이터·비밀정보를 보호하며, 변경과 검증 결과·미확인 범위를 전달한다.

직접 브라우저 검증은 inventory와 Chrome 프로필 UI에서 `leehaksun@porturun.com`을 확인한 브라우저 ID를 사용한다. 회사 프로필을 확인할 수 없으면 보고한다. 자동 E2E는 합성 계정으로 격리한다.
