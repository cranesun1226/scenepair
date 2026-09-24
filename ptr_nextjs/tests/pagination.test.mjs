import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

test("양쪽 탐색의 페이지 이동은 목록 상단으로 스크롤하고 건수에 포커스한다", () => {
  for (const file of ["src/components/company-list.tsx", "src/components/creator-channel-list.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /function goPage\(next: number\)/);
    assert.match(source, /sectionRef\.current\?\.scrollIntoView\(\{ block: "start" \}\)/);
    assert.match(source, /countRef\.current\?\.focus\(\{ preventScroll: true \}\)/);
    assert.match(source, /ref=\{countRef\} tabIndex=\{-1\}/);
  }
});

test("목록 갱신 중에는 기존 목록을 흐리게 유지하고 busy를 알린다", () => {
  for (const [file, empty] of [["src/components/company-list.tsx", "!visible.length && loading"], ["src/components/creator-channel-list.tsx", "!visible.length && loading"]]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, new RegExp(empty.replace(/[!&.]/g, "\\$&")));
    assert.match(source, /is-updating/);
    assert.match(source, /aria-busy=\{loading \|\| undefined\}/);
    assert.match(source, /목록을 갱신하고 있습니다/);
  }
});

test("채팅 목록은 섹션별로 끊어 보여주고 제한 밖 선택은 펼친다", () => {
  const source = readFileSync(join(root, "src/components/collaboration-workspace.tsx"), "utf8");
  assert.match(source, /SECTION_PAGE_SIZE = 30/);
  assert.match(source, /items\.slice\(0, limit\)/);
  assert.match(source, /더 보기 \(\{\w+\.\w+\}\/\{\w+\.\w+\}\)/);
  assert.match(source, /index \+ 1/);
});

test("내 의뢰는 종료건을 접어 두고 지원자는 끊어 보여준다", () => {
  const source = readFileSync(join(root, "src/components/business-requests.tsx"), "utf8");
  assert.match(source, /DONE_CAMPAIGN_STATUSES/);
  assert.match(source, /종료된 의뢰 \{done\.length\}건/);
  assert.match(source, /APPLICANT_PAGE_SIZE = 20/);
  assert.match(source, /related\.slice\(0, visible\)/);
});

test("콘솔은 알림 종 없이 채팅으로 안내를 확인한다", () => {
  const shared = readFileSync(join(root, "src/components/matching-shared.tsx"), "utf8");
  assert.doesNotMatch(shared, /NotificationBell/);
  assert.doesNotMatch(shared, /NotificationList/);
  const shell = readFileSync(join(root, "src/components/app-shell.tsx"), "utf8");
  assert.doesNotMatch(shell, /NotificationBell/);
  assert.doesNotMatch(shell, /bellOpen/);
  for (const file of ["src/components/creator-app.tsx", "src/components/business-app.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.doesNotMatch(source, /\/notifications\//);
    assert.doesNotMatch(source, /unreadCount/);
    assert.doesNotMatch(source, /bellOpen/);
  }
});
