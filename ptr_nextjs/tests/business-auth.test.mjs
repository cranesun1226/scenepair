import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { MESSAGES, message } from "../src/lib/creator-api.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (file) => readFileSync(join(root, file), "utf8");

const BUSINESS_CODES = [
  "ACCOUNT_SEPARATED",
  "EMAIL_LOGIN_REQUIRED",
  "EMAIL_VERIFIED",
  "INVALID_VERIFY_LINK",
  "EMAIL_TAKEN",
  "EMAIL_NOT_FOUND",
  "EMAIL_NOT_VERIFIED",
  "EMAIL_UNAVAILABLE",
  "INVALID_CREDENTIALS",
  "PASSWORD_SETUP_REQUIRED",
  "PASSWORD_SETUP_UNAVAILABLE",
  "INVALID_RESET_LINK",
  "RATE_LIMITED",
];

test("광고주 인증 에러 코드를 한글 문구로 변환한다", () => {
  for (const code of BUSINESS_CODES) {
    assert.ok(MESSAGES[code], code);
    assert.equal(message(code), MESSAGES[code]);
    assert.match(MESSAGES[code], /[가-힣]/);
  }
});

test("광고주 진입 화면은 이메일 인증을 제공하고 입력을 수집 차단한다", () => {
  const source = read("src/components/business-entry.tsx");
  assert.match(source, /ph-no-capture/);
  assert.match(source, /business\/auth\/login\//);
  assert.match(source, /business\/auth\/signup\//);
  assert.match(source, /business\/auth\/password-reset\//);
  assert.match(source, /business\/auth\/verify-email\/resend\//);
  assert.match(source, /autoComplete="email"/);
  assert.match(source, /"current-password"/);
  assert.match(source, /"new-password"/);
  assert.match(source, /disabled=\{busy\}/);
  assert.match(source, /PASSWORD_SETUP_REQUIRED/);
  assert.match(source, /EMAIL_NOT_VERIFIED/);
  assert.match(source, /EnrollmentLayout\s+role="business"/);
});

test("광고주 앱은 카카오 진입 대신 이메일 진입을 그린다", () => {
  const source = read("src/products/advertiser/app.tsx");
  assert.match(source, /BusinessEntry/);
  assert.doesNotMatch(source, /RoleEntry/);
});

test("공용 진입 화면은 인플루언서 전용이다", () => {
  const source = read("src/components/role-entry.tsx");
  assert.doesNotMatch(source, /role-entry--business/);
  assert.doesNotMatch(source, /business\s+\?=\s+false/);
});

test("비밀번호 재설정 페이지는 광고주에서만 열리고 색인하지 않는다", () => {
  const page = read("src/app/reset-password/page.tsx");
  assert.match(page, /currentSurface\(\)\)?\s+!==\s+"advertiser"/);
  assert.match(page, /notFound\(\)/);
  assert.match(page, /index:\s+false/);
  const form = read("src/components/reset-password-form.tsx");
  assert.match(form, /ph-no-capture/);
  assert.match(form, /business\/auth\/password-reset\/confirm\//);
  assert.match(form, /business\/auth\/me\//);
  assert.match(form, /autoComplete="new-password"/);
  assert.match(read("next.config.ts"), /\/reset-password/);
});
