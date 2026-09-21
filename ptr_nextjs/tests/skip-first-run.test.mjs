import assert from "node:assert/strict";
import test from "node:test";
import { createSkipFirstRun } from "../src/lib/skip-first-run.ts";

test("첫 실행(마운트)은 건너뛰고 이후 실행부터 동작한다", () => {
  const shouldRun = createSkipFirstRun();
  assert.equal(shouldRun(), false);
  assert.equal(shouldRun(), true);
  assert.equal(shouldRun(), true);
});

test("인스턴스마다 독립적으로 첫 실행을 건너뛴다", () => {
  const first = createSkipFirstRun();
  const second = createSkipFirstRun();
  assert.equal(first(), false);
  assert.equal(second(), false);
  assert.equal(first(), true);
  assert.equal(second(), true);
});
