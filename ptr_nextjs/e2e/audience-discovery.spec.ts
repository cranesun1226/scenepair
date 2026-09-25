import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

test("approved advertiser compares opted-in audience on desktop and mobile", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators`);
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

test("creator channel keeps analytics separate from collaboration consent", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
  await expect(page.getByRole("tab", { name: "성과" })).toBeVisible();
  await expect(page.getByText("광고주에게 자동 공개되지 않습니다")).toHaveCount(0);
  await page.screenshot({ path: "/private/tmp/porturun-creator-channel-desktop.png", fullPage: true });
  await page.getByRole("tab", { name: "협업 설정" }).click();
  await expect(page.getByText("시청자 통계 활용 동의 완료")).toBeVisible();
  await expect(page.getByText("조건 삭제·미확정 공유 철회")).toBeVisible();
  await expect(page.getByText("광고주에게 보이는 정보")).toHaveCount(0);
  await page.screenshot({ path: "/private/tmp/porturun-creator-settings-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await expect(page.getByRole("tab", { name: "협업 설정" })).toBeVisible();
  await expect(page.getByText("시청자 통계 활용 동의 완료")).toBeVisible();
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: "/private/tmp/porturun-creator-settings-mobile.png", fullPage: true });
});
