import assert from "node:assert/strict";
import test from "node:test";
import { needsBusinessVerification } from "../src/lib/session-transfer.ts";

function session(user, business) {
  return { user, business };
}

test("승인 전 광고주 세션은 상담 대기 퍼널 대상이다", () => {
  assert.equal(needsBusinessVerification(session(null, null)), false);
  assert.equal(needsBusinessVerification(session({ name: "담당자" }, { verified: false })), true);
  assert.equal(needsBusinessVerification(session({ name: "담당자" }, { verified: true })), false);
});
