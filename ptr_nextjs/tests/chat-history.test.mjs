import assert from "node:assert/strict";
import test from "node:test";
import { mergeMessageWindow } from "../src/lib/chat-history.ts";
const rows = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => ({ id: a + i }));
test("오래된 원문으로 이동할 때 최신 기록까지 생긴 빈 구간을 명시하고 연속 조회 후 제거한다", () => {
  const first = mergeMessageWindow(rows(100, 150), rows(1, 21), null);
  assert.equal(first.gapAfter, 21);
  const second = mergeMessageWindow(first.messages, rows(1, 41), first.gapAfter);
  assert.equal(second.gapAfter, 41);
  const last = mergeMessageWindow(second.messages, rows(22, 120), second.gapAfter);
  assert.equal(last.gapAfter, null);
  assert.equal(last.messages.length, 150);
});
