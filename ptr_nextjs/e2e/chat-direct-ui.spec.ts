import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin, showCreatorChat, businessUrl, creatorUrl } from "./qa";

async function sidebar(page: Page) {
  const panel = page.getByRole("region", { name: "채팅 목록", exact: true });
  if (!(await panel.isVisible()))
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  await expect(panel).toBeVisible();
  return panel;
}

for (const side of ["business", "creator"] as const) {
  test(`${side} 바로 정리: 삭제·업무 유지·보관함 복원·대화 이동`, async ({ page }) => {
    if (side === "business") await businessLogin(page);
    else {
      await creatorLogin(page);
      await showCreatorChat(page);
    }
    const root = side === "business" ? businessUrl : creatorUrl;
    const prefix = side === "business" ? "business" : "matching";
    const target =
      side === "business" ? "QA 조건 협의 · 양측 승인" : "QA 가이드 전달 · 인플루언서 확인";
    const home = page.locator(".chat-overview:visible");
    const homeTarget = home.getByRole("button", { name: new RegExp(target + ".*대화 열기") });
    await expect(home.getByRole("tab", { name: /내 확인 필요/ })).toBeVisible();
    await expect(homeTarget).toBeVisible();
    await page.screenshot({ path: test.info().outputPath(`${side}-home.png`) });
    const panel = await sidebar(page);
    await expect(panel.locator(".chat-pin")).toHaveCount(0);
    await expect(
      panel.locator(".workspace-room-stage, .workspace-dday, .workspace-room-action"),
    ).toHaveCount(0);
    const search = panel.getByRole("searchbox", { name: "상대·협업 찾기" });
    await search.fill(target);
    const targetRow = panel.locator(".workspace-room-row").filter({ hasText: target });
    await expect(targetRow).toHaveCount(1);
    const thread = await targetRow.locator(".workspace-room-item").getAttribute("data-thread-id");
    try {
      await targetRow.getByRole("button", { name: /목록에서 삭제:/ }).click();
      await page
        .getByRole("dialog", { name: "대화를 목록에서 삭제할까요?" })
        .getByRole("button", { name: "목록에서 삭제", exact: true })
        .click();
      await expect(targetRow).toHaveCount(0);
      await search.fill("");
      await panel.getByRole("button", { name: "보관함", exact: true }).click();
      await expect(home.getByRole("tab", { name: /보관함/ })).toHaveAttribute(
        "aria-selected",
        "true",
      );
      const saved = home.locator(".chat-overview-card").filter({ hasText: target });
      await expect(saved).toBeVisible();
      await page.screenshot({ path: test.info().outputPath(`${side}-archive.png`) });
      await expect(saved.getByRole("button", { name: /목록에 복원:/ })).toHaveText("복원");
      await expect(saved.locator(".chat-pin, .chat-overview-task-open")).toHaveCount(0);
      await home.getByRole("tab", { name: /내 확인 필요/ }).click();
      await expect(homeTarget).toBeVisible();
      await home.getByRole("tab", { name: /보관함/ }).click();
      await saved.getByRole("button", { name: /목록에 복원:/ }).click();
      await expect(saved).toHaveCount(0);
      await home.getByRole("tab", { name: /내 확인 필요/ }).click();
      await homeTarget.click();
      await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
      await expect(page.getByRole("region", { name: "채팅방", exact: true })).toBeVisible();
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      ).toBe(true);
    } finally {
      const session = await page.request.get(
        `${root}/api/${side === "business" ? "business/auth/me" : "auth/me"}/`,
      );
      const state = await session.json();
      const csrf = state.csrf_token;
      if (thread && csrf)
        await page.request.post(`${root}/api/${prefix}/chat-archive/`, {
          headers: { "X-CSRFToken": csrf },
          data: { thread, archived: false },
        });
    }
  });
}
