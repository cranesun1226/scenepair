import { expect, test } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
import type { Advertiser, AdvertisingEvidence } from "../src/lib/matching-api";

const evidence: AdvertisingEvidence[] = Array.from({ length: 11 }, (_, index) => ({
  source: "YOUTUBE",
  source_label: "YouTube 영상",
  video_id: `QA${String(index).padStart(9, "0")}`,
  url: `https://www.youtube.com/watch?v=QA${String(index).padStart(9, "0")}`,
  title: `합성 PPL 영상 ${index + 1}: 긴 제목에서도 영상 썸네일과 설명을 편안하게 읽을 수 있어요`,
  channel_name: "합성 채널",
  published_on: "2026-10-01",
  checked_on: "2026-10-02",
  source_links: [{ url: "https://example.test/product", source: "DESCRIPTION" }],
}));
const first: Advertiser = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "합성 첫 브랜드",
  website: "https://example.test",
  description: "합성 브랜드 소개",
  products: "합성 제품",
  logo_url: null,
  eligible: true,
  evidence,
};
const second: Advertiser = {
  ...first,
  id: "22222222-2222-4222-8222-222222222222",
  name: "합성 두 번째 브랜드",
  eligible: false,
  contact_thread: { kind: "inquiry", id: "33333333-3333-4333-8333-333333333333" },
};

test("광고주 상세는 짧은 이력부터 펼치고 접어도 초점과 다음 행동을 유지한다", async ({ page }) => {
  await creatorLogin(page);
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) =>
    route.fulfill({ json: { advertisers: [first, second], total: 2 } }),
  );
  for (const advertiser of [first, second]) {
    await page.route(`**/api/matching/advertisers/${advertiser.id}/`, (route) =>
      route.fulfill({ json: { advertiser } }),
    );
  }
  await page.goto(`${creatorUrl}/console/discover`);
  await page.getByRole("button", { name: `${first.name} 상세 보기`, exact: true }).click();
  const panel = page.getByRole("dialog", { name: "광고주 상세", exact: true });
  const history = panel.getByRole("region", { name: "확인된 광고 이력", exact: true });
  const items = history.locator(":scope > ul > li");
  const more = history.getByRole("button", { name: /광고 이력/ });
  await expect(items).toHaveCount(3);
  await expect(more).toHaveAttribute("aria-expanded", "false");
  const proposal = panel.getByRole("button", { name: "이 광고주에게 제안하기", exact: true });
  await expect(proposal).toBeEnabled();
  await expect(proposal).toBeInViewport();
  const thumbnail = await history.locator(".advertiser-thumb").first().boundingBox();
  expect(thumbnail).toBeTruthy();
  expect(thumbnail!.width / thumbnail!.height).toBeCloseTo(16 / 9, 1);
  await more.focus();
  await more.press("Enter");
  await expect(items).toHaveCount(8);
  await expect(more).toBeFocused();
  await history.getByRole("button", { name: "접기", exact: true }).click();
  await expect(items).toHaveCount(3);
  await expect(more).toBeFocused();
  await more.press("Enter");
  await more.press("Enter");
  await expect(items).toHaveCount(11);
  await expect(more).toHaveText("광고 이력 접기");
  await expect(more).toBeFocused();
  await more.press("Enter");
  await expect(items).toHaveCount(3);
  await expect(more).toBeFocused();
  await more.press("Enter");
  await panel.getByRole("button", { name: "목록으로 돌아가기", exact: true }).click();
  await page.getByRole("button", { name: `${second.name} 상세 보기`, exact: true }).click();
  await expect(items).toHaveCount(3);
  const resume = panel.getByRole("button", { name: "대화 이어가기", exact: true });
  await expect(resume).toBeEnabled();
  await expect(resume).toBeInViewport();
  await expect(panel).not.toContainText("포투런이 전달");
  await expect(panel).not.toContainText("지금은 이 기업에 제안을 전달할 수 없어요.");
});

for (const width of [320, 390, 768, 1440]) {
  test(`광고주 중심 탐색은 채널 없이 상세를 읽고 제안 단계에서 연결을 안내한다 (${width})`, async ({
    page,
  }) => {
    await creatorLogin(page);
    await page.setViewportSize({ width, height: 900 });
    await page.route("**/api/channels/", (route) => route.fulfill({ json: { channels: [] } }));
    await page.route(/\/api\/matching\/advertisers\/\?/, (route) =>
      route.fulfill({ json: { advertisers: [first], total: 1 } }),
    );
    await page.route(`**/api/matching/advertisers/${first.id}/`, (route) =>
      route.fulfill({ json: { advertiser: first } }),
    );
    let videoRequests = 0;
    page.on("request", (request) => {
      if (request.url().includes("/api/matching/videos/")) videoRequests++;
    });
    await page.goto(`${creatorUrl}/console/discover?q=합성`);
    const market = page.locator(".advertiser-discovery:visible");
    await expect(market.getByRole("button", { name: "PPL 영상", exact: true })).toHaveCount(0);
    await expect(market.getByRole("combobox", { name: /제안 채널/ })).toHaveCount(0);
    await expect(page.getByRole("dialog", { name: "광고주 상세", exact: true })).toHaveCount(0);
    if (width === 1440)
      await expect(
        page.getByRole("dialog", { name: "광고주 둘러보기", exact: true }),
      ).toBeVisible();
    const sorting = market.getByRole("group", { name: "광고주 정렬" });
    await expect(sorting.getByRole("button")).toHaveCount(3);
    await sorting.getByRole("button", { name: "PPL 영상 많은 순", exact: true }).click();
    await expect(
      sorting.getByRole("button", { name: "PPL 영상 많은 순", exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(page).toHaveURL(/sort=videos/);
    const row = market.locator(".advertiser-row");
    await expect(row).not.toContainText(first.products);
    await expect(row.locator("img")).toHaveCount(0);
    await expect(row.getByText("PPL 영상", { exact: true })).toBeVisible();
    const action = row;
    await action.click();
    const panel = page.getByRole("dialog", { name: "광고주 상세", exact: true });
    await expect(panel.getByRole("region", { name: "확인된 광고 이력" })).toBeVisible();
    await panel.getByRole("button", { name: "이 광고주에게 제안하기", exact: true }).click();
    const proposal = page.getByRole("dialog", { name: `${first.name}에 제안하기`, exact: true });
    await expect(
      proposal.getByRole("button", { name: "YouTube 채널 연결", exact: true }),
    ).toBeVisible();
    await proposal.getByRole("button", { name: "닫기", exact: true }).click();
    await panel.getByRole("button", { name: "목록으로 돌아가기", exact: true }).click();
    await expect(panel).toHaveCount(0);
    await expect(action).toBeFocused();
    await expect(market.getByRole("textbox", { name: "기업 검색" })).toHaveValue("합성");
    expect(new URL(page.url()).searchParams.get("q")).toBe("합성");
    expect(videoRequests).toBe(0);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
  });
}

test("이전 탐색 영상 링크는 검색어를 보존해 홈으로 이동한다", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/console/discover?show=videos&q=선크림`);
  await expect(page).toHaveURL(/\/console\?home_q=/);
  expect(new URL(page.url()).searchParams.get("home_q")).toBe("선크림");
  await expect(page.locator(".advertiser-discovery:visible")).toHaveCount(0);
});

test("광고주 카드는 긴 이름과 빈 태그에도 높이를 맞추고 키보드로 선택한다", async ({ page }) => {
  await creatorLogin(page);
  const long = {
    ...second,
    name: "합성 광고주 아주 긴 이름의 브랜드와 홍보 제품 이름",
    keywords: ["생활", "가전", "주방"],
  };
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) =>
    route.fulfill({ json: { advertisers: [first, long], total: 2 } }),
  );
  await page.route(`**/api/matching/advertisers/${long.id}/`, (route) =>
    route.fulfill({ json: { advertiser: long } }),
  );
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${creatorUrl}/console/discover`);
    const cards = page.locator(".advertiser-row");
    await expect(cards).toHaveCount(2);
    const heights = await cards.evaluateAll((nodes) =>
      nodes.map((node) => node.getBoundingClientRect().height),
    );
    expect(Math.max(...heights) - Math.min(...heights)).toBeLessThanOrEqual(1);
    const title = cards.last().locator(".advertiser-name");
    await expect(title).toHaveCSS("white-space", "nowrap");
    await title.evaluate((node) => {
      node.scrollLeft = node.scrollWidth;
    });
    expect(await title.evaluate((node) => node.scrollLeft)).toBeGreaterThan(0);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
    await cards.last().focus();
    await cards.last().press("Enter");
    await expect(cards.last()).toHaveAttribute("aria-pressed", "true");
    const panel = page.getByRole("dialog", { name: "광고주 상세", exact: true });
    await panel.getByRole("button", { name: "목록으로 돌아가기", exact: true }).click();
    await expect(cards.last()).toBeFocused();
    await expect(cards.last()).toHaveAttribute("aria-pressed", "false");
  }
});

test("광고주 페이지 크기는 모바일과 PC에 맞춰 요청과 페이지 수를 함께 바꾼다", async ({ page }) => {
  await creatorLogin(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const rows = Array.from({ length: 25 }, (_, index) => ({
    ...first,
    id: `brand-${index}`,
    name: `합성 광고주 ${index}`,
  }));
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) => {
    const query = new URL(route.request().url()).searchParams;
    const offset = Number(query.get("offset"));
    const limit = Number(query.get("limit"));
    return route.fulfill({
      json: { advertisers: rows.slice(offset, offset + limit), total: rows.length },
    });
  });
  await page.goto(`${creatorUrl}/console/discover`);
  const cards = page.locator(".advertiser-row");
  const pagination = page.getByRole("navigation", { name: "탐색 페이지" });
  await expect(cards).toHaveCount(6);
  await expect(pagination).toContainText("1 / 5");
  await pagination.getByRole("button", { name: "다음", exact: true }).click();
  await expect(cards.first()).toContainText("합성 광고주 6");
  await expect(pagination).toContainText("2 / 5");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(cards).toHaveCount(12);
  await expect(cards.first()).toContainText("합성 광고주 0");
  await expect(pagination).toContainText("1 / 3");
  await pagination.getByRole("button", { name: "다음", exact: true }).click();
  await expect(cards.first()).toContainText("합성 광고주 12");
  await expect(pagination).toContainText("2 / 3");
});
