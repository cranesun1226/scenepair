# 별도 브랜드 원본

- `symbol-source.png`: 기존 두 색 체인 심볼.
- `symbol-ink-source.png`: 기존 단색 심볼.
- `wordmark-source.png`: `porturun` 워드마크 단독 원본.

웹용 파일과 아이콘은 원본을 바탕으로 `cd ptr_nextjs && pnpm generate:brand`에서 생성한다. 생성 스크립트가 출력 파일 목록을 관리하며, 수동 편집하지 않는다.

병기 이미지는 저장하지 않는다. 화면의 병기는 `Brand` 컴포넌트에서 심볼과 워드마크를 CSS로 배치한다. 기존 공개 주소 `public/brand/porturun-logo.png`는 설치 아이콘 호환용 원형 심볼 아이콘이다. 시각적 배치 기준은 [UI 디자인 시스템](../../../docs/design-system.md)을 따른다.
