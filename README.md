# Porturun · 포투런

포투런의 새 서비스 방향을 구현하기 위한 최소 기반입니다.

기존 광고·Seed·결제·외부 연동 도메인은 제거했고 다음 기반만 유지합니다.

- Django 5.2
- Next.js 16
- PostgreSQL 17
- Docker Compose 기반 개발·운영 구성
- 포투런 이름과 브랜드 자산

## 로컬 실행

```bash
just setup
```

- 웹: http://localhost:3100
- API 상태: http://localhost:8100/api/health/
- Django 관리자: http://localhost:8100/admin/

전체 검증은 `just check`로 실행합니다.

## 피봇 개발 원칙

- 새 도메인이 확정되기 전에는 제품 전용 모델과 외부 연동을 추가하지 않습니다.
- 기존 운영 DB의 과거 테이블은 이 커밋에서 자동 삭제하지 않습니다.
- 공개 전까지 루트 페이지는 검색 노출을 요청하지 않는 준비 화면으로 유지합니다.
