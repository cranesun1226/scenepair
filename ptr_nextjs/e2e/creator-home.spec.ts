import { expect, test, type Page } from "@playwright/test";
import { creatorLogin, creatorUrl, openChat } from "./qa";
import type { Advertiser, CreatorHomeData } from "../src/lib/matching-api";

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

async function navigationButton(page: Page, name: string) {
  const button = page.getByRole("navigation").getByRole("button", { name, exact: true });
  if (!(await button.isVisible())) {
    const menu = page.getByRole("button", { name: "메뉴 열기", exact: true });
    if (await menu.isVisible()) await menu.click();
    else {
      await page.getByRole("button", { name: "대화 더보기", exact: true }).click();
      await page.getByRole("menuitem", { name: "전체 메뉴", exact: true }).click();
    }
  }
  await expect(button).toBeVisible();
  return button;
}

async function expectCurrentTab(page: Page, name: string) {
  await expect(await navigationButton(page, name)).toHaveAttribute("aria-current", "page");
  const close = page.getByRole("button", { name: "메뉴 닫기", exact: true });
  if (await close.isVisible()) {
    // 드로어 오른쪽의 배경을 눌러 닫고 본문 흐름을 이어간다.
    await close.click({ position: { x: page.viewportSize()!.width - 8, y: 8 } });
    await expect(close).toHaveCount(0);
  }
}

async function homeFixture(page: Page) {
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
          keywords: ["합성 선크림", "자외선 차단제"],
          confirmed_at: new Date().toISOString(),
          advertiser,
        },
      ],
    },
    brands: [{ advertiser, videos: 3, channels: 2, last_checked_on: today }],
    new_brands: [{ advertiser, first_checked_on: today }],
    keywords: {
      days: 7,
      sample: 40,
      minimum: 30,
      items: [
        { keyword: "합성 선크림", videos: 12 },
        { keyword: "가계부 앱", videos: 6 },
      ],
    },
  };
  await page.route("**/api/matching/home/", (route) => route.fulfill({ json: data }));
  return { brand, data };
}

test("인플루언서는 홈에서 시작하고 새로 확인된 PPL에서 제안까지 이어간다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { brand } = await homeFixture(page);
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.getByRole("heading", { name: "새로 확인된 PPL", exact: true })).toBeVisible();
  await expect(home).not.toContainText("최근 24시간");
  await expect(home.getByRole("button", { name: "광고주 탐색", exact: true })).toBeVisible();
  await expectCurrentTab(page, "홈");
  await expect(home.getByRole("link", { name: "PPL 영상 보기: 합성 홈 PPL 영상" })).toHaveAttribute(
    "target",
    "_blank",
  );
  await expect(home.getByRole("link", { name: "PPL 영상 보기: 합성 홈 PPL 영상" })).toContainText(
    "YouTube",
  );
  await expect(home.getByRole("heading", { name: "이번 주 PPL이 많은 브랜드" })).toBeVisible();
  await expect(home.getByRole("heading", { name: "포투런에 새로 등장한 브랜드" })).toBeVisible();
  const card = home.locator(".home-card").filter({ hasText: "합성 홈 PPL 영상" });
  // 썸네일 면을 눌러도 서비스 안에서 광고주 상세가 열리고 새 탭은 열리지 않는다.
  await card.locator(".home-card-open").click();
  await expect(page).toHaveURL(new RegExp(`advertiser=${brand.id}`));
  await expect(page.getByRole("dialog", { name: "광고주 상세" })).toBeVisible();
  await page
    .getByRole("dialog", { name: "광고주 상세" })
    .getByRole("button", { name: "홈으로 돌아가기" })
    .click();
  await expect(page).not.toHaveURL(/advertiser=/);
  await card.getByRole("button", { name: `${brand.name} 제안하기` }).click();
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
  // 홈 기록에는 일회성 제안 의도가 남지 않아, 돌아와서 탐색을 다시 열어도 제안 창이 뜨지 않는다.
  const proposal = page.getByRole("dialog", { name: new RegExp(`${brand.name}에 역제안`) });
  await proposal.getByRole("button", { name: "닫기", exact: true }).click();
  await page.goBack();
  await expect.poll(() => new URL(page.url()).pathname).toBe("/console");
  expect(new URL(page.url()).searchParams.has("propose")).toBe(false);
  // 뒤로 가기는 선택했던 홈 상세를 복원한다. 이를 닫은 뒤 메뉴로 탐색한다.
  await expect.poll(() => new URL(page.url()).searchParams.get("advertiser")).toBe(brand.id);
  await expect(panel).toBeVisible();
  await panel.getByRole("button", { name: "홈으로 돌아가기" }).click();
  await expect.poll(() => new URL(page.url()).searchParams.has("advertiser")).toBe(false);
  await expect(card).not.toHaveAttribute("data-selected", "true");
  await expect(panel.getByRole("button", { name: "홈으로 돌아가기" })).toHaveCount(0);
  await expect(page.locator("dialog:modal")).toHaveCount(0);
  await expect
    .poll(() =>
      page.evaluate(() => !!document.activeElement?.closest('dialog[aria-label="광고주 상세"]')),
    )
    .toBe(false);
  await (await navigationButton(page, "탐색")).click();
  await expect(page.locator(".advertiser-row").first()).toBeVisible();
  await expect(proposal).toHaveCount(0);
  for (const width of [320, 390, 768, 1440]) {
    await page.goto(`${creatorUrl}/console`);
    await page.setViewportSize({ width, height: 900 });
    await expect(home.locator(".home-card").first()).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
  }
});

test("홈 상단은 제목만 두고 빈 검색은 안내한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  data.feed.new_24h = 0;
  data.feed.items[0].checked_on = "2026-10-01";
  await page.route("**/api/matching/home/", (route) => route.fulfill({ json: data }));
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home).not.toContainText("마지막 확인");
  await expect(home).not.toContainText("24시간");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  await expect(home.getByText("검색어를 입력해 주세요")).toBeVisible();
  await expect(home.getByRole("textbox", { name: "브랜드·제품·키워드 검색" })).toBeFocused();
  expect(new URL(page.url()).pathname).toBe("/console");
});

test("홈 이전의 대화 주소와 채팅 경로는 채팅을 연다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await openChat(page, "QA 조건 협의 · 양측 승인");
  const thread = new URL(page.url()).searchParams.get("thread");
  expect(thread).toBeTruthy();
  await page.goto(`${creatorUrl}/console?${new URLSearchParams({ thread: thread! })}`);
  await expect(page.getByRole("region", { name: "채팅방" })).toBeVisible();
  if (page.viewportSize()!.width < 921) {
    await expect(page.getByRole("button", { name: "메뉴 열기", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "대화 더보기", exact: true })).toBeVisible();
  }
  await expectCurrentTab(page, "채팅");
  await expect(page.getByRole("region", { name: "홈" })).toHaveCount(0);
  await page.goto(`${creatorUrl}/console/chat`);
  await expectCurrentTab(page, "채팅");
  await (await navigationButton(page, "홈")).click();
  await expect.poll(() => new URL(page.url()).pathname).toBe("/console");
  await expect(page.getByRole("region", { name: "홈" })).toBeVisible();
});

test("존재하지 않는 대화 주소에서도 메뉴로 홈에 돌아간다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await page.goto(`${creatorUrl}/console?thread=offer:00000000-0000-0000-0000-000000000000`);
  await expect(
    page.getByRole("region", { name: "채팅", exact: true }).getByRole("alert"),
  ).toBeVisible();
  if (page.viewportSize()!.width < 921)
    await expect(page.getByRole("button", { name: "메뉴 열기", exact: true })).toBeVisible();
  await expectCurrentTab(page, "채팅");
  await (await navigationButton(page, "홈")).click();
  await expect.poll(() => new URL(page.url()).pathname).toBe("/console");
  expect(new URL(page.url()).searchParams.has("thread")).toBe(false);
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
  await expect(home.getByRole("heading", { name: "새로 확인된 PPL", exact: true })).toBeVisible();
});

test("홈의 키워드와 검색창은 탐색 결과로 이어지고 일치 이유를 보인다", async ({ page }, info) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { brand, data } = await homeFixture(page);
  const video = data.feed.items[0];
  await page.route(/\/api\/matching\/videos\/\?/, (route) => {
    const query = new URL(route.request().url()).searchParams.get("q");
    return route.fulfill({
      json: {
        videos: query === "합성 선크림" ? [video] : [],
        total: query === "합성 선크림" ? 1 : 0,
      },
    });
  });
  await page.route(/\/api\/matching\/advertisers\/\?/, async (route) => {
    // 합성 키워드는 격리 DB에 없으므로 검색어를 뺀 실제 목록에 일치 결과를 입힌다.
    const url = new URL(route.request().url());
    url.searchParams.delete("keyword");
    const response = await route.fetch({ url: url.href });
    const json = await response.json();
    json.advertisers = json.advertisers.map((item: Advertiser) =>
      item.id === brand.id
        ? { ...item, keywords: ["합성 선크림"], match: { field: "keyword", value: "합성 선크림" } }
        : item,
    );
    return route.fulfill({ response, json });
  });
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.getByRole("heading", { name: "이번 주 많이 나온 키워드" })).toBeVisible();
  await expect(home).toContainText("영상 40편 기준");
  await page.screenshot({ path: info.outputPath("home-keywords.png"), fullPage: true });
  await home.getByRole("button", { name: /합성 선크림/ }).click();
  await expect(page).toHaveURL(/\/console\/discover/);
  await expect.poll(() => new URL(page.url()).searchParams.get("show")).toBe("videos");
  const market = page.locator(".advertiser-discovery:visible");
  await expect(market.getByRole("radio", { name: "PPL 영상" })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await expect(market).toContainText("PPL 영상 1편");
  const videos = market.getByRole("list", { name: "PPL 영상 목록" });
  await expect(videos.getByText("합성 홈 PPL 영상")).toBeVisible();
  await expect(videos.getByRole("list", { name: "홍보 대상 키워드" }).first()).toContainText(
    "자외선 차단제",
  );
  await page.screenshot({ path: info.outputPath("discover-videos.png"), fullPage: true });
  await market.getByRole("radio", { name: "광고주" }).click();
  await expect.poll(() => new URL(page.url()).searchParams.has("show")).toBe(false);
  const row = market.locator(".advertiser-row").filter({ hasText: brand.name });
  await expect(row).toContainText("키워드 '합성 선크림' 일치");
  await expect(row.getByRole("list", { name: "홍보 대상 키워드" })).toContainText("합성 선크림");
  await page.screenshot({ path: info.outputPath("discover-match.png"), fullPage: true });
  await page.goto(`${creatorUrl}/console`);
  await home
    .getByRole("searchbox")
    .or(home.getByRole("textbox", { name: "브랜드·제품·키워드 검색" }))
    .fill("없는 검색어");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe("없는 검색어");
  await market.getByRole("radio", { name: "PPL 영상" }).click();
  await expect(market).toContainText("포투런이 확인한 PPL 중에는 아직 없어요");
});

test("한 영상의 여러 광고주는 썸네일을 공유하고 각각 상세를 연다", async ({ page }, info) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { brand, data } = await homeFixture(page);
  const other = {
    ...brand,
    id: "11111111-1111-4111-8111-111111111111",
    name: "아정당 모바일",
    origin: "YOUTUBE" as const,
    website: "",
    logo_url: null,
    evidence: [],
  };
  await page.route(`**/api/matching/advertisers/${other.id}/`, (route) =>
    route.fulfill({ json: { advertiser: other } }),
  );
  data.feed.items[0].video_id = "ABCDEFGHIJK";
  data.feed.items[0].advertisers = [
    {
      id: brand.id,
      name: brand.name,
      logo_url: null,
      promoted_names: [brand.name],
      products: ["인터넷 결합"],
      keywords: ["통신비 지원"],
      source_links: [{ url: "https://advertiser.example/internet", source: "DESCRIPTION" }],
    },
    {
      id: other.id,
      name: other.name,
      logo_url: null,
      origin: "YOUTUBE",
      promoted_names: [other.name],
      products: ["휴대폰"],
      keywords: ["휴대폰 혜택"],
      source_links: [{ url: "https://advertiser.example/mobile", source: "CREATOR_COMMENT" }],
    },
  ];
  await page.route("**/api/matching/home/", (route) => route.fulfill({ json: data }));
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  const card = home.locator('.home-card[data-video-id="ABCDEFGHIJK"]');
  await expect(card).toHaveCount(1);
  await expect(card.locator(".home-card-media img")).toHaveCount(1);
  await expect(card.locator(".discovery-avatar")).toHaveCount(0);
  await expect(card).toContainText("영상 속 광고주 2곳");
  await card.locator(".home-card-open").click();
  await expect(card.getByRole("button", { name: `${brand.name} 상세 보기` })).toBeFocused();
  expect(new URL(page.url()).searchParams.has("advertiser")).toBe(false);
  await card.getByRole("button", { name: `${other.name} 상세 보기` }).click();
  await expect(page).toHaveURL(new RegExp(`advertiser=${other.id}`));
  const panel = page.getByRole("dialog", { name: "광고주 상세" });
  await expect(panel).toContainText("법인이나 가입 기업의 인증을 뜻하지 않아요");
  await expect(panel.getByRole("link", { name: /공식 사이트/ })).toHaveCount(0);
  await panel.getByRole("button", { name: "홈으로 돌아가기" }).click();
  await expect(card.getByRole("button", { name: `${other.name} 상세 보기` })).toBeFocused();
  await expect(card.getByRole("link", { name: /영상 설명 · advertiser.example/ })).toHaveAttribute(
    "href",
    "https://advertiser.example/internet",
  );
  await expect(
    card.getByRole("link", { name: /제작자 댓글 · advertiser.example/ }),
  ).toHaveAttribute("rel", "noopener noreferrer");
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(card.getByRole("button", { name: `${other.name} 제안하기` })).toBeVisible();
    await card.getByRole("button", { name: `${other.name} 상세 보기` }).press("Enter");
    await expect(panel).toContainText(other.name);
    await panel.getByRole("button", { name: "홈으로 돌아가기" }).click();
    await expect(card.getByRole("button", { name: `${other.name} 상세 보기` })).toBeFocused();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({
      path: info.outputPath(`multi-advertiser-${width}.png`),
      fullPage: true,
    });
  }
});
