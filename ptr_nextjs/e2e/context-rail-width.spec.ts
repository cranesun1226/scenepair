import { expect, test, type Page } from "@playwright/test";
import { creatorLogin, creatorUrl, openChat } from "./qa";

async function expectNoOverlap(page: Page) {
  const layout = await page.evaluate(() => {
    const main = document.querySelector(".console-main")!.getBoundingClientRect();
    const context = document.querySelector(".console-context-rail")!.getBoundingClientRect();
    return {
      overlap: main.right - context.left,
      overflow: document.documentElement.scrollWidth - window.innerWidth,
      mainOverflow: document.querySelector(".console-main")!.scrollWidth - main.width,
    };
  });
  expect(layout.overlap).toBeLessThanOrEqual(1);
  expect(layout.overflow).toBeLessThanOrEqual(1);
  expect(layout.mainOverflow).toBeLessThanOrEqual(1);
}

test("홈·탐색·채팅의 우측 패널은 같은 폭을 유지하고 본문을 가리지 않는다", async ({ page }) => {
  await creatorLogin(page);
  const rail = page.getByRole("complementary", { name: "우측 업무 패널" });
  const widths = [921, 1024, 1440];
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${creatorUrl}/?tab=home`);
    await expect(page.locator(".creator-home:visible")).toBeVisible();
    await expect(rail.getByRole("dialog")).toBeVisible();
    const homeWidth = (await rail.boundingBox())!.width;

    await page.getByRole("navigation").getByRole("button", { name: "탐색", exact: true }).click();
    await expect(page.locator(".advertiser-row").first()).toBeVisible();
    await expect(rail.getByRole("dialog")).toBeVisible();
    expect((await rail.boundingBox())!.width).toBeCloseTo(homeWidth, 0);
    await expectNoOverlap(page);

    await openChat(page, "QA 조건 협의 · 양측 승인");
    await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
    expect((await rail.boundingBox())!.width).toBeCloseTo(homeWidth, 0);
    await expectNoOverlap(page);
  }
});
