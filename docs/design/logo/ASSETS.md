# Porturun 브랜드 에셋 적용

메인 로고는 사용자가 선택한 **잉크 + 라임의 두 가지 색상**이다. `symbol-color.png`의 형태와 색상을 기준으로 헤더, 푸터, 브라우저 및 홈 화면 아이콘, 공유 이미지를 통일했다. 단색/반전은 보조 에셋으로 제공하며 현재 UI에는 사용하지 않는다.

## 에셋 목록

경로는 `ptr_nextjs/` 기준.

| 에셋 | 크기 / 포맷 | 용도 |
| --- | --- | --- |
| `public/brand/logo-color.webp` | 가로 640px, 투명 WebP | 헤더·푸터. 공통 BrandLogo 컴포넌트 |
| `public/brand/logo-color.png` | 가로 960px, 투명 PNG | 컬러 가로 로고 원본 배포용 |
| `public/brand/symbol-color.png` | 가로 512px, 투명 PNG | 메인 심볼 |
| `public/brand/logo-ink.png`, `logo-ink.webp` | 단색 가로형 | 보조·단색 인쇄용 |
| `public/brand/logo-reverse.png` | 흰색 가로형 | 어두운 배경에 쓰는 보조 에셋 |
| `public/brand/symbol-ink.png`, `symbol-lime.png` | 단색 심볼 | 보조 에셋 |
| `src/app/favicon.ico` | 16·32·48px 다중 해상도 | 브라우저 탭 / 즐겨찾기 |
| `src/app/icon.png` | 48×48 | PNG 파비콘 |
| `src/app/apple-icon.png` | 180×180 | iPhone·iPad 홈 화면 |
| `public/brand/icon-192.png`, `icon-512.png` | 192×192, 512×512 | 웹 앱 매니페스트 아이콘 |
| `public/brand/icon-maskable-512.png` | 512×512 | 원형·스퀘어클 등 OS 마스크 지원 |
| `public/brand/social-card.png` | 1200×630 | Open Graph / Twitter 공유 미리보기 |
| `public/brand/porturun-logo.png` | 512×512 | 이전 공개 에셋 URL 호환 |

## 배치 및 접근성

- 헤더 가로 176px, 모바일 148px, 푸터 132px. 원래 종횡비 유지.
- 로고 링크는 높이 44px 이상. 접근성 이름은 `포투런 홈`, 중복 낭독 방지를 위해 안쪽 이미지의 alt는 빈 문자열.
- Next/Image에 원본 치수를 제공해 레이아웃 이동을 방지한다. 정적 import의 콘텐츠 해시로 변경된 로고를 갱신한다.
- 아이콘은 컬러 심볼 + 불투명 흰색 배경. 밝은/어두운 브라우저 UI 모두 일관된 바탕을 유지하며 OS가 아이콘 모서리를 처리한다.
- maskable 아이콘은 심볼을 60% 크기로 줄여 중앙 안전 영역을 확보한다.
- 본문, 버튼, 성공 상태에 브랜드 심볼을 반복 추가하지 않는다. 기능을 나타내는 기존 아이콘은 유지한다.
- 사이트 UI는 현재 디자인대로 light 색상 체계로 명시했다.

## 메타데이터

Next.js의 표준 파일 기반 파비콘/Apple 아이콘 및 `manifest.ts`를 사용한다. 공유 이미지는 Metadata API로 실제 공개 origin의 절대 URL을 설정한다.

로컬 Next 실행/빌드 시 `NEXT_PUBLIC_SITE_URL`을 설정하며 기본값은 `http://localhost:3100`이다. Docker Compose는 기존 `PUBLIC_SITE_URL`을 Next의 환경 변수와 빌드 인자로 전달한다. 운영 배포에서는 이 값을 실제 HTTPS 도메인으로 지정하고 다시 빌드한다.

매니페스트는 `start_url: /`, `scope: /`, `display: minimal-ui`이며 화면 방향을 제한하지 않는다. 홈 화면 등록에 필요한 아이콘을 제공한다. 서비스 워커나 오프라인 기능, 설치 유도 팝업은 추가하지 않는다. 설치 동작은 브라우저 지원에 따른다.

공유 이미지는 일반 브랜드 카드이며 제출 URL, 접수 토큰, 개인별 데이터가 들어가지 않는다. 비공개 접수 페이지의 noindex/no-referrer 설정은 유지된다.

참고: [Next.js 아이콘 규칙](https://nextjs.org/docs/app/api-reference/file-conventions/metadata/app-icons), [매니페스트](https://nextjs.org/docs/app/api-reference/file-conventions/metadata/manifest), [메타데이터 API](https://nextjs.org/docs/app/api-reference/functions/generate-metadata).

## 재생성

```bash
cd ptr_nextjs
pnpm generate:brand
```

`assets/brand/`에는 승인된 투명 가로 로고와 여기서 분리한 심볼 마스터를 보관한다. Image Gen 심볼 추출 시도에서 실제 투명도가 없는 배경이 생성되어 해당 시도는 사용하지 않았다. 사용자의 에셋 분리 요청에 따라 기존 투명 원본에서 심볼을 분리했으며, 배포용 파일은 sharp로 리사이즈·색상 변형·포맷 변환한다. 원본 형태를 다시 그리지 않는다. 모든 파일은 PNG/WebP/ICO이며 가짜 SVG 래퍼는 제공하지 않는다.

## 검증 결과

- TypeScript 및 Next.js 프로덕션 빌드 통과.
- IAB에서 1280px 데스크톱, 768px 태블릿, 390px/320px 모바일 뷰포트 확인. 메뉴와 로고 겹침 및 수평 넘침 없음.
- 헤더·푸터 로고 이미지 로딩, 44px 링크 높이, 메뉴 → 제품 찾기 → 로고 → 홈 이동 확인.
- 실제 HTTP 응답으로 PNG 아이콘·Apple 아이콘·매니페스트 아이콘·공유 이미지의 200 응답과 해상도 확인.
- 파비콘 ICO의 16/32/48px 프레임 확인.
- 실제 배포된 아이콘에 잉크/라임 두 색상 포함 확인. maskable 아이콘에서 두 색상 모두 중앙 80% 안전 원 내부에 위치함을 픽셀 검사.
- Open Graph 이미지의 공개 주소가 `http://localhost:3100/brand/social-card.png`로 렌더링됨을 확인. 개발 서버 내부 포트 3000을 가리키던 자동 이미지 경로는 제거.
- 실제 iOS/Android 기기에 설치하는 동작은 실행하지 않았으며, 해당 플랫폼용 파일과 매니페스트·아이콘 메타데이터를 검증함.
