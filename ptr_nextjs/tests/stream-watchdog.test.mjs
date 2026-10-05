import assert from "node:assert/strict";
import test from "node:test";
import { startStreamWatchdog } from "../src/lib/stream-watchdog.ts";

test("heartbeat는 연결 만료를 연장하고 조용한 중단은 15초 후 한 번 복구한다", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let recoveries = 0;
  const watcher = startStreamWatchdog(() => recoveries++);
  watcher.touch();
  t.mock.timers.tick(8000);
  watcher.touch();
  t.mock.timers.tick(14999);
  assert.equal(recoveries, 0);
  t.mock.timers.tick(1);
  assert.equal(recoveries, 1);
  t.mock.timers.tick(60000);
  assert.equal(recoveries, 1);
  watcher.stop();
});

test("숨김·재접속 시 타이머를 지우고 종료 후에는 다시 실행하지 않는다", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let recoveries = 0;
  const watcher = startStreamWatchdog(() => recoveries++);
  watcher.touch();
  watcher.clear();
  t.mock.timers.tick(20000);
  assert.equal(recoveries, 0);
  watcher.touch();
  watcher.stop();
  watcher.touch();
  t.mock.timers.tick(20000);
  assert.equal(recoveries, 0);
});
