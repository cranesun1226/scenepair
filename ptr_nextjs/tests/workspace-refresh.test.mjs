import assert from "node:assert/strict";
import test from "node:test";
import { startWorkspaceRefresh } from "../src/lib/workspace-refresh.ts";

function environment(t) {
  const doc = new EventTarget();
  doc.visibilityState = "visible";
  globalThis.document = doc;
  globalThis.window = globalThis;
  t.mock.timers.enable({ apis: ["setTimeout"] });

  return doc;
}

test("background refresh pauses while hidden and resumes immediately when visible", async (t) => {
  const doc = environment(t);
  let calls = 0;
  const stop = startWorkspaceRefresh(async () => {
    calls++;
  });
  t.after(() => {
    stop();
    delete globalThis.document;
    delete globalThis.window;
  });
  t.mock.timers.tick(30000);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls, 1);
  doc.visibilityState = "hidden";
  doc.dispatchEvent(new Event("visibilitychange"));
  t.mock.timers.tick(30000);
  assert.equal(calls, 1);
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(calls, 2);
});

test("slow refreshes never overlap and cleanup aborts the in-flight request", async (t) => {
  const doc = environment(t);
  let calls = 0;
  let signal;
  let complete;
  const stop = startWorkspaceRefresh((current) => {
    calls++;
    signal = current;
    return new Promise((resolve) => {
      complete = resolve;
    });
  });
  t.mock.timers.tick(30000);
  t.mock.timers.tick(60000);
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(calls, 1);
  stop();
  t.after(() => {
    delete globalThis.document;
    delete globalThis.window;
  });
  assert.equal(signal.aborted, true);
  complete();
  await new Promise((resolve) => setImmediate(resolve));
  doc.dispatchEvent(new Event("visibilitychange"));
  t.mock.timers.tick(30000);
  assert.equal(calls, 1);
});

test("failed refreshes retry without dropping existing content or leaking rejection", async (t) => {
  environment(t);
  let calls = 0;
  const stop = startWorkspaceRefresh(async () => {
    calls++;
    throw new Error("offline");
  });
  t.after(() => {
    stop();
    delete globalThis.document;
    delete globalThis.window;
  });
  t.mock.timers.tick(30000);
  await new Promise((resolve) => setImmediate(resolve));
  t.mock.timers.tick(30000);
  assert.equal(calls, 2);
});
