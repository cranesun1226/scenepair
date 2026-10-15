import { expect, test } from "@playwright/test";
import { businessLogin, creatorLogin, businessUrl, creatorUrl } from "./qa";

for (const side of ["business", "creator"] as const) {
  test(`${side} 불러오는 동안에도 확인·보관함 구조를 유지한다`, async ({ page }) => {
    if (side === "business") await businessLogin(page);
    else await creatorLogin(page);
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/workspace/?**", async (route) => {
      await gate;
      await route.continue();
    });
    try {
      await page.goto(
        `${side === "business" ? businessUrl : creatorUrl}/console${side === "creator" ? "/chat" : ""}`,
      );
      const home = page.locator(".chat-overview:visible");
      await expect(home.getByRole("tab", { name: /내 확인 필요/ })).toBeVisible();
      await expect(home.getByRole("tab", { name: /보관함/ })).toBeVisible();
      await expect(home.locator(".chat-home-stages, .chat-overview-task-open")).toHaveCount(0);
      release();
      await expect(home.locator(".chat-overview-card-main").first()).toBeVisible();
      await expect(home.locator(".chat-task-placeholder")).toHaveCount(0);
    } finally {
      release();
      await page.unrouteAll({ behavior: "wait" });
    }
  });
}
