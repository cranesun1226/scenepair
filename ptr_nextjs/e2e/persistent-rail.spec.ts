import { artifactDirectory } from "./artifacts";
import { expect, test, type Page } from "@playwright/test";
import { writeFileSync } from "node:fs";
import { businessLogin, creatorLogin, creatorUrl, openChat } from "./qa";

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

async function bounds(page: Page) {
  return page.evaluate(() => {
    const rect = (selector: string) => {
      const node = document.querySelector(selector)!;
      const r = node.getBoundingClientRect();
      return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right };
    };
    return {
      viewport: { width: innerWidth, height: innerHeight },
      documentWidth: document.documentElement.scrollWidth,
      left: rect(".console-sidebar"),
      center: rect(".console-main"),
      right: rect(".console-context-rail"),
      panel: rect(".chat-detail-panel"),
    };
  });
}

test("새 탐색·새로고침의 기본 레일은 포커스를 가져오지 않고 모바일 진입을 유지한다", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market`);
  const panel = page.locator(".chat-detail-panel");
  for (const reload of [false, true]) {
    if (reload) await page.reload();
    await expect(page.locator(".advertiser-row").first()).toBeVisible();
    await expect(panel).toBeVisible();
    await expect
      .poll(() => page.evaluate(() => !!document.activeElement?.closest(".chat-detail-panel")))
      .toBe(false);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(panel).toHaveAttribute("aria-modal", "true");
  await expect(panel).not.toHaveAttribute("open", "");
  const trigger = page.getByRole("button", { name: "필터", exact: true });
  await trigger.click();
  await expect(panel).toBeVisible();
  await expect.poll(() => panel.evaluate((node) => node.matches(":modal"))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await expect(panel).not.toHaveAttribute("open", "");
  // 사용자가 레일에 둔 포커스는 축소 후에도 같은 입력에서 이어진다.
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(panel).toHaveAttribute("aria-modal", "false");
  const checkbox = panel.getByRole("checkbox", { name: "진행 중 제외", exact: true });
  await checkbox.focus();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => panel.evaluate((node) => node.matches(":modal"))).toBe(true);
  await expect(checkbox).toBeFocused();
});

for (const role of ["business", "creator"] as const) {
  test(`${role}: 앱 셸 좌우 고정 레일·기본 필터·모바일 복귀`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await page.getByRole("button", { name: "탐색", exact: true }).click();
    const panel = page.locator(".chat-detail-panel");
    await expect(panel.getByRole("checkbox", { name: "진행 중 제외", exact: true })).toBeVisible();
    await expect(
      page.locator(role === "business" ? ".creator-row" : ".advertiser-row").first(),
    ).toBeVisible();
    for (const width of [1440, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      await expect.poll(async () => (await bounds(page)).right.right).toBe(width);
      const b = await bounds(page);
      expect(b.left).toMatchObject({ x: 0, y: 0, width: 248, height: 900 });
      expect(b.right).toMatchObject({ x: width - 248, y: 0, width: 248, height: 900 });
      expect(b.center.x).toBe(b.left.right);
      expect(b.center.right).toBe(b.right.x);
      expect(b.documentWidth).toBe(width);
      expect(b.panel.y).toBe(0);
      expect(b.panel.height).toBe(900);
      await expect(page.getByRole("button", { name: "필터", exact: true })).not.toBeVisible();
      await expect(panel.getByRole("button", { name: "탐색 조건 닫기", exact: true })).toHaveCount(
        0,
      );
      writeFileSync(
        `${artifactDirectory}/rail-${role}-${width}-bounds.json`,
        JSON.stringify(b, null, 2),
      );
      await page.screenshot({ path: `${artifactDirectory}/rail-${role}-${width}.png` });
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(panel).not.toBeVisible();
    await page.screenshot({ path: `${artifactDirectory}/rail-${role}-390-default.png` });
    const trigger = page.getByRole("button", { name: "필터", exact: true });
    await trigger.click();
    await expect(panel).toBeVisible();
    await expect(panel).toHaveAttribute("aria-modal", "true");
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.screenshot({ path: `${artifactDirectory}/rail-${role}-390.png` });
    await page.keyboard.press("Escape");
    await expect(panel).not.toBeVisible();
    await expect(trigger).toBeFocused();
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(panel).toBeVisible();
  });
}

test("협업방은 중앙 대화와 셸 우측 조건·일정을 기본 표시한다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await businessLogin(page);
  await page
    .locator(".workspace-room-item")
    .filter({ hasText: "QA 가이드 전달 · 인플루언서 확인" })
    .click();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
  const panel = page.locator(".chat-detail-panel");
  await expect(panel.getByRole("button", { name: "월 달력", exact: true })).not.toBeVisible();
  await page.screenshot({ path: `${artifactDirectory}/rail-chat-1440-default.png` });
  await panel
    .locator("summary")
    .filter({ hasText: /^일정$/ })
    .click();
  await expect(panel.getByRole("button", { name: "월 달력", exact: true })).toBeVisible();
  for (const width of [1440, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(async () => (await bounds(page)).right.right).toBe(width);
    const b = await bounds(page);
    expect(b.left.width).toBe(b.right.width);
    expect(b.right).toMatchObject({ y: 0, height: 900 });
    expect(b.documentWidth).toBe(width);
    await expect(page.getByRole("button", { name: "협업 관리", exact: true })).not.toBeVisible();
    expect((await page.locator(".chat-conversation").boundingBox())!.width).toBeGreaterThan(700);
    writeFileSync(
      `${artifactDirectory}/rail-chat-${width}-bounds.json`,
      JSON.stringify(b, null, 2),
    );
    await page.screenshot({ path: `${artifactDirectory}/rail-chat-${width}.png` });
  }
  await page.getByRole("textbox", { name: "메시지 입력", exact: true }).focus();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(panel).not.toBeVisible();
  await page.screenshot({ path: `${artifactDirectory}/rail-chat-390-default.png` });
  await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  await expect(panel).toBeVisible();
  await page.screenshot({ path: `${artifactDirectory}/rail-chat-390.png` });
});

test("새 제안의 지연된 상대 응답은 권한 초기화 뒤 레일과 폼을 다시 채우지 않는다", async ({
  page,
}) => {
  await creatorLogin(page);
  const { channels } = await (await page.request.get(`${creatorUrl}/api/channels/`)).json();
  const channel = channels.find((item: { status: string }) => item.status === "CONNECTED");
  const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json();
  const offer = offers[0];
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/matching/inquiries/resolve/?*", async (route) => {
    await held;
    await route.fulfill({
      json: {
        thread: null,
        context: {
          channel_id: channel.id,
          advertiser_id: offer.advertiser.id,
          company_name: "권한 초기화 후 보이면 안 되는 합성 상대",
          channel_title: channel.metadata.title,
          channel_youtube_id: channel.youtube_id,
          company_website: "",
          ppl_type: offer.ppl_type,
        },
      },
    });
  });
  const target = {
    channel_id: channel.id,
    advertiser_id: offer.advertiser.id,
    ppl_type: offer.ppl_type,
  };
  const url = new URL(creatorUrl);
  url.searchParams.set("thread", `draft:${encodeURIComponent(JSON.stringify(target))}`);
  await page.goto(url.href);
  await expect(page.locator(".chat-detail-panel")).toContainText("협업 정보 확인 중");
  await page.evaluate(() =>
    window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "ACCESS_DENIED" })),
  );
  release();
  await expect(page.locator(".chat-detail-panel")).toContainText("협업 정보를 불러오지 못했습니다");
  await expect(
    page.getByText("권한 초기화 후 보이면 안 되는 합성 상대", { exact: true }),
  ).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "제안 메시지", exact: true })).toHaveCount(0);
});

for (const role of ["business", "creator"] as const) {
  test(`${role}: 로딩 레일 교체는 열린 전체 메뉴의 포커스를 가져오지 않는다`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    let release!: () => void;
    const ready = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route(/\/offers\/[^/]+\/room\/(?:\?.*)?$/, async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const response = await route.fetch();
      await ready;
      await route.fulfill({ response });
    });
    await openChat(page, "QA 기획안 제출 · 광고주 검수");
    await expect(page.locator(".chat-detail-panel")).toContainText("대화 정보 확인 중");
    const more = page.getByRole("button", { name: "전체 메뉴" });
    await more.press("Enter");
    const menu = page.getByRole("navigation", {
      name: role === "business" ? "광고주 메뉴" : "인플루언서 메뉴",
    });
    await expect(menu).toBeVisible();
    await expect(menu.locator("button").first()).toBeFocused();
    release();
    await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
    await expect(menu).toBeVisible();
    await expect(menu.locator("button").first()).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(page.locator(".console-sidebar")).toBeHidden();
    await expect(more).toBeFocused();
  });
}
