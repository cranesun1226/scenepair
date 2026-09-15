# Porturun · 포투런

Port U Run
기업과 인플루언서들을 연결해주는 포트

- Django 5.2
- Next.js 16
- PostgreSQL 17
- Docker Compose 기반 개발·운영 구성

`just up` 후 메인 `localhost:3000`, 인플루언서 `localhost:3100`, 광고주 `localhost:3200`에서 확인한다.

YouTube 실제 연결은 [Google OAuth 설정 안내](docs/youtube-setup.md)에 따라 Google Cloud 프로젝트와 환경변수를 준비한 뒤 사용한다.
