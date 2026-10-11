import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl } from "./qa";
import type { Offer, Room, SchedulePlan } from "../src/lib/matching-api";

test.use({ timezoneId: "America/Los_Angeles", locale: "ko-KR" });
const fixtureTitle = "QA 가이드 전달 · 인플루언서 확인";
function plan(version = 1): SchedulePlan {
  return {
    version,
    confirmed: true,
    business_approved: true,
    creator_approved: true,
    mine_approved: true,
    note: "",
    created_at: "2026-09-30T01:00:00Z",
    brief_due_at: "2026-10-01T10:00:00+09:00",
    plan_due_at: "2026-10-03T10:00:00+09:00",
    plan_review_due_at: null,
    draft_due_at: "2026-10-10T14:00:00+09:00",
    draft_review_due_at: null,
    publication_due_at: "2026-10-31T23:00:00+09:00",
    settlement_due_at: "2026-11-01T10:00:00+09:00",
  };
}
async function setup(page: Page, width: number) {
  await page.setViewportSize({ width, height: width <= 390 ? 844 : 900 });
  await page.addInitScript(() => {
    window.EventSource = class extends EventTarget {
      static OPEN = 1;
      readyState = 1;
      close() {}
    } as unknown as typeof EventSource;
  });
  await businessLogin(page);
  await page.clock.setFixedTime(new Date("2026-10-02T12:00:00Z"));
  const offers = (await (await page.request.get(`${businessUrl}/api/business/offers/`)).json())
    .offers as Offer[];
  const source = offers.find(
    (o) => o.channel_title === fixtureTitle || o.company_name === fixtureTitle,
  )!;
  expect(source).toBeTruthy();
  const originalRoom = (
    await (await page.request.get(`${businessUrl}/api/business/offers/${source.id}/room/`)).json()
  ).room as Room;
  const state = {
    offer: {
      ...source,
      schedule_effective: plan(),
      schedule_pending: null,
      next_action: {
        actor: "business",
        key: "share_brief",
        label: "제작 가이드 전달",
        due_at: plan().brief_due_at,
      },
    } as Offer,
    room: {
      ...originalRoom,
      brief: null,
      submissions: [],
      publication: null,
      settlement: null,
      messages: [
        {
          id: 1,
          kind: "TEXT",
          side: "creator",
          mine: false,
          text: "합성 QA: 일정 확인 후 협업을 진행합니다. 긴 메시지와 줄바꿈을 확인합니다.\n초안은 대화 입력창에 유지합니다.",
          created_at: "2026-10-01T01:00:00Z",
          payload: {},
        },
      ],
      last_id: 1,
      last_read: 1,
      peer_last_read: 1,
      has_more: false,
      has_newer: false,
    } as Room,
    detailFails: false,
  };
  await page.route(`**/api/business/offers/${source.id}/`, (route) =>
    state.detailFails
      ? route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } })
      : route.fulfill({ json: { offer: state.offer } }),
  );
  await page.route(new RegExp(`/api/business/offers/${source.id}/room/\\??[^/]*$`), (route) =>
    route.fulfill({ json: { room: state.room } }),
  );
  await page.route(`**/api/business/offers/${source.id}/room/read/`, (route) =>
    route.fulfill({ json: {} }),
  );
  if (width <= 920) await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  await page.locator(".workspace-room-item").filter({ hasText: fixtureTitle }).click();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
  return state;
}
async function openPanel(page: Page) {
  const panel = page.locator(".chat-detail-panel");
  // The lazy panel may still be mounting after the header's auto-open state changes.
  if ((page.viewportSize()?.width || 0) <= 920 && !(await panel.isVisible()))
    await page
      .locator(".chat-main-header")
      .getByRole("button", { name: "협업 관리", exact: true })
      .click();
  await expect(panel).toBeVisible();
  const schedule = panel
    .locator("details.management-section")
    .filter({ has: page.locator(".schedule-view-toggle") });
  if (!(await schedule.evaluate((node) => (node as HTMLDetailsElement).open)))
    await schedule.locator(":scope > summary").click();
  return panel;
}
async function noOverflow(page: Page) {
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
  ).toBeTruthy();
  const panel = page.locator(".chat-detail-panel");
  expect(await panel.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBeTruthy();
}

for (const width of [320, 1440]) {
  test(`${width}px: 일정 선택 열기·헤더·확정/경과 타임라인·달력·입력 복귀`, async ({ page }) => {
    await setup(page, width);
    const panel = page.locator(".chat-detail-panel");
    if (width >= 921) await expect(panel).toBeVisible();
    else await expect(panel).not.toBeVisible();
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    await input.fill("보존할 미전송 초안\n두 번째 줄");
    await openPanel(page);
    await expect(panel.getByText("확정 일정 v1", { exact: true })).toBeVisible();
    await expect(panel.locator(".schedule-event--overdue")).toHaveCount(1);
    await noOverflow(page);
    if (width >= 921) {
      const left = (await page.locator(".console-sidebar").boundingBox())!;
      const right = (await page.locator(".console-context-rail").boundingBox())!;
      const conversation = (await page.locator(".chat-conversation").boundingBox())!;
      expect(conversation.x).toBeGreaterThanOrEqual(left.x + left.width - 1);
      expect(conversation.x + conversation.width).toBeLessThanOrEqual(right.x + 1);
      expect(right.x + right.width).toBeLessThanOrEqual(width + 1);
      expect(
        await page
          .locator(".chat-conversation")
          .evaluate((node) => node.scrollWidth <= node.clientWidth + 1),
      ).toBe(true);
      await expect(input).toBeInViewport();
      await expect(
        page.getByRole("button", { name: "메시지 보내기", exact: true }),
      ).toBeInViewport();
    }
    await panel.getByRole("button", { name: "월 달력", exact: true }).click();
    await expect(panel.getByText("2026년 10월", { exact: true })).toBeVisible();
    await panel.getByRole("button", { name: /2026-10-31 · 확정 1건/ }).click();
    await expect(panel.locator(".schedule-selected")).toContainText("23:00");
    await panel.getByRole("button", { name: "다음 달", exact: true }).click();
    await expect(panel.getByText("2026년 11월", { exact: true })).toBeVisible();
    await panel.getByRole("button", { name: "이전 달", exact: true }).click();
    if (width <= 920) {
      await panel.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
      await expect(input).toHaveValue("보존할 미전송 초안\n두 번째 줄");
      await page.getByRole("button", { name: "협업 관리", exact: true }).click();
      await page.keyboard.press("Escape");
      await expect(panel).not.toBeVisible();
      await expect(page.getByRole("button", { name: "협업 관리", exact: true })).toBeFocused();
    } else {
      await expect(panel.getByRole("button", { name: "협업 관리 닫기", exact: true })).toHaveCount(
        0,
      );
      await page.keyboard.press("Escape");
      await expect(panel).toBeVisible();
    }
    await expect(input).toHaveValue("보존할 미전송 초안\n두 번째 줄");
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(panel).toBeVisible();
  });
}

test("중첩 일정 폼은 크기 변경·ESC·뒤로가기에 초안·포커스를 보존한다", async ({ page }) => {
  await setup(page, 1440);
  const panel = await openPanel(page);
  await page.evaluate(() => {
    const observer = new MutationObserver(() => {
      const input = document.querySelector<HTMLInputElement>(
        '[role="region"][aria-label="새 일정안 제안"] input[placeholder="일정을 조정하는 이유"]',
      );
      if (input) {
        input.focus();
        input.dataset.earlyFocus = "true";
        observer.disconnect();
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
  });
  await panel.getByRole("button", { name: "새 일정안 제안", exact: true }).click();
  const form = page.getByRole("region", { name: "새 일정안 제안", exact: true });
  const note = form.getByRole("textbox", { name: /변경 사유/ });
  await expect(note).toHaveAttribute("data-early-focus", "true");
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await expect(note).toBeFocused();
  await note.fill("조정 사유를 입력 중입니다");
  await note.focus();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(note).toBeFocused();
  await expect(note).toHaveValue("조정 사유를 입력 중입니다");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(note).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() =>
      page
        .getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true })
        .evaluate((node) => node.contains(document.activeElement)),
    )
    .toBe(true);
  await page.getByRole("button", { name: "계속 작성", exact: true }).click();
  await expect(note).toBeFocused();
  await expect(note).toHaveValue("조정 사유를 입력 중입니다");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goBack();
  await expect(
    page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "계속 작성", exact: true }).click();
  await expect(form).toBeVisible();
  await noOverflow(page);
});

for (const width of [390, 1440]) {
  test(`${width}px: 미확인 일정 변경안을 먼저 열고 다음 할 일에서 확인하며 재시도는 같은 버전을 쓴다`, async ({
    page,
  }) => {
    const state = await setup(page, width);
    state.offer.schedule_pending = {
      ...plan(2),
      confirmed: false,
      business_approved: false,
      creator_approved: false,
      mine_approved: false,
      note: "긴 변경 사유 ".repeat(20),
      publication_due_at: "2026-11-02T23:00:00+09:00",
    };
    await page.route("**/api/business/workspace/?**", async (route) => {
      const response = await route.fetch();
      const payload = await response.json();
      const items = [
        ...(payload.items || []),
        ...Object.values(payload.groups || {}).flatMap(
          (group) =>
            (group as { items: { id: string; next_action: Offer["next_action"] }[] }).items,
        ),
      ];
      for (const item of items)
        if (item.id === `offer:${state.offer.id}`)
          item.next_action = {
            actor: "business",
            key: "approve_schedule",
            label: "새 일정안 확인",
            due_at: null,
          };
      await route.fulfill({ response, json: payload });
    });
    await page.reload();
    await page.getByRole("button", { name: "새 일정안 확인", exact: true }).click();
    const panel = page.locator(".chat-detail-panel");
    const pending = panel.locator(".schedule-proposal");
    expect(
      await pending.evaluate((e) =>
        Boolean(
          e.compareDocumentPosition(e.parentElement!.querySelector(".schedule-effective")!) &
          Node.DOCUMENT_POSITION_FOLLOWING,
        ),
      ),
    ).toBeTruthy();
    await expect(pending).toHaveAttribute("open", "");
    await expect(
      pending.getByRole("button", { name: "일정안 v2 확인", exact: true }),
    ).toBeFocused();
    await expect(
      pending.getByRole("button", { name: "일정안 v2 확인", exact: true }),
    ).toBeInViewport();
    await panel.getByRole("button", { name: "월 달력", exact: true }).click();
    await expect(panel.locator(".schedule-calendar")).toBeVisible();
    if (width <= 920)
      await panel.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
    await page.getByRole("button", { name: "새 일정안 확인", exact: true }).click();
    await expect(panel.getByRole("button", { name: "타임라인", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(pending.locator('time[datetime="2026-11-02T23:00:00+09:00"]')).toBeVisible();
    await expect(pending.getByText(/기존:.*10.*31/)).toBeVisible();
    await expect(
      pending.getByRole("button", { name: "일정안 v2 확인", exact: true }),
    ).toBeFocused();
    let attempts = 0;
    const versions: number[] = [];
    await page.route(`**/api/business/offers/${state.offer.id}/schedule/ack/`, async (route) => {
      versions.push(route.request().postDataJSON().version);
      attempts++;
      if (attempts === 1) return route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } });
      state.offer.schedule_pending = {
        ...state.offer.schedule_pending!,
        business_approved: true,
        mine_approved: true,
      };
      return route.fulfill({ json: {} });
    });
    await pending.getByRole("button", { name: "일정안 v2 확인", exact: true }).click();
    await expect(panel.getByRole("alert").first()).toBeVisible();
    await pending.getByRole("button", { name: "일정안 v2 확인", exact: true }).click();
    const confirmation = pending.getByText("내 확인 완료 · 상대방 확인을 기다립니다.", {
      exact: true,
    });
    await expect(confirmation).toBeVisible();
    await expect(confirmation).toBeFocused();
    await expect(confirmation).toBeInViewport();
    await expect(pending).toHaveAttribute("open", "");
    await expect(panel.getByRole("button", { name: "타임라인", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(versions).toEqual([2, 2]);
  });
}

test("빈 일정·날짜 전용 기한은 임의시각 없이 표시되고 제출은 명시 입력을 요구한다", async ({
  page,
}) => {
  const state = await setup(page, 390);
  state.offer.schedule_effective = null;
  await page.reload();
  const panel = await openPanel(page);
  await expect(panel).toContainText("아직 확정된 일정이 없습니다.");
  state.offer.schedule_effective = { ...plan(), brief_due_at: "2026-10-01" };
  await panel.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
  await page.reload();
  await openPanel(page);
  await expect(panel).toContainText("2026.10.01 · 시간 미정");
  await panel.getByRole("button", { name: "새 일정안 제안", exact: true }).click();
  const form = page.getByRole("region", { name: "새 일정안 제안", exact: true });
  await expect(form.getByLabel("가이드 전달", { exact: false })).toHaveValue("");
  await form.getByRole("textbox", { name: /변경 사유/ }).fill("명시 시각 지정");
  await form.getByRole("button", { name: "일정안 제안", exact: true }).click();
  await expect(form.getByRole("alert")).toContainText("시각을 지정해야");
});

test("일정 제안 성공 후 재조회 실패도 보이며 반복 클릭은 하나의 요청만 만든다", async ({
  page,
}) => {
  const state = await setup(page, 1440);
  const panel = await openPanel(page);
  await panel.getByRole("button", { name: "새 일정안 제안", exact: true }).click();
  const form = page.getByRole("region", { name: "새 일정안 제안", exact: true });
  await form.getByRole("textbox", { name: /변경 사유/ }).fill("합성 변경 테스트");
  let writes = 0;
  await page.route(`**/api/business/offers/${state.offer.id}/schedule/propose/`, async (route) => {
    writes++;
    expect(route.request().postDataJSON().base_version).toBe(1);
    state.detailFails = true;
    await route.fulfill({ json: {} });
  });
  await form.getByRole("button", { name: "일정안 제안", exact: true }).dblclick();
  await expect(panel.getByRole("alert").first()).toContainText("일정안이 접수되었습니다");
  expect(writes).toBe(1);
});

test("경합으로 버전이 바뀌면 초안을 보존하고 이전 버전의 재제출을 막는다", async ({ page }) => {
  const state = await setup(page, 390);
  const panel = await openPanel(page);
  await panel.getByRole("button", { name: "새 일정안 제안", exact: true }).click();
  const form = page.getByRole("region", { name: "새 일정안 제안", exact: true });
  const note = form.getByRole("textbox", { name: /변경 사유/ });
  await note.fill("동시 변경 중 작성한 초안");
  let writes = 0;
  await page.route(`**/api/business/offers/${state.offer.id}/schedule/propose/`, (route) => {
    writes++;
    expect(route.request().postDataJSON().base_version).toBe(1);
    state.offer.schedule_pending = {
      ...plan(2),
      confirmed: false,
      mine_approved: false,
      business_approved: false,
    };
    return route.fulfill({ status: 400, json: { error: "VALIDATION_ERROR" } });
  });
  await form.getByRole("button", { name: "일정안 제안", exact: true }).click();
  const conflict = form.getByRole("alert");
  await expect(conflict).toHaveCount(1);
  await expect(conflict).toContainText("일정 버전이 변경되었습니다");
  await expect(conflict).toBeInViewport();
  await expect(note).toHaveValue("동시 변경 중 작성한 초안");
  await expect(form.getByRole("button", { name: "일정안 제안", exact: true })).toBeDisabled();
  expect(writes).toBe(1);
});

test("권한 초기화는 열린 일정 폼과 보호된 협업 정보를 제거한다", async ({ page }) => {
  await setup(page, 1440);
  const panel = await openPanel(page);
  await panel.getByRole("button", { name: "새 일정안 제안", exact: true }).click();
  await page.getByRole("textbox", { name: /변경 사유/ }).fill("권한 확인 중 초안");
  await page.evaluate(() =>
    window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "ACCESS_DENIED" })),
  );
  await expect(panel.locator(".management-context")).toHaveCount(0);
  await expect(panel.locator(".schedule-effective")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "새 일정안 제안", exact: true })).not.toBeVisible();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).not.toBeVisible();
});

test("완료 기록은 경과 기한보다 우선하고 달력의 월·연도 이동은 정확하다", async ({ page }) => {
  const state = await setup(page, 1440);
  state.room.brief = {
    ...state.room.brief,
    created_at: "2026-10-01T10:00:00Z",
    acknowledged_at: null,
  } as Room["brief"];
  await page.reload();
  const panel = await openPanel(page);
  await expect(panel.locator(".schedule-event--completed")).toHaveCount(1);
  await expect(panel.locator(".schedule-event--overdue")).toHaveCount(0);
  await panel.getByRole("button", { name: "월 달력", exact: true }).click();
  for (let i = 0; i < 3; i++)
    await panel.getByRole("button", { name: "다음 달", exact: true }).click();
  await expect(panel.getByText("2027년 01월", { exact: true })).toBeVisible();
  await panel.getByRole("button", { name: "오늘", exact: true }).click();
  await expect(panel.getByText("2026년 10월", { exact: true })).toBeVisible();
});

test("처음 열린 PC 미저장 확인창은 첫 모바일 전환에도 초안·선택·포커스를 보존한다", async ({
  page,
}) => {
  await setup(page, 1440);
  const panel = await openPanel(page);
  await panel.getByRole("button", { name: "새 일정안 제안", exact: true }).click();
  const note = page.getByRole("textbox", { name: /변경 사유/ });
  await note.fill("선택 영역을 보존할 초안");
  await note.evaluate((node) => (node as HTMLInputElement).setSelectionRange(2, 7));
  await page.keyboard.press("Escape");
  const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await expect(prompt).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => prompt.evaluate((node) => node.contains(document.activeElement)))
    .toBe(true);
  await page.getByRole("button", { name: "계속 작성", exact: true }).click();
  await expect(note).toBeVisible();
  await expect(note).toBeFocused();
  await expect(note).toHaveValue("선택 영역을 보존할 초안");
  expect(
    await note.evaluate((node) => [
      (node as HTMLInputElement).selectionStart,
      (node as HTMLInputElement).selectionEnd,
    ]),
  ).toEqual([2, 7]);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "변경 버리기", exact: true }).click();
  await panel.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
  await expect(panel).not.toBeVisible();
  await expect(page.getByRole("button", { name: "협업 관리", exact: true })).toBeFocused();
});
