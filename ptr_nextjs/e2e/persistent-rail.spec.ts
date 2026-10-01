import { expect, test, type Page } from "@playwright/test";
import { writeFileSync } from "node:fs";
import { businessLogin, creatorLogin } from "./qa";

async function bounds(page: Page) {
  return page.evaluate(() => {
    const rect = (selector: string) => {
      const node = document.querySelector(selector)!;
      const r = node.getBoundingClientRect();
      return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right };
    };
    return { viewport: { width: innerWidth, height: innerHeight }, documentWidth: document.documentElement.scrollWidth, left: rect(".console-sidebar"), center: rect(".console-main"), right: rect(".console-context-rail"), panel: rect(".chat-detail-panel") };
  });
}

for (const role of ["business", "creator"] as const) {
  test(`${role}: 앱 셸 좌우 고정 레일·기본 필터·모바일 복귀`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await page.getByRole("button", { name: "탐색", exact: true }).click();
    const panel = page.locator(".chat-detail-panel");
    await expect(panel.getByRole("checkbox", { name: "진행 중 제외", exact: true })).toBeVisible();
    await expect(page.locator(role === "business" ? ".creator-row" : ".advertiser-row").first()).toBeVisible();
    for (const width of [1440, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      await expect.poll(async () => (await bounds(page)).right.right).toBe(width);
      const b = await bounds(page);
      expect(b.left).toMatchObject({ x: 0, y: 0, width: 248, height: 900 });
      expect(b.right).toMatchObject({ x: width - 248, y: 0, width: 248, height: 900 });
      expect(b.center.x).toBe(b.left.right);
      expect(b.center.right).toBe(b.right.x);
      expect(b.documentWidth).toBe(width);
      expect(b.panel.y).toBe(0);
      expect(b.panel.height).toBe(900);
      await expect(page.getByRole("button", { name: "필터", exact: true })).not.toBeVisible();
      await expect(panel.getByRole("button", { name: "탐색 조건 닫기", exact: true })).toHaveCount(0);
      writeFileSync(`../output/playwright/rail-${role}-${width}-bounds.json`, JSON.stringify(b, null, 2));
      await page.screenshot({ path: `../output/playwright/rail-${role}-${width}.png` });
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(panel).not.toBeVisible();
    await page.screenshot({ path: `../output/playwright/rail-${role}-390-default.png` });
    const trigger = page.getByRole("button", { name: "필터", exact: true });
    await trigger.click();
    await expect(panel).toBeVisible();
    await expect(panel).toHaveAttribute("aria-modal", "true");
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({ path: `../output/playwright/rail-${role}-390.png` });
    await page.keyboard.press("Escape");
    await expect(panel).not.toBeVisible();
    await expect(trigger).toBeFocused();
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(panel).toBeVisible();
  });
}

test("협업방은 중앙 대화와 셸 우측 조건·일정을 기본 표시한다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await businessLogin(page);
  await page.locator(".workspace-room-item").filter({ hasText: "QA 가이드 전달 · 인플루언서 확인" }).click();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
  const panel = page.locator(".chat-detail-panel");
  await expect(panel.getByRole("button", { name: "월 달력", exact: true })).toBeVisible();
  for (const width of [1440, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(async () => (await bounds(page)).right.right).toBe(width);
    const b = await bounds(page);
    expect(b.left.width).toBe(b.right.width);
    expect(b.right).toMatchObject({ y: 0, height: 900 });
    expect(b.documentWidth).toBe(width);
    await expect(page.getByRole("button", { name: "협업 관리", exact: true })).not.toBeVisible();
    expect((await page.locator(".chat-conversation").boundingBox())!.width).toBeGreaterThan(700);
    writeFileSync(`../output/playwright/rail-chat-${width}-bounds.json`, JSON.stringify(b, null, 2));
    await page.screenshot({ path: `../output/playwright/rail-chat-${width}.png` });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(panel).not.toBeVisible();
  await page.screenshot({ path: "../output/playwright/rail-chat-390-default.png" });
  await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  await expect(panel).toBeVisible();
  await page.screenshot({ path: "../output/playwright/rail-chat-390.png" });
});
