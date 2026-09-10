# Porturun 디자인 에셋

메인 로고는 잉크(`#19231d`)와 라임(`#d4f884`)의 2색 조합입니다. 두 연결 고리와 소문자 `p`를 결합한 대각선 심볼을 사용하며, 작은 크기에서도 같은 형태를 유지합니다.

모든 에셋은 PNG, WebP, ICO 형식의 래스터 이미지입니다. `symbol-color.png`를 심볼 기준으로 사용합니다.

## 주요 에셋

경로는 `ptr_nextjs/` 기준입니다.

| 경로 | 용도 |
| --- | --- |
| `public/brand/logo-color.webp` | 헤더·푸터 가로 로고 |
| `public/brand/logo-transparent.png`, `.webp` | 배경 제거 가로 로고 |
| `public/brand/symbol-color.png` | 기준 2색 심볼 |
| `public/brand/symbol-transparent.png` | 배경 제거 2색 심볼 |
| `public/brand/icon-circle-192.png`, `icon-circle-512.png` | 흰 원 + 2색 심볼, 원 밖 투명 |
| `public/brand/icon-maskable-512.png` | Android·Chrome OS용 흰 배경 아이콘 |
| `src/app/favicon.ico`, `icon.png` | 브라우저 탭·즐겨찾기 |
| `src/app/apple-icon.png` | iPhone·iPad 홈 화면 |
| `public/brand/social-card.png` | 공유 미리보기 |
| `meta-ads-dashboard-concept.png` | Meta 실험 성과 대시보드 구현 기준 |
| `meta-ads-integration-concept.png` | Meta 연결 설정 화면 구현 기준 |

단색·반전 보조본은 `public/brand/logo-ink.*`, `logo-reverse.png`, `symbol-ink.png`, `symbol-lime.png`입니다.

## 적용 기준

- 가로 로고: 헤더 176px, 모바일 148px, 푸터 132px
- 브라우저·일반 PWA: 흰 원 안의 2색 심볼, 원 밖 투명
- Apple: 흰색 불투명 배경, OS 크롭 적용
- Android·Chrome OS: 흰색 풀배경과 중앙 안전 영역 사용
- 로고 링크의 접근성 이름은 `포투런 홈`, 내부 이미지 alt는 빈 문자열

## 재생성

승인된 원본은 `ptr_nextjs/assets/brand/`에 있고, 파생 자산은 Sharp로 생성합니다.

```bash
cd ptr_nextjs
pnpm generate:brand
```

생성 스크립트는 `ptr_nextjs/scripts/generate-brand-assets.mjs`, 매니페스트는 `ptr_nextjs/src/app/manifest.ts`입니다.
