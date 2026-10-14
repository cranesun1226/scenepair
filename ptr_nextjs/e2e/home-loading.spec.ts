import { expect, test, type Page } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
import type { PplVideo } from "../src/lib/matching-api";

function gate() {
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { wait, release };
}

async function fixture(page: Page) {
  await creatorLogin(page, undefined, { landing: "home" });
  const { advertisers } = await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json();
  const advertiser = advertisers[0];
  await page.goto("about:blank");
  const video: PplVideo = {
    video_id: "LOADTEST001",
    source: "YOUTUBE",
    source_label: "YouTube 영상",
    url: "https://www.youtube.com/watch?v=LOADTEST001",
    title: "로딩 검증 영상",
    channel_name: "합성 채널",
    checked_on: "2026-10-13",
    confirmed_at: "2026-10-13T00:00:00Z",
    published_on: "2026-10-12",
    advertiser,
    advertisers: [
      {
        ...advertiser,
        promoted_names: [advertiser.name],
        products: [],
        keywords: [],
        source_links: [],
      },
    ],
    keywords: [],
  };
  return {
    video,
    feed: { feed: { items: [video] }, has_more: false, window_days: 7, updated_at: null },
    analysis: {
      market: {
        videos: 1,
        advertisers: 1,
        channels: 0,
        rankings: {
          channels: { items: [], total: 0, next_offset: null },
          videos: { items: [], total: 0, next_offset: null },
        },
      },
    },
  };
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("광고주 상세 실패는 홈 피드를 다시 읽지 않고 상세만 재시도한다", async ({ page }) => {
  const { video, feed, analysis } = await fixture(page);
  let feedCalls = 0;
  let detailCalls = 0;
  await page.route("**/api/matching/home/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/topics/")) return route.fulfill({ json: { categories: [] } });
    if (url.searchParams.get("section") === "feed") {
      feedCalls++;
      return route.fulfill({ json: feed });
    }
    return route.fulfill({ json: analysis });
  });
  await page.route(`**/api/matching/advertisers/${video.advertiser.id}/`, (route) => {
    detailCalls++;
    return detailCalls === 1
      ? route.fulfill({ status: 503, json: { error: "상세 조회 실패" } })
      : route.fulfill({ json: { advertiser: video.advertiser } });
  });
  await page.goto(`${creatorUrl}/console`);
  await page
    .locator(".home-card")
    .getByRole("button", { name: `${video.advertiser.name} 상세 보기`, exact: true })
    .click();
  const detail = page.getByRole("dialog", { name: "광고주 상세", exact: true });
  await expect(detail.getByRole("alert")).toBeVisible();
  const previousFeedCalls = feedCalls;
  await detail.getByRole("button", { name: "다시 불러오기", exact: true }).click();
  await expect(detail.getByRole("alert")).toHaveCount(0);
  await expect(detail.getByText(video.advertiser.name, { exact: true })).toBeVisible();
  expect(detailCalls).toBe(2);
  expect(feedCalls).toBe(previousFeedCalls);
});

test("필터 진입은 선택 영상을 먼저 표시하고 닫힌 모바일 분석은 요청하지 않는다", async ({
  page,
}, info) => {
  const { video, analysis } = await fixture(page);
  const videos = gate();
  const topics = gate();
  let feedCalls = 0;
  let analysisCalls = 0;
  await page.route("**/api/matching/home/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/topics/")) {
      await topics.wait;
      return route.fulfill({ json: { categories: [] } });
    }
    if (url.searchParams.get("section") === "feed") {
      feedCalls++;
      return route.fulfill({ status: 500, json: { error: "기본 피드 실패" } });
    }
    analysisCalls++;
    return route.fulfill({ json: analysis });
  });
  await page.route("**/api/matching/videos/**", async (route) => {
    await videos.wait;
    await route.fulfill({ json: { videos: [video], total: 1 } });
  });
  try {
    await page.goto(`${creatorUrl}/console?home_q=로딩`);
    const section = page
      .locator('section[aria-labelledby="home-feed-title"]')
      .filter({ visible: true });
    await expect(section).toHaveAttribute("aria-busy", "true");
    expect(
      await page.evaluate(() => performance.getEntriesByName("porturun:home-videos-ready").length),
    ).toBe(0);
    videos.release();
    await expect(section.getByText(video.title, { exact: true })).toBeVisible();
    await expect(section).toHaveAttribute("aria-busy", "false");
    await expect
      .poll(() =>
        page.evaluate(() => performance.getEntriesByName("porturun:home-videos-ready").length),
      )
      .toBe(1);
    expect(feedCalls).toBe(0);
    await expect(page.getByText("기본 피드 실패")).toHaveCount(0);
    if (info.project.name === "mobile-390") {
      expect(analysisCalls).toBe(0);
      await page.getByRole("button", { name: "광고주 분석 보기" }).click();
    }
    await expect.poll(() => analysisCalls).toBe(1);
    const timing = await page.evaluate(() =>
      performance.getEntriesByName("porturun:home-videos-ready").map(({ duration }) => duration),
    );
    console.log(
      JSON.stringify({
        project: info.project.name,
        scenario: "filtered topics held",
        rendered_ms: timing[0],
        feedCalls,
        analysisCalls,
      }),
    );
  } finally {
    videos.release();
    topics.release();
  }
});

test("필터 실패는 빈 결과나 무한 스켈레톤이 되지 않고 해당 영상만 재시도한다", async ({ page }) => {
  const { video, analysis } = await fixture(page);
  const pending = gate();
  let feedCalls = 0;
  let topicCalls = 0;
  let videoCalls = 0;
  let failVideos = true;
  await page.route("**/api/matching/home/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/topics/")) {
      topicCalls++;
      return route.fulfill({ json: { categories: [] } });
    }
    if (url.searchParams.get("section") === "feed") feedCalls++;
    return route.fulfill({ json: analysis });
  });
  await page.route("**/api/matching/videos/**", async (route) => {
    if (new URL(route.request().url()).searchParams.get("counts_only") === "1")
      return route.fulfill({ json: { total: 1 } });
    videoCalls++;
    if (failVideos) await pending.wait;
    return failVideos
      ? route.fulfill({ status: 503, json: { error: "영상 조회 실패" } })
      : route.fulfill({ json: { videos: [video], total: 1 } });
  });
  await page.goto(`${creatorUrl}/console?home_q=실패`);
  const section = page
    .locator('section[aria-labelledby="home-feed-title"]')
    .filter({ visible: true });
  await expect(section).toHaveAttribute("aria-busy", "true");
  pending.release();
  await expect(section.getByRole("alert")).toBeVisible();
  await expect(section).toHaveAttribute("aria-busy", "false");
  await expect(section.locator(".home-card--placeholder")).toHaveCount(0);
  await expect(section.locator(".home-empty")).toHaveCount(0);
  await expect
    .poll(() =>
      page.evaluate(() => performance.getEntriesByName("porturun:home-videos-error").length),
    )
    .toBe(1);
  const previousTopics = topicCalls;
  const previousVideos = videoCalls;
  failVideos = false;
  await section.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(section.getByText(video.title, { exact: true })).toBeVisible();
  await expect(section.getByRole("alert")).toHaveCount(0);
  expect(videoCalls).toBe(previousVideos + 1);
  expect(feedCalls).toBe(0);
  expect(topicCalls).toBe(previousTopics);
});

test("기본 영상은 느린 분석과 독립적으로 표시되고 분석 재시도가 피드를 다시 읽지 않는다", async ({
  page,
}, info) => {
  const { video, feed, analysis } = await fixture(page);
  const pending = gate();
  let feedCalls = 0;
  let analysisCalls = 0;
  await page.route("**/api/matching/home/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/topics/")) return route.fulfill({ json: { categories: [] } });
    if (url.searchParams.get("section") === "feed") {
      feedCalls++;
      return route.fulfill({ json: feed });
    }
    analysisCalls++;
    if (analysisCalls === 1) {
      await pending.wait;
      return route.fulfill({ status: 503, json: { error: "분석 조회 실패" } });
    }
    return route.fulfill({ json: analysis });
  });
  try {
    await page.goto(`${creatorUrl}/console`);
    await expect(page.getByText(video.title, { exact: true })).toBeVisible();
    if (info.project.name === "mobile-390") {
      expect(analysisCalls).toBe(0);
      await page.getByRole("button", { name: "광고주 분석 보기" }).click();
    }
    await expect.poll(() => analysisCalls).toBe(1);
    pending.release();
    const retry = page
      .getByRole("button", { name: "다시 불러오기", exact: true })
      .filter({ visible: true });
    await expect(retry).toHaveCount(1);
    await retry.click();
    await expect.poll(() => analysisCalls).toBe(2);
    await expect(retry).toHaveCount(0);
    expect(feedCalls).toBe(1);
    await expect(page.getByText(video.title, { exact: true })).toBeVisible();
  } finally {
    pending.release();
  }
});

test("늦게 끝난 이전 검색은 새 검색 결과를 덮지 않고 뒤로 가기는 캐시 결과를 복원한다", async ({
  page,
}) => {
  const { video, feed, analysis } = await fixture(page);
  const pending = gate();
  await page.route("**/api/matching/home/**", (route) => {
    const url = new URL(route.request().url());
    return route.fulfill({
      json: url.pathname.endsWith("/topics/")
        ? { categories: [] }
        : url.searchParams.get("section") === "feed"
          ? feed
          : analysis,
    });
  });
  await page.route("**/api/matching/videos/**", async (route) => {
    const q = new URL(route.request().url()).searchParams.get("q");
    if (q === "느린검색") await pending.wait;
    await route.fulfill({ json: { videos: [{ ...video, title: `${q} 결과` }], total: 1 } });
  });
  try {
    await page.goto(`${creatorUrl}/console?home_q=처음`);
    const section = page
      .locator('section[aria-labelledby="home-feed-title"]')
      .filter({ visible: true });
    await expect(section.getByText("처음 결과", { exact: true })).toBeVisible();
    const input = page.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" });
    await input.fill("느린검색");
    await input.press("Enter");
    await expect(section).toHaveAttribute("aria-busy", "true");
    await expect(section.getByText("처음 결과", { exact: true })).toHaveCount(0);
    await input.fill("새검색");
    await input.press("Enter");
    await expect(section.getByText("새검색 결과", { exact: true })).toBeVisible();
    pending.release();
    await expect(section.getByText("느린검색 결과", { exact: true })).toHaveCount(0);
    await page.goBack();
    await expect(section.getByText("느린검색 결과", { exact: true })).toBeVisible();
    await page.goBack();
    await expect(section.getByText("처음 결과", { exact: true })).toBeVisible();
    await expect(section).toHaveAttribute("aria-busy", "false");
  } finally {
    pending.release();
  }
});
