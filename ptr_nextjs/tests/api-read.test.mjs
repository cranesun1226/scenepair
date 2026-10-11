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

test("명시한 세션의 발견 결과만 재사용하고 다른 계정과 공유하지 않는다", async () => {
  let calls = 0;
  const reader = createApiReader(async () => new Response(JSON.stringify({ call: ++calls })));
  const scopeA = { scope: "session-a", maxAge: 60_000 };
  const scopeB = { scope: "session-b", maxAge: 60_000 };
  const url = "/api/matching/videos/?q=cream";
  assert.equal((await reader.read(url, undefined, scopeA)).payload.call, 1);
  assert.equal(reader.peek(url, scopeA).payload.call, 1, "다음 렌더 전에 결과를 읽는다");
  assert.equal((await reader.read(url, undefined, scopeA)).payload.call, 1);
  assert.equal(reader.peek(url, scopeB), undefined);
  assert.equal((await reader.read(url, undefined, scopeB)).payload.call, 2);
  assert.equal((await reader.read(url, undefined, { ...scopeA, force: true })).payload.call, 3);
  reader.clear();
  assert.equal(reader.peek(url, scopeA), undefined);
  assert.equal(reader.peek(url, scopeB), undefined);
});

test("발견 캐시는 만료·용량 제한을 지키며 실패 응답을 보관하지 않는다", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1000 });
  let calls = 0;
  const reader = createApiReader(
    async (url) =>
      new Response(JSON.stringify({ call: ++calls }), { status: url === "/denied" ? 403 : 200 }),
  );
  const options = { scope: "session-a", maxAge: 1000 };
  await reader.read("/first", undefined, options);
  t.mock.timers.tick(1000);
  assert.equal(reader.peek("/first", options), undefined);
  assert.equal((await reader.read("/first", undefined, options)).payload.call, 2);
  await reader.read("/denied", undefined, options);
  assert.equal(reader.peek("/denied", options), undefined);
  for (let index = 0; index < 48; index++) await reader.read(`/page-${index}`, undefined, options);
  assert.equal(reader.peek("/first", options), undefined, "오래된 결과는 용량 초과 시 제거한다");
  assert.ok(reader.peek("/page-47", options));
});

test("변경 또는 세션 초기화 전의 늦은 응답은 발견 캐시를 되살리지 않는다", async () => {
  const finish = [];
  const reader = createApiReader(() => new Promise((resolve) => finish.push(resolve)));
  const options = { scope: "session-a", maxAge: 60_000 };
  const beforeMutation = reader.read("/catalog", undefined, options);
  reader.invalidate();
  const afterMutation = reader.read("/catalog", undefined, options);
  assert.equal(finish.length, 2, "변경 전 진행 중 요청과 새 요청도 분리한다");
  finish[1](new Response('{"value":"fresh"}'));
  await afterMutation;
  finish[0](new Response('{"value":"stale"}'));
  await beforeMutation;
  assert.equal(reader.peek("/catalog", options).payload.value, "fresh");
  const beforeLogout = reader.read("/other", undefined, options);
  reader.clear();
  finish[2](new Response('{"value":"old-account"}'));
  await beforeLogout;
  assert.equal(reader.peek("/other", options), undefined);
  assert.equal(reader.peek("/catalog", options), undefined);
});

test("서로 다른 세션의 같은 발견 URL은 진행 중 요청도 공유하지 않는다", async () => {
  const finish = [];
  const reader = createApiReader(() => new Promise((resolve) => finish.push(resolve)));
  const a = reader.read("/catalog", undefined, { scope: "a", maxAge: 60_000 });
  const b = reader.read("/catalog", undefined, { scope: "b", maxAge: 60_000 });
  assert.equal(finish.length, 2);
  finish[0](new Response('{"account":"a"}'));
  finish[1](new Response('{"account":"b"}'));
  assert.equal((await a).payload.account, "a");
  assert.equal((await b).payload.account, "b");
});

test("변경 알림은 현재 소비자를 갱신하고 로그아웃에서는 추가 요청을 시작하지 않는다", () => {
  const reader = createApiReader(async () => new Response("{}"));
  let refreshes = 0;
  const unsubscribe = reader.subscribe(() => {
    refreshes++;
  });
  reader.invalidate();
  assert.equal(refreshes, 1);
  reader.clear();
  assert.equal(refreshes, 1);
  unsubscribe();
  reader.invalidate();
  assert.equal(refreshes, 1);
});
