import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

for (const role of ["business", "creator"] as const) {
  test(`${role} discovery fits desktop, tablet and small phones with inline details`, async ({ page }) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?tab=${role === "business" ? "creators" : "market"}`);
    const row = page.locator(".discovery-row").first();
    await expect(row).toBeVisible();
    for (const width of [1440, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: width <= 390 ? 844 : 1000 });
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      const collapsed = await row.boundingBox();
      expect(collapsed!.height).toBeLessThan(width <= 390 ? 225 : 180);
      const buttons = await row.locator("button").evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().height));
      expect(buttons.every(height => height >= 44)).toBe(true);
      await expect(row.locator(".discovery-avatar")).toBeVisible();
      await expect(row.locator("a.discovery-identity")).toHaveAttribute("target", "_blank");
      await row.getByRole("button", { name: role === "business" ? "성과 보기" : "조건 보기" }).click();
      await expect(row.locator(".discovery-expanded")).toBeVisible();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      await row.getByRole("button", { name: role === "business" ? "성과 접기" : "조건 접기" }).click();
      await page.locator(".filter-toggle").click();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      await page.locator(".filter-toggle").click();
      await page.screenshot({ path: `/tmp/porturun-discovery-${role}-${width}.png` });
    }
  });
}

async function expectAlignedRows(page: Page, numeric: boolean) {
  await page.evaluate(() => document.fonts.ready);
  await expect.poll(async () => page.locator(".discovery-list").evaluate((list, numeric) => {
    const rows = [...list.querySelectorAll<HTMLElement>(".discovery-row")];
    const ordinary = rows.filter(row => !row.hasAttribute("data-wide-price"));
    const spread = (values: number[]) => values.length ? Math.max(...values) - Math.min(...values) : 0;
    const starts = (selector: string) => ordinary.flatMap(row => {
      const element = row.querySelector(selector);
      return element ? [element.getBoundingClientRect().left] : [];
    });
    const amountsFit = rows.every(row => {
      const price = row.querySelector(".discovery-price")!.getBoundingClientRect();
      return [...row.querySelectorAll(".discovery-amount")].every(amount => {
        const box = amount.getBoundingClientRect();
        return box.left >= price.left - 1 && box.right <= price.right + 1 && box.height < 30;
      });
    });
    const controlsFit = rows.every(row => {
      const buttons = [...row.querySelectorAll<HTMLButtonElement>(".discovery-actions .button")];
      const boxes = buttons.map(button => button.getBoundingClientRect());
      return buttons.every((button, i) => boxes[i].height >= 44 && button.scrollWidth <= button.clientWidth + 1)
        && (boxes.length < 2 || boxes[0].right <= boxes[1].left + 1 || boxes[0].bottom <= boxes[1].top + 1);
    });
    const cellsFit = rows.every(row => {
      const cells = [...row.children].map(child => child.getBoundingClientRect());
      const bounds = row.getBoundingClientRect();
      return cells.every((cell, i) => cell.left >= bounds.left - 1 && cell.right <= bounds.right + 1
        && cells.slice(i + 1).every(other => cell.right <= other.left + 1 || cell.left >= other.right - 1 || cell.bottom <= other.top + 1 || cell.top >= other.bottom - 1));
    });
    const arrowsFit = rows.every(row => {
      const arrow = row.querySelector(".discovery-external")?.getBoundingClientRect();
      const name = row.querySelector(".discovery-name-label")?.getBoundingClientRect();
      return !arrow || !name || Math.abs(arrow.top - name.top) <= 3;
    });
    return {
      comparableRows: ordinary.length >= 2,
      pricesAligned: spread(starts(numeric ? ".discovery-amount" : ".discovery-price")) <= 1,
      metricsAligned: spread(starts(".discovery-metric strong")) <= 1,
      buttonsAligned: spread(starts(".discovery-actions .primary")) <= 1,
      buttonWidthsMatch: spread(rows.map(row => row.querySelector(".discovery-actions .primary")!.getBoundingClientRect().width)) <= 1,
      amountsFit, controlsFit, cellsFit, arrowsFit,
      compact: ordinary.every(row => row.getBoundingClientRect().height < 225 || row.classList.contains("expanded")),
      subscriberUnitsFit: rows.every(row => [...row.querySelectorAll(".discovery-subscriber-count")].every(count => count.getClientRects().length === 1 && count.getBoundingClientRect().right <= row.querySelector(".discovery-row-main")!.getBoundingClientRect().right + 1)),
      pageFits: document.documentElement.scrollWidth <= innerWidth + 1,
    };
  }, numeric)).toEqual({ comparableRows: true, pricesAligned: true, metricsAligned: true, buttonsAligned: true, buttonWidthsMatch: true, amountsFit: true, controlsFit: true, cellsFit: true, arrowsFit: true, compact: true, subscriberUnitsFit: true, pageFits: true });
}

for (const role of ["business", "creator"] as const) {
  test(`${role} discovery fits mixed amounts and stable action columns`, async ({ page, isMobile }) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    const errors: string[] = [];
    page.on("pageerror", error => {
      // WebKit can block local telemetry requests; keep UI/ResizeObserver errors visible.
      if (/\/(sentry-tunnel|phx-relay)[/?].* due to access control checks\.$/.test(error.message)) return;
      errors.push(error.message);
    });
    const origin = role === "business" ? businessUrl : creatorUrl;
    const endpoint = role === "business" ? "/api/business/creators/" : "/api/matching/discover/";
    const original = await page.request.get(`${origin}${endpoint}?kind=campaign`).then(response => response.json());
    const sample = role === "business" ? original.creators[0] : original.items[0].campaign;
    const amounts = [700_000, 700_000, 1, 30_000, 10_000_000, 90_000_000_000, Number.MAX_SAFE_INTEGER];
    const items = amounts.map((amount, i) => ({
      ...sample,
      id: `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
      channel_id: `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
      title: i === 4 ? "이름이 길어도 가격 열을 밀어내지 않는 채널과 캠페인" : "QA 라이프 채널",
      price: amount, budget_min: amount, budget_max: i < 2 ? 1_500_000 : amount,
      contact_thread: i % 2 ? { kind: "inquiry", id: "00000000-0000-4000-8000-000000000099" } : null,
      cpv: i % 2 ? null : 99_999.9, target_cpv: i % 2 ? null : 99_999.9, target_share: i % 2 ? null : 55.5,
    }));
    await page.route(url => url.pathname === endpoint, route => route.fulfill({ json: role === "business"
      ? { creators: items, total: items.length, analytics_enabled: true }
      : { items: items.map(campaign => ({ campaign })), total: items.length } }));
    await page.goto(`${origin}/?tab=${role === "business" ? "creators&age=age25-34" : "market"}`);
    await expect(page.locator(".discovery-row")).toHaveCount(items.length);
    // Also cover both sides of the container queries and the sidebar breakpoint.
    for (const width of [1440, 1179, 1178, 1177, 1024, 929, 928, 927, 921, 920, 919, 768, 390, 320, 1440]) {
      await page.setViewportSize({ width, height: 1000 });
      await expectAlignedRows(page, true);
      const matchingPrices = await page.locator(".discovery-row .discovery-price strong").evaluateAll(values => values.slice(0, 2).map(value => value.getBoundingClientRect().height));
      expect(Math.abs(matchingPrices[0] - matchingPrices[1])).toBeLessThanOrEqual(1);
      // Desktop keyboard navigation; mobile WebKit uses touch navigation.
      if (!isMobile && [1440, 768, 390].includes(width)) {
        const actions = page.locator(".discovery-row").first().locator(".discovery-actions");
        await actions.locator(".quiet").focus();
        await page.keyboard.press("Tab");
        await expect(actions.locator(".primary")).toBeFocused();
      }
      if ([1440, 390, 320].includes(width)) await page.screenshot({ path: `/tmp/porturun-discovery-alignment-${role}-${width}.png` });
    }
    await page.setViewportSize({ width: 320, height: 1000 });
    await expect(page.locator(".discovery-row").last()).toHaveAttribute("data-wide-price", "true");
    await expect(page.locator(".discovery-row .discovery-amount").last()).toHaveText("9,007,199,254,740,991원");
    if (role === "creator") {
      const first = page.locator(".discovery-row").first();
      await first.getByRole("button", { name: "조건 보기" }).click();
      await expectAlignedRows(page, true);
      await first.getByRole("button", { name: "조건 접기" }).click();
    }
    await page.unrouteAll({ behavior: "wait" });
    expect(errors).toEqual([]);
  });
}

test("company discovery fits campaign counts and different chat labels", async ({ page }) => {
  await creatorLogin(page);
  const original = await page.request.get(`${creatorUrl}/api/matching/companies/`).then(response => response.json());
  const companies = [1, 1234, 0].map((count, i) => ({ ...original.companies[0], id: `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`, open_campaign_count: count, contact_thread: i % 2 ? { kind: "inquiry", id: "00000000-0000-4000-8000-000000000099" } : null }));
  await page.route("**/api/matching/company-directory/?**", route => route.fulfill({ json: { items: companies.map(company => ({ kind: "registered", company })), total: companies.length } }));
  await page.goto(`${creatorUrl}/?tab=market&view=company`);
  await expect(page.locator(".company-row")).toHaveCount(3);
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    await expectAlignedRows(page, false);
  }
  await page.unrouteAll({ behavior: "wait" });
});

test("company discovery fits registered and researched brands with evidence", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&view=company`);
  const external = page.locator(".external-company-row").filter({ hasText: "QA 조사 브랜드" });
  await expect(external).toBeVisible();
  await expect(external).toContainText("미가입 기업");
  await expect(external.getByRole("button", { name: "채팅하기" })).toHaveCount(0);
  await expect(external.getByRole("link", { name: /기업 사이트 방문/ })).toHaveAttribute("href", "https://example.test/researched-brand");
  await expectAlignedRows(page, false);
  await page.getByLabel("가입 여부").click();
  await page.getByRole("option", { name: "미가입 기업", exact: true }).click();
  await expect(page).toHaveURL(/registration=external/);
  await expect(page.locator(".company-row:not(.external-company-row)")).toHaveCount(0);
  await external.getByRole("button", { name: "광고 근거 보기" }).click();
  await expect(external.locator(".directory-evidence")).toContainText("YouTube 영상");
  await expect(external).not.toContainText("QA 비공개 조사 메모");
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await expect(external.getByRole("link", { name: /기업 사이트 방문/ })).toBeVisible();
    await expect(external.getByText(/광고 이력 확인/)).toBeVisible();
    if ([1440, 390].includes(width)) await page.screenshot({ path: `/tmp/porturun-directory-${width}.png` });
  }
  await page.getByLabel("가입 여부").click();
  await page.getByRole("option", { name: "전체", exact: true }).click();
  await expect(page.locator(".company-row:not(.external-company-row)").first()).toBeVisible();
  await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  await external.getByRole("button", { name: "광고 근거 보기" }).focus();
  await expect(external.getByRole("button", { name: "광고 근거 보기" })).toBeFocused();
  await page.getByRole("button", { name: "쇼츠 PPL", exact: true }).click();
  await expect(external).toHaveCount(0);
  await expect(page.locator(".directory-explanation")).toContainText("공개 캠페인이 있는 가입 광고주");
});

test("opening a draft preserves filters and expanded row without creating an inquiry", async ({ page }) => {
  await businessLogin(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${businessUrl}/?tab=creators&q=QA+리뷰&sort=fee_asc&ppl=SIMPLE`);
  const before = await page.request.get(`${businessUrl}/api/business/inquiries/`).then(response => response.json());
  const row = page.locator(".discovery-row");
  await expect(row).toHaveCount(1);
  await row.getByRole("button", { name: "성과 보기" }).click();
  await row.getByRole("button", { name: "채팅하기" }).click();
  await expect(page.getByRole("textbox", { name: "메시지 입력" })).toBeVisible();
  const after = await page.request.get(`${businessUrl}/api/business/inquiries/`).then(response => response.json());
  expect(after.inquiries.length).toBe(before.inquiries.length);
  await page.getByRole("button", { name: "이전 화면으로" }).click();
  await expect(row.locator(".discovery-expanded")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "검색" })).toHaveValue("QA 리뷰");
  expect(new URL(page.url()).searchParams.get("sort")).toBe("fee_asc");
  await expect(page.getByRole("button", { name: "단순 PPL", exact: true })).toHaveAttribute("aria-pressed", "true");
});

test("lost first-message response retries the same inquiry and message", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators&q=QA+리뷰&ppl=SIMPLE`);
  await page.locator(".discovery-row").getByRole("button", { name: "채팅하기" }).click();
  const keys: string[] = [];
  let firstThread: { kind: string; id: string };
  await page.route("**/api/business/inquiries/start/", async route => {
    keys.push(route.request().postDataJSON().client_key);
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    if (keys.length === 1) { firstThread = (await response.json()).thread; await route.abort("failed"); }
    else { expect((await response.json()).thread).toEqual(firstThread); await route.fulfill({ response }); }
  });
  await page.getByRole("textbox", { name: "메시지 입력" }).fill("QA 문의 재시도 확인");
  await page.getByRole("button", { name: "메시지 보내기" }).click();
  await expect(page.locator(".chat-send-error")).toBeVisible();
  await page.getByRole("button", { name: "다시 보내기" }).click();
  await expect(page).toHaveURL(/thread=inquiry/);
  await expect(page.locator(".room-bubble.mine")).toHaveCount(1);
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBe(keys[1]);
  await expect(page.locator(".chat-main")).toContainText("상대방이 답장하면");
});

test("business logo upload appears on creator discovery and can be removed", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=info`);
  await page.getByRole("button", { name: "정보 수정", exact: true }).click();
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aY9sAAAAASUVORK5CYII=", "base64");
  await page.getByLabel("기업 로고 파일").setInputFiles({ name: "qa-logo.png", mimeType: "image/png", buffer: png });
  await expect(page.locator(".business-logo-editor img")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "로고 삭제" })).toBeEnabled();
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&view=company&q=QA+승인`);
  const logo = page.locator(".company-row .discovery-avatar img");
  await expect(logo).toHaveCount(1);
  await expect.poll(() => logo.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  await page.goto(`${businessUrl}/?tab=company&companyTab=info`);
  await page.getByRole("button", { name: "정보 수정", exact: true }).click();
  await page.getByRole("button", { name: "로고 삭제" }).click();
  await expect(page.locator(".business-logo-editor img")).toHaveCount(0);
});

test("discovery pages request twenty rows and restore page history", async ({ page }) => {
  await businessLogin(page);
  const original = await page.request.get(`${businessUrl}/api/business/creators/`).then(response => response.json());
  const sample = original.creators[0];
  const offsets: number[] = [];
  await page.route(/\/api\/business\/creators\/\?/, async route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("limit")).toBe("20");
    const offset = Number(params.get("offset")); offsets.push(offset);
    const creators = Array.from({ length: Math.min(20, 45 - offset) }, (_, i) => ({ ...sample, channel_id: `00000000-0000-4000-8000-${String(offset+i).padStart(12, "0")}`, title: `페이지 검증 채널 ${offset+i+1}`, contact_thread: null }));
    await route.fulfill({ json: { creators, total: 45, limit: 20, offset, analytics_enabled: false } });
  });
  await page.goto(`${businessUrl}/?tab=creators`);
  await expect(page.locator(".discovery-row")).toHaveCount(20);
  const pager = page.getByRole("navigation", { name: "탐색 페이지" });
  await pager.getByRole("button", { name: "다음" }).click();
  await expect(page.locator(".discovery-row").first()).toContainText("페이지 검증 채널 21");
  await expect(page.locator(".discovery-count")).toBeFocused();
  await pager.getByRole("button", { name: "다음" }).click();
  await expect(page.locator(".discovery-row")).toHaveCount(5);
  await expect(pager.getByRole("button", { name: "다음" })).toBeDisabled();
  await page.goBack();
  await expect(page.locator(".discovery-row").first()).toContainText("페이지 검증 채널 21");
  // 개발 모드의 StrictMode는 최초 효과를 재실행할 수 있다.
  expect(offsets.filter((offset, index) => !index || offset !== offsets[index - 1])).toEqual([0, 20, 40, 20]);
});

test("advertiser retires campaign URLs without changing filters or general chat targets", async ({ page }) => {
  await businessLogin(page);
  // Resolve the general target even if another test already contacted this channel.
  await page.route("**/api/business/creators/?**", async route => {
    const response = await route.fetch();
    const data = await response.json();
    await route.fulfill({ json: { ...data, creators: data.creators.map((row: { contact_thread?: unknown }) => ({ ...row, contact_thread: null })) } });
  });
  let optionRequests = 0;
  const directoryQueries: URLSearchParams[] = [];
  const resolveQueries: URLSearchParams[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/api/business/campaigns/options/") optionRequests++;
    if (url.pathname === "/api/business/creators/") directoryQueries.push(url.searchParams);
    if (url.pathname === "/api/business/inquiries/resolve/") resolveQueries.push(url.searchParams);
  });
  await page.goto(`${businessUrl}/?tab=creators&campaign=obsolete&q=QA+리뷰&ppl=SIMPLE&sort=fee_asc`);
  const row = page.locator(".discovery-row");
  await expect(row).toHaveCount(1);
  await expect(page.locator(".campaign-picker")).toHaveCount(0);
  await expect.poll(() => new URL(page.url()).searchParams.has("campaign")).toBe(false);
  await row.getByRole("button", { name: "성과 보기" }).click();
  await row.getByRole("button", { name: "채팅하기" }).click();
  await expect(page.getByRole("textbox", { name: "메시지 입력" })).toBeVisible();
  expect(resolveQueries.length).toBeGreaterThan(0);
  expect(resolveQueries.every(params => !params.has("campaign_id"))).toBe(true);
  await page.getByRole("button", { name: "이전 화면으로" }).click();
  await expect(row.locator(".discovery-expanded")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "검색" })).toHaveValue("QA 리뷰");
  expect(new URL(page.url()).searchParams.get("sort")).toBe("fee_asc");
  // Old history entries must be normalized on popstate as well.
  await page.evaluate(() => {
    history.pushState(history.state, "", location.href + "&campaign=old-history&page=1");
    dispatchEvent(new PopStateEvent("popstate", { state: history.state }));
  });
  await expect.poll(() => new URL(page.url()).searchParams.has("campaign")).toBe(false);
  await expect(row).toHaveCount(1);
  expect(directoryQueries.length).toBeGreaterThan(0);
  expect(directoryQueries.every(params => !params.has("campaign_id"))).toBe(true);
  expect(optionRequests).toBe(0);
});
