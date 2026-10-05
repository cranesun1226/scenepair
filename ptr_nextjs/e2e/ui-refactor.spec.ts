import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";

async function fits(page: Page) {
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
    .toBeLessThanOrEqual(1);
}

for (const side of ["creator", "business"] as const) {
  test(`${side} spacing, stable filters, settings and one management panel across devices`, async ({
    page,
  }) => {
    test.setTimeout(180000);
    // 화면 검증은 외부 수집 서비스의 로컬 호스트 접근 정책과 분리한다.
    await page.route("**/sentry-tunnel?*", (route) => route.fulfill({ json: {} }));
    await page.route("**/phx-relay/**", (route) => route.fulfill({ json: {} }));
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => {
      if (/\/(sentry-tunnel|phx-relay)[/?].* due to access control checks\.$/.test(error.message))
        return;
      pageErrors.push(error.message);
    });
    await (side === "creator" ? creatorLogin(page) : businessLogin(page));
    const origin = side === "creator" ? creatorUrl : businessUrl;
    for (const width of [320, 390, 639, 640, 768, 920, 921, 1024, 1320, 1359, 1360, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${origin}/?tab=settings`);
      const logout = page.getByRole("button", { name: "로그아웃", exact: true });
      const withdraw = page.getByRole("button", { name: "회원 탈퇴", exact: true });
      await expect(logout).toBeVisible();
      await expect(withdraw).toBeVisible();
      await expect
        .poll(() =>
          logout.evaluate((element) => {
            const peer =
              element.parentElement!.querySelector<HTMLButtonElement>("button:last-child")!;
            return Math.abs(element.getBoundingClientRect().y - peer.getBoundingClientRect().y);
          }),
        )
        .toBeLessThanOrEqual(1);
      const [first, second] = await logout.evaluate((element) => [
        element.getBoundingClientRect().toJSON(),
        element
          .parentElement!.querySelector<HTMLButtonElement>("button:last-child")!
          .getBoundingClientRect()
          .toJSON(),
      ]);
      expect(Math.abs(first!.y - second!.y)).toBeLessThanOrEqual(1);
      expect(first!.x + first!.width).toBeLessThanOrEqual(second!.x);
      await expect(page.getByText("차단 관리", { exact: true })).toHaveCount(0);
      await expect(page.getByRole("button", { name: "모든 기기에서 로그아웃" })).toHaveCount(0);
      await fits(page);
      await page.goto(`${origin}/?tab=${side === "creator" ? "market" : "creators"}`);
      if (side === "creator") {
        await expect(page.locator(".advertiser-row").first()).toBeVisible();
        await expect(page.locator(".fee-range")).toHaveCount(0);
        await fits(page);
        continue;
      }
      const toggle = page.getByRole("button", { name: /^필터/ });
      await expect(page.locator(".creator-row").first()).toBeVisible();
      if (width <= 920) {
        await expect(toggle).toBeVisible();
        const before = await toggle.evaluate((node) => {
          const r = node.getBoundingClientRect();
          return { x: r.x + scrollX, y: r.y + scrollY };
        });
        await toggle.click();
        await expect(page.locator("#discovery-filter-panel")).toBeVisible();
        const after = await toggle.evaluate((node) => {
          const r = node.getBoundingClientRect();
          return { x: r.x + scrollX, y: r.y + scrollY };
        });
        expect(Math.abs(after.x - before.x)).toBeLessThanOrEqual(1);
        expect(Math.abs(after.y - before.y)).toBeLessThanOrEqual(1);
      } else {
        await expect(toggle).not.toBeVisible();
        await expect(page.locator("#discovery-filter-panel")).toBeVisible();
      }
      const inputs = page.locator(".fee-range input");
      const min = await inputs.nth(0).boundingBox(),
        max = await inputs.nth(1).boundingBox();
      if (width <= 920) expect(Math.abs(min!.y - max!.y)).toBeLessThanOrEqual(1);
      else {
        expect(Math.abs(min!.x - max!.x)).toBeLessThanOrEqual(1);
        expect(max!.y).toBeGreaterThanOrEqual(min!.y + min!.height);
      }
      expect(min!.height).toBeGreaterThanOrEqual(44);
      await expect(page.getByRole("checkbox", { name: "직접 입력" })).toHaveCount(0);
      if (width === 320) {
        await inputs.nth(0).fill("-1");
        await inputs.nth(0).blur();
        await expect(page.locator(".fee-range .field-error")).toContainText("정수");
        await inputs.nth(0).fill("");
        await inputs.nth(0).blur();
        await expect(page.locator(".fee-range .field-error")).toHaveCount(0);
      }
      await fits(page);
      if (side === "business") {
        await expect(page.locator(".discovery .campaign-picker")).toHaveCount(0);
      }
    }
    await page.goto(`${origin}/`);
    await openChat(page, "QA 기획안 제출 · 광고주 검수");
    await page.setViewportSize({ width: 390, height: 900 });
    const trigger = page.getByRole("button", { name: "협업 관리", exact: true });
    await expect(trigger).toHaveAttribute("aria-expanded", "false");
    const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
    await expect(panel).not.toBeVisible();
    await trigger.click();
    await expect(panel).toBeVisible();
    await expect(panel.getByRole("heading", { name: "협업 요약" })).toBeVisible();
    await expect(panel.locator("summary").filter({ hasText: "작업 도구·상세 기록" })).toBeVisible();
    await expect(panel.locator(".stepper")).not.toBeVisible();
    await expect(page.locator(".chat-detail-panel[open]")).toHaveCount(1);
    await expect(page.getByRole("menuitem", { name: "제작물·진행 기록" })).toHaveCount(0);
    for (const width of [1440, 1024, 768, 390, 320, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(panel).toBeVisible();
      await expect(page.locator(".chat-detail-panel[open]")).toHaveCount(1);
      await fits(page);
      if (width < 640)
        await expect.poll(async () => (await panel.boundingBox())?.width).toBe(width);
    }
    await page.setViewportSize({ width: 390, height: 900 });
    await page.getByRole("button", { name: "협업 관리 닫기" }).click();
    await expect(panel).not.toBeVisible();
    await expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(pageErrors).toEqual([]);
  });
}

test("접어 둔 협업 조건도 다음 할 일에서 다시 열고 패널은 하나를 유지한다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await creatorLogin(page);
  await openChat(page, "QA 광고주 직접 제안 · 인플루언서 응답");
  const action = page.locator(".workspace-next-action button");
  await action.click();
  const terms = page
    .locator(".management-context > details")
    .filter({ has: page.locator("summary").filter({ hasText: /^협업 조건$/ }) });
  await expect(terms).toHaveAttribute("open", "");
  await terms.locator(":scope > summary").click();
  await expect(terms).not.toHaveAttribute("open", "");
  await action.click();
  await expect(terms).toHaveAttribute("open", "");
  await expect(page.locator(".chat-detail-panel[open]")).toHaveCount(1);
});

test("자동 수집 완료 때만 분석 내용을 갱신하고 현재 화면을 유지한다", async ({ page }) => {
  await creatorLogin(page);
  let finished = "2026-09-26T00:00:00Z",
    dashboards = 0,
    videos = 0,
    statuses = 0;
  await page.route("**/api/channels/*/sync/status/", (route) => {
    statuses++;
    return route.fulfill({ json: { status: "DONE", error_code: "", finished_at: finished } });
  });
  await page.route("**/api/channels/*/dashboard/**", async (route) => {
    dashboards++;
    await route.continue();
  });
  await page.route("**/api/channels/*/videos/**", async (route) => {
    videos++;
    await route.continue();
  });
  await page.goto(`${creatorUrl}/?tab=channel&sub=overview`);
  await expect(page.locator(".metric-grid").first()).toBeVisible();
  await expect.poll(() => statuses).toBeGreaterThan(0);
  const initial = dashboards,
    initialVideos = videos;
  const stableStatuses = statuses;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect.poll(() => statuses).toBeGreaterThan(stableStatuses);
  expect(dashboards).toBe(initial);
  finished = "2026-09-27T00:00:00Z";
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect.poll(() => dashboards).toBe(initial + 1);
  expect(videos).toBe(initialVideos);
  await expect(page.locator(".metric-grid").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /새로고침/ })).toHaveCount(0);
});
