import assert from "node:assert/strict";
import test from "node:test";
import {
  asBusinessSession,
  asCreatorSession,
  decodeSessionHeader,
  encodeSessionHeader,
  parseSetCookie,
  requestHeadersWithoutSession,
  sessionEndpointForSurface,
} from "../src/lib/session-transfer.ts";

const creator = {
  user: { name: "포투런 인플루언서" },
  contact: { email: "", email_enabled: false, email_verified: false, email_available: false },
  csrf_token: "token",
  oauth_configured: true,
  kakao_configured: true,
  matching_onboarded: true,
  matching_setup: true,
};

test("역할별 세션 조회 경로를 선택한다", () => {
  assert.equal(sessionEndpointForSurface("influencer"), "auth/me/");
  assert.equal(sessionEndpointForSurface("advertiser"), "business/auth/me/");
  assert.equal(sessionEndpointForSurface("main"), null);
  assert.equal(sessionEndpointForSurface("unknown"), null);
});

test("브라우저가 보낸 내부 세션 헤더는 서버 렌더링으로 전달하지 않는다", () => {
  const incoming = new Headers({ "x-porturun-session": "forged", cookie: "sample=1" });
  const forwarded = requestHeadersWithoutSession(incoming);
  assert.equal(forwarded.get("x-porturun-session"), null);
  assert.equal(forwarded.get("cookie"), "sample=1");
  assert.equal(incoming.get("x-porturun-session"), "forged");
});

test("세션 전달 헤더는 한글 이름을 보존하고 손상된 값은 버린다", () => {
  assert.deepEqual(decodeSessionHeader(encodeSessionHeader(creator)), creator);
  assert.equal(decodeSessionHeader(null), null);
  assert.equal(decodeSessionHeader(""), null);
  assert.equal(decodeSessionHeader("깨진-값"), null);
  assert.equal(decodeSessionHeader(Buffer.from("plain", "utf8").toString("base64url")), null);
});

test("세션 형태가 아니면 SSR 초기값으로 쓰지 않는다", () => {
  assert.deepEqual(asCreatorSession(creator), creator);
  assert.deepEqual(asCreatorSession({ ...creator, user: null }), { ...creator, user: null });
  assert.equal(asCreatorSession({ ...creator, csrf_token: "" }), null);
  assert.equal(asCreatorSession({ ...creator, contact: null }), null);
  assert.equal(asCreatorSession({ ...creator, kakao_configured: "yes" }), null);
  assert.equal(asCreatorSession({ ...creator, matching_onboarded: undefined }), null);
  assert.equal(asCreatorSession({ ...creator, matching_setup: undefined }), null);
  assert.deepEqual(asCreatorSession({ ...creator, analytics_id: "opaque-id" }), {
    ...creator,
    analytics_id: "opaque-id",
  });
  assert.equal(asCreatorSession({ ...creator, analytics_id: 7 }), null);
  assert.equal(asCreatorSession(null), null);

  const business = {
    user: { name: "광고주 담당자" },
    business: null,
    csrf_token: "token",
    oauth_configured: true,
    password_auth: true,
    email_verified: true,
    needs_password_setup: false,
    contact: { email: "", email_enabled: false, email_verified: false, email_available: false },
  };
  assert.deepEqual(asBusinessSession(business), business);
  assert.deepEqual(asBusinessSession({ ...business, analytics_id: null }), {
    ...business,
    analytics_id: null,
  });
  assert.equal(asBusinessSession({ ...business, business: "이름" }), null);
  assert.equal(asBusinessSession({ ...business, oauth_configured: 1 }), null);
  assert.equal(asBusinessSession({ ...business, password_auth: undefined }), null);
  assert.equal(asBusinessSession({ ...business, email_verified: "yes" }), null);
  assert.equal(asBusinessSession({ ...business, needs_password_setup: undefined }), null);
  assert.equal(asBusinessSession({ ...business, analytics_id: 7 }), null);
});

test("Django Set-Cookie를 응답 쿠키 옵션으로 옮긴다", () => {
  assert.deepEqual(parseSetCookie("porturun_influencer_csrf=abc123; Path=/; SameSite=Lax"), {
    name: "porturun_influencer_csrf",
    value: "abc123",
    options: { path: "/", sameSite: "lax" },
  });
  const secure = parseSetCookie(
    "porturun_business_session=xyz; Expires=Wed, 21 Oct 2030 07:28:00 GMT; Max-Age=3600; HttpOnly; Secure; SameSite=Strict; Path=/",
  );
  assert.equal(secure?.name, "porturun_business_session");
  assert.equal(secure?.options.httpOnly, true);
  assert.equal(secure?.options.secure, true);
  assert.equal(secure?.options.sameSite, "strict");
  assert.equal(secure?.options.maxAge, 3600);
  assert.ok(secure?.options.expires instanceof Date);
  assert.equal(parseSetCookie(""), null);
  assert.equal(parseSetCookie("이름없는쿠키"), null);
});
