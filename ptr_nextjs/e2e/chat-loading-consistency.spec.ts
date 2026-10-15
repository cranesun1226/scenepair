import { expect, test, type Locator } from "@playwright/test";
import { businessLogin, creatorLogin, businessUrl, creatorUrl } from "./qa";

async function boxes(tabs: Locator) {
  return tabs.getByRole("tab").evaluateAll((nodes) =>
    nodes.map((node) => {
      const { x, y, width, height } = node.getBoundingClientRect();
      return { x, y, width, height };
    }),
  );
}
for (const side of ["business", "creator"] as const) {
  test(`${side} 개수를 먼저 표시하고 탭·행의 로딩 구조를 유지한다`, async ({ page }) => {
    if (side === "business") await businessLogin(page);
    else await creatorLogin(page);
    // End the login landing page's requests before measuring a fresh navigation.
    await page.goto("about:blank");
    let releaseCounts!: () => void;
    let releaseRows!: () => void;
    const countGate = new Promise<void>((resolve) => {
      releaseCounts = resolve;
    });
    const rowGate = new Promise<void>((resolve) => {
      releaseRows = resolve;
    });
    let countsReturned = false;
    let rowsBeforeCounts = false;
    await page.route("**/workspace/?**", async (route) => {
      const params = new URL(route.request().url()).searchParams;
      if (params.get("view") !== "overview") return route.continue();
      if (params.get("counts_only") === "1") {
        await countGate;
        const response = await route.fetch();
        countsReturned = true;
        await route.fulfill({ response });
      } else {
        if (!countsReturned) rowsBeforeCounts = true;
        await rowGate;
        await route.continue();
      }
    });
    try {
      await page.goto(
        `${side === "business" ? businessUrl : creatorUrl}/console${side === "creator" ? "/chat" : ""}`,
      );
      const home = page.locator(".chat-overview:visible");
      const tabs = home.getByRole("tablist", { name: "채팅 보기" });
      await expect(tabs.locator(".loading-count")).toHaveCount(2);
      await expect(home.locator(".chat-task-placeholder")).toHaveCount(3);
      await expect(tabs.getByRole("tab").first()).toBeVisible();
      await expect.poll(async () => (await boxes(tabs)).every((box) => box.width > 0)).toBe(true);
      const pending = await boxes(tabs);
      expect(pending[0].width).toEqual(pending[1].width);
      releaseCounts();
      await expect(tabs.getByRole("tab", { name: /내 확인 필요 \d/ })).toBeVisible();
      await expect(tabs.getByRole("tab", { name: /보관함 0/ })).toBeVisible();
      await expect(tabs.locator(".loading-count")).toHaveCount(0);
      await expect(home.locator(".chat-task-placeholder")).toHaveCount(3);
      expect(rowsBeforeCounts).toBe(false);
      expect(await boxes(tabs)).toEqual(pending);
      await page.screenshot({ path: test.info().outputPath(`${side}-counts-before-rows.png`) });
      const skeleton = await home.locator(".chat-task-placeholder").first().boundingBox();
      releaseRows();
      await expect(home.locator(".chat-task-placeholder")).toHaveCount(0);
      await expect(home.locator(".chat-overview-card-main").first()).toBeVisible();
      expect(await boxes(tabs)).toEqual(pending);
      const loaded = await home.locator(".chat-overview-card").first().boundingBox();
      expect(Math.abs(loaded!.y - skeleton!.y)).toBeLessThanOrEqual(1);
      expect(Math.abs(loaded!.height - skeleton!.height)).toBeLessThanOrEqual(1);
      await page.screenshot({ path: test.info().outputPath(`${side}-count-first.png`) });
    } finally {
      releaseCounts();
      releaseRows();
      await page.unrouteAll({ behavior: "wait" });
    }
  });
}
