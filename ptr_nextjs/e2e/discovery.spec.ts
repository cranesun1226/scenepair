import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

for (const role of ["business", "creator"] as const) {
  test(`${role} discovery fits desktop, tablet and small phones with inline details`, async ({ page }, info) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?tab=${role === "business" ? "creators" : "market"}`);
    const row = page.locator(role === "business" ? ".creator-row" : ".advertiser-row").first();
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(row).toBeVisible();
      if (role === "business") {
        await row.getByRole("button", { name: "성과 보기" }).click();
        await expect(row.getByRole("button", { name: "성과 접기" })).toHaveAttribute("aria-expanded", "true");
      } else {
        await expect(row.getByRole("link", { name: "공식 사이트" })).toBeVisible();
        await expect(row.getByRole("button", { name: /기업 보기|기업 접기/ })).toHaveCount(0);
        const actions = await page.locator(".advertiser-row .discovery-actions .button").all();
        const first = (await actions[0].boundingBox())!;
        for (const action of actions.slice(1)) {
          const box = (await action.boundingBox())!;
          expect(Math.abs(box.x - first.x)).toBeLessThanOrEqual(1);
          expect(Math.abs(box.width - first.width)).toBeLessThanOrEqual(1);
        }
        const market = page.locator(".advertiser-discovery");
        const marketBox = (await market.boundingBox())!;
        const identity = (await row.locator(".discovery-row-main").boundingBox())!;
        const links = (await row.locator(".advertiser-links").boundingBox())!;
        expect(marketBox.width).toBeLessThanOrEqual(640);
        // The action stays beside the company, including on the smallest phone.
        expect(first.x).toBeGreaterThanOrEqual(identity.x + identity.width);
        expect(first.y).toBeLessThan(identity.y + identity.height);
        expect(first.y + first.height).toBeGreaterThan(identity.y);
        const heading = (await market.getByRole("heading", { name: "광고주 탐색" }).boundingBox())!;
        const count = (await market.locator(".discovery-count").boundingBox())!;
        expect(count.x).toBeGreaterThan(heading.x + heading.width);
        expect(count.y).toBeLessThan(heading.y + heading.height);
        const externalLinks = await row.getByRole("link").all();
        for (const link of externalLinks) {
          const box = (await link.boundingBox())!;
          expect(box.height).toBeGreaterThanOrEqual(44);
          expect(Math.abs(box.y - links.y)).toBeLessThanOrEqual(1);
        }
        if (marketBox.width < 600) {
          expect(links.y).toBeGreaterThanOrEqual(first.y + first.height);
          expect((await row.boundingBox())!.height).toBeLessThanOrEqual(112);
          expect(Math.abs(links.x - (await row.locator(".discovery-name").boundingBox())!.x)).toBeLessThanOrEqual(1);
        } else {
          expect(links.x).toBeGreaterThanOrEqual(identity.x + identity.width);
          expect(first.x - (links.x + links.width)).toBeLessThanOrEqual(16);
          expect((await market.locator(".market-keyword-search").boundingBox())!.width).toBeLessThanOrEqual(440);
        }
        await page.screenshot({ path: info.outputPath(`advertisers-${width}.png`), fullPage: true });
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      if (role === "business") await row.getByRole("button", { name: "성과 접기" }).click();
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
