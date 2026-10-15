import { expect, test } from "@playwright/test";
import { businessLogin, creatorLogin, showCreatorChat, openChat } from "./qa";

for (const side of ["business", "creator"] as const) {
  test(`${side} 최근 대화는 단계·고정 없이 검색하고 종료된 대화도 열 수 있다`, async ({ page }) => {
    if (side === "business") await businessLogin(page);
    else {
      await creatorLogin(page);
      await showCreatorChat(page);
    }
    await openChat(page, "QA 정산 완료 · 이력");
    await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
    await page.getByRole("button", { name: "채팅 홈으로", exact: true }).click();
    if ((page.viewportSize()?.width || 1440) < 921)
      await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    const list = page.getByRole("region", { name: "채팅 목록", exact: true });
    await expect(list.locator(".chat-pin, .workspace-room-stage, .workspace-dday")).toHaveCount(0);
    const search = list.getByRole("searchbox", { name: "상대·협업 찾기" });
    await search.fill("없는 대화 000");
    await expect(list.getByText("검색 결과가 없습니다.", { exact: true })).toBeVisible();
    await search.fill("");
    await expect(list.locator(".workspace-room-item").first()).toBeVisible();
    await expect(list.getByRole("button", { name: "보관함", exact: true })).toBeVisible();
  });
}
