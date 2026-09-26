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

test("이전 탐색 상세 URL은 해당 캠페인·광고주·채널 목록으로 해석한다", () => {
  const company = readFileSync(join(root, "src/components/company-list.tsx"), "utf8");
  const creator = readFileSync(join(root, "src/components/creator-channel-list.tsx"), "utf8");
  assert.match(company, /legacy\.startsWith\("campaign:"\)/);
  assert.match(company, /legacy\.startsWith\("company:"\)/);
  assert.match(creator, /params\.set\("channel_id"/);
  for (const source of [company, creator]) assert.doesNotMatch(source, /useDetailUrl\(/);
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
