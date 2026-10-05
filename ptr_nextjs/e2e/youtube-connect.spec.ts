import { expect, test } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";

test("채널 연결 동의는 미저장 편집 경고로 외부 이동이나 닫기를 막지 않는다", async ({ page }) => {
  await creatorLogin(page);
  const dialogs: string[] = [];
  page.on("dialog", async (dialog) => {
    dialogs.push(dialog.type());
    await dialog.dismiss();
  });
  await page.goto(`${creatorUrl}/?tab=channel`);
  await page.getByRole("button", { name: "채널 관리", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "채널 관리", exact: true });
  await panel.locator(".oauth-form input[name=consent]").check();
  await panel.getByRole("button", { name: "닫기", exact: true }).click();
  await expect(panel).toHaveCount(0);
  await expect(
    page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "채널 관리", exact: true }).click();
  await panel.locator(".oauth-form input[name=consent]").check();
  await page.goto(`${creatorUrl}/?tab=market`);
  await expect(page.getByRole("heading", { name: "광고주 탐색", exact: true })).toBeVisible();
  expect(dialogs).toEqual([]);
});
