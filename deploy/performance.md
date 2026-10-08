# 성능 관측과 복구

운영 설정 변경은 [배포 절차](README.md)를 따른다. 아래 기준은 관측·회귀 판단에 사용하며 실제 운영 달성 수치나 SLA를 뜻하지 않는다.

## 캐시·연결·쿼리 관측 운영

- Redis는 `compose.production.yml`의 고정 서비스다. 세션(`cached_db`), 읽기 전용 집계, 협업방 변경 신호가 사용하며 장애 시 DB로 폴백하므로 앱은 유지된다. 운영 환경 파일에 `REDIS_URL`을 두지 않으면 기본 주소(`redis://redis:6379/0`)를 사용한다.
  - 협업방 SSE는 2초마다 변경 신호를 확인하고, 변경이 없으면 6초마다 DB 권한·메시지를 재검사한다. 변경 신호는 트랜잭션 커밋 후에만 기록하며 본문·권한을 캐시하지 않는다. Redis 장애·미설정 시 기존 2초 DB 조회로 돌아간다. 구 슬롯의 직접 기록·일괄 기록도 6초 재검사로 회수한다.
  - 브라우저 보조 조회는 SSE 연결 중 60초, 연결 실패 시 15초이며 읽음·협업 상태 변경도 SSE로 갱신한다. 서버는 8초마다 heartbeat를 보내며 브라우저는 15초 동안 신호가 없거나 연결이 종료되면 즉시 권한·증분 조회 후 재접속한다. heartbeat가 없는 구 슬롯도 이 복구 조회로 호환한다.
- Django는 ASGI에서 영속 연결 대신 psycopg 풀(`DB_POOL`, 기본 켜짐)을 사용한다. 프로세스당 `DB_POOL_MAX_SIZE`(기본 10) 연결까지만 열며, 워커 증설 때는 합이 PostgreSQL `max_connections`를 넘지 않게 조절한다. 문장 타임아웃(`DB_STATEMENT_TIMEOUT_MS`, 기본 30000)은 장시간 마이그레이션 전에만 높인다.
- 쿼리별 통계는 `pg_stat_statements`로 모은다. 마이그레이션 0029가 확장을 켜지만 `shared_preload_libraries` 변경은 DB 재시작 후 적용되므로 점검 시간에 `compose.production.yml`의 postgres를 재시작한다. 느린 SQL은 다음 쿼리로 확인한다.

```sql
SELECT query, calls, total_exec_time, mean_exec_time, rows
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 20;
```

## 콘솔 성능 확인과 복구

앱 PostgreSQL 연결은 `DB_JIT=False`를 기본으로 짧은 조회의 JIT 컴파일 비용을 피한다. 기존 연결 옵션·statement timeout·풀 설정은 함께 유지한다. 복구가 필요하면 운영 환경 파일에 `DB_JIT=True`를 설정하고 정상 배포로 Django와 worker 연결을 교체한다. DB 전체의 JIT 설정이나 다른 클라이언트의 연결은 바꾸지 않는다.

API의 `Server-Timing`은 전체 처리(`app`), DB 실행(`db`), JSON 직렬화(`serialize`)를 밀리초로 구분한다. SSR 세션 확인은 HTML 응답의 `auth`로 확인한다. Sentry 트레이스에는 라우트 템플릿·시간·쿼리 수·상태·응답 크기만 남기며 SQL·바인딩·사용자·본문을 제거한다. 브라우저의 `console_panel_painted`, `console_panel_ready`, `web_vital`은 고정 화면명과 시간·LCP·INP·CLS·기기 구분만 수집한다. PostHog 가명 식별자가 연결되는 이벤트를 익명 자료로 설명하지 않는다. 선택 동의와 실제 처리업체 근거는 [과금·개인정보 운영](commerce.md#동의-철회파기복구)을 따른다. URL 쿼리와 개인·채널 식별자는 성능 이벤트에 넣지 않는다. PostHog SDK는 첫 페인트 뒤에 준비하고 식별·리셋·초기 이벤트의 순서를 유지한다.

운영 ASGI 접근 로그는 HTTP 메서드와 응답 상태만 기록하며 URL·IP·쿼리 원문은 남기지 않는다. 처리 시간은 위 `Server-Timing`과 수치 관측으로 확인한다.

`/api/{business|matching}/workspace/`는 요약·필터·커서 페이지를 제공한다. 구 목록 API와 파라미터 없는 대화방·대시보드 응답은 이전 클라이언트와 rollback을 위해 유지한다. 대화 목록은 가시적인 채팅 화면에서 30초마다, 활성 문의방은 5초마다 확인한다. 숨겨진 탭은 조회·SSE를 중단하고 복귀 시 증분 조회한다. 재사용 자료는 현재 세션의 메모리에만 두며 로그아웃·권한 오류·동의 철회·열람 만료 시 보호된 상태를 폐기한다.

대표 데이터 측정은 외부 자격 증명이 없는 별도 PostgreSQL 17 프로젝트와 Django 테스트 DB에서 `PERFORMANCE_BENCHMARK=1 python manage.py test matching.tests_workspace_benchmark.WorkspaceBenchmark.test_representative_data`로 실행한다. `PERFORMANCE_REPORT_PATH`를 지정하면 화면명·건수·처리 시간·SQL 수·메시지 객체 적재량·Python peak 메모리·응답 크기만 JSON으로 저장한다. 운영 DB에 테스트 자료를 넣지 않는다.

배포 직후와 24시간·72시간에 같은 라우트·기기·대표 표본으로 API p95, 오류율, DB 풀 대기, CPU·메모리, worker 처리 상태를 비교한다. 주요 조회 p95 200ms·탐색 300ms, 탭 피드백 100ms·재사용 목록 300ms, 모바일·PC p75 LCP 2.5초·INP 200ms·CLS 0.1을 기준으로 삼는다. 운영 표본이 적으면 실험실 결과와 구분한다. 권한·계약 회귀, 비교 가능한 p95의 20% 이상 악화 또는 오류율 증가가 확인되면 [호환 슬롯 복구 절차](compatibility.md#제한-복구와-실패-대응)를 따른다. 증설은 개선 후에도 지속되는 자원 포화와 지연의 상관관계가 확인될 때 판단한다.
