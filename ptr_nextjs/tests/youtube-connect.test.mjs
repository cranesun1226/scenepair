import assert from "node:assert/strict";
import test from "node:test";
import { startYouTubeConnection } from "../src/lib/youtube-connect.ts";

const realFetch = globalThis.fetch;
test.afterEach(() => {
  globalThis.fetch = realFetch;
});

test("YouTube 시작은 CSRF와 세션을 유지하고 fetch로 Google 리다이렉트를 따라가지 않는다", async () => {
  const data = new FormData();
  data.set("consent", "yes");
  globalThis.fetch = async (path, options) => {
    assert.equal(path, "/api/auth/youtube/start/");
    assert.equal(options.credentials, "same-origin");
    assert.equal(options.redirect, "error");
    assert.equal(options.headers.Accept, "application/json");
    assert.equal(options.headers["X-CSRFToken"], "synthetic-csrf");
    assert.equal(options.body, data);
    return Response.json({
      authorization_url: "https://accounts.google.com/o/oauth2/v2/auth?state=synthetic",
    });
  };
  assert.equal(
    await startYouTubeConnection(data, "synthetic-csrf"),
    "https://accounts.google.com/o/oauth2/v2/auth?state=synthetic",
  );
});

test("필수 약관 오류를 재시도 가능한 구체적인 안내로 반환한다", async () => {
  globalThis.fetch = async () =>
    Response.json(
      {
        error: "VALIDATION_ERROR",
        detail: "최신 이용약관 수락과 만 14세 이상 확인을 완료해 주세요.",
      },
      { status: 400 },
    );
  await assert.rejects(startYouTubeConnection(new FormData(), "synthetic"), /최신 이용약관/);
});

test("임의 리다이렉트와 손상된 성공 응답은 거부한다", async () => {
  for (const value of [
    "https://attacker.test/",
    "https://accounts.google.com.attacker.test/o/oauth2/v2/auth",
    "https://accounts.google.com/other",
    "https://user:pass@accounts.google.com/o/oauth2/v2/auth",
    null,
  ]) {
    globalThis.fetch = async () => Response.json({ authorization_url: value });
    await assert.rejects(
      startYouTubeConnection(new FormData(), "synthetic"),
      /요청을 처리하지 못했습니다/,
    );
  }
});
