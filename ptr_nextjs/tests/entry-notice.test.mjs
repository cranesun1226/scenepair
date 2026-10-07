import assert from "node:assert/strict";
import test from "node:test";
import { entryNotice } from "../src/lib/entry-notice.ts";

test("login failure directs cancellation, outage and role mismatch to different actions", () => {
  assert.match(entryNotice("KAKAO_CANCELLED"), /취소/);
  assert.match(entryNotice("KAKAO_UNAVAILABLE"), /잠시 후/);
  assert.match(entryNotice("ENTRY_ROLE_MISMATCH", "creator"), /광고주.*이메일/);
  assert.match(entryNotice("ENTRY_ROLE_MISMATCH", "business"), /인플루언서.*카카오/);
  assert.equal(entryNotice(), "");
});
test("unknown notice never displays raw input or object prototype values", () => {
  for (const code of ["private-query-secret", "__proto__", "constructor", "toString"]) {
    assert.equal(typeof entryNotice(code), "string");
    assert.match(entryNotice(code), /고객지원/);
    assert.ok(!entryNotice(code).includes(code));
  }
});
