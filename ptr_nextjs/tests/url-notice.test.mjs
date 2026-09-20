import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { consumeNoticeParam } from "../src/lib/url-notice.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

test("읽은 notice만 주소에서 지우고 나머지는 유지한다", () => {
  const url = new URL("https://console.example.com/?notice=KAKAO_CANCELLED&tab=workspace");
  assert.equal(consumeNoticeParam(url), true);
  assert.equal(url.search, "?tab=workspace");
  assert.equal(consumeNoticeParam(url), false);
  assert.equal(url.search, "?tab=workspace");
});

test("콘솔 화면은 저장하지 않는 캐시 지시자를 둔다", () => {
  const source = readFileSync(join(root, "next.config.ts"), "utf8");
  for (const page of ['source: "/"', 'source: "/connect"']) {
    assert.ok(source.includes(page), `${page} 헤더 규칙이 없습니다`);
  }
  assert.match(source, /Cache-Control.*private, no-store/);
});

test("뒤로가기 복원과 notice 소비를 공용 훅으로 연결한다", () => {
  const shell = readFileSync(join(root, "src/components/app-shell.tsx"), "utf8");
  assert.match(shell, /useBfcacheReload/);
  assert.match(shell, /pageshow/);
  assert.match(shell, /event\.persisted/);
  assert.match(shell, /useConsumeNotice/);
  assert.match(shell, /replaceState/);
  for (const file of ["src/components/creator-app.tsx", "src/components/business-app.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /useBfcacheReload\(\);/);
    assert.match(source, /useConsumeNotice\(notice\);/);
  }
});
