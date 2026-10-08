import assert from "node:assert/strict";
import test from "node:test";
import {
  productLocationTab,
  productTabPath,
  productPathTab,
  productPagePath,
  productReturnTarget,
  productQuery,
  writeProductTab,
} from "../src/lib/product-routing.ts";
import { signupReturnTarget } from "../src/lib/signup-routing.ts";

test("두 제품은 자기 경로만 소유하고 인증 루프와 외부 복귀를 거부한다", () => {
  assert.equal(productPagePath("creator", "/console/company"), null);
  assert.equal(productPagePath("advertiser", "/console/channels"), null);
  for (const product of ["creator", "advertiser"]) {
    assert.equal(productTabPath(product, "__proto__"), "/console");
    assert.equal(productTabPath(product, "settings"), "/settings");
    assert.equal(productPathTab(product, "/console"), product === "creator" ? "home" : "workspace");
    for (const path of [
      "//evil.test",
      "https://evil.test",
      "console",
      "/\\evil.test",
      "/%0aevil",
      "/login",
      "/signup/complete",
      "/api/auth/me/",
      "/product-surfaces/creator",
      "/console/../login",
    ])
      assert.equal(productReturnTarget(product, path), "/console");
    assert.equal(productReturnTarget(product, "/settings?notice=stale#fragment"), "/settings");
  }
  assert.equal(productReturnTarget("creator", "/console/company"), "/console");
  assert.equal(productReturnTarget("advertiser", "/onboarding/channel"), "/console");
  assert.equal(
    productReturnTarget("creator", "/console/channels?channelTab=manage"),
    "/console/channels?channelTab=manage",
  );
  assert.equal(productReturnTarget("advertiser", "/console/credits"), "/console/credits");
  assert.equal(
    signupReturnTarget("/console/discover?thread=synthetic&notice=stale"),
    "/console/discover?thread=synthetic",
  );
});
test("제품 안의 패널 전환은 복원 가능한 주소와 협업 선택을 보존한다", () => {
  const url = new URL("https://local.test/console/discover?tab=market&thread=synthetic");
  writeProductTab(url, "creator", "channel");
  assert.equal(url.pathname, "/console/channels");
  assert.equal(url.searchParams.has("tab"), false);
  assert.equal(url.searchParams.get("thread"), "synthetic");
  assert.equal(productPathTab("creator", url.pathname), "channel");
  const legacy = new URL("https://local.test/?thread=synthetic");
  writeProductTab(legacy, "advertiser", "credits");
  assert.equal(legacy.pathname, "/");
  assert.equal(legacy.searchParams.get("tab"), "credits");
  assert.equal(
    productQuery({ tab: "settings", auth: "continue", next: "/", thread: "synthetic" }),
    "?thread=synthetic",
  );
});

test("인플루언서 홈은 /console, 채팅은 /console/chat이며 이전 대화 링크는 채팅으로 연다", () => {
  assert.equal(productTabPath("creator", "home"), "/console");
  assert.equal(productTabPath("creator", "workspace"), "/console/chat");
  assert.equal(productTabPath("advertiser", "workspace"), "/console");
  assert.equal(productLocationTab("creator", new URL("https://local.test/console")), "home");
  assert.equal(
    productLocationTab("creator", new URL("https://local.test/console?thread=offer:synthetic")),
    "workspace",
  );
  assert.equal(
    productLocationTab("creator", new URL("https://local.test/?thread=offer:synthetic")),
    "workspace",
  );
  assert.equal(productLocationTab("creator", new URL("https://local.test/")), undefined);
  assert.equal(
    productLocationTab("advertiser", new URL("https://local.test/console?thread=offer:synthetic")),
    "workspace",
  );
  assert.equal(productReturnTarget("creator", "/console/chat?thread=x"), "/console/chat?thread=x");
  assert.equal(
    productPagePath("creator", "/console/chat"),
    "/product-surfaces/creator/console/chat",
  );
  assert.equal(productPagePath("advertiser", "/console/chat"), null);
  const url = new URL("https://local.test/console?advertiser=synthetic");
  writeProductTab(url, "creator", "workspace");
  assert.equal(url.pathname, "/console/chat");
});
