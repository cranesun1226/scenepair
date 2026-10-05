import assert from "node:assert/strict";
import test from "node:test";
import {
  needsSignupCompletion,
  signupReturnTarget,
  signupCompletionUrl,
} from "../src/lib/signup-routing.ts";
import { redirectHomeIfLoginRequired } from "../src/lib/creator-api.ts";

test("로그인한 미완료·구버전 회원만 가입 확인으로 보낸다", () => {
  assert.equal(needsSignupCompletion({ user: null }), false);
  assert.equal(needsSignupCompletion(undefined), false);
  assert.equal(needsSignupCompletion({ user: {}, legal_state: { required: [] } }), false);
  for (const legal_state of [
    undefined,
    null,
    {},
    { required: ["terms"] },
    { required: ["age", "terms"] },
  ])
    assert.equal(needsSignupCompletion({ user: {}, legal_state }), true);
});
test("복귀는 같은 콘솔·채널연결·결제결과로 제한하고 가입·인증루프를 거부한다", () => {
  assert.equal(
    signupReturnTarget("/?tab=workspace&thread=synthetic&notice=old"),
    "/?tab=workspace&thread=synthetic",
  );
  assert.equal(signupReturnTarget("/connect?tab=channel"), "/connect?tab=channel");
  assert.equal(signupReturnTarget(["/", "//evil.test"]), "/");
  for (const input of [
    "//evil.test",
    "https://evil.test",
    "/\\evil.test",
    "/%5cevil",
    "/%0aevil",
    "/signup/complete?next=/signup/complete",
    "/reset-password?token=private",
    "/api/business/workspace/",
  ])
    assert.equal(signupReturnTarget(input), "/");
  assert.equal(
    new URL(signupCompletionUrl("/?tab=creators"), "https://local.test").searchParams.get("next"),
    "/?tab=creators",
  );
});
test("SIGNUP_REQUIRED API 응답은 현재 콘솔의 보호 상태를 초기화하고 새 탐색을 덮어쓰지 않는다", () => {
  const replacements = [],
    resets = [];
  globalThis.window = {
    dispatchEvent: (event) => resets.push(event.detail),
    location: {
      pathname: "/",
      search: "?tab=workspace&notice=old",
      replace: (value) => replacements.push(value),
    },
  };
  try {
    redirectHomeIfLoginRequired("SIGNUP_REQUIRED");
    assert.deepEqual(replacements, []);
    assert.deepEqual(resets, ["SIGNUP_REQUIRED"]);
  } finally {
    delete globalThis.window;
  }
});
