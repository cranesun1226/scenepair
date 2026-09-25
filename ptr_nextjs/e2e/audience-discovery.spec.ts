import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

test("approved advertiser compares opted-in audience on desktop and mobile", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators`);
  await expect(page.getByRole("group", { name: "협업 가능 인플루언서 목록" })).toBeVisible();
  await page.locator(".market-filter-options > summary").click();
  test.skip(await page.getByRole("button", { name: "25~34세" }).count() === 0, "시청자 비교 기능이 꺼진 환경입니다.");
  await page.getByRole("button", { name: "25~34세" }).click();
  await page.locator("#discovery-target-gender").click();
  await page.getByRole("option", { name: "여성" }).click();

  const row = page.getByRole("group", { name: "협업 가능 인플루언서 목록" })
    .locator(".directory-card").filter({ hasText: "QA 라이프 채널" });
  await expect(row).toContainText("34.5%");
  await expect(row).toContainText("타깃 CPV 추정");
  await page.screenshot({ path: "/private/tmp/porturun-audience-desktop.png", fullPage: true });

  await row.getByRole("button", { name: "채널 상세" }).click();
  const detail = page.getByRole("dialog", { name: "QA 라이프 채널" });
  await expect(detail).toContainText("연령×성별 · 90일");
  await expect(detail).toContainText("국가별 조회 · 90일");
  await expect(detail).toContainText("최근 28일");
  await expect(detail).toContainText("최근 90일");
  await page.screenshot({ path: "/private/tmp/porturun-audience-detail-desktop.png", fullPage: true });
  await detail.locator(".dialog-body").evaluate(node => { node.scrollTop = node.scrollHeight; });
  await page.screenshot({ path: "/private/tmp/porturun-audience-detail-bottom-desktop.png" });

  await page.setViewportSize({ width: 390, height: 844 });
  await detail.locator(".dialog-body").evaluate(node => { node.scrollTop = 0; });
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: "/private/tmp/porturun-audience-detail-mobile.png", fullPage: true });
  await detail.locator(".dialog-body").evaluate(node => { node.scrollTop = node.scrollHeight; });
  await page.screenshot({ path: "/private/tmp/porturun-audience-detail-bottom-mobile.png" });
  await detail.getByRole("button", { name: "닫기" }).click();
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: "/private/tmp/porturun-audience-mobile.png", fullPage: true });
});

test("creator channel keeps its reports and settings readable on desktop and mobile", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
  await expect(page.getByRole("tab", { name: "성과" })).toBeVisible();
  await expect(page.getByText("광고주에게 자동 공개되지 않습니다")).toHaveCount(0);
  await expect(page.getByText(/요청 20\d\d-|일별 집계 20\d\d-/)).toHaveCount(0);
  await page.screenshot({ path: "/private/tmp/porturun-creator-channel-desktop.png", fullPage: true });
  await page.getByRole("tab", { name: "시청자" }).click();
  await page.screenshot({ path: "/private/tmp/porturun-creator-audience-desktop.png", fullPage: true });
  await page.getByRole("button", { name: "채널 관리" }).click();
  await page.getByRole("dialog", { name: "채널 관리" }).screenshot({ path: "/private/tmp/porturun-creator-manage-desktop.png" });
  await page.getByRole("dialog", { name: "채널 관리" }).getByRole("button", { name: "닫기" }).click();
  await page.getByRole("tab", { name: "협업 설정" }).click();
  await expect(page.getByRole("checkbox", { name: "브랜디드 PPL" })).toBeVisible();
  await expect(page.getByText("협업 조건 삭제·미확정 공유 철회")).toBeVisible();
  await expect(page.getByRole("button", { name: "탐색에서 숨기기" })).toBeVisible();
  await expect(page.getByText("광고주에게 보이는 정보")).toHaveCount(0);
  await page.screenshot({ path: "/private/tmp/porturun-creator-settings-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await expect(page.getByRole("tab", { name: "협업 설정" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "브랜디드 PPL" })).toBeVisible();
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: "/private/tmp/porturun-creator-settings-mobile.png", fullPage: true });
  await page.getByRole("button", { name: "채널 관리" }).click();
  await page.getByRole("dialog", { name: "채널 관리" }).screenshot({ path: "/private/tmp/porturun-creator-manage-mobile.png" });
  await page.getByRole("dialog", { name: "채널 관리" }).getByRole("button", { name: "닫기" }).click();
  await page.getByRole("tab", { name: "시청자" }).click();
  await page.screenshot({ path: "/private/tmp/porturun-creator-audience-mobile.png", fullPage: true });
  await page.getByRole("tab", { name: "성과" }).click();
  await page.screenshot({ path: "/private/tmp/porturun-creator-performance-mobile.png", fullPage: true });
  for (const [label, days] of [["90일", 90], ["1년", 365]] as const) {
    const response = page.waitForResponse(result => result.url().includes("/dashboard/") && result.url().includes(`period=${days}`));
    await page.getByRole("radio", { name: label }).click();
    await response;
    await expect(page.getByRole("radio", { name: label })).toHaveAttribute("aria-checked", "true");
    await expect(page.getByRole("heading", { name: "일별 추이" })).toBeVisible();
    await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
  await page.screenshot({ path: "/private/tmp/porturun-creator-performance-year-mobile.png", fullPage: true });
  await page.getByRole("button", { name: "공개 영상 목록" }).click();
  await page.screenshot({ path: "/private/tmp/porturun-creator-videos-mobile.png", fullPage: true });
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("tab", { name: "협업 설정" }).click();
  const price = page.getByRole("textbox", { name: "브랜디드 PPL 확정가" });
  await expect(price).toHaveValue("600,000");
  await price.fill("750000");
  await price.blur();
  await expect(price).toHaveValue("750,000");
  await page.reload();
  await expect(price).toHaveValue("600,000");
});

test("creator channel handles narrow screens and missing analytics", async ({ page }) => {
  await creatorLogin(page);
  await page.setViewportSize({ width: 320, height: 720 });
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
  await expect(page.getByRole("heading", { name: "일별 추이" })).toBeVisible();
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: "/private/tmp/porturun-creator-performance-narrow.png", fullPage: true });
  await page.getByRole("button", { name: "채널 관리" }).click();
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("dialog", { name: "채널 관리" }).screenshot({ path: "/private/tmp/porturun-creator-manage-narrow.png" });
  await page.getByRole("dialog", { name: "채널 관리" }).getByRole("button", { name: "닫기" }).click();

  await page.route("**/api/channels/*/dashboard/?period=28", async route => {
    const original = await (await route.fetch()).json();
    const summary = original.reports.summary;
    original.reports.summary = { ...summary, status: "EMPTY_OR_LIMITED", rows: [] };
    original.reports.daily = { ...original.reports.daily, status: "EMPTY_OR_LIMITED", rows: [] };
    await route.fulfill({ json: original });
  });
  await page.reload();
  await expect(page.getByText("해당 기간의 데이터가 없거나 개인정보 보호로 제공이 제한될 수 있습니다.")).toBeVisible();
  await page.screenshot({ path: "/private/tmp/porturun-creator-empty-mobile.png", fullPage: true });
  await page.unroute("**/api/channels/*/dashboard/?period=28");

  await page.route("**/api/channels/*/sync/status/", async route => {
    const original = await (await route.fetch()).json();
    await route.fulfill({ json: { ...original, error_code: "TRANSIENT_ERROR" } });
  });
  await page.reload();
  await expect(page.getByText("YouTube 연결이 잠시 원활하지 않습니다. 잠시 후 다시 시도해 주세요.")).toBeVisible();
  await page.screenshot({ path: "/private/tmp/porturun-creator-error-mobile.png", fullPage: true });
  await page.unroute("**/api/channels/*/sync/status/");

  await page.route("**/api/channels/", async route => {
    const original = await (await route.fetch()).json();
    original.channels[0] = { ...original.channels[0], status: "PAUSED", metadata: {}, metadata_at: null, has_offers: true };
    await route.fulfill({ json: original });
  });
  await page.route("**/api/channels/*/dashboard/?period=28", async route => {
    const original = await (await route.fetch()).json();
    original.channel = { ...original.channel, status: "PAUSED", metadata: {}, metadata_at: null, has_offers: true };
    await route.fulfill({ json: original });
  });
  await page.reload();
  await page.getByRole("button", { name: "채널 관리" }).click();
  const manager = page.getByRole("dialog", { name: "채널 관리" });
  await expect(manager.getByText("수집 중단 · 저장 데이터 삭제됨")).toBeVisible();
  await expect(manager.getByText("제안 기록이 있어 연결 해제 불가")).toBeVisible();
  await manager.screenshot({ path: "/private/tmp/porturun-creator-reconnect-mobile.png" });
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
