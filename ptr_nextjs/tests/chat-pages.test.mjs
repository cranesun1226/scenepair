import assert from "node:assert/strict";
import test from "node:test";
import { refreshedPageItems } from "../src/lib/chat-pages.ts";
test("서버 첫 페이지 재조회는 읽거나 종료된 뒷페이지 항목을 보존하지 않는다", () => {
  const old = Array.from({ length: 61 }, (_, id) => ({ id: String(id), unread: 1 }));
  const incoming = old.slice(0, 50);
  assert.deepEqual(refreshedPageItems(old, incoming, false), incoming);
  assert.equal(
    refreshedPageItems(old, incoming, false).some((x) => x.id === "60"),
    false,
  );
});
test("다음 페이지는 기존 목록에 중복 없이 추가하며 최신 행으로 대체한다", () => {
  assert.deepEqual(
    refreshedPageItems(
      [{ id: "1", unread: 1 }],
      [
        { id: "1", unread: 0 },
        { id: "2", unread: 2 },
      ],
      true,
    ),
    [
      { id: "1", unread: 0 },
      { id: "2", unread: 2 },
    ],
  );
});
