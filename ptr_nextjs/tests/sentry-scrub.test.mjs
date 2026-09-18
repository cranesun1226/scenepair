import assert from "node:assert/strict";
import test from "node:test";
import {
  scrubSentryEvent,
  stripQuery,
  redactSensitiveParams,
  resolveTracesSampleRate,
} from "../src/lib/sentry.ts";

test("URL 쿼리와 민감 헤더·쿠키를 지운다", () => {
  assert.equal(
    stripQuery("https://app.example.com/connect/?code=secret&next=/"),
    "https://app.example.com/connect/?[REDACTED]",
  );
  const event = scrubSentryEvent({
    request: {
      url: "https://app.example.com/connect/?code=secret",
      query_string: "code=secret",
      headers: { Cookie: "session=abc", Accept: "application/json" },
      cookies: { session: "abc" },
    },
  });
  assert.equal(event.request.url, "https://app.example.com/connect/?[REDACTED]");
  assert.equal(event.request.query_string, "[REDACTED]");
  assert.equal(event.request.headers.Cookie, "[REDACTED]");
  assert.equal(event.request.headers.Accept, "application/json");
  assert.deepEqual(event.request.cookies, { session: "[REDACTED]" });
});

test("예외 메시지의 민감 파라미터 값만 지운다", () => {
  assert.equal(
    redactSensitiveParams("OAuth failed: /connect/?code=secret&state=abc"),
    "OAuth failed: /connect/?code=[REDACTED]&state=[REDACTED]",
  );
  const event = scrubSentryEvent({
    exception: { values: [{ value: "GET /x/?token=t" }] },
    breadcrumbs: [{ message: "GET /connect/?code=secret" }],
    user: { id: "7", ip_address: "203.0.113.9" },
  });
  assert.equal(event.exception.values[0].value, "GET /x/?token=[REDACTED]");
  assert.equal(event.breadcrumbs[0].message, "GET /connect/?code=[REDACTED]");
  assert.deepEqual(event.user, { id: "7" });
});

test("샘플율은 환경변수·범위·기본값을 순서대로 적용한다", () => {
  const nodeEnv = process.env.NODE_ENV;
  delete process.env.NODE_ENV;
  try {
    assert.equal(resolveTracesSampleRate("0.5"), 0.5);
    assert.equal(resolveTracesSampleRate("9"), 0.1);
    assert.equal(resolveTracesSampleRate("bogus"), 0.1);
    assert.equal(resolveTracesSampleRate(undefined), 0.1);
    process.env.NODE_ENV = "development";
    assert.equal(resolveTracesSampleRate(undefined), 1.0);
  } finally {
    if (nodeEnv === undefined) delete process.env.NODE_ENV;
    else process.env.NODE_ENV = nodeEnv;
  }
});
