# 화면·기능 검증 기록

2026-09-09. 실제 Docker Compose의 PostgreSQL + Django + Next.js를 대상으로 검증했습니다.

## 시각 기준

`concept.png`는 built-in imagegen으로 만든 랜딩·추천·접수·모바일 보드입니다. 각 화면은 이 보드의 색상, 문구, 구조와 컴포넌트를 기준으로 구현했습니다. 보드는 2128×739의 여러 화면 합성본이므로 보드 전체를 브라우저 한 화면과 픽셀 대조하지 않고 개별 제품 화면으로 비교했습니다. 데스크톱은 생성 브리프의 1440×1000, 모바일은 390×844에서 확인했습니다.

첫 검증은 Codex IAB에서 진행했습니다. IAB의 모바일 크기 변경/전체 페이지 캡처에 합성 오류가 있어 Chrome Browser의 Playwright API와 screenshot으로 최종 파일을 다시 캡처했습니다. 터미널 Playwright나 별도의 자동화 브라우저는 사용하지 않았습니다. `view_image`로 concept과 최종 데스크톱·모바일·접수 이미지를 직접 비교했습니다.

| 비교 항목 | 기준 / 실제 확인 | 조치 및 결과 |
| --- | --- | --- |
| 핵심 문구 | Just send us your URL. We find your users. / 3행 구성 | 제목, 내비게이션 3개, 주 CTA, 3단계 순서 유지 |
| 색상 | 아이보리 #F6F5EF, forest #153F32, lime #D5ED8B | 실제 body computed color rgb(246,245,239) 확인. 그라데이션 없음 |
| 타이포그래피 | 굵고 촘촘한 영문 제목, 읽기 편한 한국어 본문 | Pretendard/Arial, 데스크톱 h1 65.52px. 입력·버튼·설명까지 명시적으로 스타일 지정 |
| 레이아웃 | 왼쪽 제목, 오른쪽 검토 흐름, 넓은 URL 입력, 얇은 단계 구분선 | 1200px 콘텐츠 폭, 1440px 화면 내 가로 넘침 없음 |
| 도형과 아이콘 | URL → 검토 → 사용자 연결 → 성장 실험 → 점 | 네이티브 SVG 아이콘과 CSS 선/원 사용. 생성 브리프대로 모든 UI는 실제 요소 |
| 추천 화면 | 두 질문, 역할 선택, 니즈 칩, 결과 행 | 선택 상태, 추천 근거, 실제 외부 링크, 불일치 빈 상태 확인 |
| 접수 화면 | 제출 URL, 상태, 비공개 링크 | 검토 대기에서 선정으로 변경 반영, 링크 복사와 상태 갱신 확인 |
| 모바일 | 제목·입력·CTA 세로 배치, 간결한 단계 행 | Chrome 390px에서 documentWidth=390 확인. 모바일 메뉴·질문·재검색 동작 |
| 개발 표시 | 고객에게 불필요한 개발 도구 표시 없음 | Next dev indicator 제거 후 최종 캡처 |

허용한 기능상 차이: 개인정보 안내 링크, 비공개 링크 보관 안내, 새로고침·재검색·로딩·오류·빈 상태, 추천 이유를 추가했습니다. 예시 결과 행의 개수는 실제 매칭 수에 따릅니다. 접수 페이지의 기술적 AI 제외 설명은 운영팀 검토 설명으로 대체했습니다. 위 기능상 차이를 제외한 첫 화면 문구 추가/삭제는 없습니다. 검토한 화면에서 미해결된 주요 시각 불일치나 가로 넘침은 발견하지 않았습니다.

최종 캡처: `landing-desktop.png`, `landing-mobile.png`, `matching-desktop.png`, `matching-mobile.png`, `receipt-desktop.png`. 추천과 접수의 Example 제품은 검증용이며 캡처 이후 DB에서 제거했습니다.

## 실제 동작

- URL 제출 → PostgreSQL 저장 → 비공개 상태 페이지 → 링크 복사.
- Django 관리자 로그인 → 제출 제품 메타데이터 입력 → Growth Grant 선정 → 실험 생성.
- 캠페인 링크 방문 → 1인 창업자 + 생산성 선택 → 해당 선정 제품 추천 → 외부 example.com 이동.
- 이동 URL의 utm_source=porturun, utm_medium=referral, utm_campaign=qa-focus-growth 확인.
- 관리자에서 방문/질문 완료/추천/이동 각각 1 확인. 임시 집행액 2000 입력 후 이동당 비용 2000 확인.
- 매칭 없음 상태, 재검색, 모바일 메뉴 키보드 이동, Founder 선정 상태 반영 확인.
- 임시 QA 계정·제품·실험·방문·추천은 검증 후 제거. 실제 광고는 집행하지 않았습니다.

브라우저에서 발견해 수정한 문제: Next의 끝 슬래시 제거에 의한 Django POST 실패, 전역 no-referrer로 인한 관리자 form POST Origin=null/CSRF 실패. API 슬래시를 보존하고, 일반 페이지는 same-origin, 비공개 접수 페이지와 외부 redirect는 no-referrer로 제한했습니다. smooth-scroll 메타 설정 경고도 정리했습니다.

## 코드 검증

- Django 테스트 21개: 실제 Docker PostgreSQL에서 통과.
- 동일 핵심 테스트 18개는 SQLite와 로컬 PostgreSQL에서도 먼저 통과.
- Django system check, migration drift check 통과.
- Ruff lint 통과.
- Next.js production build 및 TypeScript 검사 통과.
- Docker Compose config 검증 및 전체 이미지 빌드/기동 통과.

이 검증은 MVP 로컬 기능·화면 검증입니다. 운영 지표의 세션 단위/봇 포함 가능성, 전환 수동 입력, 공개 서버 진입점 요청 제한 및 데이터 보관 절차는 루트 README에 명시했습니다.
