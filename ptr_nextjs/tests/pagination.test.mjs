import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

test("양쪽 탐색의 페이지 이동은 목록 상단으로 스크롤하고 건수에 포커스한다", () => {
  for (const file of [
    "src/components/company-list.tsx",
    "src/components/creator-channel-list.tsx",
  ]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /function goPage\(page: number\)/);
    assert.match(source, /sectionRef\.current\?\.scrollIntoView\(\{ block: "start" \}\)/);
    assert.match(source, /countRef\.current\?\.focus\(\{ preventScroll: true \}\)/);
    assert.match(source, /ref=\{countRef\} tabIndex=\{-1\}/);
  }
});

test("현재 검색 조건의 목록을 유지하며 새 결과 대기 상태를 알린다", () => {
  for (const file of [
    "src/components/company-list.tsx",
    "src/components/creator-channel-list.tsx",
  ]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(
      source,
      /aria-busy=\{!error && \(loading(?: \|\| waiting)? \|\| !currentResults\)\}/,
    );
    assert.match(source, /role="status"/);
    assert.match(source, /불러오는 중/);
  }
  const css = readFileSync(join(root, "src/app/discovery.css"), "utf8");
  assert.doesNotMatch(css, /\[aria-busy="true"\] \{ opacity:/);
});

test("채팅 목록은 섹션별로 끊어 보여주고 제한 밖 선택은 펼친다", () => {
  const source = readFileSync(join(root, "src/components/collaboration-workspace.tsx"), "utf8");
  assert.match(source, /SECTION_PAGE_SIZE = 20/);
  assert.match(source, /items\.slice\(0, limit\)/);
  assert.match(source, /hasMore/);
  assert.match(source, /workspace\.load\("sidebar", section as WorkspaceGroup, true\)/);
  assert.match(source, /index \+ 1/);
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
