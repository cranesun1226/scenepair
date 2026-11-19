import { expect, test, type Page } from "@playwright/test";

const origin = process.env.QA_CREATOR_URL || "http://localhost:3000";
const advertiser = process.env.QA_BUSINESS_URL || "http://localhost:3200";
test.skip(process.env.QA_PUBLIC_BETA !== "True", "Runs in an isolated public beta environment");

async function navigate(page: Page, label: string) {
  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  await page
    .getByRole("navigation", { name: "인플루언서 메뉴" })
    .getByRole("button", { name: label })
    .click();
}

test("visitor browses real public videos and advertisers without authentication requests", async ({
  page,
}) => {
  const privateCalls: string[] = [];
  const errors: string[] = [];
  page.on("request", (request) => {
    if (/\/api\/(?:auth|entry|channels|business)\//.test(request.url()))
      privateCalls.push(request.url());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(origin);
  await expect(page.getByText("인플루언서 · BETA")).toBeVisible();
  await expect(page.getByRole("button", { name: /카카오|구글|Google/ })).toHaveCount(0);
  await page.locator("#start").getByRole("link", { name: "둘러보기" }).click();
  await expect(page.locator(".beta-console-banner")).toContainText("공개 베타");
  await expect(page.locator(".beta-console-banner").getByRole("button")).toHaveCount(0);
  await expect(page.locator(".beta-sidebar-footer").getByRole("button")).toHaveCount(0);
  await expect(page.locator(".home-card").first()).toBeVisible();
  await expect(
    page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "탐색" }),
  ).toHaveCount(0);
  await page.goto(`${origin}/console/discover`);
  await expect(page.getByRole("heading", { name: "광고주 탐색", exact: true })).toBeVisible();
  const row = page.locator(".advertiser-row").first();
  await expect(row).toBeVisible();
  await row.click();
  await expect(page.getByRole("button", { name: "제안하기 · 준비 중", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "제안하기 · 준비 중", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "베타 기능 안내", exact: true });
  await expect(dialog.getByRole("form", { name: "출시 알림 신청" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: "제안하기 · 준비 중", exact: true })).toBeVisible();
  expect(privateCalls).toEqual([]);
  expect(errors).toEqual([]);
});

test("private navigation and saved URLs always show beta gates", async ({ page, request }) => {
  await page.goto(`${origin}/console/chat?thread=old-private-thread`);
  await expect(page.locator(".beta-feature")).toContainText("채팅");
  await expect(page.locator(".chat-composer")).toHaveCount(0);
  await navigate(page, "채널");
  await expect(page.locator(".beta-feature")).toContainText("채널 연결·관리");
  await page.goBack();
  await expect(page.locator(".beta-feature")).toContainText("채팅");
  for (const path of [
    "/login?next=//evil.example",
    "/signup",
    "/onboarding/channel",
    "/settings",
    "/console?tab=workspace&thread=old",
  ]) {
    await page.goto(origin + path);
    await expect(page.getByRole("form", { name: "출시 알림 신청" })).toBeVisible();
    await expect(page.getByRole("button", { name: /카카오 로그인|YouTube 채널 연결/ })).toHaveCount(
      0,
    );
    expect(page.url()).toMatch(new RegExp(`^${origin}/`));
  }
  await page.goto(`${advertiser}/login`);
  await expect(page).toHaveURL(`${origin}/settings`);
  for (const path of ["/api/auth/kakao/start/", "/api/channels/", "/api/matching/workspace/"]) {
    const response = await request.post(origin + path);
    expect(response.status()).toBe(403);
    expect((await response.json()).error).toBe("BETA_FEATURE_UNAVAILABLE");
  }
});

test("email signup needs no checkbox, persists once, and safely retries a storage failure", async ({
  page,
}, info) => {
  await page.goto(`${origin}/settings`);
  const form = page.getByRole("form", { name: "출시 알림 신청" });
  const email = `public-beta-${info.project.name}@example.com`;
  await form.getByLabel("알림 받을 이메일", { exact: true }).fill(email);
  await expect(form.getByRole("checkbox")).toHaveCount(0);
  let fail = true;
  await page.route("**/api/beta/interest/", async (route) => {
    if (route.request().method() === "POST" && fail) {
      fail = false;
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ error: "BETA_UNAVAILABLE" }),
      });
    } else await route.continue();
  });
  await form.getByRole("button", { name: "출시 알림 받기", exact: true }).click();
  await expect(form.getByRole("alert")).toContainText("신청 완료를 확인하지 못했어요");
  await expect(form.getByLabel("알림 받을 이메일", { exact: true })).toHaveValue(email);
  await form.getByRole("button", { name: "출시 알림 받기", exact: true }).click();
  await expect(page.getByText("알림 신청이 완료됐어요", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "다른 이메일 등록" }).click();
  await form.getByLabel("알림 받을 이메일", { exact: true }).fill(email.toUpperCase());
  await form.getByRole("button", { name: "출시 알림 받기", exact: true }).click();
  await expect(page.getByText("알림 신청이 완료됐어요", { exact: true })).toBeVisible();
});

test("public discovery recovers from load errors and supports empty searches", async ({ page }) => {
  let fail = true;
  await page.route(/\/api\/matching\/advertisers\/\?/, async (route) => {
    if (fail)
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ error: "INTERNAL_ERROR" }),
      });
    else await route.continue();
  });
  await page.goto(`${origin}/console/discover`);
  const results = page.getByRole("group", { name: "광고주 목록" });
  await expect(results.getByRole("alert")).toBeVisible();
  fail = false;
  await results.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(page.locator(".advertiser-row").first()).toBeVisible();
  await page.getByPlaceholder("브랜드·제품·키워드 검색").fill("no-such-beta-brand-xyz");
  await page.getByRole("button", { name: "검색", exact: true }).click();
  await expect(page.getByText("조건에 맞는 광고주가 없습니다", { exact: true })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("로그인이 필요");
});

test("guest review opens directly and recovers from an unavailable collection without login or checkbox", async ({
  page,
}) => {
  let fail = true;
  const privateCalls: string[] = [];
  page.on("request", (request) => {
    if (/\/api\/(auth|entry|channels)\//.test(request.url())) privateCalls.push(request.url());
  });
  await page.route("**/api/matching/video-reviews/", async (route) => {
    if (fail) {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ error: "REVIEW_UNAVAILABLE" }),
      });
    } else await route.continue();
  });
  await page.goto(`${origin}/console/review`);
  await expect(page.getByRole("heading", { name: "검수", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "다시 불러오기" })).toBeVisible();
  fail = false;
  await page.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(
    page.locator(".console-page-header").getByRole("button", { name: "새 검수", exact: true }),
  ).toBeVisible();
  await page
    .locator(".console-page-header")
    .getByRole("button", { name: "새 검수", exact: true })
    .click();
  await expect(page.getByLabel("가이드라인 문서", { exact: true })).toBeVisible();
  await expect(page.getByLabel("유료광고 영상", { exact: true })).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "검수 시작", exact: true })).toBeDisabled();
  expect(privateCalls).toEqual([]);
  await page.goto(`${advertiser}/console/review`);
  await expect(page).toHaveURL(`${origin}/console/review`);
});
