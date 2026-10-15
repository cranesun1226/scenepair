import { expect, test } from "@playwright/test";
import { businessLogin, creatorLogin, businessUrl, creatorUrl } from "./qa";
import type { ThreadSummary } from "../src/lib/matching-api";

for (const side of ["business", "creator"] as const) {
  test(`${side}: 저장된 전송의 응답을 잃어도 재진입 후 같은 첨부 메시지를 한 번만 보낸다`, async ({
    page,
  }) => {
    await (side === "business" ? businessLogin(page) : creatorLogin(page));
    const root = side === "business" ? businessUrl : creatorUrl;
    const prefix = side === "business" ? "business" : "matching";
    const homeUrl = `${root}/console${side === "creator" ? "/chat" : ""}`;
    const payload = await (
      await page.request.get(`${root}/api/${prefix}/workspace/?sessions=1`)
    ).json();
    const session = payload.groups.queue.items[0] as ThreadSummary;
    await page.goto(`${homeUrl}?thread=${encodeURIComponent(session.id)}`);
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    await expect(input).toBeEnabled();
    await page.locator(".session-room > .chat-conversation input[type=file]").setInputFiles({
      name: "retry.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("synthetic retry attachment"),
    });
    await expect(page.locator(".composer-files li")).toHaveCount(1);
    const requests: unknown[] = [];
    const ids: number[] = [];
    await page.route("**/chat-sessions/*/room/messages/", async (route) => {
      requests.push(route.request().postDataJSON());
      const response = await route.fetch();
      expect(response.ok()).toBe(true);
      ids.push((await response.json()).message.id);
      if (requests.length === 1)
        await route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } });
      else await route.fulfill({ response });
    });
    const text = `응답 유실 재시도 ${side} ${crypto.randomUUID()}`;
    await input.fill(text);
    await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
    await expect(page.getByRole("button", { name: "전송 결과 확인", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "채팅 홈으로", exact: true }).click();
    await page
      .locator(".chat-overview:visible .chat-overview-card")
      .filter({ hasText: session.title })
      .locator(".chat-overview-card-main")
      .click();
    await expect(input).toBeDisabled();
    await page.getByRole("button", { name: "전송 결과 확인", exact: true }).click();
    await expect(input).toBeEnabled();
    await expect(input).toHaveValue("");
    expect(requests).toHaveLength(2);
    expect(requests[1]).toEqual(requests[0]);
    expect(ids[1]).toBe(ids[0]);
    const bubble = page.locator(".session-room .room-bubble").filter({ hasText: text });
    await expect(bubble).toHaveCount(1);
    const href = await bubble.getByRole("link").getAttribute("href");
    const download = await page.request.get(new URL(href!, root).href);
    expect(await download.text()).toBe("synthetic retry attachment");
  });

  test(`${side}: 같은 상대는 하나의 영구 방이며 협업 변경·재접속·보관 후에도 대화가 이어진다`, async ({
    page,
  }) => {
    test.setTimeout(120_000);
    await (side === "business" ? businessLogin(page) : creatorLogin(page));
    const root = side === "business" ? businessUrl : creatorUrl;
    const prefix = side === "business" ? "business" : "matching";
    const homeUrl = `${root}/console${side === "creator" ? "/chat" : ""}`;
    const payload = await (
      await page.request.get(`${root}/api/${prefix}/workspace/?view=sidebar&queue=1&sessions=1`)
    ).json();
    const rows = payload.groups.queue.items as ThreadSummary[];
    const session = rows.find((row) => (row.context_count || 0) >= 2)!;
    expect(session).toBeTruthy();
    expect(new Set(rows.map((row) => row.id)).size).toBe(rows.length);
    await page.goto(homeUrl);
    const home = page.locator(".chat-overview:visible");
    await expect(home.getByRole("tab", { name: /^대화/ })).toBeVisible();
    const peer = home
      .locator(".chat-overview-card")
      .filter({ has: page.getByText(session.title, { exact: true }) });
    await expect(peer).toHaveCount(1);
    await peer.locator(".chat-overview-card-main").click();
    await expect(page).toHaveURL(new RegExp(`thread=session(?:%3A|:)${session.session_id}`));
    const input = page
      .getByRole("textbox", { name: "메시지 입력", exact: true })
      .filter({ visible: true });
    await expect(input).toBeEnabled();
    const chat = page.locator(".session-room > .chat-conversation");
    await expect(chat.locator(".chat-main-header strong").first()).toHaveText(session.title);
    const message = `지속되는 1대1 방 확인 ${side} ${crypto.randomUUID()}`;
    await input.fill(message);
    await page
      .getByRole("button", { name: "메시지 보내기", exact: true })
      .filter({ visible: true })
      .click();
    await expect(input).toHaveValue("");
    await expect(chat.locator(".room-bubble").filter({ hasText: message })).toBeVisible();
    await input.fill("협업을 바꿔도 유지할 초안");
    if ((page.viewportSize()?.width || 1440) < 921)
      await page
        .getByRole("button", { name: "협업 관리", exact: true })
        .filter({ visible: true })
        .click();
    const selector = page.getByRole("combobox", { name: "협업 정보 선택", exact: true });
    await expect(selector).toBeVisible();
    const options = await selector
      .locator("option")
      .evaluateAll((nodes) => nodes.map((node) => (node as HTMLOptionElement).value));
    expect(options.length).toBeGreaterThan(1);
    const before = new URL(page.url()).searchParams.get("thread");
    const current = await selector.inputValue();
    const next = options.find((value) => value !== current)!;
    await selector.selectOption(next);
    expect(new URL(page.url()).searchParams.get("thread")).toBe(before);
    if ((page.viewportSize()?.width || 1440) < 921)
      await page.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
    await expect(input).toHaveValue("협업을 바꿔도 유지할 초안");
    await expect(chat.locator(".room-bubble").filter({ hasText: message })).toBeVisible();
    await input.fill("");
    // Old workflow URLs resolve to the same persistent room, preserving the old messages.
    await page.goto(`${homeUrl}?thread=${encodeURIComponent(next)}`);
    await expect(page).toHaveURL(new RegExp(`thread=session(?:%3A|:)${session.session_id}`));
    await expect(
      page.locator(".session-room .room-bubble").filter({ hasText: message }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: "채팅 홈으로", exact: true })
      .filter({ visible: true })
      .click();
    const sidebar = page.getByRole("region", { name: "채팅 목록", exact: true });
    if (!(await sidebar.isVisible()))
      await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    const row = sidebar
      .locator(".workspace-room-row")
      .filter({ has: page.locator(`[data-thread-id="${session.id}"]`) });
    await expect(row).toHaveCount(1);
    await row.getByRole("button", { name: /목록에서 삭제:/ }).click();
    await page
      .getByRole("dialog", { name: "대화를 목록에서 삭제할까요?" })
      .getByRole("button", { name: "목록에서 삭제", exact: true })
      .click();
    await expect(row).toHaveCount(0);
    if ((page.viewportSize()?.width || 1440) < 921)
      await page
        .getByRole("button", { name: "메뉴 닫기", exact: true })
        .click({ position: { x: (page.viewportSize()?.width || 390) - 4, y: 20 } });
    await home.getByRole("tab", { name: /보관함/ }).click();
    const saved = home.locator(".chat-overview-card").filter({ hasText: session.title });
    await expect(saved).toHaveCount(1);
    await saved.getByRole("button", { name: /목록에 복원:/ }).click();
    await home.getByRole("tab", { name: /^대화/ }).click();
    await home
      .locator(".chat-overview-card")
      .filter({ hasText: session.title })
      .locator(".chat-overview-card-main")
      .click();
    await expect(
      page.locator(".session-room .room-bubble").filter({ hasText: message }),
    ).toBeVisible();
    expect(
      await page.locator(".chat-main").evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true);
  });
}
