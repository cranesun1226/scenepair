import { expect, test } from "@playwright/test";
import { businessLogin } from "./qa";
import fixture from "./fixtures/chat-visual.json";

// 로그인과 협업 선택은 격리 QA DB, 많은 버전의 응답은 합성 fixture로 검증한다.
test("작업 이력 페이지와 오래된 메시지 카드의 상세를 이어서 읽는다", async ({ page }) => {
  await page.addInitScript(() => {
    window.EventSource = class extends EventTarget {
      static OPEN = 1;
      readyState = 1;
      close() {}
    } as unknown as typeof EventSource;
  });
  await businessLogin(page);
  const brief = {
    id: 30,
    version: 30,
    key_points: "현재 가이드",
    required: "",
    forbidden: "",
    notes: "",
    acknowledged_at: null,
    created_by_side: "business",
    created_at: "2026-10-07T00:00:00Z",
  };
  const submission = {
    id: 30,
    version: 30,
    kind: "DRAFT",
    url: "https://example.test/current",
    note: "현재 초안",
    status: "CHANGES_REQUESTED",
    status_label: "수정 요청",
    review_note: "",
    reviewed_at: null,
    created_at: "2026-10-07T00:00:00Z",
    comments: [],
  };
  const oldBrief = { ...brief, id: 1, version: 1, key_points: "오래된 가이드 내용" };
  const oldSubmission = { ...submission, id: 1, version: 1, note: "오래된 초안 내용" };
  let paged = false;
  let refreshed = false;
  let refreshedCursor: string | null = null;
  await page.route("**/room/read/", (route) => route.fulfill({ json: {} }));
  await page.route(/\/room\/(?:\?.*)?$/, (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("context_only") === "1") {
      if (refreshed) refreshedCursor = params.get("brief_before");
      return route.fulfill({
        json: {
          context: {
            briefs: [oldBrief],
            submissions: params.has("brief_id")
              ? []
              : [
                  refreshed
                    ? { ...oldSubmission, note: "상대방 검수 후 갱신된 초안" }
                    : oldSubmission,
                ],
            history: { brief_before: null, submission_before: null },
          },
        },
      });
    }
    paged ||= params.get("history") === "paged";
    return route.fulfill({
      json: {
        room: {
          ...fixture.room.room,
          brief: refreshed ? { ...brief, id: 60, version: 60 } : brief,
          briefs: [refreshed ? { ...brief, id: 60, version: 60 } : brief],
          submissions:
            refreshed && params.get("after") === "1" && params.get("include_context") !== "0"
              ? [submission, { ...oldSubmission, note: "상대방 검수 후 갱신된 초안" }]
              : [submission],
          history: { brief_before: refreshed ? 41 : 11, submission_before: 11 },
          actions: [],
          has_more: false,
          last_id: refreshed ? 2 : 1,
          messages: [
            ...(refreshed
              ? [
                  {
                    id: 2,
                    kind: "CARD",
                    side: "creator",
                    mine: false,
                    text: "과거 제출물 검수",
                    payload: { card: "review", submission_id: 1 },
                    created_at: "2026-10-07T01:00:00Z",
                  },
                ]
              : []),
            {
              id: 1,
              kind: "CARD",
              side: "business",
              mine: true,
              text: "과거 가이드 기록",
              payload: { card: "brief", brief_id: 1 },
              created_at: "2026-10-07T00:00:00Z",
            },
          ]
            .sort((a, b) => a.id - b.id)
            .filter((message) => message.id > Number(params.get("after") || 0)),
        },
      },
    });
  });
  await page.getByRole("searchbox", { name: "상대·협업 찾기" }).fill("QA 조건 협의 · 양측 승인");
  await page
    .locator(".chat-overview-card-main:visible")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" })
    .click();
  await page.getByRole("button", { name: "이전 가이드 보기", exact: true }).click();
  await expect(page.getByText("오래된 가이드 내용", { exact: true })).toBeVisible();
  expect(paged).toBe(true);
  // 일반 기록 패널로 돌아가 이전 제출물도 페이지로 불러온다.
  await page.getByRole("button", { name: "← 협업 정보", exact: true }).click();
  await page.getByText("진행 기록", { exact: true }).click();
  await page.getByRole("button", { name: "이전 작업 기록 더 보기", exact: true }).click();
  await page.getByText("이전 제출물 1건", { exact: true }).click();
  await expect(page.getByText("오래된 초안 내용", { exact: true })).toBeVisible();
  await expect(page.getByText("현재 초안", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "이전 작업 기록 더 보기", exact: true }),
  ).toHaveCount(0);
  // Hidden-tab catch-up must restore the new page cursor even after old history was exhausted.
  refreshed = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await page.getByRole("button", { name: "이전 작업 기록 더 보기", exact: true }).click();
  await expect.poll(() => refreshedCursor).toBe("41");
  await expect(page.getByText("상대방 검수 후 갱신된 초안", { exact: true })).toBeVisible();
});
