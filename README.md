# Porturun · 포투런

Port U Run
광고주와 인플루언서들을 연결해주는 서비스

## 운영 배포

운영 절차는 [deploy/README.md](deploy/README.md)에 정리되어 있다. 배포와 같은 절차로 백업 복원·롤백까지 격리된 Docker 환경에서 확인하려면 `scripts/test-production`을 실행한다.

## 운영자 센터

Django 관리자 운영 절차와 권한·안전 원칙은 [docs/admin-operations.md](docs/admin-operations.md)에 정리되어 있다.

## 로컬 QA

역할별 재사용 계정, 개발 전용 로그인, 협업 단계별 시나리오와 초기화 절차는 [docs/local-qa.md](docs/local-qa.md)에 정리되어 있다.

## 프로젝트 문서

- [개발·배포 지침](AGENTS.md) · [운영 배포](deploy/README.md)
- [가입·승인 운영](docs/onboarding-funnel.md) · [Slack 알림](docs/slack-operations.md)
- [UI 기준](docs/design-system.md) · [콘솔 URL 정책](docs/url-policy.md)
- [PostHog 분석](docs/posthog.md) · [Sentry 오류 추적](docs/sentry.md)
