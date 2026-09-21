import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { consumeNoticeParam, detailHistoryAction } from "../src/lib/url-notice.ts";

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

test("목록→상세 진입만 push하고 상세→상세·닫기는 replace다", () => {
  assert.equal(detailHistoryAction(null, "campaign:1", false), "push");
  assert.equal(detailHistoryAction("campaign:1", "company:2", true), "replace");
  assert.equal(detailHistoryAction("campaign:1", null, true), "replace");
  assert.equal(detailHistoryAction("campaign:1", "campaign:1", true), "none");
  assert.equal(detailHistoryAction(null, null, false), "none");
  // 첫 반영 방향을 모르면 히스토리를 늘리지 않는다.
  assert.equal(detailHistoryAction(null, "campaign:1", null), "replace");
});

test("양쪽 탐색 상세는 공용 상세 URL 훅을 쓴다", () => {
  for (const file of ["src/components/discover-feed.tsx", "src/components/creator-discovery.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /useDetailUrl\("/);
  }
  const hook = readFileSync(join(root, "src/components/use-url-tab.ts"), "utf8");
  assert.match(hook, /detailHistoryAction/);
  assert.match(hook, /history\.back\(\)/);
});

test("양쪽 콘솔의 메인 탭은 전환 시 선택을 정리한다", () => {
  for (const file of ["src/components/creator-app.tsx", "src/components/business-app.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /pruneSelections/);
    assert.match(source, /pushUrlOnce/);
  }
});

test("채널 탭은 선택 채널과 분석 기간을 URL에 둔다", () => {
  const source = readFileSync(join(root, "src/components/creator-app.tsx"), "utf8");
  assert.match(source, /get\("channel"\)/);
  assert.match(source, /get\("period"\)/);
  assert.match(source, /parseCreatorPeriod/);
  const preferences = readFileSync(join(root, "src/lib/creator-preferences.ts"), "utf8");
  assert.match(preferences, /CREATOR_PERIODS = \[28, 90, 365\]/);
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
