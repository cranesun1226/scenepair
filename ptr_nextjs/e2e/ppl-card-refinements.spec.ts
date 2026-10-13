import { expect, test } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
import type { Advertiser, CreatorHomeData, PplVideo } from "../src/lib/matching-api";

const brand: Advertiser = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "합성 선케어",
  website: "https://example.test",
  description: "합성 브랜드 소개",
  products: "산뜻한 선크림",
  logo_url: null,
  eligible: true,
  evidence: [],
};
const video: PplVideo = {
  source: "YOUTUBE",
  source_label: "YouTube 영상",
  video_id: "ABCDEFGHIJK",
  url: "https://www.youtube.com/watch?v=ABCDEFGHIJK",
  title: "합성 제품 소개 영상",
  channel_name: "합성 채널",
  published_on: "2026-10-01",
  checked_on: "2026-10-02",
  confirmed_at: "2026-10-02T00:00:00Z",
  advertiser: brand,
  advertisers: [
    {
      ...brand,
      promoted_names: [brand.name],
      products: [brand.products],
      keywords: ["자외선 차단", "야외 활동"],
      source_links: [{ url: "https://example.test/product", source: "DESCRIPTION" }],
    },
  ],
};

const home: CreatorHomeData = {
  updated_at: new Date().toISOString(),
  window_days: 7,
  feed: { items: [video] },
};

for (const count of [1, 2, 7]) {
  test(`홍보 대상 ${count}개도 홈 카드는 간결하고 상세에서 모두 탐색할 수 있다`, async ({
    page,
  }) => {
    await creatorLogin(page);
    await page.route("https://i.ytimg.com/**", (route) => route.abort());
    const advertisers = Array.from({ length: count }, (_, index) => ({
      ...video.advertisers![0],
      id: `11111111-1111-4111-8111-${String(index + 1).padStart(12, "0")}`,
      name: `합성 브랜드 ${index + 1}`,
      promoted_names: [`합성 브랜드 ${index + 1}`],
      products: [`합성 제품 ${index + 1}`],
    }));
    const last = advertisers.at(-1)!;
    await page.route("**/api/matching/home/**", (route) =>
      route.fulfill({
        json: { ...home, feed: { items: [{ ...video, advertisers }] } },
      }),
    );
    await page.route(`**/api/matching/advertisers/${last.id}/`, (route) =>
      route.fulfill({
        json: { advertiser: { ...brand, ...last, products: last.products[0] } },
      }),
    );
    await page.goto(`${creatorUrl}/console`);
    const card = page.locator('.home-card[data-video-id="ABCDEFGHIJK"]');
    await expect(
      card.getByRole("button", { name: `${advertisers[0].name} 상세 보기`, exact: true }),
    ).toBeVisible();
    await expect(card.getByText(advertisers[0].products[0], { exact: true })).toHaveCount(0);
    await expect(card.locator("img")).toHaveCount(0);
    const information = card.locator(".home-card-open");
    await information.focus();
    await information.press("Enter");
    const dialog = page.getByRole("dialog", { name: "영상 속 광고", exact: true });
    await expect
      .poll(() => dialog.evaluate((element) => element.contains(document.activeElement)))
      .toBe(true);
    await expect(
      dialog.getByRole("list", { name: "영상 속 홍보 대상" }).locator(":scope > li"),
    ).toHaveCount(count);
    await expect(dialog.getByText(last.products[0], { exact: true })).toBeVisible();
    await expect(dialog.getByRole("link", { name: /YouTube에서 원본 보기/ })).toHaveAttribute(
      "href",
      video.url,
    );
    await expect(
      dialog.getByRole("link", { name: /영상 설명 · example.test/ }).first(),
    ).toHaveAttribute("href", "https://example.test/product");
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(information).toBeFocused();
    await card.locator(".home-card-open").click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: `${last.name} 상세 보기`, exact: true }).click();
    await expect(dialog).toHaveCount(0);
    const detail = page.getByRole("dialog", { name: "광고주 상세", exact: true });
    await expect(detail).toContainText(last.name);
    await detail.getByRole("button", { name: "홈으로 돌아가기", exact: true }).click();
    await expect(information).toBeFocused();
    await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toHaveCount(0);
    const tag = card.getByRole("button", { name: `${last.name} 상세 보기`, exact: true });
    await tag.focus();
    await tag.press("Enter");
    await expect(dialog).toHaveCount(0);
    await expect(detail).toContainText(last.name);
    await detail.getByRole("button", { name: "홈으로 돌아가기", exact: true }).click();
    await expect(tag).toBeFocused();
    const tags = card.locator(".home-card-tags");
    const positions = await tags
      .locator("button")
      .evaluateAll((buttons) => buttons.map((button) => button.getBoundingClientRect().top));
    expect(new Set(positions).size).toBe(1);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
  });
}

test("출처와 제품이 없는 영상도 상세가 열리고 중복 홍보명은 표시하지 않는다", async ({ page }) => {
  await creatorLogin(page);
  const item = {
    ...video,
    advertisers: [
      { ...video.advertisers![0], products: [brand.name], keywords: [], source_links: [] },
    ],
  };
  await page.route("**/api/matching/home/**", (route) =>
    route.fulfill({ json: { ...home, feed: { items: [item] } } }),
  );
  await page.goto(`${creatorUrl}/console`);
  await page.locator(".home-card-open").click();
  const dialog = page.getByRole("dialog", { name: "영상 속 광고", exact: true });
  await expect(dialog.getByText(brand.name, { exact: true })).toHaveCount(1);
  await expect(dialog.getByRole("list", { name: "영상에 안내된 링크" })).toHaveCount(0);
  await expect(dialog.getByRole("link", { name: /YouTube에서 원본 보기/ })).toBeVisible();
  await expect(dialog.getByRole("link", { name: /영상 설명|제작자 댓글/ })).toHaveCount(0);
  await dialog.getByRole("button", { name: "닫기", exact: true }).click();
  await expect(page.locator(".home-card-open")).toBeFocused();
});

test("영상 패널 내부 클릭은 유지되고 배경 클릭은 홈의 원래 카드로 돌아간다", async ({ page }) => {
  await creatorLogin(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.route("**/api/matching/home/**", (route) => route.fulfill({ json: home }));
  await page.goto(`${creatorUrl}/console`);
  const origin = page.locator(".home-card-open");
  await origin.click();
  const dialog = page.getByRole("dialog", { name: "영상 속 광고", exact: true });
  await dialog.getByRole("heading", { name: "영상 속 광고", exact: true }).click();
  await expect(dialog).toBeVisible();
  const card = await dialog.locator(".dialog-card").boundingBox();
  await page.mouse.move(card!.x + 30, card!.y + 25);
  await page.mouse.down();
  await page.mouse.move(20, 25);
  await page.mouse.up();
  await expect(dialog).toBeVisible();
  await dialog.click({ position: { x: 20, y: 25 } });
  await expect(dialog).toHaveCount(0);
  await expect(origin).toBeFocused();
  await expect(page.getByRole("region", { name: "홈", exact: true })).toBeVisible();
});
