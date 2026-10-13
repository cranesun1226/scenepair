import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  POSTHOG_PROXY_PATH,
  identifyTransition,
  posthogClientOptions,
  sanitizePostHogEvent,
  sanitizePostHogNetworkRequest,
  stripPostHogQuery,
} from "../src/lib/posthog.ts";

test("성능 이벤트는 식별자·URL·입력을 버리고 수치와 고정 화면 분류만 보낸다", () => {
  const event = sanitizePostHogEvent({
    event: "web_vital",
    properties: {
      distinct_id: "private-user",
      $session_id: "private-session",
      $current_url: "/?thread=private",
      channel_id: "private-channel",
      input: "private-message",
      metric: "LCP",
      value: 123,
      device: "mobile",
    },
  });
  assert.deepEqual(event.properties, {
    distinct_id: "porturun.performance",
    $process_person_profile: false,
    metric: "LCP",
    value: 123,
    device: "mobile",
  });
  assert.doesNotMatch(JSON.stringify(event), /private/);
  const canary = sanitizePostHogEvent({
    event: "console_panel_ready",
    properties: {
      panel: "private-channel",
      surface: "private-user",
      phase: "private-input",
      device: "private-device",
      metric: "private-message",
      value: Number.NaN,
      duration_ms: Infinity,
    },
  });
  assert.deepEqual(canary.properties, {
    distinct_id: "porturun.performance",
    $process_person_profile: false,
  });
});

test("URL 쿼리를 흔적만 남기고 지운다", () => {
  assert.equal(
    stripPostHogQuery("https://app.example.com/connect/?code=secret&next=/"),
    "https://app.example.com/connect/?[REDACTED]",
  );
  assert.equal(
    stripPostHogQuery("https://app.example.com/plain/"),
    "https://app.example.com/plain/",
  );
  assert.equal(
    stripPostHogQuery("https://app.example.com/cb/#access_token=secret"),
    "https://app.example.com/cb/#[REDACTED]",
  );
  assert.equal(
    stripPostHogQuery("https://app.example.com/x/#section"),
    "https://app.example.com/x/#section",
  );
});

test("전송 직전에 쿼리를 지우고 자동 요소·자유 입력·순차 키를 버린다", () => {
  const event = sanitizePostHogEvent({
    uuid: "u",
    event: "$pageview",
    properties: {
      $current_url: "https://app.example.com/connect/?code=secret",
      $referrer: "https://app.example.com/start/?code=secret",
      $elements: [
        { tag_name: "a", href: "https://app.example.com/x/?token=t" },
        { tag_name: "button" },
      ],
      email: "private@example.com",
      input: "private message",
      channel_id: 123,
      $title: "private name",
      $utm_campaign: "private campaign",
    },
  });
  assert.equal(event.properties.$current_url, "https://app.example.com/connect/?[REDACTED]");
  assert.equal(event.properties.$referrer, "https://app.example.com/start/?[REDACTED]");
  assert.equal(event.properties.$elements, undefined);
  assert.doesNotMatch(JSON.stringify(event), /private|channel_id|\$title/);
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

test("PostHog는 동의 후에만 로드하고 철회 시 대기 이벤트를 비운다", () => {
  const root = join(dirname(fileURLToPath(import.meta.url)), "..");
  const client = readFileSync(join(root, "src/lib/analytics-client.ts"), "utf8");
  assert.match(client, /loaded\.opt_in_capturing\(\)/);
  assert.match(client, /import\("posthog-js"\)/);
  assert.match(client, /if \(!allowed \|\| started/);
  assert.match(client, /opt_out_capturing\(\)/);
  assert.match(client, /queue\.clear\(\)/);
});

test("클라이언트 옵션은 키가 없으면 null, 있으면 수집·예외·프록시를 고정한다", () => {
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
  assert.equal(options.disable_session_recording, true);
  assert.equal(options.autocapture, false);
  assert.equal(options.capture_exceptions, false);
  assert.equal(options.person_profiles, "identified_only");
  assert.equal(options.secure_cookie, true);
  assert.deepEqual(options.tracing_headers, ["app.example.com"]);
  assert.equal(typeof options.before_send, "function");
});

test("분석 수집 선택 UI를 렌더링하지 않는다", () => {
  const root = join(dirname(fileURLToPath(import.meta.url)), "..");
  const layout = readFileSync(join(root, "src/app/layout.tsx"), "utf8");
  const privacy = readFileSync(join(root, "src/app/privacy/page.tsx"), "utf8");
  assert.doesNotMatch(layout, /ConsentBanner|consent-banner/);
  assert.doesNotMatch(privacy, /ConsentSettings|수집 허용|수집 중지/);
});

test("식별·리셋 전이를 상태 조합대로 정한다", () => {
  assert.equal(identifyTransition("abc", false, "anon-1"), "identify");
  assert.equal(identifyTransition("abc", true, "abc"), "none");
  assert.equal(identifyTransition("abc", true, "anon-1"), "identify");
  assert.equal(identifyTransition(null, true, "abc"), "reset");
  assert.equal(identifyTransition(null, false, "anon-1"), "none");
  assert.equal(identifyTransition(null, false, null), "none");
});

test("탐색 링크·행동 이벤트는 고정 분류만 보낸다", () => {
  const root = join(dirname(fileURLToPath(import.meta.url)), "..");
  const source = readFileSync(join(root, "src/lib/directory-analytics.ts"), "utf8");
  assert.match(source, /capture\("directory_external_opened", \{ target_type: targetType \}\)/);
  assert.match(source, /capture\("directory_action_started", \{ action \}\)/);
  assert.match(source, /targetType: "creator" \| "business"/);
  assert.match(source, /action: "propose" \| "apply" \| "pitch"/);
});

test("홈 로딩 측정은 결과·페이지·필터 여부와 시간만 익명 집계한다", () => {
  const event = sanitizePostHogEvent({
    event: "home_videos_loaded",
    properties: {
      distinct_id: "private-user",
      $current_url: "/console?home_q=private-search",
      q: "private-search",
      advertiser_id: "private-company",
      error: "private-error",
      outcome: "ready",
      page: "first",
      filtered: true,
      duration_ms: 250,
    },
  });
  assert.deepEqual(event.properties, {
    distinct_id: "porturun.performance",
    $process_person_profile: false,
    outcome: "ready",
    page: "first",
    filtered: true,
    duration_ms: 250,
  });
  const invalid = sanitizePostHogEvent({
    event: "home_videos_loaded",
    properties: {
      outcome: "private-error",
      page: "private-search",
      filtered: "private",
      duration_ms: Infinity,
    },
  });
  assert.deepEqual(invalid.properties, {
    distinct_id: "porturun.performance",
    $process_person_profile: false,
  });
});
