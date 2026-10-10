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
test("다른 원문 구간으로 이동하면 이전 분리 구간을 교체하고 생략된 기록을 연속으로 표시하지 않는다", () => {
  const first = mergeMessageWindow(rows(500, 550), rows(1, 41), null);
  const next = mergeMessageWindow(first.messages, rows(200, 240), first.gapAfter);
  assert.equal(next.messages[0].id, 200);
  assert.equal(next.gapAfter, 240);
  assert.equal(next.messages.length, 92);
});
test("이미 연속으로 로드한 원문 안의 이동은 새 빈 구간을 만들지 않는다", () => {
  const result = mergeMessageWindow(rows(1, 150), rows(1, 41), null);
  assert.equal(result.gapAfter, null);
  assert.equal(result.messages.length, 150);
});
test("아직 폴링되지 않은 더 최신의 분리된 원문은 이전 창을 교체한다", () => {
  const result = mergeMessageWindow(rows(1, 41), rows(200, 240), null);
  assert.equal(result.gapAfter, null);
  assert.equal(result.messages[0].id, 200);
});
