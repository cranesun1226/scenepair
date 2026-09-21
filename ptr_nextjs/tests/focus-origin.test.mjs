import assert from "node:assert/strict";
import test from "node:test";
import { isKeyboardActivation } from "../src/lib/focus-origin.ts";

test("키보드 Enter·Space 활성화(detail 0)일 때만 자동 포커스를 옮긴다", () => {
  assert.equal(isKeyboardActivation(0), true);
  assert.equal(isKeyboardActivation(1), false);
  assert.equal(isKeyboardActivation(2), false);
});
