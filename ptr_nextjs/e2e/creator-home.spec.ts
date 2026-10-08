import { expect, test } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
import type { Advertiser, CreatorHomeData } from "../src/lib/matching-api";

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

async function homeFixture(page: import("@playwright/test").Page) {
  const { advertisers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json()) as { advertisers: Advertiser[] };
  const brand = advertisers.find((item) => item.eligible && !item.contact_thread)!;
  expect(brand).toBeTruthy();
  const advertiser = { id: brand.id, name: brand.name, logo_url: brand.logo_url };
  const today = new Date().toISOString().slice(0, 10);
  const data: CreatorHomeData = {
    updated_at: new Date().toISOString(),
    window_days: 7,
    feed: {
      new_24h: 1,
      items: [
        {
          source: "YOUTUBE",
          source_label: "YouTube 영상",
          url: "https://www.youtube.com/watch?v=ABCDEFGHIJK",
          title: "합성 홈 PPL 영상",
          channel_name: "합성 채널",
          published_on: today,
          checked_on: today,
          product: "합성 세럼",
          confirmed_at: new Date().toISOString(),
          advertiser,
        },
      ],
    },
    brands: [{ advertiser, videos: 3, channels: 2, last_checked_on: today }],
    new_brands: [{ advertiser, first_checked_on: today }],
  };
  await page.route("**/api/matching/home/", (route) => route.fulfill({ json: data }));
  return brand;
}

test("인플루언서는 홈에서 시작하고 새로 확인된 PPL에서 제안까지 이어간다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const brand = await homeFixture(page);
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.getByRole("heading", { name: "오늘의 PPL" })).toBeVisible();
  await expect(home).toContainText("최근 24시간 새로 확인 1편");
  await expect(page.getByRole("button", { name: "홈", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expect(home.getByRole("link", { name: "PPL 영상 보기: 합성 홈 PPL 영상" })).toHaveAttribute(
    "target",
    "_blank",
  );
  await expect(home.getByRole("heading", { name: "이번 주 PPL이 많은 브랜드" })).toBeVisible();
  await expect(home.getByRole("heading", { name: "포투런에 새로 등장한 브랜드" })).toBeVisible();
  const card = home.locator(".home-card").filter({ hasText: "합성 홈 PPL 영상" });
  await card.getByRole("button", { name: new RegExp(`${brand.name}.*상세 보기`) }).click();
  await expect(page).toHaveURL(new RegExp(`advertiser=${brand.id}`));
  const panel = page.getByRole("dialog", { name: "광고주 상세" });
  await expect(panel.getByRole("button", { name: "홈으로 돌아가기" })).toBeVisible();
  await expect(card).toHaveAttribute("data-selected", "true");
  await panel.getByRole("button", { name: "이 브랜드에 제안하기" }).click();
  await expect(page).toHaveURL(/\/console\/discover/);
  // 제안 작성 창까지만 열고 보내지 않는다.
  await expect(
    page.getByRole("dialog", { name: new RegExp(`${brand.name}에 역제안`) }),
  ).toBeVisible();
  await expect.poll(() => new URL(page.url()).searchParams.has("propose")).toBe(false);
  for (const width of [320, 390, 768, 1440]) {
    await page.goto(`${creatorUrl}/console`);
    await page.setViewportSize({ width, height: 900 });
    await expect(home.locator(".home-card").first()).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
  }
});

test("홈 이전의 대화 주소와 채팅 경로는 채팅을 연다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await page.goto(`${creatorUrl}/console?thread=offer:00000000-0000-0000-0000-000000000000`);
  await expect(page.getByRole("button", { name: "채팅", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expect(page.getByRole("region", { name: "홈" })).toHaveCount(0);
  await page.goto(`${creatorUrl}/console/chat`);
  await expect(page.getByRole("button", { name: "채팅", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await page.getByRole("button", { name: "홈", exact: true }).click();
  await expect.poll(() => new URL(page.url()).pathname).toBe("/console");
  await expect(page.getByRole("region", { name: "홈" })).toBeVisible();
});

test("홈 집계가 실패해도 다시 불러올 수 있다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  let fail = true;
  await page.route("**/api/matching/home/", (route) =>
    fail ? route.fulfill({ status: 503, json: { error: "UNAVAILABLE" } }) : route.fallback(),
  );
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.getByRole("alert")).toBeVisible();
  fail = false;
  await home.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(home.getByRole("alert")).toHaveCount(0);
  await expect(home).toContainText("최근 24시간 새로 확인");
});
