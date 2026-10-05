import assert from "node:assert/strict";
import test from "node:test";
import { createAnalyticsQueue } from "../src/lib/analytics-queue.ts";

test("SDK 지연 중 이벤트·identify·reset 순서를 유지한다", () => {
  const queue = createAnalyticsQueue();
  const log = [];
  for (const operation of ["initial", "identify", "event", "reset", "event"])
    queue.run(
      (client) => client.push(operation),
      operation === "identify" || operation === "reset",
    );
  assert.deepEqual(log, []);
  queue.ready(log);
  assert.deepEqual(log, ["initial", "identify", "event", "reset", "event"]);
  queue.run((client) => client.push("later"));
  assert.equal(log.at(-1), "later");
});

test("이벤트가 밀려도 로그아웃 reset을 버리지 않는다", () => {
  const queue = createAnalyticsQueue();
  const log = [];
  queue.run((client) => client.push("identify"));
  for (let i = 0; i < 150; i++) queue.run((client) => client.push("event"), false);
  queue.run((client) => client.push("reset"));
  queue.ready(log);
  assert.equal(log[0], "identify");
  assert.equal(log.at(-1), "reset");
  assert.equal(log.length, 100);
});
