import { expect, test } from "@playwright/test";
import { djangoUrl, operatorLogin } from "./qa";

test("administrator MFA and navigation fit a touch viewport", async ({ page }) => {
  await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/login/`);
  await expect(page.getByLabel("계정명", { exact: true })).toBeVisible();
  await expect(page.getByLabel("비밀번호", { exact: true })).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  ).toBeTruthy();
  await operatorLogin(page, "qa-local-operator-viewer");
  await expect(page.locator("#content")).toContainText("처리할 업무");
  await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/auth/user/`);
  await expect(page.locator('select[name="action"]')).toHaveCount(0);
});
