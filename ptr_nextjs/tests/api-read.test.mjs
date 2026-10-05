import assert from "node:assert/strict";
import test from "node:test";
import { createApiReader, retryAfter } from "../src/lib/api-read.ts";

test("동시 GET은 한 번 실행하고 취소는 소비자별로 적용한다", async () => {
  let calls = 0,
    finish,
    upstream;
  const reader = createApiReader((_url, options) => {
    calls++;
    upstream = options.signal;
    return new Promise((resolve) => {
      finish = resolve;
    });
  });
  const abort = new AbortController();
  const first = reader.read("/api/workspace/", abort.signal);
  const second = reader.read("/api/workspace/");
  abort.abort();
  await assert.rejects(first, { name: "AbortError" });
  assert.equal(upstream.aborted, false);
  finish(new Response('{"count":2}'));
  assert.deepEqual((await second).payload, { count: 2 });
  assert.equal(calls, 1);
  const third = reader.read("/api/workspace/");
  finish(new Response('{"count":3}'));
  assert.equal((await third).payload.count, 3);
  assert.equal(calls, 2, "완료한 응답은 캐시하지 않는다");
});

test("모든 소비자 취소와 세션 폐기는 진행 중인 요청을 중단한다", async () => {
  const signals = [];
  const reader = createApiReader((_url, options) => {
    signals.push(options.signal);
    return new Promise((_resolve, reject) =>
      options.signal.addEventListener("abort", () =>
        reject(new DOMException("Aborted", "AbortError")),
      ),
    );
  });
  const abort = new AbortController();
  const first = reader.read("/api/first/", abort.signal);
  abort.abort();
  await assert.rejects(first, { name: "AbortError" });
  assert.equal(signals[0].aborted, true);
  const second = reader.read("/api/second/");
  reader.clear();
  await assert.rejects(second, { name: "AbortError" });
  assert.equal(signals[1].aborted, true);
});

test("Retry-After의 초·날짜·잘못된 값을 처리한다", () => {
  assert.equal(retryAfter(new Response("", { headers: { "Retry-After": "40" } })), 40000);
  assert.equal(retryAfter(new Response("", { headers: { "Retry-After": "invalid" } })), undefined);
  const value = retryAfter(
    new Response("", { headers: { "Retry-After": new Date(Date.now() + 60000).toUTCString() } }),
  );
  assert.ok(value > 58000 && value <= 60000);
});
