import assert from "node:assert/strict";
import test from "node:test";
import { createDiscoveryPrefetcher } from "../src/lib/discovery-prefetch.ts";

const settled = () => new Promise((resolve) => setImmediate(resolve));

test("여러 주제에 초점을 옮겨도 미리 조회는 하나만 실행하며 대기 작업을 쌓지 않는다", async () => {
  const prefetcher = createDiscoveryPrefetcher();
  let calls = 0,
    finish;
  const load = () => {
    calls++;
    return new Promise((resolve) => {
      finish = resolve;
    });
  };
  assert.equal(prefetcher.start("beauty", load), true);
  assert.equal(prefetcher.start("food", load), false);
  assert.equal(prefetcher.start("travel", load), false);
  await settled();
  assert.equal(calls, 1);
  finish();
  await settled();
  assert.equal(calls, 1, "지나친 주제들은 나중에도 요청하지 않는다");
  assert.equal(prefetcher.start("travel", load), true);
  await settled();
  assert.equal(calls, 2);
  finish();
});

test("선택한 주제의 미리 조회는 유지하고 다른 주제나 세션의 선택은 이전 미리 조회를 취소한다", async () => {
  const prefetcher = createDiscoveryPrefetcher();
  let original, replacement;
  prefetcher.start("session-a:beauty", (signal) => {
    original = signal;
    return new Promise(() => {});
  });
  await settled();
  prefetcher.cancelExcept("session-a:beauty");
  assert.equal(original.aborted, false);
  prefetcher.cancelExcept("session-b:food");
  assert.equal(original.aborted, true);
  assert.equal(
    prefetcher.start("session-b:food", async (signal) => {
      replacement = signal;
    }),
    true,
  );
  await settled();
  assert.equal(replacement.aborted, false);
});

test("미리 조회 실패는 다음 주제를 막지 않는다", async () => {
  const prefetcher = createDiscoveryPrefetcher();
  prefetcher.start("beauty", async () => {
    throw new Error("offline");
  });
  await settled();
  assert.equal(
    prefetcher.start("food", async () => {}),
    true,
  );
});
