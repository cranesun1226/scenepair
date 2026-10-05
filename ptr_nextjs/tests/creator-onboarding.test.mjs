import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  needsMatchingOnboarding,
  onboardingChannelId,
  onboardingProfileReady,
} from "../src/lib/creator-onboarding.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (file) => readFileSync(join(root, file), "utf8");

const session = (overrides) => ({
  user: { name: "인플루언서" },
  verified: true,
  verified_channel_count: 1,
  matching_onboarded: false,
  matching_setup: false,
  contact: { email: "", email_enabled: false, email_verified: false, email_available: false },
  csrf_token: "token",
  oauth_configured: true,
  kakao_configured: true,
  ...overrides,
});

const channel = (id, status) => ({ id, status, metadata: {} });

test("온보딩 화면은 인증된 미등록자에게만 콘솔 준비 후 표시된다", () => {
  assert.equal(needsMatchingOnboarding(session({}), { ready: true, connecting: false }), true);
  assert.equal(
    needsMatchingOnboarding(session({ matching_onboarded: true }), {
      ready: true,
      connecting: false,
    }),
    false,
  );
  assert.equal(
    needsMatchingOnboarding(session({ matching_setup: true }), { ready: true, connecting: false }),
    false,
  );
  assert.equal(
    needsMatchingOnboarding(session({ user: null }), { ready: true, connecting: false }),
    false,
  );
  assert.equal(
    needsMatchingOnboarding(session({ verified: false }), { ready: true, connecting: false }),
    false,
  );
  assert.equal(needsMatchingOnboarding(session({}), { ready: false, connecting: false }), false);
  assert.equal(needsMatchingOnboarding(session({}), { ready: true, connecting: true }), false);
  assert.equal(needsMatchingOnboarding(undefined, { ready: true, connecting: false }), false);
});

test("온보딩 채널은 선택 중이던 연결 채널을 유지하고 아니면 첫 연결 채널이다", () => {
  const channels = [channel("a", "PAUSED"), channel("b", "CONNECTED"), channel("c", "CONNECTED")];
  assert.equal(onboardingChannelId(channels, "c"), "c");
  assert.equal(onboardingChannelId(channels, "a"), "b");
  assert.equal(onboardingChannelId(channels, ""), "b");
  assert.equal(onboardingChannelId([channel("a", "PAUSED")], "a"), "");
  assert.equal(onboardingChannelId([], ""), "");
});

test("조건을 불러온 채널과 선택 채널이 같을 때만 저장을 허용한다", () => {
  assert.equal(onboardingProfileReady("channel-a", "channel-a"), true);
  assert.equal(onboardingProfileReady("channel-b", "channel-a"), false);
  assert.equal(onboardingProfileReady("channel-a", ""), false);
  assert.equal(onboardingProfileReady("", ""), false);
});

test("조건 등록은 별도 화면이며 실패 복구와 계정 이동을 제공한다", () => {
  const source = read("src/components/creator-onboarding.tsx");
  assert.match(source, /EnrollmentLayout\s+role="creator"\s+step=\{2\}/);
  assert.match(source, /ph-no-capture/);
  assert.match(source, /PplPriceRows/);
  assert.match(source, /onboardingProfileReady\(channelId,\s+profileChannelId\)/);
  assert.match(source, /다시\s+불러오기/);
  assert.match(source, /GateAccountActions/);
  assert.doesNotMatch(source, /<dialog|useDialog/);
});

test("인플루언서는 온보딩 완료 후 탐색으로 이동한다", () => {
  const source = read("src/components/creator-app.tsx");
  assert.match(source, /needsMatchingOnboarding\(session/);
  assert.match(source, /onboardingChannelId\(channels,\s+selected\)/);
  assert.match(source, /showOnboarding\s+\?\s*\(?\s*<CreatorOnboarding/);
  assert.match(source, /!showOnboarding\s+&&\s+!connecting/);
  assert.match(source, /async\s+function\s+refreshSession\(\)[\s\S]*?setTab\("market"\)/);
});
