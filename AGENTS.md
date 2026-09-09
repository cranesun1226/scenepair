# porturun 작업 지침

## 언어

- 주석, docstring, 문서, PR 설명은 한국어를 기본으로 합니다.
- 식별자, API·DB 필드, 안정적인 상태값, 외부 고유명사는 영어를 유지할 수 있습니다.

## Git과 PR

사용자가 별도로 지시하지 않으면 다음 흐름을 따릅니다.

1. `main`을 `git pull --ff-only origin main`으로 최신화합니다.
2. `feat/`, `fix/`, `docs/` 등 작업 성격에 맞는 브랜치를 만듭니다.
3. 검증된 변경만 커밋하고 원격 브랜치에 푸시합니다.
4. `main` 대상 PR에 요약, 변경 사항, 검증, 참고 사항을 한국어로 적습니다.
5. 위 위험도에 맞는 검증을 통과한 뒤 병합합니다. 기본은 merge commit입니다.
6. 병합 후 로컬 feature 브랜치만 삭제합니다. 원격 브랜치는 명시 요청 없이 삭제하지 않습니다.

`main` 직접 push, force push, 우회 병합은 금지됩니다. GitHub Actions가 없으므로 로컬
검증 결과가 PR의 검증 근거입니다.

커밋 제목은 `[플래그] 한국어 현재형 요약` 형식이며 마침표를 붙이지 않습니다.
허용 플래그는 `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `build`, `ci`,
`perf`, `revert`입니다.

```text
[fix] 시장 동기화 실패 상태를 보존한다
```
