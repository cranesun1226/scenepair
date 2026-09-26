import { expect, test } from "@playwright/test";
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
      await page.locator(".discovery-filters > summary").click();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      await page.locator(".discovery-filters > summary").click();
      await page.screenshot({ path: `/tmp/porturun-discovery-${role}-${width}.png` });
    }
  });
}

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
  await page.goto(`${businessUrl}/?tab=company`);
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aY9sAAAAASUVORK5CYII=", "base64");
  await page.getByLabel("기업 로고 파일").setInputFiles({ name: "qa-logo.png", mimeType: "image/png", buffer: png });
  await expect(page.locator(".business-logo-editor img")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "로고 삭제" })).toBeEnabled();
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&view=company&q=QA+승인`);
  const logo = page.locator(".company-row .discovery-avatar img");
  await expect(logo).toHaveCount(1);
  await expect.poll(() => logo.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  await page.goto(`${businessUrl}/?tab=company`);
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
