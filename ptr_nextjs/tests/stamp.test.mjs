import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  STAMP_COOKIE,
  STAMP_MAX_AGE,
  applyStampAction,
  isStampTarget,
  parseStampRoles,
} from "../src/lib/stamp.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (file) => readFileSync(join(root, file), "utf8");
const urls = { influencer: "http://localhost:3100", advertiser: "http://localhost:3200" };

test("역할 힌트를 읽고 중복·손상 값을 버린다", () => {
  assert.deepEqual(parseStampRoles(null), []);
  assert.deepEqual(parseStampRoles(""), []);
  assert.deepEqual(parseStampRoles("creator"), ["creator"]);
  assert.deepEqual(parseStampRoles("creator+business"), ["creator", "business"]);
  assert.deepEqual(parseStampRoles("business+creator+business"), ["business", "creator"]);
  assert.deepEqual(parseStampRoles("creator+admin"), ["creator"]);
  assert.deepEqual(parseStampRoles("깨진-값"), []);
});

test("스탬프 찍기·지우기를 반영하고 잘못된 요청은 버린다", () => {
  assert.deepEqual(applyStampAction(null, "creator", "set"), ["creator"]);
  assert.deepEqual(applyStampAction("creator", "business", "set"), ["creator", "business"]);
  assert.deepEqual(applyStampAction("creator", "creator", "set"), ["creator"]);
  assert.deepEqual(applyStampAction("creator+business", "creator", "remove"), ["business"]);
  assert.deepEqual(applyStampAction("creator", "creator", "remove"), []);
  assert.equal(applyStampAction(null, "admin", "set"), null);
  assert.equal(applyStampAction(null, "creator", "toggle"), null);
  assert.equal(applyStampAction(null, "", ""), null);
});

test("스탬프 복귀 주소는 두 콘솔로만 허용한다", () => {
  assert.equal(isStampTarget("http://localhost:3100/?tab=channel", urls), true);
  assert.equal(isStampTarget("http://localhost:3200/", urls), true);
  assert.equal(isStampTarget("http://localhost:3000/", urls), false);
  assert.equal(isStampTarget("https://evil.example.com/", urls), false);
  assert.equal(isStampTarget("//localhost:3100/", urls), false);
  assert.equal(isStampTarget("javascript:alert(1)", urls), false);
  assert.equal(isStampTarget("/connect", urls), false);
  assert.equal(isStampTarget(null, urls), false);
  assert.equal(isStampTarget("", urls), false);
});

test("스탬프 라우트는 메인에서만 쿠키를 찍고 복귀한다", () => {
  const source = read("src/app/stamp/route.ts");
  assert.match(source, /hostMatchesUrl\(request.headers.get\("host"\), SURFACE_URLS.main\)/);
  assert.match(source, /STAMP_COOKIE/);
  assert.match(source, /STAMP_MAX_AGE/);
  assert.match(source, /httpOnly: true/);
  assert.match(source, /sameSite: "lax"/);
  assert.match(source, /isStampTarget/);
  assert.match(source, /private, no-store/);
  assert.equal(STAMP_COOKIE, "porturun_roles");
  assert.equal(STAMP_MAX_AGE, 60 * 60 * 24 * 14);
});

test("메인은 단일 역할만 자동 이동하고 겸업은 선택 화면이 기본이다", () => {
  const source = read("src/app/page.tsx");
  assert.match(source, /parseStampRoles/);
  assert.match(source, /roles\.length === 1/);
  assert.match(source, /SURFACE_URLS\.influencer : SURFACE_URLS\.advertiser/);
  assert.match(source, /!params\.select/);
});

test("콘솔은 로그인·로그아웃·탈퇴에 스탬프를 경유한다", () => {
  assert.match(read("src/components/business-entry.tsx"), /stamp_url/);
  assert.match(read("src/components/business-app.tsx"), /unstamp_url/);
  assert.match(read("src/components/creator-app.tsx"), /unstamp_url/);
  assert.match(read("src/components/creator-app.tsx"), /result\.unstamp_url \|\| "\/"/);
});
