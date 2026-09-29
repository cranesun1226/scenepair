import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = file => readFileSync(join(root, file), "utf8");

test("카카오 시작 폼은 로그인 복귀 경로를 함께 보낸다", () => {
  const source = read("src/components/kakao-login.tsx");
  assert.match(source, /name="next"/);
  assert.match(source, /window\.location\.pathname \+ window\.location\.search/);
});

test("OAuth 시작 폼은 이중 제출을 막는다", () => {
  for (const file of ["src/components/kakao-login.tsx", "src/components/youtube-connect.tsx"]) {
    assert.match(read(file), /querySelector\("button\[type=submit\]"\)\?\.setAttribute\("disabled", ""\)/);
  }
});

test("설정은 로그아웃과 회원 탈퇴만 병기한다", () => {
  const shell = read("src/components/settings-groups.tsx");
  assert.doesNotMatch(shell, /모든 기기에서 로그아웃/);
  assert.match(shell, /회원 탈퇴/);
  for (const file of ["src/components/creator-app.tsx", "src/components/business-app.tsx"]) {
    const source = read(file);
    assert.doesNotMatch(source, /account\/logout-everywhere\//);
    assert.doesNotMatch(source, /onLogoutEverywhere/);
  }
});
