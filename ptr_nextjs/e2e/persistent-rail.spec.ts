import { expect, test } from "@playwright/test";
import { businessLogin, creatorLogin, creatorUrl, openChat } from "./qa";

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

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
