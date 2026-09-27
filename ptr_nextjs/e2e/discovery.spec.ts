import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

for (const role of ["business", "creator"] as const) {
  test(`${role} discovery fits desktop, tablet and small phones with inline details`, async ({ page }) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?tab=${role === "business" ? "creators" : "market"}`);
    const row = page.locator(role === "business" ? ".creator-row" : ".advertiser-row").first();
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(row).toBeVisible();
      const details = row.getByRole("button", { name: role === "business" ? "성과 보기" : "기업 보기" });
      await details.click();
      await expect(row.getByRole("button", { name: role === "business" ? "성과 접기" : "기업 접기" })).toHaveAttribute("aria-expanded", "true");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      await row.getByRole("button", { name: role === "business" ? "성과 접기" : "기업 접기" }).click();
    }
  });
}

test("channel discovery retains four PPL types, prices, CPV and audience filters", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators`);
  for (const name of ["브랜디드 PPL", "기획 PPL", "단순 PPL", "쇼츠 PPL"]) await expect(page.getByRole("button", { name, exact: true })).toBeVisible();
  await expect(page.locator(".creator-row").first()).toContainText("원");
  await page.getByRole("button", { name: /^필터/ }).click();
  await expect(page.getByRole("spinbutton", { name: "희망 보수 최소", exact: true })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "진행 중 제외" })).toBeVisible();
  await expect(page.locator(".campaign-picker")).toHaveCount(0);
});
