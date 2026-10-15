import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin, creatorUrl, showCreatorChat, openChat } from "./qa";
import type { ThreadSummary } from "../src/lib/matching-api";

async function room(page: Page, title: string) {
  const back = page.getByRole("button", { name: "채팅 홈으로" });
  if (await back.isVisible()) await back.click();
  else if (await page.locator(".creator-home").first().isVisible()) await showCreatorChat(page);
  await openChat(page, title);
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
}

async function geometry(page: Page) {
  return page.locator(".session-room > .chat-conversation .room-composer").evaluate((form) => {
    const input = form.querySelector("textarea")!.getBoundingClientRect();
    const buttons = Array.from(form.querySelectorAll("button")).map((button) =>
      button.getBoundingClientRect(),
    );
    return {
      overflow: document.documentElement.scrollWidth - innerWidth,
      height: input.height,
      buttonSizes: buttons.map((rect) => ({ width: rect.width, height: rect.height })),
      gaps: buttons.map((rect) => Math.abs(rect.y + rect.height / 2 - input.y - input.height / 2)),
      bottom: form.getBoundingClientRect().bottom,
      dockBottom: form.closest(".chat-composer-dock")!.getBoundingClientRect().bottom,
      viewportBottom: visualViewport
        ? visualViewport.height + visualViewport.offsetTop
        : innerHeight,
    };
  });
}

test("두 역할의 입력 버튼은 모든 폭과 입력 길이에서 중앙 정렬된다", async ({ page }, info) => {
  const widths =
    info.project.name === "desktop"
      ? [320, 360, 390, 430, 768, 920, 921, 1024, 1319, 1320, 1440, 1920]
      : [390, 1024];
  for (const login of [businessLogin, creatorLogin]) {
    await login(page);
    await room(page, "QA 조건 협의 · 양측 승인");
    for (const width of widths) {
      await page.setViewportSize({ width, height: 844 });
      for (const text of [
        "안녕하세요",
        "협업 일정을 확인했습니다.\n배송일에 맞춰 촬영을 준비하겠습니다.",
        "상세 내용과 일정 확인\n".repeat(300).slice(0, 3000),
      ]) {
        await page.getByRole("textbox", { name: "메시지 입력", exact: true }).fill(text);
        await expect
          .poll(async () => (await geometry(page)).gaps.every((gap) => gap <= 1))
          .toBe(true);
        const result = await geometry(page);
        expect(result.overflow).toBeLessThanOrEqual(1);
        expect(result.height).toBeLessThanOrEqual(193);
        for (const size of result.buttonSizes) expect(size).toEqual({ width: 44, height: 44 });
        await expect
          .poll(async () => {
            const value = await geometry(page);
            return Math.abs(value.dockBottom - value.viewportBottom);
          })
          .toBeLessThanOrEqual(1);
        expect(result.bottom).toBeLessThanOrEqual(result.viewportBottom);
      }
    }
    for (const viewport of [
      { width: 844, height: 390 },
      { width: 390, height: 460 },
    ]) {
      await page.setViewportSize(viewport);
      await expect
        .poll(async () => {
          const value = await geometry(page);
          return Math.abs(value.dockBottom - value.viewportBottom);
        })
        .toBeLessThanOrEqual(1);
      await expect(
        page.getByRole("button", { name: "메시지 보내기", exact: true }),
      ).toBeInViewport();
      expect((await geometry(page)).overflow).toBeLessThanOrEqual(1);
    }
  }
});

test("협업의 줄바꿈·한글 조합·초안·실패 재시도가 일관된다", async ({ page }) => {
  await businessLogin(page);
  {
    const title = "QA 조건 협의 · 양측 승인";
    await room(page, title);
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    const requests: Record<string, unknown>[] = [];
    const pattern = "**/room/messages/";
    await page.route(pattern, async (route) => {
      requests.push(route.request().postDataJSON());
      await route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } });
    });
    await input.fill("한글 조합 확인");
    await input.dispatchEvent("keydown", { key: "Enter", code: "Enter", isComposing: true });
    expect(requests).toHaveLength(0);
    await input.press("Shift+Enter");
    await expect(input).toHaveValue("한글 조합 확인\n");
    if (await page.evaluate(() => matchMedia("(pointer: coarse)").matches)) {
      await input.press("Enter");
      await expect(input).toHaveValue("한글 조합 확인\n\n");
      expect(requests).toHaveLength(0);
    }
    await input.fill("협업의 임시 작성 내용");
    await page.getByRole("button", { name: "채팅 홈으로" }).click();
    await room(page, title);
    await expect(input).toHaveValue("협업의 임시 작성 내용");
    await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
    await expect(page.locator(".chat-send-error")).toContainText("전송 결과 확인 필요");
    await expect(input).toBeDisabled();
    await page.getByRole("button", { name: "전송 결과 확인" }).click();
    await expect.poll(() => requests.length).toBe(2);
    expect(requests[1]).toEqual(requests[0]);
    await page.getByRole("button", { name: "채팅 홈으로" }).click();
    await room(page, title);
    await expect(input).toBeDisabled();
    await page.getByRole("button", { name: "전송 결과 확인" }).click();
    await expect.poll(() => requests.length).toBe(3);
    expect(requests[2]).toEqual(requests[0]);
    await page.unroute(pattern);
  }
});

test("첨부와 오류 안내가 입력 행을 밀지 않고 파일 취소와 제한을 제공한다", async ({ page }) => {
  await businessLogin(page);
  await room(page, "QA 조건 협의 · 양측 승인");
  let sequence = 0;
  await page.route("**/room/files/", (route) =>
    route.fulfill({
      json: {
        file: {
          id: `preview-${++sequence}`,
          filename: `브랜드_제작_가이드_최종_${sequence}.pdf`,
          size: 2048,
        },
      },
    }),
  );
  const fileInput = page.locator('.session-room > .chat-conversation input[type="file"]');
  for (let i = 0; i < 5; i++) {
    await fileInput.setInputFiles({
      name: `guide-${i}.pdf`,
      mimeType: "application/pdf",
      buffer: Buffer.from("preview"),
    });
    await expect(page.locator(".composer-files li")).toHaveCount(i + 1);
  }
  await expect(page.getByRole("button", { name: "파일 첨부", exact: true })).toBeDisabled();
  await page.locator(".composer-files button").first().click();
  await expect(page.getByRole("button", { name: "파일 첨부", exact: true })).toBeEnabled();
  await page
    .getByRole("textbox", { name: "메시지 입력", exact: true })
    .fill("가이드 확인 부탁드립니다.\n공개 일정을 함께 확인해 주세요.");
  expect((await geometry(page)).gaps.every((gap) => gap <= 1)).toBe(true);
  await page.route("**/room/messages/", (route) =>
    route.fulfill({ status: 400, json: { error: "VALIDATION_ERROR" } }),
  );
  await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
  await expect(page.locator(".chat-send-error")).toContainText("전송 실패");
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
  expect((await geometry(page)).gaps.every((gap) => gap <= 1)).toBe(true);
  for (const viewport of [
    { width: 390, height: 460 },
    { width: 844, height: 390 },
  ]) {
    await page.setViewportSize(viewport);
    await expect(page.getByRole("button", { name: "메시지 보내기", exact: true })).toBeInViewport();
    await expect
      .poll(async () => {
        const value = await geometry(page);
        return Math.abs(value.dockBottom - value.viewportBottom);
      })
      .toBeLessThanOrEqual(1);
  }
  await page.getByRole("button", { name: "수정하기" }).click();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeFocused();
});

test("두 역할에서 첨부 실패·재첨부는 본문과 기존 파일을 보존한다", async ({ page }) => {
  for (const login of [businessLogin, creatorLogin]) {
    await login(page);
    await room(page, "QA 조건 협의 · 양측 승인");
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    const fileInput = page.locator('.session-room > .chat-conversation input[type="file"]');
    let count = 0;
    let sends = 0;
    const upload = "**/room/files/";
    const messages = "**/room/messages/";
    await page.route(messages, (route) => {
      sends++;
      return route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } });
    });
    await page.route(upload, (route) =>
      ++count === 2
        ? route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } })
        : route.fulfill({
            json: {
              file: { id: `attachment-${count}`, filename: `guide-${count}.pdf`, size: 2048 },
            },
          }),
    );
    const file = {
      name: "guide.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("synthetic attachment"),
    };
    await input.fill("실패 후에도 유지할 미전송 본문");
    await fileInput.setInputFiles(file);
    await expect(page.locator(".composer-files li")).toHaveCount(1);
    await fileInput.setInputFiles(file);
    const error = page.locator(".chat-attachment-error");
    await expect(error).toHaveAttribute("role", "alert");
    await expect(error).toContainText("첨부 실패");
    await expect(input).toHaveValue("실패 후에도 유지할 미전송 본문");
    await expect(page.locator(".composer-files li")).toHaveCount(1);
    const chooser = page.waitForEvent("filechooser");
    await error.getByRole("button", { name: "다시 첨부", exact: true }).click();
    await (await chooser).setFiles(file);
    await expect(error).toHaveCount(0);
    await expect(page.locator(".composer-files li")).toHaveCount(2);
    await expect(input).toHaveValue("실패 후에도 유지할 미전송 본문");
    expect(sends).toBe(0);
    await page.unroute(upload);
    await page.unroute(messages);
  }
});

test("완료 상태가 일치하고 좁은 화면 메뉴·업무 폼·포커스가 복원된다", async ({ page }) => {
  await creatorLogin(page);
  await room(page, "QA 정산 완료 · 이력");
  await expect(page.locator(".session-context-select option:checked")).toContainText("완료");
  const peer = await page.locator(".session-room .workspace-room-identity").textContent();
  await page.getByRole("button", { name: "채팅 홈으로" }).click();
  const active = page.getByRole("tab", { name: /진행 중/ });
  if (await active.isVisible()) await active.click();
  await room(page, "QA 초안 수정 · 의견 반영");
  await expect(page.locator(".session-room .workspace-room-identity")).toHaveText(peer!);
  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  const action = page
    .getByRole("dialog", { name: "협업 관리", exact: true })
    .getByRole("button", { name: "초안 제출", exact: true });
  await action.click();
  const dialog = page.getByRole("dialog", { name: "초안 제출", exact: true });
  const note = dialog.getByLabel("설명 (선택)");
  await note.fill("작성 중인 제작 설명");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(dialog).toHaveAttribute("aria-modal", "false");
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeInViewport();
  await expect(note).toHaveValue("작성 중인 제작 설명");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(dialog).toHaveAttribute("aria-modal", "true");
  await expect(note).toHaveValue("작성 중인 제작 설명");
  await dialog.press("Escape");
  await page
    .getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true })
    .getByRole("button", { name: "변경 버리기" })
    .click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole("dialog", { name: "협업 관리", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
  await page.getByRole("button", { name: "전체 메뉴", exact: true }).press("Enter");
  await expect(page.locator(".console-sidebar")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expect(page.getByRole("button", { name: "전체 메뉴", exact: true })).toBeFocused();
});

test("대화 로딩이 끝나기 전에는 업무 버튼으로 다른 패널을 열지 않는다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "chat" });
  const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json();
  const offer = offers.find(
    (row: { channel_title: string }) => row.channel_title === "QA 가이드 전달 · 인플루언서 확인",
  );
  const resolved = await (
    await page.request.get(
      `${creatorUrl}/api/matching/chat-sessions/resolve/?thread=offer:${offer.id}`,
    )
  ).json();
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(/\/api\/matching\/chat-sessions\/[^/]+\/room\/(?:\?.*)?$/, async (route) => {
    await gate;
    await route.continue();
  });
  await page.goto(
    `${creatorUrl}/console/chat?thread=session:${resolved.session_id}&chatContext=offer:${offer.id}`,
  );
  const action = page
    .getByRole("dialog", { name: "협업 관리", exact: true })
    .getByRole("button", { name: "제작 가이드 확인", exact: true });
  try {
    await expect(page.locator(".chat-room-skeleton")).toBeVisible();
    await expect(action.filter({ visible: true })).toHaveCount(0);
    await expect(page.locator(".chat-detail-panel .room-form")).toHaveCount(0);
    await expect(page.locator(".chat-detail-panel .management-context")).toHaveCount(1);
  } finally {
    release();
  }
  await expect(page.locator(".chat-room-skeleton")).toHaveCount(0);
  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  await expect(action).toBeEnabled();
  await action.click();
  await expect(page.getByRole("dialog", { name: "가이드 확인", exact: true })).toBeVisible();
});

test("협업 메시지는 한 번 저장되고 다시 열어도 보인다", async ({ page }, info) => {
  await businessLogin(page);
  await room(page, "QA 조건 협의 · 양측 승인");
  const text = `E2E 협업 전송 확인 · ${info.project.name} · ${Date.now()}`;
  const input = page.getByRole("textbox", { name: "메시지 입력" });
  await input.fill(text);
  const keyboard = await page.evaluate(() => matchMedia("(pointer: fine)").matches);
  if (keyboard) await input.press("Enter");
  else await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
  await expect(input).toHaveValue("");
  if (keyboard) await expect(input).toBeFocused();
  await expect(page.locator(".room-bubble.mine p").filter({ hasText: text })).toHaveCount(1);
  await page.reload();
  await expect(page.locator(".room-bubble.mine p").filter({ hasText: text })).toHaveCount(1);
});

test("대화의 웹 링크는 바로 열 수 있고 문장과 줄바꿈을 보존한다", async ({ page }, info) => {
  await businessLogin(page);
  await room(page, "QA 조건 협의 · 양측 승인");
  const marker = `링크 확인 ${info.project.name} ${Date.now()}`;
  const address = "https://example.com/guide?step=1&lang=ko";
  const text = `${marker}\n제작 가이드를 확인해 주세요 (${address}).\njavascript:alert(1)`;
  const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
  await input.fill(text);
  await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
  await expect(input).toHaveValue("");
  const message = page.locator(".room-bubble.mine p").filter({ hasText: marker });
  await expect(message).toHaveCount(1);
  await expect.poll(() => message.textContent()).toBe(text);
  const link = message.getByRole("link", { name: address, exact: true });
  await expect(link).toHaveAttribute("href", address);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", /noopener/);
  await expect(message.getByRole("link")).toHaveCount(1);
});

test("과거 대화를 읽을 때 새 메시지는 스크롤을 이동시키지 않는다", async ({ page }) => {
  await businessLogin(page);
  const original = await page.evaluate(async () => {
    const { offers } = await (await fetch("/api/business/offers/")).json();
    const offer = offers.find(
      (item: { collaboration: { product_name: string } }) =>
        item.collaboration.product_name === "QA 조건 협의 · 양측 승인",
    );
    const resolved = await (
      await fetch(`/api/business/chat-sessions/resolve/?thread=offer:${offer.id}`)
    ).json();
    return (await (await fetch(`/api/business/chat-sessions/${resolved.session_id}/room/`)).json())
      .room;
  });
  let arrived = false;
  const message = (id: number) => ({
    id,
    mine: false,
    side: "creator",
    kind: "TEXT",
    text: `협업 대화 ${id}\n제작 일정을 함께 확인해 주세요.`,
    payload: {},
    created_at: "2026-09-26T01:00:00Z",
  });
  await page.route("**/room/read/", (route) => route.fulfill({ json: {} }));
  await page.route(/\/chat-sessions\/[^/]+\/room\/(?:\?.*)?$/, (route) => {
    const after = new URL(route.request().url()).searchParams.has("after");
    return route.fulfill({
      json: {
        room: {
          ...original,
          has_more: false,
          last_read: 60,
          last_id: arrived ? 61 : 60,
          messages: after
            ? arrived
              ? [message(61)]
              : []
            : Array.from({ length: 60 }, (_, index) => message(index + 1)),
        },
      },
    });
  });
  await room(page, "QA 조건 협의 · 양측 승인");
  const messages = page.locator(".session-room > .chat-conversation .room-messages");
  await messages.evaluate((element) => {
    element.scrollTop = 250;
    element.dispatchEvent(new Event("scroll"));
  });
  const before = await messages.evaluate((element) => element.scrollTop);
  arrived = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(page.getByRole("button", { name: "새 메시지", exact: true })).toBeVisible();
  expect(
    Math.abs((await messages.evaluate((element) => element.scrollTop)) - before),
  ).toBeLessThanOrEqual(1);
  await page.getByRole("button", { name: "새 메시지", exact: true }).click();
  await expect(page.locator(".room-bubble p").filter({ hasText: "협업 대화 61" })).toBeInViewport();
  await expect(page.getByRole("button", { name: "새 메시지", exact: true })).toHaveCount(0);
});

test("대화에서 채팅 홈으로 돌아오면 목록 위치를 유지한다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 600 });
  // A long list of distinct peers must scroll even when many workflows share one real pair.
  await page.route("**/workspace/?**", async (route) => {
    if (new URL(route.request().url()).searchParams.get("view") !== "overview")
      return route.continue();
    const response = await route.fetch();
    const payload = await response.json();
    const group = payload.groups?.queue;
    if (group?.items.length) {
      const source = group.items[0] as ThreadSummary;
      group.items = Array.from({ length: 15 }, (_, index) => {
        const sessionId = index === 4 ? source.session_id! : crypto.randomUUID();
        return {
          ...source,
          id: `session:${sessionId}`,
          session_id: sessionId,
          last_at: new Date(Date.now() - index * 60_000).toISOString(),
        };
      });
      group.count = 15;
      group.next_cursor = null;
    }
    await route.fulfill({ response, json: payload });
  });
  await businessLogin(page);
  const card = page.locator(".chat-overview-card-main:visible").nth(4);
  await card.scrollIntoViewIfNeeded();
  const main = page.locator(".chat-main > .workspace-main");
  const position = await main.evaluate((element) => element.scrollTop);
  expect(position).toBeGreaterThan(0);
  await card.click();
  await expect(page.locator(".chat-main-header:visible")).toHaveCount(1);
  await page.getByRole("button", { name: "채팅 홈으로" }).click();
  await expect
    .poll(async () => Math.abs((await main.evaluate((element) => element.scrollTop)) - position))
    .toBeLessThanOrEqual(1);
  // 보드 카드뿐 아니라 PC 왼쪽 목록으로 연 대화에서도 복귀 위치를 보존한다.
  await page.setViewportSize({ width: 1280, height: 600 });
  await page.locator(".chat-overview-card-main:visible").nth(4).scrollIntoViewIfNeeded();
  const railPosition = await main.evaluate((element) => element.scrollTop);
  expect(railPosition).toBeGreaterThan(0);
  await page.locator(".workspace-room-item:visible").first().click();
  await expect(page.locator(".chat-main-header:visible")).toHaveCount(1);
  await page.getByRole("button", { name: "채팅 홈으로" }).click();
  await expect
    .poll(async () =>
      Math.abs((await main.evaluate((element) => element.scrollTop)) - railPosition),
    )
    .toBeLessThanOrEqual(1);
});
