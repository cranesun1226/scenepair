import { expect, test } from "@playwright/test";
import { businessLogin } from "./qa";
import fixture from "./fixtures/chat-visual.json";

test.use({ timezoneId: "Asia/Seoul", locale: "ko-KR" });

// QA 시드에서 추출한 고정 응답: 다른 E2E의 쓰기 작업과 시간에 영향받지 않는다.
test("협업 현황·대화·입력 오류·상세의 시각 기준", async ({ page }, info) => {
  test.skip(!["desktop", "mobile-390"].includes(info.project.name));
  // 고정 방의 실시간 연결은 화면 비교에서 제외한다. 실제 SSE는 교환 E2E가 검사한다.
  await page.addInitScript(() => {
    window.EventSource = class extends EventTarget {
      static OPEN = 1;
      readyState = 1;
      close() {}
    } as unknown as typeof EventSource;
  });
  await page.clock.setFixedTime(new Date("2026-09-26T01:00:00Z"));
  await businessLogin(page);
  await page.route("**/api/business/offers/", route => route.fulfill({ json: { offers: fixture.offers } }));
  await page.route("**/api/business/campaigns/", route => route.fulfill({ json: { campaigns: fixture.campaigns } }));
  await page.route("**/api/business/inquiries/", route => route.fulfill({ json: { inquiries: [] } }));
  await page.route("**/api/business/chat-pins/**", route => route.fulfill({ json: { pins: [] } }));
  await page.reload();
  await expect(page.locator(".chat-overview-card").first()).toBeVisible();
  await expect(page).toHaveScreenshot("collaboration-overview.png", { animations: "disabled", maxDiffPixelRatio: .002 });
  const card = page.locator(".chat-overview-card:visible").first();
  await page.keyboard.press("Tab");
  await card.locator(".chat-overview-card-main").focus();
  await expect(card).toHaveScreenshot("collaboration-card-focus.png", { animations: "disabled" });
  await page.keyboard.press("Tab");
  await expect(card.locator(".chat-pin")).toBeFocused();
  await expect(card).toHaveScreenshot("collaboration-pin-focus.png", { animations: "disabled" });
  await page.route("**/room/read/", route => route.fulfill({ json: {} }));
  await page.route(/\/room\/(?:\?.*)?$/, route => {
    return route.fulfill({ json: { room: { ...fixture.room.room, last_id: 2, last_read: 2, peer_last_read: 2, has_more: false, messages: [
      { id: 1, kind: "TEXT", side: "creator", mine: false, text: "안녕하세요. 제작 가이드 확인했습니다.\n다음 주 촬영 일정으로 진행할 수 있어요.", created_at: "2026-09-25T01:00:00Z", payload: {} },
      { id: 2, kind: "TEXT", side: "business", mine: true, text: "좋습니다. 제품 배송일도 확인해서 알려드릴게요.", created_at: "2026-09-25T01:05:00Z", payload: {} },
    ] } } });
  });
  await page.getByRole("searchbox", { name: "협업 현황 검색" }).fill("QA 조건 협의 · 양측 승인");
  await page.locator(".chat-overview-card-main:visible").filter({ hasText: "QA 조건 협의 · 양측 승인" }).click();
  const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
  await input.fill("일정 확인 감사합니다.\n제품 배송 후 다시 연락드리겠습니다.");
  await expect(page.locator(".room-bubble")).toHaveCount(2);
  await expect(page).toHaveScreenshot("conversation.png", { animations: "disabled", maxDiffPixelRatio: .002 });
  await page.route("**/room/files/", route => route.fulfill({ json: { file: { id: "preview", filename: "제작 가이드.pdf", size: 240000 } } }));
  await page.locator('input[type="file"]').setInputFiles({ name: "guide.pdf", mimeType: "application/pdf", buffer: Buffer.from("preview") });
  await expect(page.locator(".composer-files li")).toHaveCount(1);
  await page.route("**/room/messages/", route => route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } }));
  await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
  await expect(page.locator(".chat-send-error")).toBeVisible();
  await expect(page.locator(".chat-composer-dock")).toHaveScreenshot("composer-retry.png", { animations: "disabled", maxDiffPixelRatio: .002 });
  await page.getByRole("button", { name: "협업 정보", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveScreenshot("collaboration-detail.png", { animations: "disabled", maxDiffPixelRatio: .002 });
});
