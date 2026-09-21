import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

test("양쪽 탐색의 페이지 이동은 목록 상단으로 스크롤하고 건수에 포커스한다", () => {
  for (const file of ["src/components/discover-feed.tsx", "src/components/creator-discovery.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /function goPage\(next: number\)/);
    assert.match(source, /sectionRef\.current\?\.scrollIntoView\(\{ block: "start" \}\)/);
    assert.match(source, /countRef\.current\?\.focus\(\{ preventScroll: true \}\)/);
    assert.match(source, /ref=\{countRef\} tabIndex=\{-1\}/);
  }
});

test("목록 갱신 중에는 기존 목록을 흐리게 유지하고 busy를 알린다", () => {
  for (const [file, empty] of [["src/components/discover-feed.tsx", "!items.length && loading"], ["src/components/creator-discovery.tsx", "!creators.length && loading"]]) {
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

test("알림 종은 커서로 이전 알림을 더 불러오고 서버 집계 배지를 쓴다", () => {
  const shared = readFileSync(join(root, "src/components/matching-shared.tsx"), "utf8");
  assert.match(shared, /이전 알림 더 보기/);
  assert.match(shared, /hasMore && onLoadMore/);
  for (const file of ["src/components/creator-app.tsx", "src/components/business-app.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /notifications\/\?before=/);
    assert.match(source, /unread: unreadCount/);
  }
});
