import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin } from "./qa";

test("광고주 채팅은 PPL 단계·상담방·서버 고정을 함께 보여준다", async ({ page }) => {
  await businessLogin(page);
  const panel = page.getByRole("region", { name: "채팅 목록" });
  await expect(panel).toContainText("PPL 전");
  await expect(panel).toContainText("PPL 중");
  await expect(panel).toContainText("지난 대화");
  await expect(panel).not.toContainText("내 차례");

  await panel.getByRole("searchbox", { name: "채팅 검색" }).fill("QA 운영 의뢰 · 상담");
  const consultation = panel.locator(".workspace-room-row").filter({ hasText: "QA 운영 의뢰 · 상담" });
  await expect(consultation).toContainText("포투런 상담");
  await expect(consultation).toContainText("내 할 일");
  await consultation.getByRole("button", { name: /고정하기/ }).click();
  await expect(panel.locator(".workspace-section").first()).toContainText("고정됨");
  await consultation.locator(".workspace-room-item").click();
  await expect(page).toHaveURL(/thread=consultation%3A/);
  await expect(page.locator(".chat-main")).toContainText("목표 시청자를 확인해 주세요.");

  await page.goto(`${businessUrl}/?tab=workspace`);
  await expect(panel.locator(".workspace-section").first()).toContainText("QA 운영 의뢰 · 상담");
  await panel.locator(".workspace-section").first().getByRole("button", { name: /고정 해제/ }).click();
  await expect(panel).not.toContainText("고정됨");

  await panel.getByRole("searchbox", { name: "채팅 검색" }).fill("QA 영상 공개 예정");
  const production = panel.locator(".workspace-room-row").filter({ hasText: "QA 영상 공개 예정" });
  await expect(production.locator(".workspace-dday")).toContainText(/^D-\d+$/);
});

test("인플루언서는 완료와 무산을 지난 대화에서 구분한다", async ({ page }) => {
  await creatorLogin(page);
  const panel = page.getByRole("region", { name: "채팅 목록" });
  await expect(panel).toContainText("PPL 전");
  await expect(panel).toContainText("PPL 중");
  const history = panel.locator(".workspace-history");
  await history.getByRole("button", { name: /지난 대화/ }).click();
  await expect(history).toContainText("완료");
  await expect(history).toContainText("무산");
});
