# Porturun — 첫 번째 연결

2026-09-09 서비스 전면 리디자인. 사용자 요청에 따라 디자이너가 시안을 선정하고 구현했다. 사용자의 별도 시안 승인 절차는 요청되지 않았다.

## 디자인 기준

- 배경 `#ffffff`, 본문/주요 버튼 `#19231d`, 라임 `#d4f884`, 보조 패널 `#f5f7f3`, 경계 `#e4e8e2`.
- Pretendard: 큰 한국어 헤드라인, 명확한 본문과 작은 보조 정보. 1280px 최대 콘텐츠 폭, 모바일 20px 좌우 여백.
- Link2 기반 워드마크 및 동일한 모티프의 SVG 파비콘. 1.6–1.8px 선 아이콘.
- 랜딩은 제출 중심의 2열 히어로 → 열린 3단계 설명 → 라임 제품 발견 영역 → 푸터.
- 제품 찾기는 실제 API 역할/니즈를 라디오 타일로 표시. 접수는 진행 단계, 실제 상태, 비공개 확인 링크로 구성.
- 모든 버튼/텍스트/폼은 실제 HTML. 기존 API, 오류 처리, 캠페인 판정과 추천 추적은 보존.

## 생성 시안 및 에셋

내장 Image Gen 사용. CLI/API 키 사용 없음.

- `landing-concept.png`: 전체 랜딩 시안. 프롬프트: Korean Porturun product discovery, full landing, Swiss editorial typography, pure white/ink/lime palette. Header porturun / 이용 방법 / 제품 찾기 / 제품 제출. Hero “당신의 제품에, 첫 번째 연결을.”, URL form, interlocking satin-lime and chrome-silver loops. Three steps describing URL submission, human review and selected-product introduction. Lime discovery band and footer. No invented metrics, testimonials or AI claims.
- `flows-concept.png`: 추천/접수 시안. 프롬프트: two coherent white/ink/lime screens, Korean Pretendard, actual four roles and six needs as selectable radio tiles, matching CTA and empty state; receipt with check, three progress stages, product status and private link copy. No fabricated metrics.
- `../../ptr_nextjs/public/images/connection.webp`: 최종 프로덕션 이미지(1200px WebP). 프롬프트: extract/re-render only the interlocking lime and chrome sculpture from the landing concept; preserve materials, orientation and proportions; white background and natural shadows; no UI/text, entire sculpture visible with margin. 내장 도구 생성 후 로컬 포맷 최적화.

## 시안 대조 기록

Codex IAB에서 실제 로컬 서비스를 확인했다. Playwright 외부 브라우저 대체는 사용하지 않았다. IAB 스크린샷과 `view_image`로 시안 및 최종 화면을 직접 대조했다. 랜딩 시안 원본 1036×1518와 동일한 뷰포트, 일반 데스크톱 1280px 및 모바일 390×844에서 확인했다. 세로 페이지는 콘텐츠에 따라 스크롤된다.

| 비교 항목 | 시안 / 실제 확인 | 조정 및 판정 |
| --- | --- | --- |
| 첫 화면 위계 | 큰 2줄 제목, 설명, URL 제출 | 제목 크기를 키우고 상단 정렬을 수정하여 핵심 행동이 명확하게 보이도록 조정 |
| 팔레트 | 화이트, 짙은 잉크, 라임 | 원래 베이지/빨강 제거. 배경과 강조색 일치 |
| 이미지 | 라임·크롬 연결 조형물 | 독립 에셋 생성, WebP 최적화, 오버레이 없이 자연 그림자 유지 |
| 섹션 구성 | 히어로→3단계→발견 CTA→푸터 | 순서/콘텐츠/개방형 열 구조 유지 |
| 폼과 아이콘 | URL 입력, 화살표, 라디오 타일 | 명시적 글꼴·크기·선 굵기 통일. 선택/오류/비활성 상태 확인 |
| 여백 | 넓은 여백 및 얇은 구분선 | fieldset 구분선이 제목을 가로지르던 문제 수정 |
| 반응형 | 모바일 단일 열, 선택 타일 2열 | 390px에서 가로 오버플로 없음. 메뉴 Escape 닫힘/포커스 복원 확인 |
| 접수 | 진행 단계와 비공개 링크 | 실제 검토 상태 반영, 긴 URL 줄바꿈, 모바일 복사 버튼 전체 폭 |

첫 화면 문구 대조: 제목, 설명, CTA, 도움말, 탐색 링크 모두 시안과 일치. 임의 배지/성과 지표 추가 없음.

의도적 차이: 벡터 워드마크는 일관된 Lucide Link2로 구현. 생성 이미지의 미세한 재질과 한국어 폰트 래스터 형태는 시안과 픽셀 단위로 동일하지 않다. 검토 설명은 실제 운영 방식에 맞게 표현했다. 추천 CTA는 공통 알약형 버튼으로 통일했고, 시안의 가상 이용약관 링크는 실제 서비스에 없어 추가하지 않았다. 접수 링크에는 기존 개인정보 경고를 유지한다. 추천 빈 결과는 실제 응답 후에만 나타난다.

이 차이를 제외하고 시안의 구성·브랜드·주요 동선을 충실하게 구현하여 검증했다. 확인한 최종 화면에 잘림이나 수정이 필요한 중대한 시각 문제는 없다. 스크린샷은 최종 디자인 검토 자료로 보관하며 임시 캡처는 덮어썼다.

## 동작 검증

- 빈 URL: 오류 안내 및 입력 포커스.
- 실제 API URL 제출 → 비공개 접수 페이지 이동 → 검토 대기 표시.
- 접수 링크 복사 성공 안내, 상태 다시 확인 동작.
- 실제 테스트 접수 한 건은 토큰과 URL로 정확히 식별하여 검증 후 삭제.
- 추천 역할 미선택 오류 및 포커스, 역할/니즈 선택, 실제 API 추천 요청(0건), 조건 바꾸기로 재활성화.
- 현재 데이터에 맞는 추천이 없어 성공 제품 링크 이동은 이번 브라우저 검증에서 실행하지 않음. 결과 매핑 및 링크 로직은 기존과 동일.
- 모바일 메뉴 열기 및 Escape 닫기, 제품 찾기/홈 이동.
- TypeScript 검사 및 최종 Next.js 프로덕션 빌드 통과. 첫 샌드박스 빌드는 Turbopack 임시 포트 제한으로 실패했으며 같은 명령을 제한 밖에서 실행하여 통과.

최종 화면: `landing-desktop.png`, `landing-mobile.png`, `finder-desktop.png`, `finder-mobile.png`, `receipt-mobile.png`.
