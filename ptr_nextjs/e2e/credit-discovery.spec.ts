import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl } from "./qa";

test("locked metrics, bulk quote and keyboard selection fit advertiser screens", async ({ page }) => {
  test.skip(process.env.QA_CREDIT_UI !== "1", "독립 과금 테스트 DB에서만 실행합니다.");
  await businessLogin(page);
  const wallet = await (await page.request.get(`${businessUrl}/api/business/credits/wallet/`)).json();
  expect(wallet.payment_mode).toBe("test");
  expect(wallet.balance).toBe(0);
  await page.goto(`${businessUrl}/?tab=creators`);
  const api = await (await page.request.get(`${businessUrl}/api/business/creator-channels/`)).json();
  expect(api.creators.length).toBeGreaterThan(0);
  for (const item of api.creators) {
    expect(item.access.state).toBe("LOCKED");
    for (const field of ["cpv", "target_cpv", "avg_views", "target_share"]) expect(item[field]).toBeNull();
    for (const price of item.prices) expect(price.cpv).toBeNull();
  }
  const row = page.locator(".creator-row").filter({ hasText: "QA 라이프 채널" });
  await expect(row.getByRole("button", { name: "대화 이어가기" })).toBeVisible();
  await expect(row).toContainText("해제 후 확인");
  const selection = row.getByRole("checkbox", { name: "QA 라이프 채널 선택" });
  await selection.focus();
  await page.keyboard.press("Space");
  await expect(selection).toBeChecked();
  await page.getByRole("button", { name: "상위 10개", exact: true }).click();
  const quote = page.getByRole("dialog", { name: "채널 해제 확인" });
  await expect(quote).toContainText("광고 집행 예상 보수");
  await expect(quote).toContainText("채널 해제 비용");
  await expect(quote).toContainText("제외 9개");
  await expect(quote).toContainText("잔액이 부족합니다");
  await expect(quote.getByRole("button", { name: "1크레딧 사용하고 해제" })).toBeDisabled();
  await quote.getByRole("button", { name: "닫기" }).click();
  await expect(selection).toBeChecked();
  await page.locator(".filter-toggle").click();
  await page.getByRole("button", { name: "25~34세", exact: true }).click();
  await page.locator("#discovery-target-gender").click();
  await page.getByRole("option", { name: "여성", exact: true }).click();
  await expect(row).toContainText("타깃 CPV");
  await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await expect(row.getByRole("checkbox", { name: "QA 라이프 채널 선택" })).toBeVisible();
  }
  await page.locator("#discovery-ordering").click();
  await page.getByRole("option", { name: "타깃 CPV 낮은 순", exact: true }).click();
  const targetRange = page.locator("fieldset").filter({ has: page.locator("legend", { hasText: "타깃 CPV · 원" }) });
  await targetRange.getByRole("spinbutton").last().fill("9999");
  await expect(page.getByLabel("적용한 검색 조건")).toContainText("타깃 CPV 0~9,999원");
  await page.getByRole("button", { name: "25~34세", exact: true }).click();
  await page.locator("#discovery-target-gender").click();
  await page.getByRole("option", { name: "전체", exact: true }).click();
  await expect(page.locator("#discovery-ordering")).toContainText("CPV 낮은 순");
  await expect(targetRange.getByRole("spinbutton").last()).toHaveValue("");
  await expect(page.locator(".creator-market").getByRole("alert")).toHaveCount(0);
  await expect(row).toContainText("해제 후 확인");
});
