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
      await page.getByRole("button", { name: "전체 메뉴", exact: true }).click();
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
  };
  data.market = {
    videos: 1,
    brands: [{ advertiser, videos: 1, channels: 1, unknown_channel_videos: 0 }],
    brands_by_videos: [{ advertiser, videos: 1, channels: 1, unknown_channel_videos: 0 }],
    topics: [{ keyword: "합성 선크림", videos: 1 }],
  };
  await page.route("**/api/matching/home/**", (route) =>
    new URL(route.request().url()).pathname.endsWith("/topics/")
      ? route.fulfill({
          json: { categories: data.market?.categories, topics: data.market?.topics },
        })
      : route.fulfill({ json: { ...data, total: data.market?.videos ?? data.feed.items.length } }),
  );
  return { brand, data };
}

test("인플루언서는 홈에서 시작하고 유료광고 트렌드에서 제안까지 이어간다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { brand } = await homeFixture(page);
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.getByRole("heading", { name: "유료광고 트렌드", exact: true })).toBeVisible();
  await expect(home).not.toContainText("최근 24시간");
  await expect(home.getByRole("button", { name: "광고주 탐색", exact: true })).toBeVisible();
  await expectCurrentTab(page, "홈");
  await expect(home.getByRole("heading", { name: "최근 PPL 영상" })).toBeVisible();
  const card = home.locator(".home-card").filter({ hasText: "합성 홈 PPL 영상" });
  await card.locator(".home-card-open").click();
  const information = page.getByRole("dialog", { name: "영상 속 광고", exact: true });
  await expect(information.getByRole("link", { name: /YouTube에서 원본 보기/ })).toHaveAttribute(
    "target",
    "_blank",
  );
  await information.getByRole("button", { name: `${brand.name} 상세 보기` }).click();
  await expect(page).toHaveURL(new RegExp(`advertiser=${brand.id}`));
  await expect(page.getByRole("dialog", { name: "광고주 상세" })).toBeVisible();
  await page
    .getByRole("dialog", { name: "광고주 상세" })
    .getByRole("button", { name: "홈으로 돌아가기" })
    .click();
  await expect(page).not.toHaveURL(/advertiser=/);
  await card.locator(".home-card-open").click();
  await information.getByRole("button", { name: `${brand.name} 상세 보기` }).click();
  await expect(page).toHaveURL(new RegExp(`advertiser=${brand.id}`));
  const panel = page.getByRole("dialog", { name: "광고주 상세" });
  await expect(panel.getByRole("button", { name: "홈으로 돌아가기" })).toBeVisible();
  await expect(card).toHaveAttribute("data-selected", "true");
  await panel.getByRole("button", { name: "이 광고주에게 제안하기" }).click();
  await expect(page).toHaveURL(/\/console\/discover/);
  // 제안 작성 창까지만 열고 보내지 않는다.
  await expect(
    page.getByRole("dialog", { name: new RegExp(`${brand.name}에 제안하기`) }),
  ).toBeVisible();
  await expect.poll(() => new URL(page.url()).searchParams.has("propose")).toBe(false);
  // 홈 기록에는 일회성 제안 의도가 남지 않아, 돌아와서 탐색을 다시 열어도 제안 창이 뜨지 않는다.
  const proposal = page.getByRole("dialog", { name: new RegExp(`${brand.name}에 제안하기`) });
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
  for (const width of [320, 1440]) {
    await page.goto(`${creatorUrl}/console`);
    await page.setViewportSize({ width, height: 900 });
    const media = home.locator(".home-card:not(.home-card--placeholder) .home-card-media").first();
    await expect(media).toBeVisible();
    const thumbnail = await media.boundingBox();
    expect(thumbnail!.y + 60).toBeLessThan(900);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
  }
});

test("홈 상단은 제목만 두고 빈 검색은 안내한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  data.feed.items[0].checked_on = "2026-10-01";
  await page.route("**/api/matching/home/**", (route) =>
    new URL(route.request().url()).pathname.endsWith("/topics/")
      ? route.fulfill({
          json: { categories: data.market?.categories, topics: data.market?.topics },
        })
      : route.fulfill({ json: { ...data, total: data.market?.videos ?? data.feed.items.length } }),
  );
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home).not.toContainText("마지막 확인");
  await expect(home).not.toContainText("24시간");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  await expect(home.getByText("검색어를 입력해 주세요")).toBeVisible();
  await expect(home.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" })).toBeFocused();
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
    await expect(page.getByRole("button", { name: "전체 메뉴", exact: true })).toBeVisible();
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
  await page.route("**/api/matching/home/?section=feed", (route) =>
    fail ? route.fulfill({ status: 503, json: { error: "UNAVAILABLE" } }) : route.fallback(),
  );
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.getByRole("alert")).toBeVisible();
  fail = false;
  await home.getByRole("button", { name: "다시 불러오기", exact: true }).click();
  await expect(home.getByRole("alert")).toHaveCount(0);
  await expect(home.getByRole("heading", { name: "유료광고 트렌드", exact: true })).toBeVisible();
});

test("영상 검색 실패는 빈 결과와 구분하고 재시도하면 결과를 표시한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  let fail = true;
  await page.route(/\/api\/matching\/videos\/\?/, (route) =>
    fail
      ? route.fulfill({ status: 503, json: { error: "UNAVAILABLE" } })
      : route.fulfill({ json: { videos: data.feed.items, total: 1 } }),
  );
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.locator(".home-card")).toHaveCount(1);
  await home.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" }).fill("합성 채널");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  const feed = home.getByRole("region", { name: "“합성 채널” 검색 결과" });
  await expect(feed.getByRole("alert")).toBeVisible();
  await expect(feed.getByText(/일치하는 PPL 영상이 없어요/)).toHaveCount(0);
  await expect(feed.getByRole("status")).toHaveCount(0);
  fail = false;
  await feed.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(feed.getByRole("alert")).toHaveCount(0);
  await expect(feed.getByRole("status")).toHaveText("1편");
  await expect(feed.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
});

test("주제와 검색은 홈 안에서 필터링되고 새로고침·뒤로 가기에서 복원된다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  await page.route(/\/api\/matching\/videos\/\?/, (route) => {
    const params = new URL(route.request().url()).searchParams;
    const matched =
      (!params.get("topic") || params.get("topic") === "합성 선크림") &&
      (!params.get("q") || params.get("q") === "합성 채널");
    return route.fulfill({
      json: { videos: matched ? data.feed.items : [], total: matched ? 1 : 0 },
    });
  });
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await home
    .getByRole("group", { name: "영상 주제" })
    .getByRole("button", { name: "합성 선크림", exact: true })
    .click();
  await expect(page).toHaveURL(/home_topic=/);
  await expect(home.getByRole("heading", { name: "합성 선크림 PPL 영상" })).toBeVisible();
  await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
  await page.reload();
  await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
  await home.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" }).fill("없는 검색어");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  await expect(home.getByText(/일치하는 PPL 영상이 없어요/)).toBeVisible();
  await page.goBack();
  await expect(home.getByRole("heading", { name: "합성 선크림 PPL 영상" })).toBeVisible();
  await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
  await home.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" }).fill("합성 채널");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
  expect(new URL(page.url()).pathname).toBe("/console");
  if (page.viewportSize()!.width < 921) {
    await home.getByRole("button", { name: "광고주 분석 보기", exact: true }).click();
    await expect(home.getByRole("heading", { name: "광고주 순위" })).toBeVisible();
    await home
      .getByRole("group", { name: "광고주 순위 기준" })
      .getByRole("button", { name: "영상 수", exact: true })
      .click();
    await home.getByRole("button", { name: "합성 선크림 1편", exact: true }).press("Enter");
    await expect(home.getByRole("heading", { name: "합성 선크림 PPL 영상" })).toBeFocused();
    await expect(home.getByRole("button", { name: "광고주 분석 보기", exact: true })).toBeVisible();
  } else {
    const analysis = page.getByRole("dialog", { name: "광고주 분석", exact: true });
    await expect(analysis.getByRole("heading", { name: "광고주 순위" })).toBeVisible();
    await analysis
      .getByRole("group", { name: "광고주 순위 기준" })
      .getByRole("button", { name: "영상 수", exact: true })
      .click();
  }
});

test("한 영상의 여러 광고주는 썸네일을 공유하고 각각 상세를 연다", async ({ page }) => {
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
  data.feed.items[0].advertisers!.push({
    id: "22222222-2222-4222-8222-222222222222",
    name: "QA 세 번째 홍보명",
    logo_url: null,
    promoted_names: ["QA 세 번째 홍보명"],
    products: ["추가 제품"],
    keywords: [],
    source_links: [],
  });
  await page.route("**/api/matching/home/**", (route) =>
    new URL(route.request().url()).pathname.endsWith("/topics/")
      ? route.fulfill({
          json: { categories: data.market?.categories, topics: data.market?.topics },
        })
      : route.fulfill({ json: { ...data, total: data.market?.videos ?? data.feed.items.length } }),
  );
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  const card = home.locator('.home-card[data-video-id="ABCDEFGHIJK"]');
  await expect(card).toHaveCount(1);
  await expect(card.locator(".home-card-media img")).toHaveCount(1);
  await expect(card.locator(".discovery-avatar")).toHaveCount(0);
  await expect(card.getByText("인터넷 결합", { exact: true })).toHaveCount(0);
  await expect(card.getByText("휴대폰", { exact: true })).toHaveCount(0);
  await card.locator(".home-card-open").click();
  const information = page.getByRole("dialog", { name: "영상 속 광고", exact: true });
  await expect(
    information.getByRole("button", { name: "QA 세 번째 홍보명 상세 보기" }),
  ).toBeVisible();
  expect(new URL(page.url()).searchParams.has("advertiser")).toBe(false);
  if ((page.viewportSize()?.width || 0) >= 921) {
    await expect(information).toHaveAttribute("aria-modal", "false");
    expect(await information.evaluate((node) => node.matches(":modal"))).toBe(false);
    const search = home.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" });
    await search.click();
    await expect(search).toBeFocused();
    await card.locator(".home-card-open").click();
    await expect(information).toBeVisible();
  }
  await expect(
    information.locator('a[href="https://advertiser.example/internet"]'),
  ).toHaveAttribute("href", "https://advertiser.example/internet");
  await expect(information.locator('a[href="https://advertiser.example/mobile"]')).toHaveAttribute(
    "rel",
    "noopener noreferrer",
  );
  await expect(information.getByRole("button", { name: "닫기", exact: true })).toHaveCount(0);
  await information.getByRole("button", { name: "영상 목록으로 돌아가기", exact: true }).click();
  const origin = card.locator(".home-card-open");
  for (const width of [320, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await origin.click();
    await information.getByRole("button", { name: `${other.name} 상세 보기` }).click();
    await expect(page).toHaveURL(new RegExp(`advertiser=${other.id}`));
    const panel = page.getByRole("dialog", { name: "광고주 상세" });
    await expect(panel).toContainText(other.name);
    await expect(panel.getByRole("link", { name: /공식 사이트/ })).toHaveCount(0);
    await panel.getByRole("button", { name: "홈으로 돌아가기" }).click();
    await expect(origin).toBeFocused();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
    await page.evaluate(() => window.scrollTo(0, 0));
  }
});

test("더 보기 뒤 상세를 닫아도 추가 영상과 원래 버튼 초점이 유지된다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  const videos = Array.from({ length: 12 }, (_, index) => ({
    ...data.feed.items[0],
    video_id: `QAHOME000${String(index).padStart(2, "0")}`,
    url: `https://www.youtube.com/watch?v=QAHOME000${String(index).padStart(2, "0")}`,
    title: `QA 추가 영상 ${index + 1}`,
  }));
  data.feed.items = videos.slice(0, 9);
  data.market!.videos = 12;
  await page.route(/\/api\/matching\/videos\/\?/, (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get("offset"));
    return route.fulfill({ json: { videos: videos.slice(offset, offset + 9), total: 12 } });
  });
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.locator(".home-card")).toHaveCount(
    (page.viewportSize()?.width || 0) <= 600 ? 6 : 9,
  );
  await home.getByRole("button", { name: "PPL 영상 더 보기", exact: true }).click();
  await expect(home.locator(".home-card")).toHaveCount(12);
  const origin = home.locator(".home-card").last().locator(".home-card-open");
  await origin.click();
  await page
    .getByRole("dialog", { name: "영상 속 광고", exact: true })
    .getByRole("button", { name: /상세 보기/ })
    .click();
  await page
    .getByRole("dialog", { name: "광고주 상세" })
    .getByRole("button", { name: "홈으로 돌아가기" })
    .click();
  await expect(home.locator(".home-card")).toHaveCount(12);
  await expect(origin).toBeFocused();
  await expect(home.getByRole("button", { name: "PPL 영상 더 보기", exact: true })).toHaveCount(0);
});

test("광고주 분석의 순위 기준과 선택 버튼 초점은 상세 복귀에서 유지된다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  const current = { ...data.market!.brands![0], videos: 100, channels: 5 };
  const other = {
    advertiser: {
      ...current.advertiser,
      id: "11111111-1111-4111-8111-111111111111",
      name: "합성 채널 확산 광고주",
    },
    videos: 8,
    channels: 6,
    unknown_channel_videos: 0,
  };
  data.market!.brands = [other, current];
  data.market!.brands_by_videos = [current, other];
  await page.goto(`${creatorUrl}/console`);
  if (page.viewportSize()!.width < 921) {
    await page.getByRole("button", { name: "광고주 분석 보기", exact: true }).click();
  }
  const analysis = page.locator(".home-analysis:visible");
  const rows = analysis.locator(".home-advertiser-ranking button");
  await expect(rows.first()).toHaveAccessibleName("합성 채널 확산 광고주 상세 보기");
  const sort = analysis
    .getByRole("group", { name: "광고주 순위 기준" })
    .getByRole("button", { name: "영상 수", exact: true });
  await sort.press("Enter");
  const origin = rows.first();
  await expect(origin).toHaveAccessibleName(`${current.advertiser.name} 상세 보기`);
  await origin.press("Enter");
  await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toHaveCount(0);
  await page
    .getByRole("dialog", { name: "광고주 상세" })
    .getByRole("button", { name: "홈으로 돌아가기" })
    .click();
  await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toHaveCount(0);
  await expect(sort).toHaveAttribute("aria-pressed", "true");
  await expect(origin).toBeFocused();
});

test("분석이 늦어도 영상을 먼저 표시하고 홈 재방문은 요청 없이 복원한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  // Stop the login document before counting the measured navigation's requests.
  await page.goto("about:blank");
  const { data } = await homeFixture(page);
  data.market!.videos = 2;
  await page.route("**/api/matching/home/?section=feed", (route) =>
    route.fulfill({
      json: {
        updated_at: data.updated_at,
        window_days: data.window_days,
        feed: { items: data.feed.items },
        has_more: true,
      },
    }),
  );
  let releaseInsights!: () => void;
  const insightsReady = new Promise<void>((resolve) => {
    releaseInsights = resolve;
  });
  let feedRequests = 0;
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname === "/api/matching/home/" && url.searchParams.get("section") === "feed")
      feedRequests++;
  });
  await page.route("**/api/matching/home/?section=analysis", async (route) => {
    await insightsReady;
    await route.fallback();
  });
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  let firstVideoTop: number | undefined;
  try {
    await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
    const topics = home.getByRole("group", { name: "영상 주제" });
    await expect(topics.getByRole("button", { name: "전체", exact: true })).toBeVisible();
    await expect(topics.getByRole("button", { name: "합성 선크림", exact: true })).toBeVisible();
    firstVideoTop = (await home.locator(".home-card-media").first().boundingBox())!.y;
    const feed = home.getByRole("region", { name: "최근 PPL 영상" });
    await expect(feed.getByRole("status")).toHaveCount(0);
    await expect(feed.getByRole("button", { name: "PPL 영상 더 보기", exact: true })).toBeVisible();
    expect(feedRequests).toBe(1);
  } finally {
    releaseInsights();
  }
  await expect(
    home
      .getByRole("group", { name: "영상 주제" })
      .getByRole("button", { name: "합성 선크림", exact: true }),
  ).toBeVisible();
  expect(
    Math.abs((await home.locator(".home-card-media").first().boundingBox())!.y - firstVideoTop!),
  ).toBeLessThanOrEqual(1);
  await (await navigationButton(page, "탐색")).click();
  await expect(page.getByRole("heading", { name: "광고주 탐색", exact: true })).toBeVisible();
  const returnHome = await navigationButton(page, "홈");
  const firstHomeFrame = page.evaluate(
    () =>
      new Promise<{ videos: number; placeholders: number; elapsedMs: number }>((resolve) => {
        const started = performance.now();
        const sample = () => {
          const home = Array.from(document.querySelectorAll(".creator-home")).find(
            (element) => element.getClientRects().length > 0,
          );
          if (home) {
            resolve({
              videos: home.querySelectorAll(".home-card-title").length,
              placeholders: home.querySelectorAll(".home-card--placeholder").length,
              elapsedMs: performance.now() - started,
            });
          } else requestAnimationFrame(sample);
        };
        requestAnimationFrame(sample);
      }),
  );
  await returnHome.click();
  const restoredFrame = await firstHomeFrame;
  expect(restoredFrame.videos).toBe(1);
  expect(restoredFrame.placeholders).toBe(0);
  test.info().annotations.push({
    type: "home-return-first-frame",
    description: `${Math.round(restoredFrame.elapsedMs)}ms; populated first frame`,
  });
  await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
  expect(feedRequests).toBe(1);
});

test("영상과 분석을 기다리지 않고 분야를 표시하고 필터링한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await page.goto("about:blank");
  const { data } = await homeFixture(page);
  const categories = [{ id: "beauty", label: "뷰티", videos: 1, channels: 1, default: true }];
  let releaseFeed!: () => void;
  const feedReady = new Promise<void>((resolve) => {
    releaseFeed = resolve;
  });
  let feedFinished = false;
  let analysisRequests = 0;
  await page.route("**/api/matching/home/topics/", (route) =>
    route.fulfill({ json: { categories, category_version: 1 } }),
  );
  await page.route("**/api/matching/home/?section=feed", async (route) => {
    await feedReady;
    feedFinished = true;
    await route.fulfill({ json: { feed: data.feed, total: 1 } });
  });
  await page.route("**/api/matching/home/?section=analysis", (route) => {
    analysisRequests++;
    return route.fulfill({ status: 503, json: { error: "UNAVAILABLE" } });
  });
  await page.route(/\/api\/matching\/videos\/\?/, (route) =>
    route.fulfill({ json: { videos: data.feed.items, total: 1 } }),
  );
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  const fields = home.getByRole("group", { name: "영상 주제" });
  try {
    await expect(fields.getByRole("button", { name: "뷰티", exact: true })).toBeEnabled();
    expect(feedFinished).toBe(false);
    expect(analysisRequests).toBe(0);
    const mobileAnalysis = home.getByRole("button", { name: "광고주 분석 보기", exact: true });
    if (await mobileAnalysis.isVisible()) await mobileAnalysis.click();
    await expect(
      page
        .locator(".home-field-distribution:visible")
        .getByRole("button", { name: "뷰티 1편", exact: true }),
    ).toBeVisible();
    await fields.getByRole("button", { name: "뷰티", exact: true }).click();
    await expect(home.getByRole("heading", { name: "뷰티 PPL 영상", exact: true })).toBeVisible();
    await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
    expect(feedFinished).toBe(false);
  } finally {
    releaseFeed();
  }
  const reopenAnalysis = home.getByRole("button", { name: "광고주 분석 보기", exact: true });
  if (await reopenAnalysis.isVisible()) await reopenAnalysis.click();
  await expect(page.locator(".home-analysis:visible").getByRole("alert")).toBeVisible();
  await expect(fields.getByRole("button", { name: "뷰티", exact: true })).toBeEnabled();
  await expect(
    page
      .locator(".home-field-distribution:visible")
      .getByRole("button", { name: "뷰티 1편", exact: true }),
  ).toBeVisible();
});

test("분야 조회 실패는 영상과 분석을 유지하고 분야만 다시 요청한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await page.goto("about:blank");
  const { data } = await homeFixture(page);
  let feedRequests = 0;
  let analysisRequests = 0;
  let topicRequests = 0;
  let topicsFail = true;
  await page.route("**/api/matching/home/?section=feed", (route) => {
    feedRequests++;
    return route.fulfill({ json: { feed: data.feed, total: 1 } });
  });
  await page.route("**/api/matching/home/?section=analysis", (route) => {
    analysisRequests++;
    return route.fulfill({
      json: { market: { videos: 1, advertisers: 1, channels: 1, rankings: {} } },
    });
  });
  await page.route("**/api/matching/home/topics/", (route) => {
    topicRequests++;
    return topicsFail
      ? route.fulfill({ status: 503, json: { error: "UNAVAILABLE" } })
      : route.fulfill({
          json: {
            categories: [{ id: "beauty", label: "뷰티", videos: 1, channels: 1, default: true }],
            category_version: 1,
          },
        });
  });
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  const fields = home.getByRole("group", { name: "영상 주제" });
  await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
  const mobileAnalysis = home.getByRole("button", { name: "광고주 분석 보기", exact: true });
  if (await mobileAnalysis.isVisible()) await mobileAnalysis.click();
  await expect(page.locator(".home-data-overview:visible")).toContainText("1편");
  const before = { feedRequests, analysisRequests, topicRequests };
  topicsFail = false;
  await fields.getByRole("button", { name: "분야 다시 불러오기", exact: true }).click();
  await expect(fields.getByRole("button", { name: "뷰티", exact: true })).toBeEnabled();
  expect({ feedRequests, analysisRequests, topicRequests }).toEqual({
    ...before,
    topicRequests: before.topicRequests + 1,
  });
});

test("여러 분야를 미리 조회해도 하나만 실행하고 선택한 분야를 먼저 불러온다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  data.market!.categories = [
    ["beauty", "뷰티"],
    ["food", "식품"],
    ["travel", "여행"],
  ].map(([id, label]) => ({ id, label, default: true, videos: 1, channels: 1 }));
  const topics: string[] = [];
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(/\/api\/matching\/videos\/\?/, async (route) => {
    const topic = new URL(route.request().url()).searchParams.get("topic") || "";
    topics.push(topic);
    if (topic === "category:beauty") await held;
    await route.fulfill({ json: { videos: data.feed.items, total: 1 } }).catch(() => {});
  });
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  const mobileAnalysis = home.getByRole("button", { name: "광고주 분석 보기", exact: true });
  if (await mobileAnalysis.isVisible()) await mobileAnalysis.click();
  await expect(page.locator(".home-data-overview:visible")).toContainText("1편");
  const fields = home.getByRole("group", { name: "영상 주제" });
  try {
    await fields.getByRole("button", { name: "뷰티", exact: true }).focus();
    await expect.poll(() => topics).toEqual(["category:beauty"]);
    await fields.getByRole("button", { name: "식품", exact: true }).focus();
    await fields.getByRole("button", { name: "여행", exact: true }).focus();
    await page.evaluate(() => new Promise(requestAnimationFrame));
    expect(topics).toEqual(["category:beauty"]);
    await fields.getByRole("button", { name: "식품", exact: true }).click();
    await expect(home.getByRole("heading", { name: "식품 PPL 영상", exact: true })).toBeVisible();
    await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
    expect(topics).toEqual(["category:beauty", "category:food"]);
  } finally {
    release();
  }
});

test("이전 서버의 통합 분석 응답에서도 분야 필터를 유지한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  data.market!.categories = [
    { id: "beauty", label: "뷰티", videos: 1, channels: 1, default: true },
  ];
  await page.route("**/api/matching/home/topics/", (route) =>
    route.fulfill({ status: 404, json: { error: "NOT_FOUND" } }),
  );
  await page.goto(`${creatorUrl}/console`);
  const fields = page.getByRole("region", { name: "홈" }).getByRole("group", { name: "영상 주제" });
  await expect(fields.getByRole("button", { name: "뷰티", exact: true })).toBeEnabled();
  await expect(fields.getByRole("button", { name: "분야 다시 불러오기", exact: true })).toHaveCount(
    0,
  );
});

test("접근 거절은 열려 있는 홈 영상 상세도 닫는다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await homeFixture(page);
  let deny!: () => void;
  const denied = new Promise<void>((resolve) => (deny = resolve));
  await page.route("**/api/matching/home/topics/", async (route) => {
    await denied;
    await route.fulfill({ status: 403, json: { error: "ACCESS_DENIED" } });
  });
  await page.goto(`${creatorUrl}/console`);
  await page.locator(".home-card-open").first().click();
  const information = page.getByRole("dialog", { name: "영상 속 광고", exact: true });
  await expect(information).toBeVisible();
  deny();
  await expect(information).toHaveCount(0);
  await expect(page.getByText("합성 홈 PPL 영상", { exact: true })).toHaveCount(0);
});

test("접근 거절 뒤 검색을 바꿔도 이전 광고주를 노출하지 않는다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { brand } = await homeFixture(page);
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) => {
    const keyword = new URL(route.request().url()).searchParams.get("keyword");
    return keyword
      ? route.fulfill({ status: 403, json: { error: "ACCESS_DENIED" } })
      : route.fulfill({ json: { advertisers: [brand], total: 1 } });
  });
  await page.goto(`${creatorUrl}/console/discover`);
  const market = page.getByRole("region", { name: "탐색", exact: true });
  await expect(market.locator(".advertiser-row")).toHaveCount(1);
  await market.getByRole("textbox", { name: "기업 검색" }).fill("다른 검색");
  await market.getByRole("button", { name: "검색", exact: true }).click();
  await expect(market.getByRole("alert")).toBeVisible();
  await expect(market.locator(".advertiser-row")).toHaveCount(0);
});

test("이전 광고주 링크가 없어도 정상 탐색과 제안은 사용할 수 있다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { brand } = await homeFixture(page);
  await page.route("**/api/matching/companies/424242/", (route) =>
    route.fulfill({ status: 404, json: { error: "NOT_FOUND" } }),
  );
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) =>
    route.fulfill({ json: { advertisers: [brand], total: 1 } }),
  );
  await page.goto(`${creatorUrl}/console/discover?opportunity=company:424242`);
  const market = page.getByRole("region", { name: "탐색", exact: true });
  const dismiss = market.getByRole("button", { name: "이전 광고주 링크 안내 닫기", exact: true });
  await expect(dismiss).toBeVisible();
  const card = market.getByRole("button", { name: `${brand.name} 상세 보기`, exact: true });
  await expect(card).toBeEnabled();
  await dismiss.click();
  await expect(dismiss).toHaveCount(0);
  await card.click();
  const panel = page.getByRole("dialog", { name: "광고주 상세", exact: true });
  await panel.getByRole("button", { name: "이 광고주에게 제안하기", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: `${brand.name}에 제안하기`, exact: true }),
  ).toBeVisible();
});

test("홈의 유휴 시간에 준비된 탐색은 첫 화면부터 광고주를 표시한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await page.goto("about:blank");
  const { brand } = await homeFixture(page);
  let requests = 0;
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) => {
    requests++;
    return route.fulfill({ json: { advertisers: [brand], total: 1 } });
  });
  const warmed = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/matching/advertisers/",
  );
  await page.goto(`${creatorUrl}/console`);
  await expect(page.getByRole("region", { name: "홈" }).locator(".home-card-title")).toHaveText(
    "합성 홈 PPL 영상",
  );
  await (await warmed).finished();
  const discover = await navigationButton(page, "탐색");
  const firstDiscoveryFrame = page.evaluate(
    () =>
      new Promise<{ rows: number; placeholders: number }>((resolve) => {
        const sample = () => {
          const market = Array.from(document.querySelectorAll(".advertiser-discovery")).find(
            (element) => element.getClientRects().length > 0,
          );
          if (market)
            resolve({
              rows: market.querySelectorAll(".advertiser-row").length,
              placeholders: market.querySelectorAll(".advertiser-skeleton").length,
            });
          else requestAnimationFrame(sample);
        };
        requestAnimationFrame(sample);
      }),
  );
  await discover.click();
  expect(await firstDiscoveryFrame).toEqual({ rows: 1, placeholders: 0 });
  expect(requests).toBe(1);
});

test("실제 API의 28개 분야를 펼치고 검색과 함께 적용한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  await page.goto(`${creatorUrl}/console`);
  const home = page.getByRole("region", { name: "홈" });
  const fields = home.getByRole("group", { name: "영상 주제" });
  await expect(fields.getByRole("button", { name: "뷰티", exact: true })).toBeEnabled();
  await expect(fields.getByRole("button", { name: "보험", exact: true })).toHaveCount(0);
  await fields.getByRole("button", { name: "더보기", exact: true }).click();
  await expect(fields.getByRole("button")).toHaveCount(30); // 전체, 28개 분야, 접기
  await expect(fields.getByRole("button", { name: "공공서비스", exact: true })).toBeDisabled();
  await fields.getByRole("button", { name: "보험", exact: true }).click();
  await expect(fields.getByRole("button", { name: "보험", exact: true })).toBeFocused();
  await expect(fields.getByRole("button", { name: "보험", exact: true })).toBeInViewport({
    ratio: 1,
  });
  await expect(fields.getByRole("button", { name: "더보기", exact: true })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  await expect(home.locator(".home-card-title")).toHaveText("QA 분야 보험 영상");
  await expect(home.getByRole("heading", { name: "보험 PPL 영상", exact: true })).toBeVisible();
  await home
    .getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" })
    .fill("QA 분야 검증 채널");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  await expect(home.locator(".home-card-title")).toHaveText("QA 분야 보험 영상");
  expect(new URL(page.url()).searchParams.get("home_topic")).toBe("category:insurance");
  await fields.getByRole("button", { name: "뷰티", exact: true }).click();
  expect(new URL(page.url()).searchParams.get("home_q")).toBe("QA 분야 검증 채널");
  await expect(home.locator(".home-card-title")).toHaveText("QA 분야 뷰티 영상");
  await page.reload();
  await expect(home.locator(".home-card-title")).toHaveText("QA 분야 뷰티 영상");
  await page.goBack();
  await expect(home.locator(".home-card-title")).toHaveText("QA 분야 보험 영상");
  await expect(fields.getByRole("button", { name: "보험", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const search = home.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" });
  await search.fill("없는 광고주");
  await expect(search).toHaveValue("없는 광고주");
  await search.press("Enter");
  await expect(home.getByText(/일치하는 PPL 영상이 없어요/)).toBeVisible();
  await fields.getByRole("button", { name: "전체", exact: true }).click();
  expect(new URL(page.url()).searchParams.has("home_topic")).toBe(false);
  expect(new URL(page.url()).searchParams.has("home_q")).toBe(false);
  await expect(home.getByRole("heading", { name: "최근 PPL 영상", exact: true })).toBeVisible();
  await expect(home.locator(".home-card-title").first()).toBeVisible();
});

test("광고주 데이터 요약과 분야 그래프가 실제 영상 탐색으로 이어진다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  data.market!.advertisers = 127;
  data.market!.channels = 389;
  data.market!.categories = [
    ["beauty", "뷰티"],
    ["food", "식품"],
    ["games", "게임"],
    ["telecom", "통신"],
    ["electronics", "전자기기"],
    ["travel", "여행"],
    ["insurance", "보험"],
    ["shopping", "쇼핑"],
  ].map(([id, label], index) => ({ id, label, default: true, videos: index + 1, channels: 1 }));
  let homeRequests = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/matching/home/")) homeRequests++;
  });
  let selectedTopic = "";
  await page.route(/\/api\/matching\/videos\/\?/, (route) => {
    selectedTopic = new URL(route.request().url()).searchParams.get("topic") || "";
    return route.fulfill({ json: { videos: data.feed.items, total: 1 } });
  });
  await page.goto(`${creatorUrl}/console?home_q=없는검색`);
  if (page.viewportSize()!.width < 921) {
    await page.getByRole("button", { name: "광고주 분석 보기", exact: true }).click();
  }
  const analysis = page.locator(".home-analysis:visible");
  const overview = analysis.getByRole("region", { name: "확인된 유료광고" });
  await expect(overview).toContainText("127");
  await expect(overview).toContainText("389");
  await expect(overview).toContainText("1편");
  const fields = analysis.getByRole("region", { name: "분야별 유료광고" });
  await expect(fields.getByRole("button", { name: "쇼핑 8편", exact: true })).toBeVisible();
  await expect(fields.getByRole("button", { name: "뷰티 1편", exact: true })).toHaveCount(0);
  const initialRequests = homeRequests;
  await fields.getByRole("button", { name: "분야 더보기", exact: true }).press("Enter");
  await expect(fields.getByRole("button", { name: "분야 접기", exact: true })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  await fields.getByRole("button", { name: "분야 접기", exact: true }).click();
  await expect(fields.getByRole("button", { name: "뷰티 1편", exact: true })).toHaveCount(0);
  await fields.getByRole("button", { name: "분야 더보기", exact: true }).click();
  expect(homeRequests).toBe(initialRequests);
  await fields.getByRole("button", { name: "뷰티 1편", exact: true }).press("Enter");
  await expect(page).toHaveURL(/home_topic=category%3Abeauty/);
  expect(new URL(page.url()).searchParams.has("home_q")).toBe(false);
  await expect.poll(() => selectedTopic).toBe("category:beauty");
  const home = page.getByRole("region", { name: "홈" });
  await expect(home.getByRole("heading", { name: "뷰티 PPL 영상" })).toBeVisible();
  await expect(home.locator(".home-card-title")).toHaveText("합성 홈 PPL 영상");
  if (page.viewportSize()!.width < 921) {
    await expect(home.getByRole("heading", { name: "뷰티 PPL 영상" })).toBeFocused();
    await home.getByRole("button", { name: "광고주 분석 보기", exact: true }).click();
  }
  await expect(fields.getByRole("button", { name: "뷰티 1편", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(analysis).toBeVisible();
  expect(await analysis.evaluate((element) => getComputedStyle(element).animationName)).toBe(
    "none",
  );
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
});

test("광고주 순위를 반복해서 접고 펼쳐도 받은 페이지를 재사용한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "home" });
  const { data } = await homeFixture(page);
  const items = Array.from({ length: 45 }, (_, index) => ({
    advertiser: {
      ...data.market!.brands![0].advertiser,
      id: `rank-${index}`,
      name: `순위 광고주 ${index + 1}`,
    },
    videos: 50 - index,
    channels: 45 - index,
    unknown_channel_videos: 0,
  }));
  const ordered = { channels: items, videos: [...items].reverse() };
  data.market!.rankings = {
    channels: { items: ordered.channels.slice(0, 20), total: 45, next_offset: 20 },
    videos: { items: ordered.videos.slice(0, 20), total: 45, next_offset: 20 },
  };
  const requests: string[] = [];
  await page.route(/\/api\/matching\/home\/rankings\//, async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const sort = params.get("sort") as "channels" | "videos";
    const offset = Number(params.get("offset"));
    requests.push(`${sort}:${offset}`);
    await route.fulfill({
      json: {
        items: ordered[sort].slice(offset, offset + 20),
        total: 45,
        next_offset: offset + 20 < 45 ? offset + 20 : null,
      },
    });
  });
  await page.goto(`${creatorUrl}/console`);
  if (page.viewportSize()!.width < 921)
    await page.getByRole("button", { name: "광고주 분석 보기", exact: true }).click();
  const rank = page.locator(".home-analysis:visible").getByRole("region", { name: "광고주 순위" });
  const rows = rank.locator("ol > li");
  await expect(rows).toHaveCount(5);
  await rank.getByRole("button", { name: "광고주 더보기", exact: true }).press("Enter");
  await expect(rows).toHaveCount(20);
  expect(requests).toEqual([]);
  await rank.getByRole("button", { name: "광고주 더보기", exact: true }).click();
  await expect(rows).toHaveCount(40);
  for (let repeat = 0; repeat < 2; repeat++) {
    await rank.getByRole("button", { name: "광고주 접기", exact: true }).click();
    await expect(rows).toHaveCount(5);
    await expect(rank.getByRole("button", { name: "광고주 더보기", exact: true })).toBeFocused();
    await rank.getByRole("button", { name: "광고주 더보기", exact: true }).click();
    await expect(rows).toHaveCount(40);
  }
  expect(requests).toEqual(["channels:20"]);
  await rank.getByRole("button", { name: "광고주 더보기", exact: true }).click();
  await expect(rows).toHaveCount(45);
  await expect(rank.getByRole("button", { name: "광고주 더보기", exact: true })).toHaveCount(0);
  await rank.getByRole("button", { name: "광고주 접기", exact: true }).click();
  await rank.getByRole("button", { name: "광고주 더보기", exact: true }).click();
  await expect(rows).toHaveCount(45);
  await rank.getByRole("button", { name: "영상 수", exact: true }).click();
  await expect(rows).toHaveCount(5);
  await rank.getByRole("button", { name: "광고주 더보기", exact: true }).click();
  await expect(rows).toHaveCount(20);
  await expect(rows.first()).toContainText("순위 광고주 45");
  await rank.getByRole("button", { name: "광고주 더보기", exact: true }).click();
  await expect(rows).toHaveCount(40);
  await rank.getByRole("button", { name: "채널 수", exact: true }).click();
  await expect(rows).toHaveCount(45);
  expect(requests).toEqual(["channels:20", "channels:40", "videos:20"]);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
});

test("홈은 모바일에서 여섯 편씩 펼치고 다음 요청은 받은 영상 이후부터 시작한다", async ({
  page,
}) => {
  await creatorLogin(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const { data } = await homeFixture(page);
  const videos = Array.from({ length: 24 }, (_, index) => ({
    ...data.feed.items[0],
    video_id: `QA${String(index).padStart(9, "0")}`,
    url: `https://www.youtube.com/watch?v=QA${String(index).padStart(9, "0")}`,
    title: `합성 반응형 영상 ${index}`,
  }));
  await page.route("**/api/matching/home/**", (route) =>
    route.fulfill({
      json: {
        ...data,
        feed: { ...data.feed, items: videos.slice(0, 12) },
        total: 24,
        has_more: true,
      },
    }),
  );
  const offsets: number[] = [];
  await page.route("**/api/matching/videos/**", (route) => {
    const query = new URL(route.request().url()).searchParams;
    const offset = Number(query.get("offset"));
    offsets.push(offset);
    return route.fulfill({
      json: { videos: videos.slice(offset, offset + Number(query.get("limit"))), total: 24 },
    });
  });
  await page.goto(`${creatorUrl}/console`);
  const cards = page.locator(".home-card");
  const more = page.getByRole("button", { name: "PPL 영상 더 보기", exact: true });
  await expect(cards).toHaveCount(6);
  await more.click();
  await expect(cards).toHaveCount(12);
  expect(offsets).toEqual([]);
  await more.click();
  await expect(cards).toHaveCount(18);
  expect(offsets).toContain(12);
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(cards).toHaveCount(24);
  const ids = await cards.evaluateAll((nodes) =>
    nodes.map((node) => node.getAttribute("data-video-id")),
  );
  expect(new Set(ids).size).toBe(24);
});
