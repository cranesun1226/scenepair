import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

const phones = [{ width: 320, height: 568 }, { width: 390, height: 844 }, { width: 430, height: 932 }];

async function settleLayout(page: Page) {
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
}

async function expectPosition(page: Page, top: number) {
  await settleLayout(page);
  expect(Math.abs(await page.evaluate(() => scrollY) - top)).toBeLessThanOrEqual(1);
}

async function navigate(page: Page, role: "business" | "creator", label: string) {
  await page.getByRole("button", { name: "메뉴 열기", exact: true }).tap();
  await page.getByRole("navigation", { name: role === "business" ? "광고주 메뉴" : "인플루언서 메뉴" }).getByRole("button", { name: label, exact: true }).tap();
  await expect(page.locator(".console-sidebar")).toBeHidden();
}

test("광고 첫 진입·직접 링크·재진입은 광고주 요약부터 시작한다", async ({ page }) => {
  await businessLogin(page);
  for (const size of phones) {
    await page.setViewportSize(size);
    await page.goto(businessUrl);
    await expect(page.locator(".chat-overview")).toBeVisible();
    await navigate(page, "business", "광고");
    await expect(page.locator(".business-requests .market-item").first()).toBeVisible();
    await expectPosition(page, 0);
    await expect(page.locator(".business-summary")).toBeInViewport();
    await expect(page.getByRole("tab", { name: "내 의뢰", exact: true })).toBeInViewport();
    await page.evaluate(() => scrollTo(0, 700));
    await navigate(page, "business", "탐색");
    await expect(page.locator(".creator-row").first()).toBeVisible();
    await navigate(page, "business", "광고");
    await expect(page.locator(".business-requests .market-item").first()).toBeVisible();
    await expectPosition(page, 0);
    await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
    await expect(page.locator(".business-requests .market-item").first()).toBeVisible();
    await expectPosition(page, 0);
  }
});

for (const role of ["business", "creator"] as const) {
  test(`${role} 정렬 선택과 키보드 옵션 이동은 페이지를 스크롤하지 않는다`, async ({ page }) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    for (const size of phones) {
      await page.setViewportSize(size);
      await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?tab=${role === "business" ? "creators" : "market"}`);
      await expect(page.locator(role === "business" ? ".creator-row" : ".campaign-row").first()).toBeVisible();
      const sort = page.getByRole("combobox", { name: /정렬/ });
      await sort.tap();
      await expect(page.getByRole("listbox")).toBeInViewport();
      await expectPosition(page, 0);
      await sort.press("End");
      await expectPosition(page, 0);
      await expect(page.locator(".select-option.active")).toBeInViewport();
      await sort.press("Home");
      await expectPosition(page, 0);
      await page.getByRole("option").first().tap();
      await expect(page.getByRole("listbox")).toHaveCount(0);
      await expectPosition(page, 0);
    }
  });
}
