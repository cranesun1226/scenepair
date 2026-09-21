# 별도 브랜드 원본

- `symbol-source.png`: 기존 두 색 체인 심볼.
- `symbol-ink-source.png`: 기존 단색 심볼.
- `wordmark-source.png`: `porturun` 워드마크 단독 원본.

웹용 파일은 `pnpm generate:brand`로 `public/brand`에 출력한다.
병기 이미지는 저장하지 않는다. 화면의 병기는 `Brand` 컴포넌트에서 두 이미지를 CSS로 배치한다.
`porturun-logo.png`라는 기존 공개 주소는 설치 아이콘 호환용 심볼 단독 파일이다.

워드마크 분리 도구: 내장 image_gen. 제작 프롬프트:

> Extract only the existing lowercase wordmark 'porturun' from this image. Remove the chain symbol completely. Preserve exactly the existing letter shapes, spacing and dark green-black color. Do not redesign or retype. Transparent background. Single horizontal wordmark only centered, no symbol, no labels, no extra text, crisp edges. This will be a standalone website wordmark asset.
