import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  ApiError,
  api,
  isLoginRequired,
  message,
  redirectHomeIfLoginRequired,
  responseErrorCode,
} from "../src/lib/creator-api.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const realFetch = globalThis.fetch;

function stubFetch(response) {
  globalThis.fetch = async () => response;
}

test.afterEach(() => {
  globalThis.fetch = realFetch;
  // @ts-ignore 테스트 격리용 전역 정리
  delete globalThis.window;
});

async function catchApiError() {
  try {
    await api("channels/");
  } catch (error) {
    assert.ok(error instanceof ApiError);
    return error;
  }
  assert.fail("api()가 에러를 던지지 않았습니다");
}

test("서버 에러 코드는 ApiError.code로 보존된다", async () => {
  stubFetch({ ok: false, json: async () => ({ error: "VERIFICATION_REQUIRED" }) });
  const error = await catchApiError();
  assert.equal(error.code, "VERIFICATION_REQUIRED");
  assert.equal(isLoginRequired(error), false);
});

test("401 LOGIN_REQUIRED는 코드로 식별된다", async () => {
  stubFetch({ ok: false, json: async () => ({ error: "LOGIN_REQUIRED" }) });
  const error = await catchApiError();
  assert.equal(error.code, "LOGIN_REQUIRED");
  assert.equal(isLoginRequired(error), true);
});

test("HTML 에러 응답은 SyntaxError 대신 REQUEST_FAILED로 변환된다", async () => {
  stubFetch({
    ok: false,
    json: async () => { throw new SyntaxError("Unexpected token"); },
  });
  const error = await catchApiError();
  assert.equal(error.code, "REQUEST_FAILED");
  assert.ok(!(error instanceof SyntaxError));
});

test("손상된 응답 본문의 에러 코드는 REQUEST_FAILED로 처리된다", () => {
  assert.equal(responseErrorCode({ error: "LOGIN_REQUIRED" }), "LOGIN_REQUIRED");
  assert.equal(responseErrorCode(null), "REQUEST_FAILED");
  assert.equal(responseErrorCode({}), "REQUEST_FAILED");
  assert.equal(responseErrorCode({ error: "" }), "REQUEST_FAILED");
  assert.equal(responseErrorCode({ error: 401 }), "REQUEST_FAILED");
});

test("카카오 콜백의 모든 사용자 복귀 상태를 구체적인 문구로 안내한다", () => {
  const fallback = message("UNKNOWN_NOTICE");
  for (const code of [
    "KAKAO_NOT_CONFIGURED",
    "KAKAO_SIGNUP_NOT_CONFIGURED",
    "KAKAO_TERMS_REQUIRED",
    "KAKAO_CANCELLED",
    "KAKAO_UNAVAILABLE",
    "INVALID_KAKAO_IDENTITY",
    "INVALID_OAUTH_RESPONSE",
    "INVALID_OAUTH_STATE",
    "KAKAO_ACCOUNT_MISMATCH",
    "CONNECTION_CONFLICT",
    "LOGIN_DISABLED",
  ]) {
    assert.notEqual(message(code), fallback, `${code} 안내가 일반 오류 문구로 폴백했습니다`);
  }
});

test("로그인 필요 리다이렉트는 브라우저에서만 홈으로 보낸다", () => {
  assert.doesNotThrow(() => redirectHomeIfLoginRequired("LOGIN_REQUIRED"));
  const assigned = [];
  // @ts-ignore 브라우저 location 모방
  globalThis.window = { location: { assign: url => assigned.push(url) } };
  redirectHomeIfLoginRequired("LOGIN_REQUIRED");
  redirectHomeIfLoginRequired("VERIFICATION_REQUIRED");
  assert.deepEqual(assigned, ["/"]);
});

test("matchingApi는 공용 세션 만료 처리에 위임한다", () => {
  const source = readFileSync(join(root, "src/lib/matching-api.ts"), "utf8");
  assert.match(source, /redirectHomeIfLoginRequired\(code\)/);
  assert.match(source, /new ApiError\(code/);
});

test("양쪽 앱은 세션 만료 에러를 홈 이동으로 처리한다", () => {
  for (const file of ["src/components/creator-app.tsx", "src/components/business-app.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /isLoginRequired\(e(?:rr)?\)/);
  }
});


test("열린 콘솔의 미동의 응답은 보호 상태를 초기화하고 진행 중인 문서 탐색을 덮어쓰지 않는다", () => {
  const resets = [], redirects = [];
  globalThis.window = {
    dispatchEvent: event => resets.push(event.detail),
    location: { pathname: "/", search: "?tab=market&q=QA", replace: url => redirects.push(url) },
  };
  redirectHomeIfLoginRequired("SIGNUP_REQUIRED");
  assert.deepEqual(resets, ["SIGNUP_REQUIRED"]);
  assert.deepEqual(redirects, []);
  for (const file of ["creator-app.tsx", "business-app.tsx"]) {
    const source = readFileSync(join(root, "src/components", file), "utf8");
    assert.match(source, /"SIGNUP_REQUIRED", "SESSION_CHANGED"/);
    assert.match(source, /needsSignupCompletion\(session\).*SignupCompletion/);
  }
});
