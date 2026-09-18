# Porturun AI Agent Guide

- 원격 `main`을 확인하고 로컬 `main`을 fast-forward로 최신화한 뒤 `<플래그>/<작업명>` 브랜치((ex. fix/agents-guide-docs))에서 작업한다. `<플래그>`는 작업의 컨셉과 어울리는 1개의 단어로, `<작업명>`은 작업의 내용을 요약한 3개의 단어를 `-` 로 이어서 구성한다. 현재 브랜치가 이미 `main`에서 따온 작업 브랜치라면 새 브랜치를 만들지 말고 그 브랜치에서 이어서 작업한다. `main`에 직접 커밋하거나 push하지 않는다.
- 검토 가능한 작업 단위로 커밋한다. 메시지는 과거 커밋 규칙을 참조하여 `[deploy]`처럼 범위와 짧은 한국어 설명을 쓴다. 코드리뷰 및 qa, 수정사항 등도 별도 커밋으로 남긴다.
- PR 전 전체 diff를 리뷰하고 로컬 `just check`와 `scripts/test-production`을 실행한다. GitHub Actions에 의존하지 않고 작업 단위 커밋을 보존하도록 merge commit으로 병합한다.
- 배포는 병합된 `main`의 전체 SHA로 한다. 운영 접속 별칭은 `porturun-production`, 체크아웃은 `/opt/porturun`이다. 배포 전 작업 트리·디스크·Docker·환경 파일·백업 위치를 확인하고 비밀값은 출력하지 않는다.
- `scripts/production deploy`는 온라인 DB 백업·마이그레이션·대기 슬롯 기동·HTTPS 확인·Caddy 경로 전환 순서로 진행된다. 첫 기존 구성 전환 때만 Caddy 컨테이너를 한 번 교체한다. 마이그레이션은 기존 앱과 호환되는 확장 우선 방식으로 작성하고, 실패하면 중단 단계·백업·활성 슬롯·서비스 상태를 확인한다.
- 배포 후 원격 HEAD를 확인하고 `scripts/production verify`로 이미지 태그·백업 완료·활성 슬롯·컨테이너 상태와 공개 HTTPS·주요 API를 확인한다. 앱 문제가 생기면 이전 슬롯과 DB 호환성을 확인한 후 `scripts/production rollback`을 사용한다. 이어 로컬 `main`을 최신화하고 병합된 작업 브랜치를 삭제한다.
