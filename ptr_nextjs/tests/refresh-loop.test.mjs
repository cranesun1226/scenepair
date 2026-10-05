import assert from "node:assert/strict";
import test from "node:test";
import { startVisibleRefresh, retryDelay } from "../src/lib/refresh-loop.ts";

test("중복 변경은 진행 중인 갱신 뒤 한 번 더 조회하고 숨김 상태는 중단한다", async (t) => {
  const document = new EventTarget();
  document.visibilityState = "visible";
  globalThis.document = document;
  let calls = 0,
    finish,
    signal;
  const loop = startVisibleRefresh(
    (current) => {
      calls++;
      signal = current;
      return new Promise((resolve) => {
        finish = resolve;
      });
    },
    { interval: 5000 },
  );
  t.after(() => {
    loop.stop();
    delete globalThis.document;
  });
  void loop.request();
  void loop.request();
  assert.equal(calls, 1);
  finish();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls, 2);
  document.visibilityState = "hidden";
  document.dispatchEvent(new Event("visibilitychange"));
  assert.equal(signal.aborted, true);
  finish();
  await new Promise((resolve) => setImmediate(resolve));
  void loop.request();
  assert.equal(calls, 2);
  document.visibilityState = "visible";
  document.dispatchEvent(new Event("visibilitychange"));
  assert.equal(calls, 3);
  loop.stop();
  finish();
});

test("오류 간격은 최대 30초로 늘리되 서버 Retry-After를 우선한다", () => {
  assert.equal(retryDelay(new Error("offline"), 1, 5000), 10000);
  assert.equal(retryDelay(new Error("offline"), 7, 5000), 30000);
  assert.equal(retryDelay({ retryAfterMs: 60000 }, 7, 5000), 60000);
});

test("SSE 연결 상태가 바뀌면 다음 보조 조회 간격을 다시 계산한다", async (t) => {
  const document = new EventTarget();
  document.visibilityState = "visible";
  globalThis.document = document;
  const originalTimeout = globalThis.setTimeout;
  const originalClear = globalThis.clearTimeout;
  const delays = [];
  globalThis.setTimeout = (_callback, delay) => {
    delays.push(delay);
    return 1;
  };
  globalThis.clearTimeout = () => {};
  let connected = false;
  const loop = startVisibleRefresh(async () => {}, {
    interval: () => (connected ? 60000 : 15000),
    initial: false,
  });
  t.after(() => {
    loop.stop();
    globalThis.setTimeout = originalTimeout;
    globalThis.clearTimeout = originalClear;
    delete globalThis.document;
  });
  assert.equal(delays.at(-1), 15000);
  connected = true;
  await loop.request();
  assert.equal(delays.at(-1), 60000);
  connected = false;
  await loop.request();
  assert.equal(delays.at(-1), 15000);
});
