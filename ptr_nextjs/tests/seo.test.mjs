import assert from "node:assert/strict";
import test from "node:test";
import {
  homeStructuredData,
  legacyPublicRedirectStatus,
  publicRobots,
  publicSitemap,
  serializeStructuredData,
} from "../src/lib/seo.ts";

const main = "https://porturun.com";
const advertiser = "https://advertiser.porturun.com";

test("사이트맵은 각 홈과 메인의 대표 공개 문서만 포함한다", () => {
  assert.deepEqual(
    publicSitemap(main, main).map((item) => item.url),
    [`${main}/`, `${main}/pricing`, `${main}/terms`, `${main}/privacy`],
  );
  assert.deepEqual(publicSitemap(advertiser, main), [{ url: `${advertiser}/` }]);
});

test("robots는 공개 문서와 noindex 인증 페이지의 수집을 허용한다", () => {
  for (const origin of [main, advertiser]) {
    const robots = publicRobots(origin);
    assert.equal(robots.sitemap, `${origin}/sitemap.xml`);
    for (const path of [
      "/login",
      "/signup",
      "/pricing",
      "/terms",
      "/privacy",
      "/reset-password",
      "/payments/return",
    ]) {
      assert.equal(
        robots.rules.disallow.some((prefix) => path.startsWith(prefix)),
        false,
      );
    }
    assert.ok(robots.rules.disallow.includes("/api/"));
    assert.ok(robots.rules.disallow.includes("/product-surfaces/"));
  }
});

test("역할 홈은 각 사이트 URL과 동일한 운영자 식별자를 제공한다", () => {
  for (const origin of [main, advertiser]) {
    const data = homeStructuredData(origin, main, "포투런");
    const [organization, website] = data["@graph"];
    assert.equal(website.url, `${origin}/`);
    assert.equal(organization.url, `${main}/`);
    assert.equal(website.publisher["@id"], organization["@id"]);
    assert.equal(website.name, "포투런");
  }
});

test("구조화 데이터의 HTML 종료 태그는 스크립트를 탈출할 수 없다", () => {
  const value = { name: "</script><script>alert(1)</script>" };
  const serialized = serializeStructuredData(value);
  assert.equal(serialized.includes("<"), false);
  assert.deepEqual(JSON.parse(serialized), value);
});

test("이전 도메인의 공개 문서만 영구 이동하고 인증·작업·쿼리는 임시 이동한다", () => {
  for (const path of ["/", "/pricing", "/terms", "/privacy"]) {
    assert.equal(legacyPublicRedirectStatus(path), 308);
  }
  for (const path of [
    "/?tab=channel",
    "/?code=secret",
    "/?utm_source=test",
    "/login",
    "/connect?code=secret",
    "/console",
    "/api/auth/callback/",
    "/stamp",
    "/pricing?token=secret",
  ]) {
    assert.equal(legacyPublicRedirectStatus(path), 307);
  }
});
