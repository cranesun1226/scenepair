import { expect, test, type Locator } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
import type { ThreadSummary } from "../src/lib/matching-api";

async function geometry(node: Locator) {
  return node.evaluate((element) => {
    const { x, y, width, height } = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    return { x, y, width, height, font: style.font, lineHeight: style.lineHeight };
  });
}

test("채팅 홈에서 상세 로딩을 거쳐도 헤더·입력창·패널 탭이 움직이지 않는다", async ({ page }) => {
  await creatorLogin(page);
  const payload = await (
    await page.request.get(`${creatorUrl}/api/matching/workspace/?sessions=1&view=overview&queue=1`)
  ).json();
  const session = (payload.groups.queue.items as ThreadSummary[]).find(
    (row) => (row.context_count || 0) > 1,
  )!;
  expect(session).toBeTruthy();
  await page.goto(`${creatorUrl}/console/chat`);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(`**/chat-sessions/${session.session_id}/room/**`, async (route) => {
    if (route.request().method() === "GET") await gate;
    await route.continue();
  });
  try {
    await page
      .locator(".chat-overview-card")
      .filter({ hasText: session.title })
      .locator(".chat-overview-card-main")
      .click();
    await expect(page.locator(".chat-room-skeleton")).toBeVisible();
    const header = page.locator(".chat-main-header:visible");
    await expect(header).toHaveCount(1);
    const input = page.locator(".chat-composer-dock textarea:visible");
    await expect(input).toBeDisabled();
    const before = await Promise.all([geometry(header), geometry(input)]);
    const rail = page.locator(".console-context-rail > .chat-detail-panel[open]");
    const desktop = (page.viewportSize()?.width || 0) >= 921;
    const railBefore = desktop
      ? await Promise.all([
          geometry(rail.locator(".chat-detail-heading")),
          geometry(rail.locator(".management-context > .tabs")),
          geometry(rail.locator(".session-context-select")),
        ])
      : [];
    release();
    await expect(page.locator(".chat-room-skeleton")).toHaveCount(0);
    await expect(input).toBeEnabled();
    const after = await Promise.all([geometry(header), geometry(input)]);
    if (desktop) {
      await expect(rail.locator(".skeleton-block")).toHaveCount(0);
      after.push(
        ...(await Promise.all([
          geometry(rail.locator(".chat-detail-heading")),
          geometry(rail.locator(".management-context > .tabs")),
          geometry(rail.locator(".session-context-select")),
        ])),
      );
    }
    for (const [index, pending] of [...before, ...railBefore].entries()) {
      for (const key of ["x", "y", "width", "height"] as const)
        expect(Math.abs(pending[key] - after[index][key]), `${index}: ${key}`).toBeLessThanOrEqual(
          1,
        );
      expect(after[index].font).toBe(pending.font);
      expect(after[index].lineHeight).toBe(pending.lineHeight);
    }
    await input.fill("입력창 배치 확인");
    const typed = await geometry(input);
    expect(typed.width).toBe(after[1].width);
    expect(typed.height).toBe(after[1].height);
    await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
    await expect(input).toHaveValue("");
    await expect(input).toBeEnabled();
    const sent = await geometry(input);
    expect(sent.width).toBe(typed.width);
    expect(sent.height).toBe(typed.height);
    expect(await page.getByText("Enter 전송 · Shift+Enter 줄바꿈").count()).toBe(0);
    expect(await page.getByText("초안 보관 안내").count()).toBe(0);
    expect(
      await page.locator(".chat-main").evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true);
  } finally {
    release();
    await page.unrouteAll({ behavior: "wait" });
  }
});
