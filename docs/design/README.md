# Porturun 디자인

화이트, 잉크(`#19231d`), 라임(`#d4f884`)을 중심으로 한 제품 발견 UI입니다. Pretendard를 사용하며, 넓은 여백과 명확한 제목·행동 버튼을 우선합니다.

## 기준

- 최대 콘텐츠 폭 1280px, 모바일 좌우 여백 20px
- 랜딩: 제품 제출 → 이용 단계 → 제품 발견
- 제품 찾기: 역할과 니즈 선택 → 추천
- 접수 페이지: 진행 상태와 비공개 확인 링크
- 실제 HTML 폼과 기존 API·오류·추적 동작 유지

브랜드 로고와 아이콘 기준은 [logo/ASSETS.md](logo/ASSETS.md)에 있습니다.

## 화면 자료

- `landing-desktop.png`, `landing-mobile.png`
- `finder-desktop.png`, `finder-mobile.png`
- `receipt-mobile.png`
- `landing-concept.png`, `flows-concept.png`

## 검증

1280px 데스크톱, 768px 태블릿, 390px·320px 모바일에서 주요 화면과 가로 넘침을 확인했습니다. TypeScript 검사와 Next.js 프로덕션 빌드를 통과했습니다.
