import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

test("proposal returns to discovery with filters after opening or reloading a draft", async ({
  page,
}) => {
  await businessLogin(page);
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${businessUrl}/?tab=creators&q=QA&min=100000`);
    const row = page
      .locator(".creator-row")
      .filter({ has: page.getByRole("button", { name: "제안하기", exact: true }) })
      .first();
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: "제안하기", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "탐색으로 돌아가기", exact: true }),
    ).toBeVisible();
    if (width === 1440) await page.reload();
    if (width === 390)
      await page
        .getByRole("textbox", { name: "제안 메시지", exact: true })
        .fill("복귀 동선 회귀 확인");
    await page.getByRole("button", { name: "탐색으로 돌아가기", exact: true }).click();
    if (width === 390) {
      await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toBeVisible();
      await page.getByRole("button", { name: "변경 버리기", exact: true }).click();
    }
    await expect(page.getByRole("heading", { name: "인플루언서 탐색", exact: true })).toBeVisible();
    const returned = new URL(page.url());
    expect(returned.searchParams.get("tab")).toBe("creators");
    expect(returned.searchParams.get("q")).toBe("QA");
    expect(returned.searchParams.get("min")).toBe("100000");
    expect(returned.searchParams.has("thread")).toBe(false);
    await expect(row).toBeVisible();
  }
});

for (const role of ["business", "creator"] as const) {
  test(`${role} discovery fits desktop, tablet and small phones with inline details`, async ({
    page,
  }, info) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await page.goto(
      `${role === "business" ? businessUrl : creatorUrl}/?tab=${role === "business" ? "creators" : "market"}`,
    );
    const row = page.locator(role === "business" ? ".creator-row" : ".advertiser-row").first();
    for (const width of [320, 390, 600, 768, 920, 921, 1024, 1280, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(row).toBeVisible();
      if (role === "business") {
        await row.getByRole("button", { name: "성과 보기" }).click();
        await expect(row.getByRole("button", { name: "성과 접기" })).toHaveAttribute(
          "aria-expanded",
          "true",
        );
      } else {
        await expect(row.getByRole("link", { name: "공식 사이트" })).toBeVisible();
        await expect(row.getByRole("button", { name: /기업 보기|기업 접기/ })).toHaveCount(0);
        const market = page.locator(".advertiser-discovery");
        const marketBox = (await market.boundingBox())!;
        const contentBox = await page.locator(".console-content").evaluate((element) => ({
          width: element.clientWidth,
          padding: parseFloat(getComputedStyle(element).paddingLeft),
        }));
        expect(
          Math.abs(marketBox.width - (contentBox.width - 2 * contentBox.padding)),
        ).toBeLessThanOrEqual(1);
        const list = market.locator(".discovery-list");
        const columns = await list.evaluate(
          (element) => getComputedStyle(element).gridTemplateColumns.split(" ").length,
        );
        expect(columns).toBe(marketBox.width >= 900 ? 2 : 1);
        const first = (await row.locator(".discovery-actions .button").boundingBox())!;
        for (const item of await market.locator("article.advertiser-row").all()) {
          const action = (await item.locator(".discovery-actions .button").boundingBox())!;
          const box = (await item.boundingBox())!;
          const inset = await item.evaluate(
            (element) =>
              parseFloat(getComputedStyle(element).paddingRight) +
              parseFloat(getComputedStyle(element).borderRightWidth),
          );
          expect(Math.abs(action.x + action.width - box.x - box.width + inset)).toBeLessThanOrEqual(
            1,
          );
          expect(action.width).toBeGreaterThanOrEqual(104);
        }
        const identity = (await row.locator(".discovery-row-main").boundingBox())!;
        const links = (await row.locator(".advertiser-links").boundingBox())!;
        if (marketBox.width < 600) {
          expect(first.y).toBeGreaterThanOrEqual(links.y + links.height);
        } else {
          expect(first.x).toBeGreaterThanOrEqual(links.x + links.width);
          expect(first.y).toBeLessThan(links.y + links.height);
        }
        const heading = (await market.getByRole("heading", { name: "광고주 탐색" }).boundingBox())!;
        const count = (await market.locator(".discovery-count").boundingBox())!;
        expect(count.x).toBeGreaterThan(heading.x + heading.width);
        expect(count.y).toBeLessThan(heading.y + heading.height);
        const externalLinks = await row.getByRole("link").all();
        for (const link of externalLinks) {
          const box = (await link.boundingBox())!;
          expect(box.height).toBeGreaterThanOrEqual(44);
          expect(Math.abs(box.y - links.y)).toBeLessThanOrEqual(1);
        }
        expect(links.y).toBeGreaterThanOrEqual(identity.y + identity.height);
        expect(Math.abs(links.x - identity.x)).toBeLessThanOrEqual(1);
        const search = (await market.locator(".market-keyword-search").boundingBox())!;
        const filter = (await market
          .getByRole("checkbox", { name: "진행 중 제외", exact: true })
          .boundingBox())!;
        expect(filter.y).toBeGreaterThanOrEqual(search.y);
        await expect(market.getByRole("button", { name: "필터", exact: true })).toHaveCount(0);
        await expect(market.locator(".chat-detail-panel")).toHaveCount(0);
        await page.screenshot({
          path: info.outputPath(`advertisers-${width}.png`),
          fullPage: true,
        });
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(1);
      if (role === "business") await row.getByRole("button", { name: "성과 접기" }).click();
    }
  });
}

test("creator chunk loading and API loading keep the same responsive frame", async ({
  page,
}, info) => {
  await creatorLogin(page);
  let releaseChunk = () => {};
  const chunkReady = new Promise<void>((resolve) => {
    releaseChunk = resolve;
  });
  let releaseApi = () => {};
  const apiReady = new Promise<void>((resolve) => {
    releaseApi = resolve;
  });
  await page.route(/\/_next\/static\/chunks\/.*\.js$/, async (route) => {
    const response = await route.fetch();
    if ((await response.text()).includes("matching/advertisers/?")) await chunkReady;
    await route.fulfill({ response });
  });
  await page.route(/\/api\/matching\/advertisers\/\?/, async (route) => {
    const response = await route.fetch();
    await apiReady;
    await route.fulfill({ response });
  });
  await page.getByRole("button", { name: "탐색", exact: true }).click();
  const market = page.locator(".advertiser-discovery");
  await expect(market.locator(".advertiser-list-loading")).toBeVisible();
  const measure = () =>
    market.evaluate((element) => ({
      listTop: element.querySelector(".discovery-list")!.getBoundingClientRect().top,
      searchHeight: element.querySelector(".market-keyword-search")!.getBoundingClientRect().height,
    }));
  const before = new Map<number, Awaited<ReturnType<typeof measure>>>();
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    before.set(width, await measure());
    const panel = page.getByRole("dialog", { name: "탐색 조건", exact: true });
    if (width >= 921) {
      await expect(panel).toBeVisible();
      await expect(panel.getByRole("heading", { name: "탐색 조건", exact: true })).toBeVisible();
      await expect(panel.getByText("진행 중 제외", { exact: true })).toBeVisible();
      await expect(market.locator(".filter-toggle")).toBeHidden();
    } else {
      await expect(market.locator(".filter-toggle")).toBeVisible();
      await expect(panel).toBeHidden();
    }
    await page.screenshot({
      path: info.outputPath(`advertiser-chunk-${width}.png`),
      fullPage: true,
    });
  }
  releaseChunk();
  await expect(market.getByRole("combobox", { name: /제안 채널/ })).toBeVisible();
  await expect(market.locator(".advertiser-list-loading")).toHaveCount(0);
  for (const width of before.keys()) {
    await page.setViewportSize({ width, height: 900 });
    const after = await measure();
    expect(Math.abs(after.listTop - before.get(width)!.listTop)).toBeLessThanOrEqual(1);
    expect(Math.abs(after.searchHeight - before.get(width)!.searchHeight)).toBeLessThanOrEqual(1);
  }
  releaseApi();
  await expect(market.getByRole("group", { name: "광고주 목록" })).toHaveAttribute(
    "aria-busy",
    "false",
  );
});

test("creator loading preserves the responsive frame and hides stale rows when filters change", async ({
  page,
}, info) => {
  await creatorLogin(page);
  let release = () => {};
  let pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(/\/api\/matching\/advertisers\/\?/, async (route) => {
    const response = await route.fetch();
    await pending;
    await route.fulfill({ response });
  });
  await page.goto(`${creatorUrl}/?tab=market`);
  const market = page.locator(".advertiser-discovery");
  const list = market.getByRole("group", { name: "광고주 목록" });
  await expect(market.getByRole("combobox", { name: /제안 채널/ })).toBeVisible();
  await expect(list.locator(".advertiser-skeleton")).toHaveCount(4);
  await expect(list.getByRole("button")).toHaveCount(0);
  const measure = () =>
    market.evaluate((element) => {
      const rect = (selector: string) => element.querySelector(selector)!.getBoundingClientRect();
      const list = rect(".discovery-list");
      const search = rect(".market-keyword-search");
      const action = rect(".discovery-actions");
      return {
        left: list.left,
        top: list.top,
        width: list.width,
        searchTop: search.top,
        actionRight: action.right,
      };
    });
  const before = new Map<number, Awaited<ReturnType<typeof measure>>>();
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    before.set(width, await measure());
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
    await page.screenshot({
      path: info.outputPath(`advertiser-loading-${width}.png`),
      fullPage: true,
    });
  }
  release();
  await expect(list).toHaveAttribute("aria-busy", "false");
  await expect(list.locator(".advertiser-skeleton")).toHaveCount(0);
  for (const width of before.keys()) {
    await page.setViewportSize({ width, height: 900 });
    const after = await measure();
    // Card content varies in height; the list/search frame and action column stay fixed.
    for (const key of ["left", "top", "width", "searchTop", "actionRight"] as const)
      expect(
        Math.abs(after[key] - before.get(width)![key]),
        `${width}px ${key}: ${before.get(width)![key]} → ${after[key]}`,
      ).toBeLessThanOrEqual(1);
  }
  expect(await list.locator("article").count()).toBeGreaterThan(0);
  pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  if ((page.viewportSize()?.width || 0) <= 920)
    await market.getByRole("button", { name: "필터", exact: true }).click();
  await page.getByRole("checkbox", { name: "진행 중 제외" }).check();
  if ((page.viewportSize()?.width || 0) <= 920)
    await page.getByRole("button", { name: "탐색 조건 닫기", exact: true }).click();
  await expect(list).toHaveAttribute("aria-busy", "true");
  await expect(list.locator(".advertiser-skeleton")).toHaveCount(4);
  await expect(list.locator("article")).toHaveCount(0);
  await expect(list.getByRole("button")).toHaveCount(0);
  release();
  await expect(list).toHaveAttribute("aria-busy", "false");
});

test("channel discovery retains four PPL types, prices, CPV and audience filters", async ({
  page,
}) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators`);
  for (const name of ["브랜디드 PPL", "기획 PPL", "단순 PPL", "쇼츠 PPL"])
    await expect(page.getByRole("button", { name, exact: true })).toBeVisible();
  await expect(page.locator(".creator-row").first()).toContainText("원");
  if ((page.viewportSize()?.width || 0) <= 920)
    await page.getByRole("button", { name: /^필터/ }).click();
  await expect(page.getByRole("spinbutton", { name: "광고비 최소", exact: true })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "진행 중 제외" })).toBeVisible();
  await expect(page.locator(".campaign-picker")).toHaveCount(0);
});

test("advertiser search details and proposal preserve the result context without sending", async ({
  page,
}, info) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market`);
  const market = page.locator(".advertiser-discovery");
  const search = market.getByRole("textbox", { name: "기업 검색" });
  await search.fill("QA");
  await market.getByRole("button", { name: "검색", exact: true }).click();
  await expect(page).toHaveURL(/q=QA/);
  await search.fill("QA 승인");
  await market.getByRole("button", { name: "검색", exact: true }).click();
  await expect(page).toHaveURL(/q=QA/);
  await market.getByRole("checkbox", { name: "진행 중 제외", exact: true }).check();
  await expect(page).toHaveURL(/hide=1/);
  await market.getByRole("button", { name: "초기화", exact: true }).click();
  await expect(search).toHaveValue("");
  await expect(
    market.getByRole("checkbox", { name: "진행 중 제외", exact: true }),
  ).not.toBeChecked();
  const row = market
    .locator(".advertiser-row")
    .filter({ has: page.getByRole("button", { name: "제안하기", exact: true }) })
    .first();
  await expect(row).toBeVisible();
  const resultsUrl = page.url();
  await row.scrollIntoViewIfNeeded();
  const scrollBefore = await page.evaluate(() => ({
    window: window.scrollY,
    main: document.querySelector(".console-main")?.scrollTop || 0,
  }));
  await row.getByRole("button", { name: /상세 보기/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page).toHaveURL(/advertiser=/);
  await page.goBack();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(page.url()).toBe(resultsUrl);
  expect(
    await page.evaluate(() => ({
      window: window.scrollY,
      main: document.querySelector(".console-main")?.scrollTop || 0,
    })),
  ).toEqual(scrollBefore);
  await page.goForward();
  await expect(page.getByRole("button", { name: "검색 결과로 돌아가기" })).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "제안하기", exact: true }).click();
  await expect(page.getByText(/제안 수신:/)).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "닫기", exact: true }).click();
  await expect(page.getByRole("button", { name: "검색 결과로 돌아가기" })).toBeVisible();
  await page.getByRole("button", { name: "검색 결과로 돌아가기" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await row.getByRole("button", { name: "제안하기", exact: true }).click();
  await expect(page.getByText(/제안 수신:/)).toBeVisible();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "제안하기", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("dialog").getByRole("checkbox")).toBeEnabled();
  await page.screenshot({ path: info.outputPath("proposal-recipient.png"), fullPage: true });
  await page.getByRole("dialog").getByRole("button", { name: "닫기", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await row.getByRole("button", { name: "제안하기", exact: true }).click();
  await expect(page.getByText(/제안 수신:/)).toBeVisible();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "제안하기", exact: true }),
  ).toBeVisible();
});
