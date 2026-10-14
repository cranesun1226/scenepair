import { expect, test } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";

test("홈과 탐색 숫자는 목록과 순위 응답이 완료되기 전에 표시된다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await page.goto("about:blank");
  let release!: () => void;
  const waiting = new Promise<void>((resolve) => {
    release = resolve;
  });
  const summary = {
    market: { videos: 33078, advertisers: 17049, channels: 2052 },
    directory_advertisers: 17067,
    categories: [],
    category_version: 1,
    computed_at: new Date().toISOString(),
  };
  await page.route("**/api/matching/summary/", (route) => route.fulfill({ json: { summary } }));
  await page.route("**/api/matching/home/**", async (route) => {
    await waiting;
    return route.fulfill({
      json: {
        feed: { items: [] },
        market: { ...summary.market, rankings: {} },
        categories: [],
        window_days: 7,
        updated_at: null,
      },
    });
  });
  await page.route("**/api/matching/advertisers/?**", async (route) => {
    await waiting;
    return route.fulfill({ json: { advertisers: [], total: 17067 } });
  });
  try {
    await page.goto(`${creatorUrl}/console`, { waitUntil: "domcontentloaded" });
    await expect(page.locator(".home-data-overview:visible")).toContainText("33,078");
    await expect(page.locator(".home-data-overview:visible")).toContainText("17,049");
    await expect(page.locator(".home-data-overview:visible")).toContainText("2,052");
    await expect(page.locator(".home-feed-status:visible")).toHaveText("33,078편");
    await expect(page.locator(".home-feed-list .home-card")).toHaveCount(0);
    await page
      .getByRole("navigation", { name: "인플루언서 메뉴" })
      .getByRole("button", { name: "탐색", exact: true })
      .click();
    await expect(page.locator(".advertiser-overview:visible > strong")).toHaveText(
      "17,067곳의 광고주",
    );
    await expect(page.locator(".advertiser-result-card")).toHaveCount(0);
  } finally {
    release();
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
