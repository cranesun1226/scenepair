# 코드 스타일 검사

Python은 기존 Ruff 규칙과 Ruff formatter를 사용한다. Next.js는 ESLint의
`eslint-config-next/core-web-vitals`, TypeScript 권장 규칙, Prettier를 사용한다.
`.editorconfig`는 UTF-8, LF, 마지막 개행과 언어별 들여쓰기를 지정한다.

저장소 루트의 `just check`는 Python lint·format 검사와 프런트엔드 lint·format
검사를 기존 타입 검사·테스트·빌드와 함께 실행한다.

자동 정리는 다음 명령으로 수행한다.

```sh
just format-backend
just format-frontend
```

프런트엔드만 검사하거나 ESLint 자동 수정을 적용할 때는 `ptr_nextjs`에서 실행한다.

```sh
pnpm lint
pnpm lint:fix
pnpm format:check
```

생성 파일인 `next-env.d.ts`, 빌드·테스트 산출물과 Django 원본에서 생성되는
`src/lib/legal-content.json`은 Prettier 대상에서 제외한다. 잠금 파일은 pnpm이 관리한다.

## 기존 React 검사 이력

기존 컴포넌트의 effect 의존성·동기 상태 갱신·ref 접근·순수성 관련 경고는
`ptr_nextjs/eslint-suppressions.json`에 파일·규칙별 개수로 기록했다. 이 파일은
기존 경고의 점진적 개선을 위한 기준이며 해결 완료를 뜻하지 않는다. 해당 규칙은
계속 활성화되어 있고 기록된 개수를 초과하는 위반은 lint 실패로 처리한다.
같은 파일·규칙에서 위반 하나를 없애고 다른 위반을 추가하면 개수 기준만으로는
구분하지 못하므로 변경 검토에서도 확인한다.

관련 동작을 검증하며 경고를 수정한 뒤 `pnpm exec eslint . --prune-suppressions`로
기록을 줄인다. 검사 통과만을 위해 기준을 늘리거나 `--suppress-all`을 사용하지 않는다.

서버 세션을 다시 조회해야 하는 진입·복구·인증 경로의 전체 페이지 이동과
blob 미리보기·외부 썸네일의 직접 이미지 사용은 `eslint.config.mjs`에 이유와
대상 파일을 명시했다. 그 밖의 파일에는 Next.js 기본 규칙을 적용한다.

ESLint는 Next.js 플러그인이 지원하는 9.x, TypeScript는 typescript-eslint가
지원하는 6.0.x를 사용한다. 도구를 올릴 때는 peer dependency 호환성을 확인한다.
