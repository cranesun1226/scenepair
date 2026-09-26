import { expect, test } from "@playwright/test";
import { operatorLogin } from "./qa";

for (const [role, username] of [
  ["manager", "qa-local-operator-manager"],
  ["viewer", "qa-local-operator-viewer"],
] as const) {
  test(`${role} can search, filter and inspect operational records`, async ({ page }) => {
    await operatorLogin(page, username);
    await expect(page.locator("#content")).toContainText("처리할 업무");
    await expect(page.getByRole("link", { name: "직접 거래 차단", exact: true })).toHaveCount(0);
    await page.goto("http://localhost:8100/admin/operations/search/?q=QA%20라이프");
    await expect(page.locator("body")).toContainText("QA 라이프 채널");

    for (const [model, term, filter] of [
      ["businessaccount", "QA 승인 광고주", "status__exact=REVIEW_APPROVED"],
      ["campaign", "QA 기획안 제출", "status__exact=AGREED"],
      ["matchoffer", "QA 조건 협의", "status__exact=SELECTED"],
      ["submission", "QA 기획안 제출", "status__exact=SUBMITTED"],
      ["settlement", "QA 정산 완료", "status__exact=CONFIRMED"],
    ] as const) {
      const listUrl = `http://localhost:8100/admin/matching/${model}/`;
      await page.goto(`${listUrl}?q=${encodeURIComponent(term)}`);
      await expect(page.locator("#result_list")).toContainText(term);
      await page.goto(`${listUrl}?${filter}`);
      await expect(page.locator("#result_list tbody tr").first()).toBeVisible();
      await page.goto(`${listUrl}?q=${encodeURIComponent(term)}`);
      await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
      await expect(page.locator("#content")).toContainText(term);
      if (model === "businessaccount") await expect(page.locator(".field-directory_registered_at .readonly")).not.toHaveText("-");
      if (role === "viewer") {
        await expect(page.locator('input[name="_save"]')).toHaveCount(0);
        await expect(page.locator('input[name="_delete"]')).toHaveCount(0);
      } else {
        await expect(page.locator('input[name="_save"]').first()).toBeVisible();
        await expect(page.locator('input[name="_delete"]')).toHaveCount(0);
      }
    }
    await page.goto("http://localhost:8100/admin/matching/collaborationprofile/?q=QA%20라이프");
    await expect(page.locator("#result_list")).toContainText("공개");
    await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
    await expect(page.locator(".field-discovery_paused_at")).toHaveCount(0);
    await expect(page.locator(".field-available")).toHaveCount(0);
    await page.goto("http://localhost:8100/admin/creators/channel/?q=QA%20라이프");
    await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
    await expect(page.locator(".field-last_requested_at")).toHaveCount(0);
  });
}
