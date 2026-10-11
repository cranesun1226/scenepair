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
  feed: { new_24h: 1, items: [video] },
  brands: [],
  new_brands: [],
  keywords: { days: 7, sample: 1, minimum: 30, items: [] },
};

test("홈 카드의 브랜드와 제품은 바로 보이고 광고 정보는 카드 크기를 바꾸지 않고 열린다", async ({
  page,
}) => {
  await creatorLogin(page);
  await page.route("https://i.ytimg.com/**", (route) => route.abort());
  await page.route("**/api/matching/home/**", (route) => route.fulfill({ json: home }));
  await page.route(`**/api/matching/advertisers/${brand.id}/`, (route) =>
    route.fulfill({ json: { advertiser: brand } }),
  );
  await page.goto(`${creatorUrl}/console`);
  const card = page.locator('.home-card[data-video-id="ABCDEFGHIJK"]');
  await expect(card.getByText(brand.products, { exact: true })).toBeVisible();
  const media = card.locator(".home-card-media");
  await expect(media.locator("img")).toHaveCount(0);
  // A failed image still leaves a usable thumbnail and keeps its source link inside it.
  await expect
    .poll(async () => {
      const thumbnail = await media.locator(".home-card-open").boundingBox();
      const source = await media.getByRole("link", { name: /PPL 영상 보기/ }).boundingBox();
      return Boolean(
        thumbnail &&
        source &&
        thumbnail.width > 0 &&
        thumbnail.height > 0 &&
        source.x >= thumbnail.x &&
        source.y >= thumbnail.y &&
        source.x + source.width <= thumbnail.x + thumbnail.width &&
        source.y + source.height <= thumbnail.y + thumbnail.height,
      );
    })
    .toBe(true);
  const select = card.getByRole("button", { name: `${brand.name} 상세 보기`, exact: true });
  await expect(select).toBeVisible();
  const information = card.getByRole("button", { name: "광고 정보·출처", exact: true });
  const heightBefore = (await card.boundingBox())!.height;
  await information.focus();
  await information.press("Enter");
  const dialog = page.getByRole("dialog", { name: "광고 정보·출처", exact: true });
  await expect
    .poll(() => dialog.evaluate((element) => element.contains(document.activeElement)))
    .toBe(true);
  await expect(dialog.getByText("자외선 차단", { exact: true })).toBeVisible();
  await expect(dialog.getByRole("link", { name: /영상 설명 · example.test/ })).toHaveAttribute(
    "href",
    "https://example.test/product",
  );
  expect((await card.boundingBox())!.height).toBeCloseTo(heightBefore, 0);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(information).toBeFocused();
  await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toHaveCount(0);
  await select.press("Enter");
  const detail = page.getByRole("dialog", { name: "광고주 상세", exact: true });
  await expect(detail).toContainText(brand.name);
  await detail.getByRole("button", { name: "홈으로 돌아가기", exact: true }).click();
  await expect(select).toBeFocused();
  await media.locator(".home-card-open").click();
  await expect(detail).toContainText(brand.name);
  await detail.getByRole("button", { name: "홈으로 돌아가기", exact: true }).click();
});

test("추가 광고주를 펼치면 마지막 브랜드까지 선택하고 원래 목록으로 돌아올 수 있다", async ({
  page,
}) => {
  await creatorLogin(page);
  const advertisers = Array.from({ length: 7 }, (_, index) => ({
    ...video.advertisers![0],
    id: `11111111-1111-4111-8111-${String(index + 1).padStart(12, "0")}`,
    name: `합성 브랜드 ${index + 1}`,
    promoted_names: [`합성 브랜드 ${index + 1}`],
    products: [`합성 제품 ${index + 1}`],
  }));
  const data = { ...home, feed: { ...home.feed, items: [{ ...video, advertisers }] } };
  await page.route("**/api/matching/home/**", (route) => route.fulfill({ json: data }));
  const last = advertisers.at(-1)!;
  await page.route(`**/api/matching/advertisers/${last.id}/`, (route) =>
    route.fulfill({ json: { advertiser: { ...brand, ...last, products: last.products[0] } } }),
  );
  await page.goto(`${creatorUrl}/console`);
  const card = page.locator('.home-card[data-video-id="ABCDEFGHIJK"]');
  await expect(card.getByText("합성 제품 1", { exact: true })).toBeVisible();
  await expect(card.getByText("합성 제품 2", { exact: true })).toBeVisible();
  const lastBrand = card.getByRole("button", { name: `${last.name} 상세 보기`, exact: true });
  await expect(lastBrand).toBeHidden();
  await card.getByText("다른 광고주 5곳 보기", { exact: true }).click();
  await expect(lastBrand).toBeVisible();
  await lastBrand.click();
  const detail = page.getByRole("dialog", { name: "광고주 상세", exact: true });
  await expect(detail).toContainText(last.name);
  await detail.getByRole("button", { name: "홈으로 돌아가기", exact: true }).click();
  await expect(lastBrand).toBeFocused();
  await card.getByRole("button", { name: "광고 정보·출처", exact: true }).click();
  const information = page.getByRole("dialog", { name: "광고 정보·출처", exact: true });
  await expect(
    information.getByRole("list", { name: "영상 속 광고 정보" }).locator(":scope > li"),
  ).toHaveCount(7);
  await information.getByRole("button", { name: "닫기", exact: true }).click();
});
