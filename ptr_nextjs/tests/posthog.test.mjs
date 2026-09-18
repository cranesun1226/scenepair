import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  POSTHOG_READY_EVENT,
  POSTHOG_PROXY_PATH,
  consentCookieHeader,
  identifyTransition,
  parseConsentChoice,
  posthogClientOptions,
  sanitizePostHogEvent,
  sanitizePostHogNetworkRequest,
  shouldShowConsentBanner,
  stripPostHogQuery,
} from "../src/lib/posthog.ts";

test("URL 쿼리를 흔적만 남기고 지운다", () => {
  assert.equal(
    stripPostHogQuery("https://app.example.com/connect/?code=secret&next=/"),
    "https://app.example.com/connect/?[REDACTED]",
  );
  assert.equal(stripPostHogQuery("https://app.example.com/plain/"), "https://app.example.com/plain/");
  assert.equal(
    stripPostHogQuery("https://app.example.com/cb/#access_token=secret"),
    "https://app.example.com/cb/#[REDACTED]",
  );
  assert.equal(
    stripPostHogQuery("https://app.example.com/x/#section"),
    "https://app.example.com/x/#section",
  );
});

test("전송 직전에 URL·리퍼러·요소 href 쿼리를 치환한다", () => {
  const event = sanitizePostHogEvent({
    uuid: "u",
    event: "$pageview",
    properties: {
      $current_url: "https://app.example.com/connect/?code=secret",
      $referrer: "https://app.example.com/start/?code=secret",
      $elements: [{ tag_name: "a", href: "https://app.example.com/x/?token=t" }, { tag_name: "button" }],
    },
  });
  assert.equal(event.properties.$current_url, "https://app.example.com/connect/?[REDACTED]");
  assert.equal(event.properties.$referrer, "https://app.example.com/start/?[REDACTED]");
  assert.equal(event.properties.$elements[0].href, "https://app.example.com/x/?[REDACTED]");
  assert.equal(event.properties.$elements[1].tag_name, "button");
  assert.equal(sanitizePostHogEvent(null), null);
  const bare = sanitizePostHogEvent({ uuid: "u", event: "$pageview", properties: undefined });
  assert.deepEqual(bare.properties.$current_url, undefined);
});

test("리플레이 네트워크 기록에서 본문을 버리고 URL 쿼리를 지운다", () => {
  const request = sanitizePostHogNetworkRequest({
    name: "https://app.example.com/api/x/?code=secret",
    status: 200,
    requestBody: '{"note":"hello"}',
    responseBody: '{"ok":true}',
  });
  assert.equal(request.name, "https://app.example.com/api/x/?[REDACTED]");
  assert.equal(request.status, 200);
  assert.equal(request.requestBody, undefined);
  assert.equal(request.responseBody, undefined);
});

test("클라이언트와 리라이트가 같은 프록시 경로를 쓴다", () => {
  const root = join(dirname(fileURLToPath(import.meta.url)), "..");
  const config = readFileSync(join(root, "next.config.ts"), "utf8");
  const match = config.match(/const posthogPath = "([^"]+)";/);
  assert.ok(match, "next.config.ts에 posthogPath가 없다");
  assert.equal(match[1], POSTHOG_PROXY_PATH);
  assert.ok(config.includes("posthogPath}/static/:path*"), "에셋 리라이트가 없다");
  assert.ok(config.includes("posthogPath}/array/:path*"), "설정 리라이트가 없다");
  assert.ok(config.includes("posthogPath}/:path*"), "수집 리라이트가 없다");
});

test("동의 UI가 비동기 초기화 완료 이벤트를 공유한다", () => {
  assert.equal(POSTHOG_READY_EVENT, "porturun:posthog-loaded");
  const root = join(dirname(fileURLToPath(import.meta.url)), "..");
  const instrumentation = readFileSync(join(root, "src/instrumentation-client.ts"), "utf8");
  assert.ok(instrumentation.includes("POSTHOG_READY_EVENT"));
  assert.ok(instrumentation.includes("loaded: () => window.dispatchEvent"));
});

test("클라이언트 옵션은 키가 없으면 null, 있으면 동의·예외·프록시를 고정한다", () => {
  assert.equal(posthogClientOptions({ key: undefined, uiHost: undefined }), null);
  assert.equal(posthogClientOptions({ key: "", uiHost: undefined }), null);
  const options = posthogClientOptions({
    key: "phc_test",
    uiHost: undefined,
    hostname: "app.example.com",
    secure: true,
  });
  assert.equal(options.api_host, "/phx-relay");
  assert.equal(options.ui_host, "https://us.posthog.com");
  assert.equal(options.opt_out_capturing_by_default, true);
  assert.equal(options.capture_exceptions, false);
  assert.equal(options.person_profiles, "identified_only");
  assert.equal(options.secure_cookie, true);
  assert.deepEqual(options.tracing_headers, ["app.example.com"]);
  assert.equal(typeof options.before_send, "function");
});

test("동의 쿠키를 읽고 쓴다", () => {
  assert.equal(parseConsentChoice("a=1; porturun_analytics_consent=granted"), "granted");
  assert.equal(parseConsentChoice("porturun_analytics_consent=denied; a=1"), "denied");
  assert.equal(parseConsentChoice("a=1"), null);
  assert.equal(parseConsentChoice("porturun_analytics_consent=yes"), null);
  assert.equal(
    consentCookieHeader("granted", true),
    "porturun_analytics_consent=granted; Max-Age=31536000; Path=/; SameSite=Lax; Secure",
  );
  assert.equal(
    consentCookieHeader("denied", false),
    "porturun_analytics_consent=denied; Max-Age=31536000; Path=/; SameSite=Lax",
  );
});

test("동의 배너는 PostHog 기본 opt-out이 아니라 명시적 선택을 따른다", () => {
  assert.equal(shouldShowConsentBanner(false, null), true);
  assert.equal(shouldShowConsentBanner(true, "granted"), true);
  assert.equal(shouldShowConsentBanner(false, "granted"), false);
  assert.equal(shouldShowConsentBanner(false, "denied"), false);
});

test("식별·리셋 전이를 상태 조합대로 정한다", () => {
  assert.equal(identifyTransition("abc", false, "anon-1"), "identify");
  assert.equal(identifyTransition("abc", true, "abc"), "none");
  assert.equal(identifyTransition("abc", true, "anon-1"), "identify");
  assert.equal(identifyTransition(null, true, "abc"), "reset");
  assert.equal(identifyTransition(null, false, "anon-1"), "none");
  assert.equal(identifyTransition(null, false, null), "none");
});
