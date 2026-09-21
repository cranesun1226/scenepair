import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { needsMatchingOnboarding, onboardingChannelId, onboardingProfileReady } from "../src/lib/creator-onboarding.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = file => readFileSync(join(root, file), "utf8");

const session = overrides => ({
  user: { name: "유튜버" },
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

test("온보딩 모달은 인증된 미등록자에게만 콘솔 준비 후 표시된다", () => {
  assert.equal(needsMatchingOnboarding(session({}), { ready: true, connecting: false }), true);
  assert.equal(needsMatchingOnboarding(session({ matching_onboarded: true }), { ready: true, connecting: false }), false);
  assert.equal(needsMatchingOnboarding(session({ matching_setup: true }), { ready: true, connecting: false }), false);
  assert.equal(needsMatchingOnboarding(session({ user: null }), { ready: true, connecting: false }), false);
  assert.equal(needsMatchingOnboarding(session({ verified: false }), { ready: true, connecting: false }), false);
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

test("온보딩 모달은 닫을 수 없고 조건 저장만 둔다", () => {
  const source = read("src/components/creator-onboarding.tsx");
  assert.match(source, /dialog-overlay dialog-overlay--centered/);
  assert.match(source, /role="dialog" aria-modal="true"/);
  assert.match(source, /ph-no-capture/);
  assert.match(source, /PplPriceRows/);
  assert.match(source, /matching\/channels\/.*\/profile\/save\//);
  assert.match(source, /setPrices\(\{\}\); setProfileChannelId\(""\)/);
  assert.match(source, /onboardingProfileReady\(channelId, profileChannelId\)/);
  assert.match(source, /다시 불러오기/);
  assert.match(source, /if \(!onboardingProfileReady\(channelId, profileChannelId\) \|\| loading\) return/);
  assert.match(source, /useDialog\(true\)/);
  assert.match(source, /onCancel=\{event => event.preventDefault\(\)\}/);
  assert.match(read("src/app/globals.css"), /\.dialog-overlay--centered \{[^}]*align-items: center;/);
  assert.doesNotMatch(source, /dialog-close/);
  assert.doesNotMatch(source, /onClose/);
  assert.doesNotMatch(source, /Escape/);
  assert.doesNotMatch(source, /GateAccountActions/);
  assert.doesNotMatch(source, /로그아웃/);
  assert.doesNotMatch(source, /탈퇴/);
});

test("크리에이터 콘솔은 온보딩 대상에게 뒤 화면을 잠그고 모달을 올린다", () => {
  const source = read("src/components/creator-app.tsx");
  assert.match(source, /needsMatchingOnboarding\(session/);
  assert.match(source, /onboardingChannelId\(channels, selected\)/);
  assert.match(source, /<CreatorOnboardingModal/);
  assert.match(source, /inert=\{showOnboarding\}/);
  assert.match(source, /auth\/me\//);
});
