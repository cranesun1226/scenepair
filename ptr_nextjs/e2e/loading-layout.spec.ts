import { expect, test, type Page } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
import { HOME_CATEGORY_OPTIONS } from "../src/lib/home-categories";

function gate() {
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { wait, release };
}

async function fixture(page: Page) {
  await creatorLogin(page);
  const { advertisers } = await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json();
  await page.goto("about:blank");
  return advertisers[0];
}

async function geometry(page: Page, selectors: string[]) {
  return page.evaluate(
    (selectors) =>
      Object.fromEntries(
        selectors.map((selector) => {
          const element = Array.from(document.querySelectorAll(selector)).find(
            (node) => node.getBoundingClientRect().width > 0,
          )!;
          const { x, y, width, height } = element.getBoundingClientRect();
          return [selector, { x, y, width, height }];
        }),
      ),
    selectors,
  );
}

function unchanged(
  before: Awaited<ReturnType<typeof geometry>>,
  after: Awaited<ReturnType<typeof geometry>>,
  flowingHeight: string[] = [],
) {
  for (const selector of Object.keys(before)) {
    for (const key of ["x", "y", "width", "height"] as const) {
      if (key === "height" && flowingHeight.includes(selector)) continue;
      expect(
        Math.abs(before[selector][key] - after[selector][key]),
        `${selector} ${key}`,
      ).toBeLessThanOrEqual(2);
    }
  }
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

for (const sample of ["full", "sparse", "empty"] as const) {
  test(`홈 ${sample}: 분야·분석·영상이 같은 자리를 유지한다`, async ({ page }, info) => {
    const advertiser = await fixture(page);
    const count = info.project.name === "mobile-390" ? 6 : 12;
    const resultCount = sample === "full" ? count : sample === "sparse" ? 1 : 0;
    const feed = gate();
    const topics = gate();
    const insights = gate();
    const video = {
      source: "YOUTUBE",
      source_label: "YouTube 영상",
      url: "https://www.youtube.com/watch?v=LOADTEST001",
      title: "로딩 후에도 같은 자리를 유지하는 합성 영상",
      channel_name: "합성 채널",
      checked_on: "2026-10-13",
      published_on: "2026-10-12",
      confirmed_at: "2026-10-13T00:00:00Z",
      advertiser,
      keywords: [],
    };
    const categories = HOME_CATEGORY_OPTIONS.map((row, index) => ({
      ...row,
      videos: sample === "empty" ? 0 : 100 - index,
    }));
    const ranks = Array.from({ length: sample === "full" ? 8 : resultCount }, (_, index) => ({
      advertiser: { ...advertiser, id: `layout-${index}` },
      videos: 10,
      channels: 5,
    }));
    await page.route("**/api/matching/home/**", async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/topics/")) {
        await topics.wait;
        return route.fulfill({ json: { categories } });
      }
      if (url.searchParams.get("section") === "feed") {
        await feed.wait;
        return route.fulfill({
          json: {
            feed: {
              items: Array.from({ length: resultCount }, (_, index) => ({
                ...video,
                video_id: `layout-video-${index}`,
              })),
            },
            total: resultCount,
            has_more: false,
            window_days: 7,
            updated_at: null,
          },
        });
      }
      await insights.wait;
      return route.fulfill({
        json: {
          market: {
            videos: resultCount,
            advertisers: 12345,
            channels: 1234,
            brands: ranks,
            brands_by_videos: ranks,
          },
        },
      });
    });
    try {
      await page.goto(`${creatorUrl}/console`);
      await expect(page.locator(".home-card--placeholder")).toHaveCount(count);
      await expect(page.getByRole("button", { name: "뷰티", exact: true })).toBeEnabled();
      if (info.project.name === "mobile-390")
        await page.getByRole("button", { name: "광고주 분석 보기" }).click();
      const selectors = [
        ".creator-home > .console-page-header",
        ".home-search",
        ".home-category-controls",
        ".home-section-head",
        ".home-feed",
        ".home-feed > :first-child",
        ".home-analysis",
        ".home-data-overview",
        ".home-analysis-section",
      ];
      const before = await geometry(page, selectors);
      if (sample === "full") await page.screenshot({ path: test.info().outputPath("loading.png") });
      const buttons = await page.locator(".home-topic-filters button").allTextContents();
      topics.release();
      await expect(page.getByRole("group", { name: "영상 주제" })).toHaveAttribute(
        "aria-busy",
        "false",
      );
      unchanged(before, await geometry(page, selectors));
      expect(await page.locator(".home-topic-filters button").allTextContents()).toEqual(buttons);
      feed.release();
      await expect(page.locator(".home-card--placeholder")).toHaveCount(0);
      unchanged(before, await geometry(page, selectors));
      insights.release();
      await expect(page.locator(".home-analysis:visible")).toHaveAttribute("aria-busy", "false");
      unchanged(before, await geometry(page, selectors));
      await expect(page.locator(".home-feed > .home-card")).toHaveCount(resultCount);
      const after = await geometry(page, selectors);
      if (sample === "full") await page.screenshot({ path: test.info().outputPath("loaded.png") });
      unchanged(before, after);
      const countGap = await page.evaluate(() => {
        const heading = document.querySelector(".home-section-head h3")!;
        const status = document.querySelector(".home-feed-status")!;
        const text = document.createRange();
        text.selectNodeContents(status);
        return {
          actual: text.getBoundingClientRect().left - heading.getBoundingClientRect().right,
          expected: parseFloat(getComputedStyle(heading.parentElement!).columnGap),
        };
      });
      expect(countGap.actual).toBeCloseTo(countGap.expected, 0);
      console.log(
        JSON.stringify({ project: info.project.name, screen: "home", sample, before, after }),
      );
    } finally {
      feed.release();
      topics.release();
      insights.release();
    }
  });
}

for (const sample of ["full", "sparse", "empty", "failure"] as const) {
  test(`탐색 ${sample}: 카드·우측 목록·페이지 버튼이 같은 자리를 유지한다`, async ({
    page,
  }, info) => {
    const advertiser = await fixture(page);
    const pending = gate();
    await page.route("**/api/matching/advertisers/?**", async (route) => {
      await pending.wait;
      const count = Number(new URL(route.request().url()).searchParams.get("limit"));
      if (sample === "failure")
        return route.fulfill({ status: 503, json: { error: "합성 조회 실패" } });
      return route.fulfill({
        json: {
          total: sample === "empty" ? 0 : 14604,
          advertisers: Array.from(
            { length: sample === "full" ? count : sample === "sparse" ? 2 : 0 },
            (_, index) => ({
              ...advertiser,
              id: `layout-${index}`,
              name: index % 2 ? "긴 기업명을 가진 합성 광고주와 홍보 제품의 이름" : "합성 광고주",
              keywords: index % 2 ? ["키워드", "긴 제품 키워드", "세 번째"] : [],
              ppl_videos: 568,
              last_ppl_checked_on: "2026-10-12",
            }),
          ),
        },
      });
    });
    try {
      await page.goto(`${creatorUrl}/console/discover`);
      const count = info.project.name === "mobile-390" ? 6 : 12;
      await expect(page.locator(".advertiser-skeleton")).toHaveCount(count);
      const selectors = [
        ".advertiser-discovery > .console-page-header",
        ".discovery-toolbar",
        ".discovery-list",
        ".discovery-list > .discovery-row",
        ".market-pagination",
        ...(info.project.name === "desktop" ? [".advertiser-overview"] : []),
      ];
      const before = await geometry(page, selectors);
      if (sample === "full") await page.screenshot({ path: test.info().outputPath("loading.png") });
      pending.release();
      await expect(page.getByRole("group", { name: "광고주 목록" })).toHaveAttribute(
        "aria-busy",
        "false",
      );
      await expect(page.locator(".advertiser-row")).toHaveCount(
        sample === "full" ? count : sample === "sparse" ? 2 : 0,
      );
      if (sample === "full" || sample === "sparse") {
        const cards = page.locator(".advertiser-row");
        const short = await cards.nth(0).boundingBox();
        const long = await cards.nth(1).boundingBox();
        expect(long!.height).toBeCloseTo(short!.height, 0);
        const title = cards.nth(1).locator(".advertiser-name");
        expect(await title.evaluate((node) => node.scrollWidth > node.clientWidth)).toBe(true);
        await title.evaluate((node) => {
          node.scrollLeft = node.scrollWidth;
        });
        expect(await title.evaluate((node) => node.scrollLeft)).toBeGreaterThan(0);
      }
      if (sample === "failure")
        await expect(page.locator(".advertiser-discovery").getByRole("alert")).toBeVisible();
      const after = await geometry(page, selectors);
      if (sample === "full") await page.screenshot({ path: test.info().outputPath("loaded.png") });
      unchanged(before, after);
      console.log(
        JSON.stringify({ project: info.project.name, screen: "discover", sample, before, after }),
      );
    } finally {
      pending.release();
    }
  });
}

for (const screen of ["home", "discover"] as const) {
  test(`${screen}: 자바스크립트 도착 전부터 우측 자리와 본문 너비를 유지한다`, async ({
    page,
  }, info) => {
    const advertiser = await fixture(page);
    const scripts = gate();
    const data = gate();
    await page.route(/\/_next\/static\/.*\.js(?:\?.*)?$/, async (route) => {
      await scripts.wait;
      await route.continue();
    });
    await page.route("**/api/matching/advertisers/?**", async (route) => {
      await data.wait;
      const count = Number(new URL(route.request().url()).searchParams.get("limit"));
      await route.fulfill({
        json: {
          advertisers: Array.from({ length: count }, (_, index) => ({
            ...advertiser,
            id: `cold-${index}`,
            keywords: [],
            ppl_videos: 1,
          })),
          total: count,
        },
      });
    });
    await page.route("**/api/matching/home/**", async (route) => {
      await data.wait;
      const url = new URL(route.request().url());
      await route.fulfill({
        json: url.pathname.endsWith("/topics/")
          ? { categories: HOME_CATEGORY_OPTIONS.map((row) => ({ ...row, videos: 1 })) }
          : url.searchParams.get("section") === "feed"
            ? { feed: { items: [] }, total: 0, has_more: false }
            : { market: { videos: 0, advertisers: 0, channels: 0, brands: [] } },
      });
    });
    try {
      await page.goto(`${creatorUrl}/console${screen === "discover" ? "/discover" : ""}`, {
        waitUntil: "commit",
      });
      const selectors = [
        ".console-main",
        ".console-content",
        screen === "discover" ? ".discovery-toolbar" : ".home-search",
        ...(info.project.name === "desktop" ? [".console-context-rail"] : []),
      ];
      await expect(page.locator(selectors[2])).toBeVisible();
      if (info.project.name === "desktop")
        await expect(page.locator(".console-context-fallback")).toBeVisible();
      if (screen === "discover")
        await expect(
          page.locator(".advertiser-skeleton .advertiser-name .skeleton-block").first(),
        ).toBeVisible();
      // Mobile main height includes task rows arriving independently below the feed.
      const flowingHeight =
        info.project.name === "mobile-390" ? [".console-main", ".console-content"] : [];
      const cold = await geometry(page, selectors);
      await page.screenshot({ path: test.info().outputPath("cold-code.png") });
      scripts.release();
      if (info.project.name === "desktop") {
        await expect(page.locator(".console-context-rail .chat-detail-panel")).toBeVisible();
        await expect(page.locator(".console-context-fallback")).toBeHidden();
      } else {
        await expect(page.getByRole("button", { name: "메뉴 열기" })).toBeEnabled();
      }
      unchanged(cold, await geometry(page, selectors), flowingHeight);
      data.release();
      if (screen === "discover")
        await expect(page.locator(".advertiser-row")).toHaveCount(
          info.project.name === "mobile-390" ? 6 : 12,
        );
      else await expect(page.locator(".home-card--placeholder")).toHaveCount(0);
      unchanged(cold, await geometry(page, selectors), flowingHeight);
      await page.screenshot({ path: test.info().outputPath("cold-loaded.png") });
    } finally {
      scripts.release();
      data.release();
    }
  });
}
