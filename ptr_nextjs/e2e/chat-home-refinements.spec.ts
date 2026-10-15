import { expect, test } from "@playwright/test";
import { creatorLogin, showCreatorChat, businessLogin } from "./qa";

for (const side of ["business", "creator"] as const) {
  test(`${side} 확인 목록과 보관함은 중복 업무 버튼 없이 역할을 구분한다`, async ({ page }) => {
    if (side === "business") await businessLogin(page);
    else {
      await creatorLogin(page);
      await showCreatorChat(page);
    }
    const home = page.locator(".chat-overview:visible");
    await expect(home.getByRole("tablist", { name: "채팅 보기" })).toBeVisible();
    await expect(home.getByRole("searchbox")).toHaveCount(0);
    await expect(
      home.locator(".chat-pin, .chat-overview-task-open, .chat-home-stages"),
    ).toHaveCount(0);
    await expect(home.locator(".chat-overview-card").first()).toBeVisible();
    await home.getByRole("tab", { name: /보관함/ }).click();
    await expect(home.getByText("보관한 대화가 없습니다.", { exact: true })).toBeVisible();
    await home.getByRole("tab", { name: /내 확인 필요/ }).click();
    await expect(home.locator(".chat-overview-card").first()).toBeVisible();
  });
}
