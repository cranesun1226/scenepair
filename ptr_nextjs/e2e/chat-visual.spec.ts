import { expect, test } from "@playwright/test";
import { businessLogin } from "./qa";
import fixture from "./fixtures/chat-visual.json";
import { chatSectionKey, offerStage } from "../src/lib/thread-format";
import type { Offer, ThreadSummary } from "../src/lib/matching-api";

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
  await page.route("**/api/business/offers/", (route) =>
    route.fulfill({ json: { offers: fixture.offers } }),
  );
  await page.route("**/api/business/inquiries/", (route) =>
    route.fulfill({ json: { inquiries: [] } }),
  );
  await page.route("**/api/business/chat-pins/**", (route) =>
    route.fulfill({ json: { pins: [] } }),
  );
  // 목록과 개별 조회도 고정해 다른 테스트의 로컬 DB 변경이 시각 기준에 섞이지 않게 한다.
  const offers = fixture.offers as unknown as Offer[];
  const rows: ThreadSummary[] = offers.map((offer) => {
    const section = chatSectionKey(offer, new Date("2026-09-26T01:00:00Z").getTime());
    const result =
      section !== "history"
        ? ""
        : offer.status === "CONFIRMED"
          ? offer.room?.progress === "SETTLED"
            ? "완료"
            : "중단"
          : (
              { DECLINED: "거절", WITHDRAWN: "제안 종료", EXPIRED: "응답 기한 만료" } as Record<
                string,
                string
              >
            )[offer.status] || "제안 종료";
    const stage = offerStage(offer.status);
    return {
      id: `offer:${offer.id}`,
      kind: "offer",
      section,
      title: offer.channel_title,
      subtitle: offer.collaboration.product_name,
      image: offer.channel_thumbnail || null,
      company: false,
      status: offer.status,
      stage:
        result ||
        (offer.status === "CONFIRMED"
          ? offer.room?.progress_label || "진행 중"
          : stage?.label || offer.status_label),
      stage_tone: section === "history" ? "neutral" : stage?.tone || "neutral",
      result,
      mine: section !== "history" && offer.next_action.actor === "business",
      due_at: section === "history" ? null : offer.next_action.due_at,
      last_text: offer.room?.last_text || "",
      last_at: offer.room?.last_at || offer.updated_at,
      unread: offer.room?.unread || 0,
      next_action: offer.next_action,
      pinned: false,
    };
  });
  await page.route("**/api/business/workspace/**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.has("thread"))
      return route.fulfill({
        json: { items: rows.filter((row) => row.id === params.get("thread")) },
      });
    const q = params.get("q") || "";
    const filtered = rows.filter(
      (row) =>
        [row.title, row.subtitle, row.stage, row.next_action.label].join(" ").includes(q) &&
        (!params.has("mine") || row.mine) &&
        (!params.has("unread") || row.unread),
    );
    const counts = { pinned: 0, before: 0, active: 0, history: 0 };
    for (const row of filtered) counts[row.section]++;
    const keys = params.has("group")
      ? [params.get("group")!]
      : params.get("view") === "sidebar"
        ? ["pinned", "active", "before"]
        : ["before", "active", "history"];
    const groups = Object.fromEntries(
      keys.map((key) => [
        key,
        {
          items: filtered.filter((row) => row.section === key),
          count: counts[key as keyof typeof counts],
          next_cursor: null,
        },
      ]),
    );
    return route.fulfill({
      json: { groups, counts, unread: filtered.reduce((sum, row) => sum + row.unread, 0) },
    });
  });
  await page.route(/\/api\/business\/offers\/[^/]+\/(?:\?.*)?$/, (route) => {
    const id = new URL(route.request().url()).pathname.split("/").filter(Boolean).at(-1);
    return route.fulfill({ json: { offer: offers.find((offer) => offer.id === id) } });
  });
  await page.reload();
  await expect(page.locator(".chat-overview-card:visible").first()).toBeVisible();
  await expect(page).toHaveScreenshot("collaboration-overview.png", {
    animations: "disabled",
    maxDiffPixelRatio: 0.002,
  });
  const card = page.locator(".chat-overview-card:visible").first();
  await page.keyboard.press("Tab");
  await card.locator(".chat-overview-card-main").focus();
  await expect(card).toHaveScreenshot("collaboration-card-focus.png", { animations: "disabled" });
  await page.keyboard.press("Tab");
  await expect(card.locator(".chat-pin")).toBeFocused();
  await expect(card).toHaveScreenshot("collaboration-pin-focus.png", { animations: "disabled" });
  await page.route("**/room/read/", (route) => route.fulfill({ json: {} }));
  await page.route(/\/room\/(?:\?.*)?$/, (route) => {
    return route.fulfill({
      json: {
        room: {
          ...fixture.room.room,
          last_id: 2,
          last_read: 2,
          peer_last_read: 2,
          has_more: false,
          messages: [
            {
              id: 1,
              kind: "TEXT",
              side: "creator",
              mine: false,
              text: "안녕하세요. 제작 가이드 확인했습니다.\n다음 주 촬영 일정으로 진행할 수 있어요.",
              created_at: "2026-09-25T01:00:00Z",
              payload: {},
            },
            {
              id: 2,
              kind: "TEXT",
              side: "business",
              mine: true,
              text: "좋습니다. 제품 배송일도 확인해서 알려드릴게요.",
              created_at: "2026-09-25T01:05:00Z",
              payload: {},
            },
          ],
        },
      },
    });
  });
  await page.getByRole("searchbox", { name: "협업 현황 검색" }).fill("QA 조건 협의 · 양측 승인");
  await page
    .locator(".chat-overview-card-main:visible")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" })
    .click();
  const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
  await input.fill("일정 확인 감사합니다.\n제품 배송 후 다시 연락드리겠습니다.");
  await expect(page.locator(".room-bubble")).toHaveCount(2);
  await expect(page).toHaveScreenshot("conversation.png", {
    animations: "disabled",
    maxDiffPixelRatio: 0.002,
  });
  await page.route("**/room/files/", (route) =>
    route.fulfill({ json: { file: { id: "preview", filename: "제작 가이드.pdf", size: 240000 } } }),
  );
  await page.locator('input[type="file"]').setInputFiles({
    name: "guide.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("preview"),
  });
  await expect(page.locator(".composer-files li")).toHaveCount(1);
  await page.route("**/room/messages/", (route) =>
    route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } }),
  );
  await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
  await expect(page.locator(".chat-send-error")).toBeVisible();
  await expect(page.locator(".chat-composer-dock")).toHaveScreenshot("composer-retry.png", {
    animations: "disabled",
    maxDiffPixelRatio: 0.002,
  });
  if (page.viewportSize()!.width <= 920)
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveScreenshot("collaboration-detail.png", {
    animations: "disabled",
    maxDiffPixelRatio: 0.002,
  });
});
