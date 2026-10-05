import assert from "node:assert/strict";
import test from "node:test";
import {
  scrubSentryEvent,
  stripQuery,
  redactSensitiveParams,
  resolveTracesSampleRate,
} from "../src/lib/sentry.ts";

test("성능 트레이스에는 사용자·SQL·객체 경로·입력·본문이 남지 않는다", () => {
  const event = scrubSentryEvent({
    type: "transaction",
    transaction: "GET /api/matching/offers/11111111-1111-1111-1111-111111111111/",
    user: { id: "private" },
    request: { url: "/api/x/123/?query=private", data: "private", headers: { Cookie: "private" } },
    breadcrumbs: [{ message: "private" }],
    extra: { note: "private" },
    spans: [
      { op: "db", description: "SELECT private", data: { sql: "private" } },
      {
        op: "resource.img",
        description: "https://example.test/private-channel-image",
        data: { channel: "private" },
      },
    ],
    measurements: { "api.duration": { value: 12, unit: "millisecond" } },
  });
  assert.doesNotMatch(JSON.stringify(event), /private|11111111|123/);
  assert.equal(event.spans[0].description, "DB query");
  assert.equal(event.measurements["api.duration"].value, 12);
});

test("payment keys are scrubbed from HTTP spans and request bodies", () => {
  const event = scrubSentryEvent({
    request: { data: { payment_key: "private-key" } },
    spans: [
      {
        data: {
          "http.url":
            "https://api.tosspayments.com/v1/payments/private-key/cancel?token=private-token",
        },
      },
    ],
    exception: { values: [{ value: "GET https://api.tosspayments.com/v1/payments/private-key" }] },
  });
  assert.equal(JSON.stringify(event).includes("private-key"), false);
  assert.equal(JSON.stringify(event).includes("private-token"), false);
});

test("URL 쿼리와 민감 헤더·쿠키를 지운다", () => {
  assert.equal(
    stripQuery("https://app.example.com/connect/?code=secret&next=/"),
    "https://app.example.com/connect/?[REDACTED]",
  );
  assert.equal(
    stripQuery("https://app.example.com/cb/#access_token=secret"),
    "https://app.example.com/cb/#[REDACTED]",
  );
  assert.equal(
    stripQuery("https://app.example.com/x/#section"),
    "https://app.example.com/x/#section",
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

test("예외 프래그먼트·트랜잭션·스팬 URL을 지운다", () => {
  assert.equal(
    redactSensitiveParams("failed: /cb/#code=secret-code"),
    "failed: /cb/#code=[REDACTED]",
  );
  const event = scrubSentryEvent({
    transaction: "/connect/?code=secret-code",
    spans: [
      { description: "GET https://app.example.com/api/x/?token=t" },
      { data: { url: "https://app.example.com/y/?state=s" } },
      { description: "db query" },
    ],
  });
  assert.equal(event.transaction, "/connect/?[REDACTED]");
  assert.equal(event.spans[0].description, "GET https://app.example.com/api/x/?[REDACTED]");
  assert.equal(event.spans[1].data.url, "https://app.example.com/y/?[REDACTED]");
  assert.equal(event.spans[2].description, "db query");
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
