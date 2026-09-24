import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin } from "./qa";

async function openMenu(page: Page) {
  await page.getByRole("button", { name: "메뉴 열기" }).click();
  await expect(page.locator(".console-sidebar")).toBeVisible();
  await expect(page.locator(".console-account-trigger")).toBeInViewport();
}

async function expectNoHorizontalOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
}

test("mobile chat list, detail, composer, and drawer navigation", async ({ page }) => {
  await businessLogin(page);
  await expect(page.getByRole("button", { name: "채팅 목록" })).toBeVisible();
  await openMenu(page);
  const search = page.getByRole("searchbox", { name: "채팅 검색" });
  await search.fill("QA 조건 협의 · 양측 승인");
  await page.locator(".workspace-room-item").filter({ hasText: "QA 조건 협의 · 양측 승인" }).click();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expect(page.locator(".chat-main-header")).toContainText("QA 조건 협의 · 양측 승인");
  await page.getByRole("textbox", { name: "메시지 입력" }).fill("모바일 입력 확인");
  await expect(page.getByRole("textbox", { name: "메시지 입력" })).toHaveValue("모바일 입력 확인");
  await expectNoHorizontalOverflow(page);

  await page.getByRole("button", { name: "채팅 목록으로" }).click();
  await expect(page.locator(".console-sidebar")).toBeVisible();
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "탐색" }).click();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expect(page.getByRole("search", { name: "검색 조건" })).toBeVisible();
});

test("mobile creator discovery detail and list transition", async ({ page }) => {
  await creatorLogin(page);
  await openMenu(page);
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "탐색" }).click();
  const market = page.locator(".creator-market");
  await market.getByRole("group", { name: "협업 기회 목록" }).locator(".market-item")
    .filter({ hasText: "QA 공개 모집 · 지원 시작" }).click();
  await expect(market.locator(".market-detail h3")).toHaveText("QA 공개 모집 · 지원 시작");
  await expect(market.getByRole("search", { name: "검색 조건" })).toBeHidden();
  await expect(market).toContainText("지원 상태: 지원 접수");
  await expectNoHorizontalOverflow(page);
  await market.getByRole("button", { name: "← 목록으로" }).click();
  await expect(market.getByRole("search", { name: "검색 조건" })).toBeVisible();
});

test("mobile advertiser campaign form and discovery detail", async ({ page }) => {
  await businessLogin(page);
  await openMenu(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "광고" }).click();
  await page.getByRole("tab", { name: "내 의뢰" }).click();
  await page.getByRole("button", { name: "+ 새 의뢰" }).click();
  const form = page.getByRole("dialog", { name: "새 의뢰" });
  await form.getByRole("textbox", { name: "브랜드·제품" }).fill("모바일 작성 확인");
  await form.getByRole("button", { name: "다음" }).click();
  await expect(form.getByRole("progressbar", { name: "의뢰 작성 단계" })).toHaveAttribute("aria-valuenow", "2");
  await form.locator("#campaign-objective").click();
  await form.getByRole("option", { name: "브랜드·제품 인지도" }).click();
  await expectNoHorizontalOverflow(page);
  await form.getByRole("button", { name: "닫기" }).first().click();

  await openMenu(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "탐색" }).click();
  const search = page.getByRole("search", { name: "검색 조건" });
  await search.getByPlaceholder("채널명").fill("QA 라이프 채널");
  await search.getByRole("button", { name: "검색" }).click();
  const market = page.locator(".creator-market");
  await market.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".market-item").first().click();
  await expect(market.locator(".market-detail h3")).toHaveText("QA 라이프 채널");
  await expect(search).toBeHidden();
  await expectNoHorizontalOverflow(page);
  await market.getByRole("button", { name: "← 인플루언서 목록" }).click();
  await expect(search).toBeVisible();
});

test("console switches from drawer to fixed sidebar at 921px", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "mobile-390");
  await businessLogin(page);
  await page.setViewportSize({ width: 920, height: 900 });
  await expect(page.getByRole("button", { name: "메뉴 열기" })).toBeVisible();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expectNoHorizontalOverflow(page);

  await page.setViewportSize({ width: 921, height: 900 });
  await expect(page.getByRole("button", { name: "메뉴 열기" })).toBeHidden();
  await expect(page.locator(".console-sidebar")).toBeVisible();
  await expect(page.getByRole("searchbox", { name: "채팅 검색" })).toBeVisible();
  await expectNoHorizontalOverflow(page);
});
