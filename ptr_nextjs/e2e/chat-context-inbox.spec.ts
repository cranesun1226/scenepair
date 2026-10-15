import { expect, test } from "@playwright/test";
import { businessLogin, creatorLogin, businessUrl, creatorUrl } from "./qa";

for (const side of ["business", "creator"] as const) {
  test(`${side} 목록의 협업 패널에서 대화로 이어지고 모바일에서 닫을 수 있다`, async ({ page }) => {
    if (side === "business") await businessLogin(page);
    else await creatorLogin(page);
    await page.goto(
      `${side === "business" ? businessUrl : creatorUrl}/console${side === "creator" ? "/chat" : ""}`,
    );
    const mobile = (page.viewportSize()?.width || 1440) < 921;
    const trigger = page.getByRole("button", { name: "협업 확인", exact: true });
    if (mobile) await trigger.click();
    const overview = page.getByRole("dialog", { name: "협업 확인", exact: true });
    await expect(overview).toBeVisible();
    await expect(overview.getByRole("heading", { name: "다가오는 확인" })).toBeVisible();
    await expect(overview.locator(".chat-upcoming-item").first()).toBeVisible();
    if (mobile) {
      await overview.getByRole("button", { name: /닫기/ }).click();
      await expect(overview).not.toBeVisible();
      await expect(trigger).toBeFocused();
      await trigger.click();
    }
    await overview.locator(".chat-upcoming-item").first().click();
    await expect(page.getByRole("region", { name: "채팅방", exact: true })).toBeVisible();
    await expect(overview).toHaveCount(0);
    if (mobile) await page.getByRole("button", { name: "협업 관리", exact: true }).click();
    const details = page.getByRole("dialog", { name: "협업 관리", exact: true });
    await expect(details).toBeVisible();
    await expect(details.getByRole("heading", { name: "협업 요약", exact: true })).toBeVisible();
    await expect(details.locator(".workspace-next-action")).toBeVisible();
    if (mobile) {
      await details.getByRole("button", { name: /닫기/ }).click();
      await expect(details).not.toBeVisible();
      await expect(page.getByRole("region", { name: "채팅방", exact: true })).toBeVisible();
    }
    await page.screenshot({ path: test.info().outputPath(`${side}-connected-panel.png`) });
  });
}
