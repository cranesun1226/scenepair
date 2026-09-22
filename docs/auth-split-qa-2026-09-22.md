# 광고주 인증 분리 검증

- `just check`: 통과 (compose config, 백엔드 check·makemigrations --check·ruff·test, 프론트 typecheck·test:unit·build).
- `scripts/test-production`: 통과 (HTTPS·세 진입점·백업 복원·슬롯 전환·rollback).
- 백엔드 `manage.py test`: 355개 통과, 2개 스킵(기존 스킵).
- 프론트 `pnpm test:unit`: 152개 통과.
- 마이그레이션 `0024_split_business_accounts`: 테스트 DB 적용 확인, 정방향 전용·역방향 noop.
- `check_role_separation`: 혼합 없음·광고주 카카오 없음 보고 확인, 위반 시 실패 확인.
- 스탬프 매트릭스(단위): 단일 역할 이동, 겸업·없음·손상 선택 화면, `next` allowlist 위반 메인 복귀, `?select=1` 우회.

브라우저 실동작(가입 메일 왕복·카카오 로그인 스탬프 경유·양쪽 콘솔 로그아웃)은 로컬·스테이징에서 수행하지 않았다. 배포 전 스테이징에서 실데이터 복제본으로 0024 사전 실행·건수 대조, 운영 SMTP 발송·수신 실측, `login_email` 빈값·충돌 사전 감사를 해야 한다.

PR 작성 및 배포는 수행하지 않았다.
